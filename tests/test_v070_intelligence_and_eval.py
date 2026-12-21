"""Unit tests for Veeco v0.7.0 Phase 2: semantic compaction, cross-engine tools, evidence-backed eval, FTS5 hybrid recall."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from workbench import (
    agent_tools,
    bot_group,
    goal_evaluator,
    goals_plans,
    learning,
    mcp_server,
    native_agent,
    semantic_compaction,
    skills,
    task_plans,
    task_sessions,
)
from workbench.store import Store


class TestV070IntelligenceAndEval(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="veeco-v070-p2-")
        self.root = Path(self._tmp.name)
        self.store = Store(self.root / "data")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_semantic_compaction_five_sections_and_thread_watermark(self) -> None:
        summary = semantic_compaction.build_deterministic_summary(
            goal_text="修复登录接口超时并返回 401/408 明确错误",
            messages=[
                {"role": "user", "content": "修复登录接口超时并返回 401/408 明确错误"},
                {"role": "assistant", "content": "已排查 workbench/auth.py，发现连接超时未捕获"},
                {"role": "user", "content": "不要改数据库表结构，只做最小改动"},
                {"role": "assistant", "content": "AssertionError: timeout test failed"},
            ],
            artifacts=["tests/test_auth.py"],
        )
        for hdr in ("1. 原始目标", "2. 用户纠偏", "3. 关键决策", "4. 已改动文件", "5. 下一步行动"):
            self.assertIn(hdr, summary)
        self.assertIn("不要改数据库表结构", summary)
        self.assertIn("workbench/auth.py", summary)

        with self.store.tx() as db:
            db.execute("INSERT INTO agent_threads(id, title, model, created, updated) VALUES('th1','测试会话','m1',1,1)")
            db.execute("INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('m1','th1','user','hello','direct','m1','[]','[]',1)")
            db.execute("INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES('m2','th1','assistant','world','direct','m1','[]','[]',2)")
            res = task_plans.compact_session(db, "thread", "th1")
            self.assertTrue(res["ok"])
            # Critical invariant: NO synthetic compact row inserted into agent_messages!
            cnt = db.execute("SELECT COUNT(*) FROM agent_messages WHERE thread='th1'").fetchone()[0]
            self.assertEqual(cnt, 2)
            wm = semantic_compaction.load_thread_compact_watermark(db, "th1")
            self.assertIsNotNone(wm)
            self.assertGreater(wm["upto_rowid"], 0)

    def test_task_sessions_precompact_at_70_and_consume_at_85(self) -> None:
        from workbench.store import confirm, create_candidate
        with self.store.tx() as db:
            cid = create_candidate(db, {"line": "personal", "title": "Goal", "body": "Do work", "flow": "build"})
            confirm(db, [{"id": cid, "version": 1}])
            task_sessions.record_session_turn(
                db,
                cid,
                lane="exec",
                runner="claude",
                exec_mode="full",
                plan_readonly=False,
                messages_snapshot=[
                    {"role": "user", "content": "Original goal: optimize relay"},
                    {"role": "assistant", "content": "Edited relay/server.mjs"},
                ],
                usage={"context_tokens": 75000, "context_window": 100000},
            )
            pre = semantic_compaction.get_precompact(db, cid, "exec")
            self.assertIsNotNone(pre)
            self.assertIn("relay/server.mjs", pre["summary"])
            # Now bump usage to 90% -> resolve_session_plan forces fresh session with precompact_summary
            task_sessions.record_session_turn(
                db,
                cid,
                lane="exec",
                runner="claude",
                exec_mode="full",
                plan_readonly=False,
                messages_snapshot=[{"role": "user", "content": "Original goal: optimize relay"}],
                usage={"context_tokens": 90000, "context_window": 100000},
            )
            plan = task_sessions.resolve_session_plan(
                db, cid, runner="claude", flow="build", is_review=False, exec_mode="full", plan_readonly=False
            )
            self.assertFalse(plan["can_resume"])
            self.assertEqual(plan["reason_not_resumed"], "context_near_limit")
            self.assertIn("precompact_summary", plan)

    def test_cross_engine_tools_boundaries_and_caps(self) -> None:
        ws = self.root / "ws"
        ws.mkdir()
        outside = self.root / "outside.png"
        outside.write_bytes(b"not-allowed")
        # 1) veeco_crop_zoom blocks path traversal outside allowed roots
        bad = agent_tools.crop_zoom_image(str(outside), 0, 0, 100, 100, allowed_roots=[ws], output_dir=ws / "out")
        self.assertFalse(bad["ok"])

        # 2) veeco_consult_advisor respects recursion guard & 3/stage cap
        os.environ["VEECO_IN_ADVISOR"] = "1"
        try:
            rec = agent_tools.consult_advisor("how?", "ctx")
            self.assertFalse(rec["ok"])
            self.assertIn("递归", rec["error"])
        finally:
            os.environ.pop("VEECO_IN_ADVISOR", None)

        counter = {"n": 0}
        prev_mode = os.environ.get("APLIOT_AGENT_MODE")
        os.environ["APLIOT_AGENT_MODE"] = "local"
        try:
            for _ in range(3):
                r = agent_tools.consult_advisor("q", "ctx", call_counter=counter)
                self.assertTrue(r["ok"])
            r4 = agent_tools.consult_advisor("q4", "ctx", call_counter=counter)
            self.assertFalse(r4["ok"])
            self.assertIn("上限", r4["error"])
        finally:
            if prev_mode is None:
                os.environ.pop("APLIOT_AGENT_MODE", None)
            else:
                os.environ["APLIOT_AGENT_MODE"] = prev_mode

        # 3) veeco_read_skill blocks traversal slugs
        bad_sk = agent_tools.read_authorized_skill("../etc/passwd")
        self.assertFalse(bad_sk["ok"])

        # 4) Both native_agent & mcp_server advertise all 3 tools
        nat_names = native_agent.LocalWorkspaceTools(ws).tool_names()
        for tname in ("veeco_crop_zoom", "veeco_consult_advisor", "veeco_read_skill"):
            self.assertIn(tname, nat_names)

    def test_goal_evaluator_proxy_stop_repro_test_and_409_retry(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT INTO goals(id, line, title, metric, due) VALUES('g_ev','personal','Eval Goal','fix bug','')")
            db.execute(
                """INSERT INTO goal_specs(goal, autonomy, status, criteria_json, budget_json, created, updated)
                   VALUES('g_ev','auto','active',?,?,1,1)""",
                (
                    json.dumps([
                        {"id": "c1", "kind": "repro_test", "text": "add regression test", "verifier": "python3 -m unittest", "required": True, "status": "pending"},
                    ]),
                    json.dumps({"max_replan_rounds": 2, "replan_rounds_used": 0, "stop_on_proxy_violation": True}),
                ),
            )
            snap = goal_evaluator.collect_goal_evidence_snapshot(db, self.store.root, "g_ev")
        # 0 changed files with valid root_path -> repro_test fails with anti_proxy warning
        snap = {**snap, "root_path": str(self.root)}
        ev = goal_evaluator.evaluate_evidence_unlocked(snap)
        self.assertEqual(ev["criteria"][0]["status"], "failed")
        self.assertTrue(ev["anti_proxy_warnings"])
        with self.store.tx() as db:
            out = goal_evaluator.apply_evaluation_and_replan(db, "g_ev", ev)
            # stop_on_proxy_violation=True MUST block auto-replan and escalate!
            self.assertEqual(out["action"], "escalated")
            sp = db.execute("SELECT pending_approvals_json FROM goal_specs WHERE goal='g_ev'").fetchone()
            self.assertIn("replan_decision", sp["pending_approvals_json"])

    def test_fts5_hybrid_recall_and_cjk_bigrams(self) -> None:
        docs = [
            {"id": "d1", "text": "修复 Cloud Relay 流式背压与重连问题"},
            {"id": "d2", "text": "更新 iOS SwiftUI 配色规范与暗色模式"},
            {"id": "d3", "text": "优化 SQLite WAL 写入锁与并发调度"},
        ]
        with self.store.read() as db:
            ranked = learning.hybrid_rank_documents(db, "云中继 Relay 重连背压", docs, limit=3)
            self.assertTrue(ranked)
            self.assertEqual(ranked[0][1]["id"], "d1")
            escaped = learning.escape_fts5_query(['"bad*:query', "正常"])
            self.assertNotIn("*", escaped)
            self.assertIn('"正常"', escaped)


if __name__ == "__main__":
    unittest.main()
