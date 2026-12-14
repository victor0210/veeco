import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from workbench import goal_evaluator, goals_plans, secretary_pulse
from workbench.server import mutate
from workbench.store import Problem, Store, one, rows


class GoalCoPlanningTests(unittest.TestCase):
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

    def _create_planning_goal(self, intent="VMEG KA Outreach：梳理目标客户清单并推进 Q2 触达转化", line="personal"):
        with self.store.tx() as db:
            res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": line,
                    "scope": "personal" if line == "personal" else "org",
                    "brief": intent,
                    "mode": "planning",
                    "milestones": [],
                    "criteria": [],
                    "phases": [],
                    "request_id": f"req-plan-{time.time_ns()}",
                },
            )
        return res["id"], res["goal"]

    def test_instant_planning_creation_and_empty_update_preservation(self):
        t0 = time.monotonic()
        gid, goal = self._create_planning_goal("制定并落地 VMEG KA Outreach 客户拓展方案")
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.0)
        self.assertEqual(goal["status"], "planning")
        self.assertEqual(goal["nodes"], [])
        self.assertIn("VMEG KA Outreach", goal["brief"])
        self.assertTrue(any("聊聊" in (e.get("body") or "") for e in goal["pm_feed"]))

        with self.store.tx() as db:
            queued_tasks = rows(db, "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=?", (gid,))
            self.assertEqual(queued_tasks, [])
            updated = mutate(
                db,
                "/api/goal/update",
                {"id": gid, "brief": "聚焦欧美头部 MCN 与代理商客户", "milestones": [], "revision": goal["revision"]},
            )
            self.assertEqual(updated["goal"]["status"], "planning")
            self.assertEqual(updated["goal"]["brief"], "聚焦欧美头部 MCN 与代理商客户")
            self.assertEqual(updated["goal"]["nodes"], [])

            with self.assertRaises(Problem) as ctx:
                mutate(db, "/api/goal/action", {"id": gid, "action": "complete", "revision": updated["goal"]["revision"]})
            self.assertEqual(ctx.exception.status, 400)

    def test_secretary_pulse_and_evaluator_guard_for_planning(self):
        gid, goal = self._create_planning_goal("Q3 渠道增长专项")
        with self.store.tx() as db:
            items = secretary_pulse._collect_goals_bundle(goals_plans.list_enriched_goals(db), "")["items"]
            matched = next(it for it in items if it["goal_id"] == gid)
            self.assertEqual(matched["state"], "not_started")
            self.assertEqual(matched["state_label"], "方案共创中")
            self.assertEqual(matched["launch_node_id"], "")

            with self.assertRaises(Problem) as ctx:
                goal_evaluator.collect_goal_evidence_snapshot(db, self.store.root, gid)
            self.assertEqual(ctx.exception.status, 400)

            with self.assertRaises(Problem) as launch_err:
                mutate(
                    db,
                    "/api/goal/node/create",
                    {"goal_id": gid, "title": "偷跑节点", "phase_id": "p1", "launch_now": True, "revision": goal["revision"]},
                )
            self.assertEqual(launch_err.exception.status, 400)

            mutate(
                db,
                "/api/goal/update",
                {"id": gid, "criteria": [{"id": "c1", "text": "完成复核"}], "revision": goal["revision"]},
            )
            with self.assertRaises(Problem) as crit_err:
                mutate(
                    db,
                    "/api/goal/criterion",
                    {"goal_id": gid, "criterion_id": "c1", "action": "reject", "note": "打回重跑"},
                )
            self.assertEqual(crit_err.exception.status, 400)
            goal = goals_plans.get_goal_detail(db, gid)

            # Still planning after adding draft nodes: pulse becomes `待定稿启动` without launch bypass
            mutate(
                db,
                "/api/goal/node/create",
                {"goal_id": gid, "title": "梳理高潜名单", "phase_id": "p1", "owner_type": "agent", "revision": goal["revision"]},
            )
            items2 = secretary_pulse._collect_goals_bundle(goals_plans.list_enriched_goals(db), "")["items"]
            matched2 = next(it for it in items2 if it["goal_id"] == gid)
            self.assertEqual(matched2["state"], "not_started")
            self.assertEqual(matched2["state_label"], "待定稿启动")
            self.assertEqual(matched2["launch_node_id"], "")

    def test_finalize_validation_idempotency_conflict_and_external_gate(self):
        gid, goal = self._create_planning_goal("对外发版准备")
        with self.store.tx() as db:
            with self.assertRaises(Problem) as empty_err:
                mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": goal["revision"]})
            self.assertEqual(empty_err.exception.status, 400)

            created = mutate(
                db,
                "/api/goal/node/create",
                {
                    "goal_id": gid,
                    "title": "找外部法务确认合同条款",
                    "phase_id": "p1",
                    "owner_type": "external",
                    "owner_label": "外部法务",
                    "revision": goal["revision"],
                },
            )
            rev = created["goal"]["revision"]

            with self.assertRaises(Problem) as stale_err:
                mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": rev - 1})
            self.assertEqual(stale_err.exception.status, 409)

            res = mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": rev})
            self.assertEqual(res["goal"]["status"], "active")
            # External first node must NEVER auto-dispatch external message; generates pending approval instead
            self.assertEqual(rows(db, "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=?", (gid,)), [])
            self.assertTrue(any(a["status"] == "pending" for a in res["goal"]["pending_approvals"]))

            # Repeat finalize is idempotent
            res2 = mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": res["goal"]["revision"]})
            self.assertEqual(res2["goal"]["status"], "active")

    def test_domain_neutral_proposal_ignores_code_repo_root_and_resolves_bot_default(self):
        with self.store.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,?,?)",
                ("biz", "商业化合作", 0, 1),
            )
            db.execute(
                "INSERT OR REPLACE INTO targets(id,line,name,path,kind) VALUES(?,?,?,?,?)",
                ("t_biz", "biz", "repo", "/tmp/some-git-repo-path", "dir"),
            )
            proposal = goals_plans.propose_goal(db, self.store.root, {"line": "biz", "intent": "VMEG KA Outreach"})
            titles = " ".join(m["title"] for m in proposal["milestones"])
            self.assertNotIn("代码实现", titles)
            self.assertNotIn("联调", titles)
            self.assertNotIn("单元测试", titles)
            with patch("workbench.composer_models.bot_default", return_value={"agent": "codex", "params": {"effort": "high"}}):
                with patch(
                    "workbench.line_routing._resolve_routing_engine",
                    return_value={"kind": "cli", "cli_id": "codex", "agent": "codex"},
                ) as mock_route:
                    with patch(
                        "workbench.providers.resolve_background_provider",
                        return_value={"id": "bg", "model": "bg-api", "key_configured": True},
                    ):
                        eng = goals_plans._resolve_goal_ai_engine(db, self.store.root, {"line": "biz"})
                        self.assertEqual(mock_route.call_args.kwargs.get("agent"), "codex")
                        self.assertEqual((eng.get("cli_routing_spec") or {}).get("cli_id"), "codex")
                        self.assertEqual((eng.get("model_params") or {}).get("effort"), "high")
                        # Background API provider must never shadow active CLI choice
                        self.assertIsNone(eng.get("fast_provider_cfg"))
                        self.assertFalse(eng.get("has_deepseek_key"))

    def test_concurrent_pm_chat_preserves_completed_node_and_feed_and_discuss_empty_guard(self):
        gid, goal = self._create_planning_goal("客户分级与复购专项")
        with self.store.tx() as db:
            n1 = mutate(db, "/api/goal/node/create", {"goal_id": gid, "title": "盘点历史成交客户", "phase_id": "p1", "owner_type": "agent", "revision": goal["revision"]})
            n2 = mutate(db, "/api/goal/node/create", {"goal_id": gid, "title": "制定复购触达话术", "phase_id": "p1", "owner_type": "agent", "deps": [n1["node_id"]], "revision": n1["goal"]["revision"]})
            fin = mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": n2["goal"]["revision"]})
            nid1, nid2 = n1["node_id"], n2["node_id"]

        # Start slow out-of-transaction compute; while computing, complete node 1 in DB!
        entered = threading.Event()
        proceed = threading.Event()

        def _fake_transport(*args, **kwargs):
            entered.set()
            proceed.wait(timeout=3.0)
            payload = json.dumps(
                {
                    "operation": "replace_plan",
                    "reply": "已按要求调整第二阶段并新增第三阶段总结。",
                    "phases": [
                        {"id": "p1", "title": "阶段 1 · 盘点与话术"},
                        {"id": "p2", "title": "阶段 2 · 复盘总结"},
                    ],
                    "milestones": [
                        {"id": nid1, "phase_id": "p1", "title": "盘点历史成交客户", "owner_type": "agent", "deps": []},
                        {"id": nid2, "phase_id": "p1", "title": "制定分行业复购话术（更新）", "owner_type": "agent", "deps": [nid1]},
                        {"id": "m_new", "phase_id": "p2", "title": "输出首轮触达复盘", "owner_type": "agent", "deps": [nid2]},
                    ],
                    "criteria": [{"id": "c1", "text": "触达至少 20 家 KA 客户并回收反馈"}],
                },
                ensure_ascii=False,
            )
            return (payload, None)

        with self.store.tx() as db:
            ctx = goals_plans.read_goal_pm_chat_context(
                db,
                self.store.root,
                {"goal_id": gid, "text": "把话术细化成按行业拆，并加一轮复盘节点", "request_id": "pm-conc-1"},
            )
        ctx["fast_provider_cfg"] = {"base_url": "http://127.0.0.1:9/v1", "api_key": "k", "model": "m"}

        result_holder = {}

        def _worker():
            os.environ["APLIOT_AGENT_MODE"] = "auto"
            try:
                with patch("workbench.secretary_pulse._light_transport", side_effect=_fake_transport):
                    result_holder["computed"] = goals_plans.compute_goal_pm_chat_turn(ctx)
            finally:
                os.environ["APLIOT_AGENT_MODE"] = "local"

        th = threading.Thread(target=_worker)
        th.start()
        self.assertTrue(entered.wait(timeout=2.0))

        # Meanwhile in another transaction, node 1 is completed & appended to pm_feed!
        try:
            with self.store.tx() as db:
                done_res = mutate(db, "/api/goal/node/update", {"goal_id": gid, "node_id": nid1, "status": "done"})
                done_node = next(n for n in done_res["goal"]["nodes"] if n["id"] == nid1)
                self.assertEqual(done_node["status"], "done")
        finally:
            proceed.set()
            th.join(timeout=3.0)
            os.environ["APLIOT_AGENT_MODE"] = "local"

        with self.store.tx() as db:
            applied = goals_plans.apply_goal_pm_chat_turn(db, ctx, result_holder["computed"])
            self.assertTrue(applied["mutated"])
            g_after = applied["goal"]
            node_map = {n["id"]: n for n in g_after["nodes"]}
            # nid1 stayed `done` despite stale ctx having nid1 != done!
            self.assertEqual(node_map[nid1]["status"], "done")
            self.assertEqual(node_map[nid2]["title"], "制定分行业复购话术（更新）")
            self.assertIn("m_new", node_map)
            # Re-applying same request_id is idempotent
            replay = goals_plans.apply_goal_pm_chat_turn(db, ctx, result_holder["computed"])
            self.assertFalse(replay["mutated"])
            self.assertEqual(replay["reply"], applied["reply"])
            self.assertEqual(replay["goal"]["revision"], g_after["revision"])

            # Discuss intent with empty arrays from AI never wipes existing nodes!
            ctx2 = goals_plans.read_goal_pm_chat_context(
                db,
                self.store.root,
                {"goal_id": gid, "text": "先帮我分析一下现在哪些风险最大", "request_id": "pm-disc-2"},
            )
            ctx2["fast_provider_cfg"] = {"base_url": "http://127.0.0.1:9/v1", "api_key": "k", "model": "m"}
            discuss_json = json.dumps(
                {"operation": "discuss", "reply": "当前重点风险在于触达话术是否贴合不同行业痛点。", "phases": [], "milestones": [], "criteria": []},
                ensure_ascii=False,
            )
            os.environ["APLIOT_AGENT_MODE"] = "auto"
            try:
                with patch("workbench.secretary_pulse._light_transport", return_value=(discuss_json, None)):
                    comp2 = goals_plans.compute_goal_pm_chat_turn(ctx2)
            finally:
                os.environ["APLIOT_AGENT_MODE"] = "local"
            app2 = goals_plans.apply_goal_pm_chat_turn(db, ctx2, comp2)
            self.assertFalse(app2["mutated"])
            self.assertEqual(len(app2["goal"]["nodes"]), 3)

    def test_dag_cycle_breaker_multi_dep_edit_and_delete_no_ghost_resurrection(self):
        gid, goal = self._create_planning_goal("多依赖节点编辑与删除验证")
        with self.store.tx() as db:
            n1 = mutate(db, "/api/goal/node/create", {"goal_id": gid, "title": "步骤 A", "phase_id": "p1", "revision": goal["revision"]})
            n2 = mutate(db, "/api/goal/node/create", {"goal_id": gid, "title": "步骤 B", "phase_id": "p1", "revision": n1["goal"]["revision"]})
            n3 = mutate(
                db,
                "/api/goal/node/create",
                {
                    "goal_id": gid,
                    "title": "步骤 C",
                    "body": "汇总 A 与 B 产出",
                    "phase_id": "p1",
                    "deps": [n1["node_id"], n2["node_id"]],
                    "revision": n2["goal"]["revision"],
                },
            )
            # Switching owner_type from external to agent must clear stale external identity fields
            ext_node = mutate(
                db,
                "/api/goal/node/create",
                {
                    "goal_id": gid,
                    "title": "外部确认测试",
                    "phase_id": "p1",
                    "owner_type": "external",
                    "owner_label": "林川·飞书",
                    "owner_member_id": "mem_1",
                    "owner_feishu_open_id": "ou_123",
                    "revision": n3["goal"]["revision"],
                },
            )
            cleared_node_res = mutate(
                db,
                "/api/goal/node/update",
                {
                    "goal_id": gid,
                    "node_id": ext_node["node_id"],
                    "owner_type": "agent",
                    "owner_label": "本地 Agent",
                    "revision": ext_node["goal"]["revision"],
                },
            )
            cleared_n = next(n for n in cleared_node_res["goal"]["nodes"] if n["id"] == ext_node["node_id"])
            self.assertEqual(cleared_n["owner_type"], "agent")
            self.assertEqual(cleared_n["owner_member_id"], "")
            self.assertEqual(cleared_n["owner_feishu_open_id"], "")
            n3_after_clear = mutate(db, "/api/goal/node/delete", {"goal_id": gid, "node_id": ext_node["node_id"], "revision": cleared_node_res["goal"]["revision"]})

            # Edit step A trying to create a cycle A -> C -> A: must strip C from A's deps!
            edited_a = mutate(
                db,
                "/api/goal/node/update",
                {
                    "goal_id": gid,
                    "node_id": n1["node_id"],
                    "title": "步骤 A1",
                    "body": "补充前置要求",
                    "deps": [n3["node_id"]],
                    "revision": n3_after_clear["goal"]["revision"],
                },
            )
            node_a = next(n for n in edited_a["goal"]["nodes"] if n["id"] == n1["node_id"])
            self.assertEqual(node_a["deps"], [])
            self.assertEqual(node_a["body"], "补充前置要求")

            # Finalize and delete node A: cancels its queued/running task and detaches candidate.goal so extra_tasks won't resurrect it
            fin = mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": edited_a["goal"]["revision"]})
            node_a_after = next(n for n in fin["goal"]["nodes"] if n["id"] == n1["node_id"])
            tid_a = node_a_after["task_id"]
            self.assertTrue(tid_a)

            del_res = mutate(db, "/api/goal/node/delete", {"goal_id": gid, "node_id": n1["node_id"], "revision": fin["goal"]["revision"]})
            self.assertEqual(del_res["cancel_ids"], [tid_a])
            self.assertEqual(one(db, "SELECT status FROM tasks WHERE id=?", (tid_a,))["status"], "paused")
            self.assertIsNone(one(db, "SELECT goal FROM candidates WHERE id=?", (tid_a,))["goal"])
            node_c_after = next(n for n in del_res["goal"]["nodes"] if n["id"] == n3["node_id"])
            self.assertEqual(node_c_after["deps"], [n2["node_id"]])
            # Deleting the node must not resurrect as extra_tasks
            extra_ids = [n["id"] for n in del_res["goal"]["nodes"]]
            self.assertNotIn(tid_a, extra_ids)

    def test_risk_alerts_and_event_driven_pm_feed(self):
        gid, goal = self._create_planning_goal("风险识别与实时提醒测试")
        yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
        with self.store.tx() as db:
            n1 = mutate(
                db,
                "/api/goal/node/create",
                {"goal_id": gid, "title": "关键阻塞项", "phase_id": "p1", "due": yesterday, "revision": goal["revision"]},
            )
            fin = mutate(db, "/api/goal/action", {"id": gid, "action": "finalize", "revision": n1["goal"]["revision"]})
            tid = next(n for n in fin["goal"]["nodes"] if n["id"] == n1["node_id"])["task_id"]

            # Trigger blocked alert -> deduplicated risk message in pm_feed & risk_alerts
            goals_plans.on_goal_task_blocked(db, tid, "缺少对外授权凭据")
            goals_plans.on_goal_task_blocked(db, tid, "缺少对外授权凭据")
            detail = goals_plans.get_goal_detail(db, gid)
            self.assertTrue(any(al["kind"] in ("blocked_cascade", "node_overdue") for al in detail["risk_alerts"]))
            alert_entries = [e for e in detail["pm_feed"] if e.get("kind") == "alert"]
            self.assertEqual(len(alert_entries), 1)
            self.assertIn("执行受阻", alert_entries[0]["body"])

            # Legacy MM/DD due string on completed node must NOT crash risk_alerts
            risks = goals_plans._compute_goal_risk_alerts(
                status="active",
                nodes=[{"id": "old", "title": "旧节点", "status": "done", "raw_due": "12/06", "deps": []}],
                days_left=None,
                time_pct=None,
                pct_overall=100,
                done_n=1,
                total_n=1,
                running_n=0,
                blocked_n=0,
            )
            self.assertEqual(risks, [])


if __name__ == "__main__":
    unittest.main()
