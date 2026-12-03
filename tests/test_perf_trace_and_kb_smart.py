import tempfile
import unittest
from pathlib import Path

from workbench import knowledge, perf_trace, store, task_todolist


class PerfTraceAndSmartKbTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.st = store.Store(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_smart_kb_skips_unrelated_and_no_silent_line_pollution(self):
        with self.st.tx() as db:
            src_id = knowledge.configure(db, "add", {
                "line": "personal",
                "provider": "local",
                "name": "PixRipple Wiki",
                "locator": "wiki.md",
                "writable": False,
                "trigger_mode": "on_demand",
            })["id"]
            db.execute(
                "UPDATE knowledge_sources SET fingerprint='h1', content='PixRipple 退款风控规范与商品发布检查项' WHERE id=?",
                (src_id,),
            )

            # Mentioning @PixRipple Wiki in task 1 binds to task 1 ONLY (no silent personal-line pollution)
            cid1 = store.create_candidate(db, {
                "line": "personal",
                "title": "按 @PixRipple Wiki 核对退款风控",
                "body": "按 @PixRipple Wiki 核对退款风控规范",
                "flow": "brief",
                "agent": "auto",
            })
            self.assertEqual(knowledge.get_bound_ids(db, "task", cid1), [src_id])
            self.assertEqual(knowledge.get_bound_ids(db, "line", "personal"), [])

            # Even if explicitly mounted on line, unrelated queries smart-skip with trace
            knowledge.bind_sources(db, "line", "personal", [src_id])
            docs_irrel, tr_irrel = knowledge.context_with_trace(
                db, "personal", query="现在有哪些mcp可以接入？", flow="brief", task_id="other-task",
            )
            self.assertEqual(docs_irrel, [])
            self.assertEqual(len(tr_irrel["skipped"]), 1)
            self.assertEqual(tr_irrel["skipped"][0]["reason"], "low_relevance")

            # Relevant query matches cleanly
            docs_rel, tr_rel = knowledge.context_with_trace(
                db, "personal", query="查一下商品发布检查项", flow="brief", task_id="other-task",
            )
            self.assertEqual([d["id"] for d in docs_rel], [src_id])
            self.assertEqual(tr_rel["matched"][0]["reason"], "line_bound_relevant")

            # Direct @mention always injects regardless of lexical overlap
            docs_direct, tr_direct = knowledge.context_with_trace(
                db, "personal", query="总结一下 @PixRipple Wiki", flow="brief", task_id="other-task",
            )
            self.assertEqual([d["id"] for d in docs_direct], [src_id])
            self.assertEqual(tr_direct["matched"][0]["reason"], "direct_mention")

    def test_todolist_note_strips_markdown_and_skips_conclusion_prose(self):
        self.assertEqual(
            task_todolist._strip_markdown_note("**核心结论**：Veeco MCP Hub 当前已发现 **17 个 MCP** (==已启用 0 个==)"),
            "",
        )
        self.assertEqual(
            task_todolist._strip_markdown_note("| 类别 | 数量 |"),
            "",
        )
        self.assertEqual(
            task_todolist._strip_markdown_note("- 正在读取 `workbench.sqlite3` **配置表**"),
            "正在读取 workbench.sqlite3 配置表",
        )

    def test_simple_everyday_lookups_route_to_quick_without_heavy_plan(self):
        self.assertEqual(store.infer_flow("", "今天天气咋样"), "quick")
        self.assertEqual(store.infer_flow("", "现在有哪些mcp可以接入？"), "quick")
        self.assertEqual(store.infer_flow("", "美元汇率多少"), "quick")
        self.assertEqual(store.infer_flow("", "整理今天同步结论"), "brief")
        self.assertEqual(store.infer_flow("", "@PixRipple Wiki 核对退款风控"), "brief")
        self.assertEqual(store.infer_flow("", "调研对比三款竞品"), "research")

    def test_perf_trace_records_waterfall_and_diagnoses_same_engine_review(self):
        with self.st.tx() as db:
            cid = store.create_candidate(db, {
                "line": "personal",
                "title": "现在有哪些mcp可以接入？",
                "body": "现在有哪些mcp可以接入？",
                "flow": "brief",
                "agent": "auto",
            })
            store.confirm(db, [{"id": cid, "version": 1}])
            perf_trace.record_stage_claim(
                db, cid, stage=0, phase="交付草稿", runner="antigravity", flow="brief",
                agent_spec="auto", reviewer_spec="auto", exec_mode="full", phases=["交付草稿", "验收"],
                round_no=1, claim_prep_ms=42, kb_trace={"matched": [], "skipped": [{"id": "kb1", "name": "PixRipple Wiki", "score": 0.0, "reason": "low_relevance"}]},
            )
            perf_trace.record_stage_exec(
                db, cid, stage=0, round_no=1, phase="交付草稿", runner="antigravity",
                prompt_chars=3200, ttfo_ms=14500, runner_wall_ms=135000, finish_ms=120,
                mcp_isolated=False, output_chars=2314, status="done",
            )
            perf_trace.record_stage_claim(
                db, cid, stage=1, phase="验收", runner="antigravity", flow="brief",
                agent_spec="auto", reviewer_spec="auto", exec_mode="full", phases=["交付草稿", "验收"],
                round_no=1, claim_prep_ms=35,
            )
            perf_trace.record_stage_exec(
                db, cid, stage=1, round_no=1, phase="验收", runner="antigravity",
                prompt_chars=5600, ttfo_ms=12000, runner_wall_ms=110000, finish_ms=80,
                mcp_isolated=False, output_chars=1800, status="done",
            )
            db.execute("INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (cid, "x" * 2314, "abc", store.now()))
            db.execute("UPDATE tasks SET status='done', stage=2 WHERE id=?", (cid,))

            rep = perf_trace.get_task_debug_report(db, cid)
            self.assertTrue(rep["has_ms_trace"])
            self.assertEqual(len(rep["stages"]), 2)
            codes = {d["code"] for d in rep["diagnostics"]}
            self.assertIn("same_engine_self_review", codes)
            self.assertIn("short_query_multi_stage", codes)
            self.assertIn("slow_cli_ttfo", codes)
            self.assertIn("kb_smart_skipped", codes)

            ov = perf_trace.get_pipeline_overview(db, limit=10)
            self.assertEqual(ov["summary"]["total_tasks"], 1)
            self.assertEqual(ov["summary"]["same_engine_review_count"], 1)
            self.assertEqual(ov["summary"]["same_engine_review_wasted_ms"], 110000)


if __name__ == "__main__":
    unittest.main()
