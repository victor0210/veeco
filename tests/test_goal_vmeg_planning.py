"""VMEG Lookalike 100k North-Star planning-stage acceptance tests."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import goals_plans as gp, secretary_pulse
from workbench.store import Store

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "goal_vmeg_lookalike.json"


class VmegPlanningAcceptanceTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"})
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
        with self.store.tx() as db:
            self.goal = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": self.fx["title"], "brief": self.fx["brief"],
                "boundaries": self.fx["boundaries"],
            })["goal"]

    def _step_review(self, m, *, requires=None, basis="assumed", repair=None):
        book = m["playbook"]
        st = {
            "id": m["id"],
            "requires": list(m["deps"]) if requires is None else requires,
            "input": f"样本输入-{m['id']}",
            "output": f"样本输出-{m['id']}",
            "check": f"核验-{m['id']}",
            "result": "revise" if repair else "ok",
            "path": book["resource"],
            "action": book["method"],
            "probe": book["test"],
            "basis": basis,
        }
        if repair:
            st["repair"] = repair
        return st

    def test_vmeg_12_task_draft_exposes_root_missing_dep_assumed_criteria_and_scale(self):
        # Model checks M11 and honestly infers it needs M9, M10 even though draft left M11 deps=[].
        ms = self.fx["milestones_12"]
        review = {
            "steps": [
                self._step_review(
                    m,
                    requires=["M9", "M10"] if m["id"] == "M11" else None,
                    basis="given" if m["id"] == "M1" else "assumed",
                )
                for m in ms
            ],
            "counterexample": "同日评论已发但邮件凭证次日到达且缺少批号",
            "observed": "日结列出缺口，待归批暂存不计入达标人数",
            "advice": "需确认可见评论是否计入建连及 M11 是否等待 M9/M10。",
        }
        plan = {
            "operation": "replace_plan",
            "reply": "已按评论与官网邮箱两路拆出 12 项任务，含按批回收与每日汇总。",
            "summary": "受限渠道下人工审核外发，按批回收与日结分流。",
            "criteria": self.fx["criteria"],
            "phases": self.fx["phases"],
            "milestones": ms,
            "scale": self.fx["scale"],
            "design_review": review,
        }
        req = {
            "goal_id": self.goal["id"], "revision": self.goal["revision"],
            "action": "draft_plan", "auto_review": True, "text": "按最新 12 项方案拟稿", "request_id": "vmeg_p1",
        }
        with self.store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, req)
        ctx.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport", return_value=(json.dumps(plan), None)):
            turn = gp.compute_goal_pm_chat_turn(ctx)
        with self.store.tx() as db:
            goal = gp.apply_goal_pm_chat_turn(db, req, turn)["goal"]

        rep = goal["pm_feed"][-1]["design_review"]
        self.assertEqual(rep["passes"], 1)
        self.assertEqual(rep["structure"]["status"], "error")
        self.assertEqual([r["id"] for r in goal["readiness"]["roots"]], ["M1", "M11"])
        self.assertEqual(goal["readiness"]["structure_missing"][0]["task"], "M11")
        self.assertEqual(goal["readiness"]["structure_missing"][0]["needs"], ["M10", "M9"])
        self.assertEqual(goal["readiness"]["criteria_unconfirmed"][0]["id"], "c_leads")
        self.assertFalse(goal["scale_summary"]["committable"])
        self.assertTrue(goal["readiness"]["scale_unverified"])
        self.assertGreater(goal["scale_summary"]["days"], 1000)

    def test_vmeg_v4_to_v5_pulls_upstream_senders_into_review(self):
        # First draft passes structurally (M11 depends on M9, M10).
        ms1 = json.loads(json.dumps(self.fx["milestones_12"]))
        next(m for m in ms1 if m["id"] == "M11")["deps"] = ["M9", "M10"]
        plan1 = {
            "operation": "replace_plan",
            "reply": "初稿就绪。",
            "summary": "两路回收汇入日结与总账。",
            "criteria": self.fx["criteria"],
            "phases": self.fx["phases"],
            "milestones": ms1,
            "scale": self.fx["scale"],
            "design_review": {
                "steps": [self._step_review(m, basis="given" if m["id"] == "M1" else "assumed") for m in ms1],
                "counterexample": "邮件凭证迟到且缺批号",
                "observed": "待归批暂存",
            },
        }
        req1 = {"goal_id": self.goal["id"], "revision": self.goal["revision"],
                "action": "draft_plan", "auto_review": True, "text": "Draft", "request_id": "v1"}
        with self.store.read() as db:
            ctx1 = gp.read_goal_pm_chat_context(db, self.store.root, req1)
        ctx1.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport", return_value=(json.dumps(plan1), None)):
            t1 = gp.compute_goal_pm_chat_turn(ctx1)
        with self.store.tx() as db:
            goal = gp.apply_goal_pm_chat_turn(db, req1, t1)["goal"]
        self.assertEqual(goal["readiness"]["unverified_count"], 13)  # 12 assumed tasks (M1 resource not verbatim in brief) + 1 unverified scale
        self.assertEqual(goal["pm_feed"][-1]["design_review"]["evidence"]["assumed"], 12)

        # v4 -> v5: M9 and M10 demand batch_id in playbook.input -> M6 and M7 must be pulled into review and repaired at source!
        ms2 = json.loads(json.dumps(ms1))
        next(m for m in ms2 if m["id"] == "M9")["playbook"]["input"] = "带批号的评论发布回执"
        next(m for m in ms2 if m["id"] == "M10")["playbook"]["input"] = "带批号的邮件投递凭证"
        plan2 = {**plan1, "milestones": ms2}
        plan2.pop("design_review")
        seen_scopes = []
        ms_map = {m["id"]: m for m in ms2}

        def mock_t(_r, _rt, _dl, user_p, *_a, **_kw):
            payload = json.loads(user_p)
            if "tasks" in payload:
                ids = [t["id"] for t in payload["tasks"]]
                seen_scopes.append(ids)
                if len(seen_scopes) == 1:
                    steps = []
                    for nid in ids:
                        rep = {"output": f"带批号{nid}的回执"} if nid in ("M6", "M7") else None
                        steps.append(self._step_review(ms_map[nid], repair=rep))
                    return (json.dumps({"steps": steps, "counterexample": "邮件凭证迟到且缺批号", "observed": "上游已补批号"}), None)
                return (json.dumps({"steps": [self._step_review(ms_map[nid]) for nid in ids],
                                    "counterexample": "邮件凭证迟到且缺批号", "observed": "上游已带批号"}), None)
            return (json.dumps(plan2), None)

        req2 = {"goal_id": goal["id"], "revision": goal["revision"], "action": "chat",
                "auto_review": True, "text": "M9 和 M10 需要按批号回收，请核对上游", "request_id": "v2"}
        with self.store.read() as db:
            ctx2 = gp.read_goal_pm_chat_context(db, self.store.root, req2)
        ctx2.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport", side_effect=mock_t):
            t2 = gp.compute_goal_pm_chat_turn(ctx2)
        with self.store.tx() as db:
            goal = gp.apply_goal_pm_chat_turn(db, req2, t2)["goal"]

        self.assertIn("M6", seen_scopes[0])
        self.assertIn("M7", seen_scopes[0])
        rep2 = goal["pm_feed"][-1]["design_review"]
        self.assertEqual(rep2["state"], "simulated")
        self.assertEqual(len(rep2["pulled_upstreams"]), 2)
        m6 = next(m for m in goal["milestones"] if m["id"] == "M6")
        m7 = next(m for m in goal["milestones"] if m["id"] == "M7")
        self.assertIn("批号", m6["playbook"]["output"])
        self.assertIn("批号", m7["playbook"]["output"])


if __name__ == "__main__":
    unittest.main()
