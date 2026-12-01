import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from workbench import goals_plans
from workbench.agents import work_once
from workbench.server import mutate, snapshot
from workbench.store import Problem, Store, claim, finish, one, rows


class GoalsPlansTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.old_mode = os.environ.get("APLIOT_AGENT_MODE")
        os.environ["APLIOT_AGENT_MODE"] = "local"

    def tearDown(self):
        if self.old_mode is None:
            os.environ.pop("APLIOT_AGENT_MODE", None)
        else:
            os.environ["APLIOT_AGENT_MODE"] = self.old_mode

    def _finish_task_stub(self, tid: str, outputs_by_phase: dict | None = None):
        outputs_by_phase = outputs_by_phase or {}
        while True:
            with self.store.tx() as db:
                t = one(db, "SELECT status FROM tasks WHERE id=?", (tid,))
                if t["status"] != "queued":
                    return t["status"]
                job = claim(db, {"codex", "antigravity", "deepseek", "local"})
                if not job or job["id"] != tid:
                    return t["status"]
            phase = job["phase"]
            if phase in ("验收", "测试与验收"):
                res = {"pass": True, "output": outputs_by_phase.get(phase, "验收通过")}
            else:
                res = {"output": outputs_by_phase.get(phase, f"**核心结论**：完成阶段 {phase}")}
            with self.store.tx() as db:
                finish(db, job, res)

    def test_propose_launch_idempotent_and_autonomous_milestone_loop(self):
        future_due = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
        with self.store.tx() as db:
            proposal = goals_plans.propose_goal(
                db,
                self.temp.name,
                {"line": "personal", "intent": "优化移动端验收体验并补齐单元测试", "due": future_due},
            )
        self.assertEqual(proposal["source"], "heuristic")
        self.assertTrue(len(proposal["criteria"]) >= 2)
        self.assertTrue(len(proposal["boundaries"]) >= 2)
        self.assertTrue(len(proposal["milestones"]) >= 2)
        if proposal["questions"]:
            self.assertTrue(any(o.get("recommended") for o in proposal["questions"][0]["options"]))

        req_id = "goal-launch-req-1"
        with self.store.tx() as db:
            launched = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "title": proposal["title"],
                    "summary": proposal["summary"],
                    "criteria": proposal["criteria"],
                    "boundaries": proposal["boundaries"],
                    "questions": proposal["questions"],
                    "milestones": proposal["milestones"][:2],
                    "autonomy": "auto",
                    "due": future_due,
                    "auto_schedule_review": True,
                    "request_id": req_id,
                },
            )
            launched_again = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "title": proposal["title"],
                    "request_id": req_id,
                },
            )
        self.assertEqual(launched["id"], launched_again["id"])
        gid = launched["id"]
        self.assertTrue(launched["first_task_id"])
        self.assertTrue(launched["schedule_id"])

        # Complete Milestone 1 -> should auto-dispatch Milestone 2 with collab link
        m1_tid = launched["first_task_id"]
        self.assertEqual(self._finish_task_stub(m1_tid), "done")

        with self.store.tx() as db:
            detail = goals_plans.get_goal_detail(db, gid)
            self.assertEqual(detail["status"], "active")
            self.assertEqual(detail["done_count"], 1)
            m2_tid = detail["milestones"][1]["task_id"]
            self.assertTrue(m2_tid)
            links = rows(db, "SELECT * FROM task_links WHERE src_task=? AND dst_task=?", (m2_tid, m1_tid))
            self.assertEqual(len(links), 1)
            self.assertEqual(links[0]["kind"], "context_ref")

        # Complete Milestone 2 -> should auto-dispatch final_review task
        self.assertEqual(self._finish_task_stub(m2_tid), "done")
        with self.store.tx() as db:
            detail2 = goals_plans.get_goal_detail(db, gid)
            final_tid = detail2["final_review_task_id"]
            self.assertTrue(final_tid)

        # Complete final_review -> goal enters review state -> confirm complete -> done
        self.assertEqual(self._finish_task_stub(final_tid), "done")
        with self.store.tx() as db:
            detail3 = goals_plans.get_goal_detail(db, gid)
            self.assertEqual(detail3["status"], "review")
            mutate(db, "/api/goal/action", {"id": gid, "action": "complete", "revision": detail3["revision"]})
            detail4 = goals_plans.get_goal_detail(db, gid)
            self.assertEqual(detail4["status"], "done")

    def test_goal_blocker_pause_resume_update_and_delete(self):
        with self.store.tx() as db:
            res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "title": "验证目标受阻与生命周期",
                    "criteria": [{"text": "可暂停恢复更新删除", "checked": True}],
                    "milestones": [
                        {"id": "m1", "title": "步骤1", "body": "做步骤1", "flow": "brief"},
                        {"id": "m2", "title": "步骤2", "body": "做步骤2", "flow": "brief"},
                    ],
                    "request_id": "goal-lifecycle-1",
                },
            )
            gid = res["id"]
            tid = res["first_task_id"]
            job = claim(db, {"codex"})
            self.assertEqual(job["id"], tid)
            # Trigger 3rd-try blocked error
            db.execute("UPDATE tasks SET tries=3 WHERE id=?", (tid,))
            finish(db, job, error="缺失关键环境配置")
            detail = goals_plans.get_goal_detail(db, gid)
            self.assertEqual(detail["status"], "blocked")
            self.assertIn("缺失关键环境配置", detail["summary"])

            # Pause & Resume
            p_res = mutate(db, "/api/goal/action", {"id": gid, "action": "pause", "revision": detail["revision"]})
            self.assertEqual(p_res["goal"]["status"], "paused")
            r_res = mutate(db, "/api/goal/action", {"id": gid, "action": "resume", "revision": p_res["goal"]["revision"]})
            self.assertEqual(r_res["goal"]["status"], "active")

            # Stale revision -> 409
            with self.assertRaises(Problem) as ctx:
                mutate(db, "/api/goal/update", {"id": gid, "revision": 1, "title": "旧版本冲突"})
            self.assertEqual(ctx.exception.status, 409)

            # Valid update + archive + delete
            u_res = mutate(
                db,
                "/api/goal/update",
                {"id": gid, "revision": r_res["goal"]["revision"], "title": "更新后标题", "criteria": ["新标准A"]},
            )
            self.assertEqual(u_res["goal"]["title"], "更新后标题")
            a_res = mutate(db, "/api/goal/action", {"id": gid, "action": "archive", "revision": u_res["goal"]["revision"]})
            self.assertEqual(a_res["goal"]["status"], "archived")
            del_res = mutate(db, "/api/goal/action", {"id": gid, "action": "delete", "revision": a_res["goal"]["revision"]})
            self.assertTrue(del_res["ok"])
            self.assertFalse(rows(db, "SELECT id FROM goals WHERE id=?", (gid,)))
            self.assertFalse(rows(db, "SELECT goal FROM goal_specs WHERE goal=?", (gid,)))

    def test_plan_mode_confirm_revise_conflict_and_cancel(self):
        with self.store.tx() as db:
            run_res = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "personal",
                    "title": "Plan 模式测试任务",
                    "body": "重构目标交互并保持兼容",
                    "flow": "build",
                    "agent": "codex",
                    "reviewer": "codex",
                    "plan_mode": True,
                    "request_id": "plan-req-1",
                },
            )
            tid = run_res["id"]
            job = claim(db, {"codex"})
            self.assertEqual(job["id"], tid)
            self.assertEqual(job["phase"], "制定方案")
            self.assertTrue(job["plan_readonly"])

        plan_json = json.dumps(
            {
                "summary": "先补齐后端状态机，再接入前端确认卡。",
                "criteria": ["保持旧接口兼容", "通过全部单测"],
                "questions": [
                    {
                        "id": "q1",
                        "question": "默认推进策略选哪种？",
                        "options": [
                            {"label": "批准后全自动跑完", "recommended": True},
                            {"label": "每步停下确认", "recommended": False},
                        ],
                    }
                ],
                "steps": [
                    {"id": "s1", "title": "新增表结构", "detail": "在 goals_plans.py 建表", "risk": "write"},
                    {"id": "s2", "title": "跑通测试", "detail": "执行 unittest", "risk": "low"},
                ],
            },
            ensure_ascii=False,
        )
        with self.store.tx() as db:
            finish(db, job, {"output": f"```json\n{plan_json}\n```"})
            t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t["status"], "waiting")
            self.assertEqual(t["reason"], "plan_confirm")
            plan = goals_plans.get_task_plan(db, tid)
            self.assertEqual(plan["status"], "awaiting_confirm")
            self.assertEqual(len(plan["steps"]), 2)

            # Revise sends back to stage 0
            rev_res = mutate(
                db,
                "/api/task/plan/confirm",
                {"id": tid, "decision": "revise", "revision": plan["revision"], "user_note": "补充边界测试步骤"},
            )
            self.assertEqual(rev_res["plan"]["status"], "revising")
            t_rev = one(db, "SELECT status,stage FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_rev["status"], "queued")
            self.assertEqual(t_rev["stage"], 0)

            job2 = claim(db, {"codex"})
            self.assertEqual(job2["phase"], "制定方案")
            finish(db, job2, {"output": plan_json})
            plan2 = goals_plans.get_task_plan(db, tid)
            self.assertEqual(plan2["status"], "awaiting_confirm")

            # Stale revision -> 409
            with self.assertRaises(Problem) as err_409:
                mutate(db, "/api/task/plan/confirm", {"id": tid, "decision": "approve", "revision": 1})
            self.assertEqual(err_409.exception.status, 409)

            # Approve wakes task to stage 1 queued with compiled material
            app_res = mutate(
                db,
                "/api/task/plan/confirm",
                {
                    "id": tid,
                    "decision": "approve",
                    "revision": plan2["revision"],
                    "criteria": [{"id": "c1", "text": "保持兼容且新增单测通过", "checked": True}],
                    "questions": plan2["questions"],
                    "steps": plan2["steps"],
                    "autonomy": "auto",
                    "user_note": "请优先保证兼容性",
                    "request_id": "plan-app-1",
                },
            )
            self.assertEqual(app_res["plan"]["status"], "approved")
            t_app = one(db, "SELECT status,stage,reason FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_app["status"], "queued")
            self.assertEqual(t_app["stage"], 1)
            self.assertEqual(t_app["reason"], "")
            mats = rows(db, "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id DESC LIMIT 1", (tid,))
            self.assertIn("用户已批准执行方案", mats[0]["body"])

        # Complete remaining stages -> done
        self.assertEqual(self._finish_task_stub(tid), "done")

        # Test cancel on another plan task
        with self.store.tx() as db:
            c_res = mutate(
                db,
                "/api/candidate/run",
                {"line": "personal", "title": "取消测试", "body": "测试取消", "plan_mode": True, "request_id": "plan-cancel-1"},
            )
            ctid = c_res["id"]
            cjob = claim(db, {"codex", "antigravity", "deepseek"})
            finish(db, cjob, {"output": plan_json})
            cplan = goals_plans.get_task_plan(db, ctid)
            mutate(db, "/api/task/plan/confirm", {"id": ctid, "decision": "cancel", "revision": cplan["revision"]})
            self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (ctid,))["status"], "paused")
            self.assertEqual(goals_plans.get_task_plan(db, ctid)["status"], "cancelled")

    def test_session_compact_and_legacy_goal_compat(self):
        with self.store.tx() as db:
            legacy = mutate(db, "/api/goal", {"line": "personal", "title": "旧入口目标", "metric": "兼容旧接口"})
            snap = snapshot(db, self.temp.name)
            g = next(x for x in snap["goals"] if x["id"] == legacy["id"])
            self.assertEqual(g["status"], "active")
            plan_cand = mutate(db, "/api/goal/plan", {"id": legacy["id"]})
            self.assertTrue(plan_cand["id"])

            # Task compact
            run_res = mutate(
                db,
                "/api/candidate/run",
                {"line": "personal", "title": "压缩测试", "body": "测试上下文压缩", "flow": "quick", "request_id": "cmp-1"},
            )
            cmp_res = mutate(db, "/api/session/compact", {"kind": "task", "id": run_res["id"]})
            self.assertTrue(cmp_res["ok"])
            self.assertIn("已压缩", cmp_res["summary"])


if __name__ == "__main__":
    unittest.main()
