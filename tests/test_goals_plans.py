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
            if phase in ("验收", "独立验收", "测试与验收"):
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
                    "reviewer": "antigravity",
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

    def test_goal_tree_risk_chain_external_gate_approval_and_pm_chat(self):
        future_due = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
        start_d = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES('veeco','veeco',0,1)")
            res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "veeco",
                    "scope": "org",
                    "title": "Veeco v0.3.0 团队协作与目标发布",
                    "start_date": start_d,
                    "due": future_due,
                    "phases": [
                        {"id": "p1", "title": "阶段 1 · 联机底座打通", "date_range": "12/01–12/09"},
                        {"id": "p2", "title": "阶段 2 · 跨人委派与联调", "date_range": "12/08–12/18"},
                    ],
                    "milestones": [
                        {
                            "id": "m1",
                            "phase_id": "p1",
                            "title": "Org Hub 私网暴露与联机",
                            "owner_type": "agent",
                            "owner_label": "Antigravity",
                            "flow": "brief",
                            "deps": [],
                        },
                        {
                            "id": "m2",
                            "phase_id": "p2",
                            "title": "飞书交互卡权限边界确认",
                            "owner_type": "external",
                            "owner_label": "林川·飞书",
                            "status": "blocked",
                            "wait_text": "等回复 18h",
                            "deps": ["m1"],
                        },
                        {
                            "id": "m3",
                            "phase_id": "p2",
                            "title": "双机 Org Hub 联调验收",
                            "owner_type": "external",
                            "owner_label": "陈默·Agent",
                            "status": "pending",
                            "deps": ["m2"],
                        },
                    ],
                    "request_id": "tree-goal-1",
                },
            )
            gid = res["id"]
            g = res["goal"]
            self.assertEqual(g["scope"], "org")
            self.assertEqual(g["scope_label"], "团队 · veeco")
            self.assertEqual(len(g["phases"]), 2)
            self.assertEqual(len(g["nodes"]), 3)
            self.assertIn("m2->m3", g["risk_dep_edges"])
            self.assertIn("m2", g["risk_chain_ids"])
            self.assertIn("m3", g["risk_chain_ids"])
            # Blocked external node synthesizes a pending nudge approval card
            self.assertGreaterEqual(g["pending_approvals_count"], 1)
            ap_id = g["pending_approvals"][0]["id"]

            # Confirm approval -> records action & updates wait_text
            ap_res = mutate(
                db,
                "/api/goal/approval",
                {"goal_id": gid, "approval_id": ap_id, "action": "confirm", "revision": g["revision"]},
            )
            self.assertEqual(ap_res["goal"]["pending_approvals_count"], 0)
            self.assertTrue(any(e["kind"] == "action" for e in ap_res["goal"]["pm_feed"]))

            # PM chat: add task node + generate progress briefing + draft nudge without auto-send
            chat_add = mutate(db, "/api/goal/pm-chat", {"goal_id": gid, "text": "加一个任务：补充移动端验收截图"})
            self.assertTrue(chat_add["mutated"])
            self.assertEqual(len(chat_add["goal"]["nodes"]), 4)

            chat_rep = mutate(db, "/api/goal/pm-chat", {"goal_id": gid, "text": "给我出一份当前进度周报"})
            self.assertIn("总进度", chat_rep["reply"])

            chat_nudge = mutate(db, "/api/goal/pm-chat", {"goal_id": gid, "text": "帮我催一下林川"})
            self.assertGreaterEqual(chat_nudge["goal"]["pending_approvals_count"], 1)

            # Explicit node create + node update (mark done)
            add_res = mutate(
                db,
                "/api/goal/node/create",
                {
                    "goal_id": gid,
                    "title": "拍板 UI 终稿",
                    "phase_id": "p2",
                    "owner_type": "me",
                    "owner_label": "我",
                    "deps": ["m1"],
                    "revision": chat_nudge["goal"]["revision"],
                },
            )
            new_nid = add_res["node_id"]
            done_res = mutate(
                db,
                "/api/goal/node/update",
                {"goal_id": gid, "node_id": new_nid, "status": "done", "revision": add_res["goal"]["revision"]},
            )
            done_node = next(n for n in done_res["goal"]["nodes"] if n["id"] == new_nid)
            self.assertEqual(done_node["status"], "done")
            self.assertEqual(done_node["pct"], 100)

        # Complete m1 -> downstream external node m3 / blocked m2 must NOT auto-dispatch silently
        m1_tid = res["first_task_id"]
        self.assertTrue(m1_tid)
        self.assertEqual(self._finish_task_stub(m1_tid), "done")
        with self.store.tx() as db:
            g_after = goals_plans.get_goal_detail(db, gid)
            m1_node = next(n for n in g_after["nodes"] if n["id"] == "m1")
            self.assertEqual(m1_node["status"], "done")
            m3_node = next(n for n in g_after["nodes"] if n["id"] == "m3")
            self.assertEqual(m3_node["task_id"], "")

    def test_goal_milestone_title_not_drowned_by_goal_prefix(self):
        from workbench import secretary_prep, server
        from workbench.store import confirm, create_candidate

        # 1. Pure helper edge cases
        g_long = "Veeco v0.3.0 团队协作与目标进度树长标题验证发布"
        g_short = "调研并体验10个音视频翻译相关的竞品"
        self.assertEqual(
            goals_plans.strip_goal_title_prefix(f"{g_short} · 资料收集与口径核对", g_short),
            "资料收集与口径核对",
        )
        self.assertEqual(
            goals_plans.strip_goal_title_prefix(f"{g_long[:22]} · 右侧栏目标关联视觉优化", g_long),
            "右侧栏目标关联视觉优化",
        )
        self.assertEqual(
            goals_plans.strip_goal_title_prefix(f"{g_short}（核心能力评测）", g_short),
            "核心能力评测",
        )
        self.assertEqual(
            goals_plans.strip_goal_title_prefix(f"{g_short}（价格与字幕质量体…", g_short),
            "价格与字幕质量体…",
        )
        # Non-matching or equal titles must remain intact
        self.assertEqual(
            goals_plans.strip_goal_title_prefix(f"终验：{g_short}", g_short),
            f"终验：{g_short}",
        )
        self.assertEqual(
            goals_plans.strip_goal_title_prefix(g_short, g_short),
            g_short,
        )

        # 2. Newly dispatched milestone task stores concrete milestone title directly (no `<goal> · ` prefix)
        with self.store.tx() as db:
            launched = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": g_short,
                    "metric": "输出10款竞品深度对比",
                    "milestones": [
                        {"id": "m1", "title": "资料收集与口径核对", "body": "收集10款音视频翻译竞品清单", "flow": "research"},
                        {"id": "m2", "title": "结构化结论与行动方案产出", "body": "整理评测结论与建议", "flow": "research", "deps": ["m1"]},
                    ],
                    "request_id": "goal-title-clean-1",
                },
            )
            gid = launched["id"]
            m1_tid = launched["first_task_id"]
            c1 = db.execute("SELECT title FROM candidates WHERE id=?", (m1_tid,)).fetchone()
            self.assertEqual(c1["title"], "资料收集与口径核对")

            # 3. Legacy DB task whose title still has `<goal> · <milestone>` gets cleaned in matters, detail & notch
            legacy_tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "goal": gid,
                    "title": f"{g_short} · 结构化结论与行动方案产出",
                    "body": "历史数据中的带前缀子任务",
                    "flow": "research",
                },
            )
            confirm(db, [{"id": legacy_tid, "version": 1}])
            ws = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=True)
            by_fp = {m.get("source_fingerprint"): m for m in ws["matters"]}
            legacy_mat = by_fp.get(f"task:{legacy_tid}")
            self.assertIsNotNone(legacy_mat)
            self.assertEqual(legacy_mat["title"], "结构化结论与行动方案产出")
            self.assertEqual(legacy_mat["goal_id"], gid)
            self.assertEqual(legacy_mat["goal_title"], g_short)

            # Searching by goal name still finds the task even after prefix stripping
            ws_search = secretary_prep.build_workspace(db, store_root=self.store.root, query="音视频翻译", sync=False)
            search_fps = {m.get("source_fingerprint"): m for m in ws_search["search"]["items"]}
            self.assertIn(f"task:{legacy_tid}", search_fps)
            self.assertEqual(search_fps[f"task:{legacy_tid}"]["search_match"]["snippet_source"], "goal")

            # Notch / Dynamic Island payload also strips legacy goal prefix
            notch = server.build_notch_status(db, self.store.root)
            notch_by_id = {t["id"]: t for t in notch["tasks"]}
            if legacy_tid in notch_by_id:
                self.assertEqual(notch_by_id[legacy_tid]["title"], "结构化结论与行动方案产出")

    def test_goal_verification_sync_and_outside_life_goal_completion(self):
        from workbench import secretary_prep, secretary_store as ss
        from workbench.store import confirm, create_candidate, now

        # 1. Pure-life / human-only goal: checking off nodes directly goes to review (no AI final_review spawned),
        #    and outside `complete` / `reactivate` works smoothly.
        with self.store.tx() as db:
            life_res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "本周背完 100 个英语单词",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1 · 每日打卡"}],
                    "milestones": [
                        {"id": "d1", "phase_id": "p1", "title": "周一到周三背完前 50 词", "owner_type": "me", "owner_label": "我"},
                        {"id": "d2", "phase_id": "p1", "title": "周四到周日复盘并测验", "owner_type": "me", "owner_label": "我"},
                    ],
                    "request_id": "life-goal-verify-1",
                },
            )
            lgid = life_res["id"]
            r1 = mutate(db, "/api/goal/node/update", {"goal_id": lgid, "node_id": "d1", "status": "done", "revision": life_res["goal"]["revision"]})
            r2 = mutate(db, "/api/goal/node/update", {"goal_id": lgid, "node_id": "d2", "status": "done", "revision": r1["goal"]["revision"]})
            # Pure-life goal should move to review directly without creating an AI final_review task
            self.assertEqual(r2["goal"]["status"], "review")
            self.assertEqual(r2["goal"]["final_review_task_id"], "")
            self.assertEqual(r2["task_id"], "")

            # Complete from outside card, then reactivate without spawning an AI rework task
            comp = mutate(db, "/api/goal/action", {"id": lgid, "action": "complete", "revision": r2["goal"]["revision"]})
            self.assertEqual(comp["goal"]["status"], "done")
            self.assertEqual(comp["goal"]["pct"], 100)
            reac = mutate(db, "/api/goal/action", {"id": lgid, "action": "reactivate", "revision": comp["goal"]["revision"]})
            self.assertEqual(reac["goal"]["status"], "active")
            self.assertEqual(len(reac["goal"]["nodes"]), 2)

        # 2. Agent-backed goal: verifying final_review matter auto-completes goal AND archives leftover milestone verify matters
        with self.store.tx() as db:
            ts = now()
            ag_res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "调研并体验 10 个竞品",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1 · 调研"}],
                    "milestones": [
                        {"id": "m1", "phase_id": "p1", "title": "资料收集与口径核对", "owner_type": "agent", "owner_label": "本地 Agent"},
                        {"id": "m2", "phase_id": "p1", "title": "结构化结论与行动方案产出", "owner_type": "agent", "owner_label": "本地 Agent"},
                    ],
                    "request_id": "agent-goal-verify-sync-1",
                },
            )
            gid = ag_res["id"]
            m1_tid = create_candidate(db, {"line": "personal", "goal": gid, "title": "资料收集与口径核对", "body": "完成后等我亲自验收", "flow": "brief"}, external=f"goal:{gid}:m:m1")
            m2_tid = create_candidate(db, {"line": "personal", "goal": gid, "title": "结构化结论与行动方案产出", "body": "完成后等我亲自验收", "flow": "brief"}, external=f"goal:{gid}:m:m2")
            fr_tid = create_candidate(db, {"line": "personal", "goal": gid, "title": "终验：调研并体验 10 个竞品", "body": "终验汇总", "flow": "brief"}, external=f"goal:{gid}:final_review")
            confirm(db, [{"id": m1_tid, "version": 1}, {"id": m2_tid, "version": 1}, {"id": fr_tid, "version": 1}])
            for tid in (m1_tid, m2_tid, fr_tid):
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts, tid))
                db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid, "交付已完成，请人工核验。", "sha", ts))
            spec = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone())
            ms = json.loads(spec["milestones_json"])
            ms[0].update({"task_id": m1_tid, "status": "done", "progress": 100})
            ms[1].update({"task_id": m2_tid, "status": "done", "progress": 100})
            db.execute(
                "UPDATE goal_specs SET status='review', milestones_json=?, revision=revision+1, updated=? WHERE goal=?",
                (json.dumps(ms, ensure_ascii=False), ts, gid),
            )

            # Sync matters -> final_review MUST be classified strict_verify (`目标终验`), never silent implicit_pass
            ws = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=True)
            by_fp = {m.get("source_fingerprint"): m for m in ws["matters"]}
            self.assertEqual(by_fp[f"task:{fr_tid}"]["sub_bucket"], "verify")
            self.assertEqual(by_fp[f"task:{fr_tid}"]["one_line_meta"], "目标终验")
            self.assertEqual(by_fp[f"task:{m2_tid}"]["sub_bucket"], "verify")

            # Enriched goal exposes pending_verify on milestone nodes
            g_det = goals_plans.get_goal_detail(db, gid)
            m2_node = next(n for n in g_det["nodes"] if n["id"] == "m2")
            self.assertTrue(m2_node["pending_verify"])
            self.assertEqual(m2_node["verify_matter_id"], by_fp[f"task:{m2_tid}"]["id"])

            # Accept final_review matter -> goal auto-completes (`done`) AND leftover m2 verify matter is archived too
            act_res = secretary_prep.execute_matter_action(
                db,
                by_fp[f"task:{fr_tid}"]["id"],
                {"action": "accept", "revision": by_fp[f"task:{fr_tid}"]["revision"]},
                store_root=self.store.root,
            )
            self.assertTrue(act_res["ok"])
            g_after = goals_plans.get_goal_detail(db, gid)
            self.assertEqual(g_after["status"], "done")
            m2_mat = ss.get_matter(db, by_fp[f"task:{m2_tid}"]["id"])
            self.assertEqual(m2_mat["bucket"], "archived")

        # 3. Direct outside `goal_action(..., complete)` also archives any leftover milestone verify matters
        with self.store.tx() as db:
            ts = now()
            ag2 = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "人机协作发布目标",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1"}],
                    "milestones": [
                        {"id": "m1", "phase_id": "p1", "title": "Agent 写稿", "owner_type": "agent", "owner_label": "本地 Agent"},
                        {"id": "m2", "phase_id": "p1", "title": "我线下确认发布", "owner_type": "me", "owner_label": "我"},
                    ],
                    "request_id": "hybrid-goal-complete-1",
                },
            )
            gid2 = ag2["id"]
            t1 = create_candidate(db, {"line": "personal", "goal": gid2, "title": "Agent 写稿", "body": "完成后等我亲自验收", "flow": "brief"}, external=f"goal:{gid2}:m:m1")
            confirm(db, [{"id": t1, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts, t1))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (t1, "草稿已完成，请核验。", "sha", ts))
            spec2 = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid2,)).fetchone())
            ms2 = json.loads(spec2["milestones_json"])
            ms2[0].update({"task_id": t1, "status": "done", "progress": 100})
            db.execute("UPDATE goal_specs SET milestones_json=?, revision=revision+1, updated=? WHERE goal=?", (json.dumps(ms2, ensure_ascii=False), ts, gid2))

            ws2 = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=True)
            m1_mat_row = next(m for m in ws2["matters"] if m.get("source_fingerprint") == f"task:{t1}")
            self.assertEqual(m1_mat_row["sub_bucket"], "verify")

            # Click outside verify on the goal card -> completes goal, marks m2 done, and archives m1 verify matter
            g2_before = goals_plans.get_goal_detail(db, gid2)
            done2 = mutate(db, "/api/goal/action", {"id": gid2, "action": "complete", "revision": g2_before["revision"]})
            self.assertEqual(done2["goal"]["status"], "done")
            self.assertEqual(done2["goal"]["pct"], 100)
            self.assertEqual(ss.get_matter(db, m1_mat_row["id"])["bucket"], "archived")

        # 4. Single-milestone agent goal (no final_review task spawned): verifying its task matter auto-completes goal
        with self.store.tx() as db:
            ts = now()
            ag3 = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "单项深度调研目标",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1"}],
                    "milestones": [
                        {"id": "only1", "phase_id": "p1", "title": "产出调研清单", "owner_type": "agent", "owner_label": "本地 Agent"},
                    ],
                    "request_id": "single-ms-goal-verify-1",
                },
            )
            gid3 = ag3["id"]
            t_only = create_candidate(db, {"line": "personal", "goal": gid3, "title": "产出调研清单", "body": "完成后等我亲自验收", "flow": "brief"}, external=f"goal:{gid3}:m:only1")
            confirm(db, [{"id": t_only, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts, t_only))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (t_only, "清单已完成，待核验。", "sha", ts))
            spec3 = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid3,)).fetchone())
            ms3 = json.loads(spec3["milestones_json"])
            ms3[0].update({"task_id": t_only, "status": "done", "progress": 100})
            db.execute("UPDATE goal_specs SET status='review', milestones_json=?, revision=revision+1, updated=? WHERE goal=?", (json.dumps(ms3, ensure_ascii=False), ts, gid3))

            ws3 = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=True)
            only_mat = next(m for m in ws3["matters"] if m.get("source_fingerprint") == f"task:{t_only}")
            self.assertEqual(only_mat["sub_bucket"], "verify")
            act3 = secretary_prep.execute_matter_action(
                db,
                only_mat["id"],
                {"action": "accept", "revision": only_mat["revision"]},
                store_root=self.store.root,
            )
            self.assertTrue(act3["ok"])
            self.assertEqual(goals_plans.get_goal_detail(db, gid3)["status"], "done")

        # 5. Historical `review` goal whose tasks & final_review were already acked (`ack:done:<tid>`) auto-reconciles to `done` on sync
        with self.store.tx() as db:
            ts = now()
            ag4 = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "历史已验收但滞留终验态的目标",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1"}],
                    "milestones": [
                        {"id": "h1", "phase_id": "p1", "title": "收集资料", "owner_type": "agent", "owner_label": "本地 Agent"},
                        {"id": "h2", "phase_id": "p1", "title": "输出方案", "owner_type": "agent", "owner_label": "本地 Agent"},
                    ],
                    "request_id": "legacy-review-reconcile-1",
                },
            )
            gid4 = ag4["id"]
            th1 = create_candidate(db, {"line": "personal", "goal": gid4, "title": "收集资料", "body": "收集", "flow": "brief"}, external=f"goal:{gid4}:m:h1")
            th2 = create_candidate(db, {"line": "personal", "goal": gid4, "title": "输出方案", "body": "方案", "flow": "brief"}, external=f"goal:{gid4}:m:h2")
            thf = create_candidate(db, {"line": "personal", "goal": gid4, "title": "终验：历史已验收但滞留终验态的目标", "body": "终验", "flow": "brief"}, external=f"goal:{gid4}:final_review")
            confirm(db, [{"id": th1, "version": 1}, {"id": th2, "version": 1}, {"id": thf, "version": 1}])
            for tid in (th1, th2, thf):
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts - 120, tid))
                db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid, "已完成交付", "sha", ts - 120))
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{tid}", str(ts - 60)))
            spec4 = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid4,)).fetchone())
            ms4 = json.loads(spec4["milestones_json"])
            ms4[0].update({"task_id": th1, "status": "done", "progress": 100})
            ms4[1].update({"task_id": th2, "status": "done", "progress": 100})
            db.execute("UPDATE goal_specs SET status='review', milestones_json=?, revision=revision+1, updated=? WHERE goal=?", (json.dumps(ms4, ensure_ascii=False), ts - 50, gid4))

            secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=True)
            self.assertEqual(goals_plans.get_goal_detail(db, gid4)["status"], "done")

    def test_dispatch_milestone_task_is_idempotent_and_ignores_repeat_done(self):
        from workbench.store import confirm, now

        with self.store.tx() as db:
            launched = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "里程碑幂等派发回归",
                    "autonomy": "checkpoint",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1"}],
                    "milestones": [
                        {"id": "m1", "phase_id": "p1", "title": "第一步", "owner_type": "agent", "owner_label": "本地 Agent"},
                        {"id": "m2", "phase_id": "p1", "title": "第二步", "owner_type": "agent", "owner_label": "本地 Agent", "deps": ["m1"]},
                    ],
                    "request_id": "milestone-idempotent-1",
                },
            )
            gid = launched["id"]
            db.execute("UPDATE goal_specs SET status='active' WHERE goal=?", (gid,))

            # 1. Repeated pending dispatches reuse the same candidate instead of minting uid suffixes
            t1_a = goals_plans._dispatch_milestone_task(db, gid, 0, auto_confirm=False)
            t1_b = goals_plans._dispatch_milestone_task(db, gid, 0, auto_confirm=False)
            self.assertEqual(t1_a, t1_b)
            cnt = db.execute("SELECT COUNT(*) FROM candidates WHERE goal=?", (gid,)).fetchone()[0]
            self.assertEqual(cnt, 1)

            # 2. Promoting to auto_confirm=True confirms the existing pending candidate in place (no orphan)
            t1_c = goals_plans._dispatch_milestone_task(db, gid, 0, auto_confirm=True)
            self.assertEqual(t1_c, t1_a)
            self.assertEqual(db.execute("SELECT status FROM candidates WHERE id=?", (t1_a,)).fetchone()[0], "confirmed")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates WHERE goal=?", (gid,)).fetchone()[0], 1)
            ms = json.loads(db.execute("SELECT milestones_json FROM goal_specs WHERE goal=?", (gid,)).fetchone()[0])
            self.assertEqual(ms[0]["status"], "running")

            # 3. Repeated dispatch while confirmed/running still returns the same task_id
            self.assertEqual(goals_plans._dispatch_milestone_task(db, gid, 0, auto_confirm=True), t1_a)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates WHERE goal=?", (gid,)).fetchone()[0], 1)

            # 4. Completing m1 queues m2 as pending; repeat completion (e.g. followup round) is a no-op
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), t1_a))
            goals_plans.on_goal_task_finished(db, t1_a)
            m2_rows = db.execute("SELECT id, status FROM candidates WHERE goal=? AND id<>?", (gid, t1_a)).fetchall()
            self.assertEqual(len(m2_rows), 1)
            self.assertEqual(m2_rows[0]["status"], "pending")
            t2_a = m2_rows[0]["id"]

            db.execute("UPDATE goal_specs SET status='active' WHERE goal=?", (gid,))
            goals_plans.on_goal_task_finished(db, t1_a)
            self.assertEqual(db.execute("SELECT status FROM goal_specs WHERE goal=?", (gid,)).fetchone()[0], "active")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates WHERE goal=?", (gid,)).fetchone()[0], 2)

            # 5. Once a task is cancelled, re-dispatching m2 creates a fresh replacement candidate
            confirm(db, [{"id": t2_a, "version": 1}])
            db.execute("UPDATE tasks SET status='cancelled', updated=? WHERE id=?", (now(), t2_a))
            t2_b = goals_plans._dispatch_milestone_task(db, gid, 1, auto_confirm=False)
            self.assertNotEqual(t2_b, t2_a)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates WHERE goal=?", (gid,)).fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
