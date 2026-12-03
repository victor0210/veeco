from email.message import Message
import io
import tempfile
import unittest

from remote_access import mobile_handler
from workbench import a2ui, agent_core, stream_bus
from workbench.server import handler as make_server_handler
from workbench.store import Store, claim, confirm, create_candidate, finish


class TestA2uiProtocolAndInterleavedTimeline(unittest.TestCase):
    def test_tool_group_semantic_compression_matches_codex_style(self):
        tools = [
            {"name": "mcp__web__search_web", "label": "搜索 LecturePilot 付费设计与竞品", "status": "ok"},
            {"name": "read_file", "path": "docs/pricing_flow.md", "status": "ok"},
        ]
        meta = a2ui.summarize_tool_group(tools)
        self.assertEqual(meta["status"], "ok")
        self.assertEqual(meta["icon"], "search")
        self.assertIn("已调研 LecturePilot 付费设计与竞品", meta["summary"])

        running_tools = [
            {"name": "search_web", "label": "调研 LecturePilot 付费设计与竞品", "status": "running"},
        ]
        rmeta = a2ui.summarize_tool_group(running_tools)
        self.assertEqual(rmeta["status"], "running")
        self.assertEqual(rmeta["summary"], "正在调研 LecturePilot 付费设计与竞品")

    def test_a2ui_fence_parsing_and_catalog_whitelist(self):
        src = (
            "已完成候选定价模型对比，核心指标如下：\n\n"
            "```a2ui\n"
            '{"component":"veeco.metric_grid","title":"付费转化基线","items":[{"label":"周活留存","value":"68%","delta":"+12%","tone":"ok"}]}\n'
            "```\n\n"
            "```a2ui\n"
            '{"component":"unsafe.raw_html","html":"<script>alert(1)</script>"}\n'
            "```\n\n"
            "建议优先灰度双语课堂周卡。"
        )
        blocks = a2ui.extract_a2ui_blocks_from_text(src)
        self.assertEqual(blocks[0]["type"], "text")
        self.assertEqual(blocks[0]["role"], "commentary")
        self.assertEqual(blocks[1]["type"], "a2ui")
        self.assertEqual(blocks[1]["component"], "veeco.metric_grid")
        self.assertEqual(blocks[1]["props"]["items"][0]["value"], "68%")
        # Unapproved component is rejected as an A2UI surface
        self.assertFalse(any(b.get("type") == "a2ui" and b.get("component") == "unsafe.raw_html" for b in blocks))
        self.assertEqual(blocks[-1]["type"], "text")
        self.assertIn("双语课堂周卡", blocks[-1]["text"])

    def test_stream_bus_preserves_interleaved_commentary_and_tool_groups(self):
        tid = "test-interleaved-1"
        stream_bus.clear(tid)
        try:
            stream_bus.start_stage(tid, phase="调研对标", runner="codex", model="gpt-5.4", transport="codex_app")
            stream_bus.publish(tid, "text_delta", {"delta": "我会用 market-research 技能做一轮对标。"})
            stream_bus.publish(tid, "tool_start", {"call_id": "c1", "name": "search_web", "label": "调研 LecturePilot 付费设计与竞品"})
            stream_bus.publish(tid, "tool_end", {"call_id": "c1", "name": "search_web", "ok": True})
            stream_bus.publish(tid, "text_delta", {"delta": "对标后倾向保留已保存资料免费规则。"})
            stream_bus.publish(tid, "tool_start", {"call_id": "c2", "name": "read_file", "path": "docs/pricing.md"})

            snap = stream_bus.get_snapshot(tid)
            self.assertIsNotNone(snap)
            blocks = snap["blocks"]
            self.assertEqual([b["type"] for b in blocks], ["text", "tool_group", "text", "tool_group"])
            self.assertEqual(blocks[0]["role"], "commentary")
            self.assertEqual(blocks[1]["status"], "ok")
            self.assertIn("已调研 LecturePilot 付费设计与竞品", blocks[1]["summary"])
            self.assertEqual(blocks[2]["role"], "commentary")
            self.assertEqual(blocks[3]["status"], "running")

            stream_bus.publish(tid, "tool_end", {"call_id": "c2", "name": "read_file", "ok": True})
            stream_bus.publish(tid, "text_delta", {"delta": "## 最终评审稿\n\n采用周度订阅加免费录音归档。"})
            exported = stream_bus.export_stage_blocks(tid, final_body="## 最终评审稿\n\n采用周度订阅加免费录音归档。")
            self.assertEqual([b["type"] for b in exported], ["text", "tool_group", "text", "tool_group", "text"])
            self.assertEqual(exported[-1]["role"], "final")
            self.assertIn("最终评审稿", exported[-1]["text"])
        finally:
            stream_bus.clear(tid)

    def test_multistage_store_persists_turn_blocks_without_polluting_delivery_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(tmp)
            with st.tx() as db:
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "付费方案调研",
                    "body": "调研付费设计与竞品",
                    "flow": "brief",
                    "agent": "codex",
                })
                confirm(db, [{"id": tid, "version": 1}])

            # Stage 0: draft with commentary + tool + final draft
            with st.tx() as db:
                j0 = claim(db, {"codex"})
            self.assertEqual(j0["id"], tid)
            stream_bus.publish(tid, "text_delta", {"delta": "先核对现有免费额度与竞品档位。"})
            stream_bus.publish(tid, "tool_start", {"call_id": "t1", "name": "search_web", "label": "调研竞品订阅价格"})
            stream_bus.publish(tid, "tool_end", {"call_id": "t1", "name": "search_web", "ok": True})
            draft_body = "## 付费设计建议\n\n保留录音免费回看，课后 Agent 按周订阅。"
            stream_bus.publish(tid, "text_delta", {"delta": draft_body})
            with st.tx() as db:
                finish(db, j0, {"output": draft_body})

            # Stage 1: review stage with verification tool
            with st.tx() as db:
                j1 = claim(db, {"codex"})
            self.assertEqual(j1["id"], tid)
            stream_bus.publish(tid, "tool_start", {"call_id": "v1", "name": "read_file", "path": "docs/pricing_spec.md"})
            stream_bus.publish(tid, "tool_end", {"call_id": "v1", "name": "read_file", "ok": True})
            with st.tx() as db:
                finish(db, j1, {"pass": True, "output": "已核对竞品依据与免费回看条款一致。"})

            with st.tx() as db:
                from workbench.store import one, task_turns
                deliv = one(db, "SELECT body,hash FROM deliveries WHERE task=?", (tid,))
                self.assertEqual(deliv["body"], draft_body)
                turns = task_turns(db, tid)
                asst = [x for x in turns if x["role"] == "assistant"][-1]
                self.assertEqual(asst["text"], draft_body)
                btypes = [b["type"] for b in asst["blocks"]]
                self.assertEqual(btypes, ["text", "tool_group", "tool_group", "text"])
                self.assertEqual(asst["blocks"][0]["role"], "commentary")
                self.assertEqual(asst["blocks"][-1]["text"], draft_body)
            stream_bus.clear(tid)

    def test_agent_core_message_decode_and_static_a2ui_js_routes(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(tmp)
            decoded = agent_core._decode_message({
                "id": "m1",
                "role": "assistant",
                "content": "已为你梳理待确认任务。",
                "tools": '[{"name":"list_candidates","summary":"3 项待确认"}]',
                "cards": '[{"kind":"candidate","id":"cand-1","note":""}]',
                "created": 1700000000,
            })
            self.assertEqual([b["type"] for b in decoded["blocks"]], ["tool_group", "text", "a2ui"])
            self.assertEqual(decoded["blocks"][0]["summary"], "已查看 3 项待确认")
            self.assertEqual(decoded["blocks"][2]["component"], "veeco.task_candidate")

            # Verify /a2ui.js is served by both main server and authenticated mobile handler
            scls = make_server_handler(st)
            sh = object.__new__(scls)
            sh.path = "/a2ui.js"
            sh.headers = Message()
            sh.rfile = io.BytesIO()
            captured = []
            sh.reply = lambda code, body, mime="text/plain", extra=None: captured.append((code, body, mime))
            sh.safe(False)
            self.assertEqual(captured[0][0], 200)
            self.assertIn(b"partitionTurnBlocks", captured[0][1])

            mcls = mobile_handler(st, "owner@example.com")
            mh = object.__new__(mcls)
            mh.path = "/a2ui.js"
            mh.headers = Message()
            mh.headers["Tailscale-User-Login"] = "owner@example.com"
            mh.rfile = io.BytesIO()
            mstatus = []
            mh.reply = lambda c, *a, **kw: mstatus.append(c)
            mh.safe(False)
            self.assertEqual(mstatus[0], 200)

        # Skill SKILL.md reads humanize to Codex-style book icon + `已阅读 <Name> 技能` / `正在阅读 <Name> 技能`
        cat_grp = a2ui.summarize_tool_group([
            {
                "name": "run_shell",
                "kind": "command",
                "cmd": "cat /Users/humengtao/.agents/skills/caveman/SKILL.md",
                "label": "运行命令: cat /Users/humengtao/.agents/skills/caveman/SKILL.md",
                "status": "ok",
            }
        ])
        self.assertEqual(cat_grp["summary"], "已阅读 Caveman 技能")
        self.assertEqual(cat_grp["icon"], "book")

        run_skill_grp = a2ui.summarize_tool_group([
            {
                "name": "read_file",
                "path": "/Users/humengtao/.agents/skills/caveman/SKILL.md",
                "status": "running",
            }
        ])
        self.assertEqual(run_skill_grp["summary"], "正在阅读 Caveman 技能")
        self.assertEqual(run_skill_grp["icon"], "book")

    def test_stream_snapshot_preserves_closed_commentary_state(self):
        tid = "task-pretool-caret"
        try:
            stream_bus.start_stage(tid, phase="执行中", runner="codex", model="gpt-5.4")
            stream_bus.publish(tid, "text_delta", {"delta": "我用 caveman 技能，简短回。"})
            with stream_bus.subscribe(tid) as (snap_open, _):
                self.assertFalse(snap_open["text_closed"])
                self.assertEqual(snap_open["blocks"][-1]["role"], "final")

            stream_bus.publish(tid, "segment_break", {})
            with stream_bus.subscribe(tid) as (snap_closed, _):
                self.assertTrue(snap_closed["text_closed"])
                self.assertEqual(snap_closed["blocks"][-1]["role"], "commentary")
        finally:
            stream_bus.clear(tid)


if __name__ == "__main__":
    unittest.main()
