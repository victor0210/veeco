"""Regression tests for single-turn host-UI vs guest-data corroboration and direct visual inspect."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from routing_replay.model import IMAGE
from workbench import agent_core, bot_hub, composer_models, harness, line_context, line_routing, uploads
from workbench.store import Store


HOST_UI_2055_OCR = (
    "progress.json\n"
    "{\n"
    '  "name": "vmeg-core outreach phase",\n'
    '  "step": "1/3"\n'
    "}\n"
    "＜返回 Bot 对话\n"
    "监控中 查看进度\n"
    "任务动态 旁路追踪\n"
    "输入补充指令...\n"
)

VEECO_INSPECT_2057_OCR = (
    "全组 · 6 线\n"
    "已置顶\n"
    "梳理 inbound 用户触达与运营机会 vmeg-core\n"
    "执行中\n"
    "优化监控中任务查看进度弹窗展示 veeco 1/3\n"
    "已完成 122\n"
    "Vixi 20:56 已在「veeco」确认任务并加入执行队列\n"
)


class SecretaryVisualHostUiAndDirectInspectTests(unittest.TestCase):
    def _setup_store(self, *, with_veeco_profile: bool = True, veeco_ui_files: bool = True):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": home, "CODEX_HOME": home, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "demo",
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))

        store = Store(home)
        veeco_dir = Path(home) / "veeco_repo"
        vmeg_dir = Path(home) / "vmeg_repo"
        (veeco_dir / "static").mkdir(parents=True)
        vmeg_dir.mkdir(parents=True)
        if veeco_ui_files:
            (veeco_dir / "static" / "app.js").write_text(
                "function renderMonitorBanner() {\n"
                "  const badge = '监控中';\n"
                "  const action = '查看进度';\n"
                "  return badge + ' ' + action;\n"
                "}\n",
                encoding="utf-8",
            )
            (veeco_dir / "static" / "styles.css").write_text(
                ".section-hdr { border-top: 1px solid var(--border); }\n"
                ".task-list .section-hdr { border-bottom: 1px solid var(--border); }\n",
                encoding="utf-8",
            )
        else:
            (veeco_dir / "static" / "app.js").write_text("export const v = 1;\n", encoding="utf-8")

        (vmeg_dir / "worker.py").write_text(
            "def dispatch_outreach_batch():\n    return {'ok': True}\n",
            encoding="utf-8",
        )

        veeco_instructions = (
            "Veeco 工作台桌面端、任务动态、旁路追踪、监控中查看进度弹窗与 Bot 对话界面。"
            if with_veeco_profile else ""
        )
        with store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            thread = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
            db.execute("INSERT INTO lines(id,name) VALUES('veeco','veeco')")
            db.execute("INSERT INTO lines(id,name) VALUES('vmeg-core','vmeg-core')")
            line_context.save_line_context(db, {
                "line": "veeco",
                "root_path": str(veeco_dir),
                "instructions": veeco_instructions,
            })
            line_context.save_line_context(db, {
                "line": "vmeg-core",
                "root_path": str(vmeg_dir),
                "instructions": "vmeg-core 自动化外呼与客户触达运营后端服务。",
            })
            composer_models.save_project(db, "veeco", "execute", {"agent": "codex", "params": {"model": "veeco-default"}})
            composer_models.save_project(db, "vmeg-core", "execute", {"agent": "codex", "params": {"model": "vmeg-default"}})
        return store, thread, veeco_dir, vmeg_dir

    def test_2055_cropped_host_ui_with_guest_task_name_resolves_directly_via_profile_corroboration(self):
        store, thread, _, _ = self._setup_store(with_veeco_profile=True, veeco_ui_files=False)
        with store.tx() as db:
            img1 = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "modal.png")
            img2 = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "detail.png")
        calls = []

        def respond(**kwargs):
            calls.append(json.loads(kwargs["user_text"]))
            return json.dumps({
                "intent": "execute",
                "request": "这个展示可以优化一下吗？",
                "title": "优化监控中任务查看进度弹窗展示",
                "summary": "优化 Veeco 任务详情页顶部「监控中 查看进度」弹窗的展示效果。",
                "constraints": [],
                "flow": "build",
                "project": "veeco",
                "auto_start": False,
                "vision": {"line": "veeco", "confidence": 0.96, "role": "subject"},
            }, ensure_ascii=False)

        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": HOST_UI_2055_OCR}):
            res = agent_core.chat_turn(
                store, thread, "这个展示可以优化一下吗？", line_override="", page_context="bot",
                attachment_ids=[img1["id"], img2["id"]], cli_agent="codex",
                cli_qa_runner_fn=respond, inherit_project_exec=True, remember_selection=False, include_state=False,
            )

        msg = res["assistant_message"]
        self.assertEqual(len(calls), 1)
        self.assertEqual([c["kind"] for c in msg["cards"]], ["candidate"])
        with store.read() as db:
            row = db.execute("SELECT id, line, status FROM candidates WHERE id=?", (msg["cards"][0]["id"],)).fetchone()
            self.assertEqual((row["line"], row["status"]), ("veeco", "pending"))
            decision = line_routing.get_task_routing_decision(db, row["id"])
            self.assertEqual(decision["line"], "veeco")
            self.assertEqual(decision["level"], "high")
            self.assertFalse(decision.get("image_conflict"))
            self.assertFalse(decision.get("needs_confirmation"))

    def test_2055_cold_db_zero_profile_resolves_host_ui_via_source_tree_evidence(self):
        store, thread, _, _ = self._setup_store(with_veeco_profile=False, veeco_ui_files=True)
        with store.tx() as db:
            img1 = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "modal.png")
            img2 = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "detail.png")
        calls = []

        def respond(**kwargs):
            calls.append(json.loads(kwargs["user_text"]))
            return json.dumps({
                "intent": "execute",
                "request": "这个展示可以优化一下吗？",
                "title": "优化监控中任务查看进度弹窗展示",
                "summary": "优化 Veeco 任务详情页顶部「监控中 查看进度」弹窗的展示效果。",
                "constraints": [],
                "flow": "build",
                "project": "veeco",
                "auto_start": False,
                "vision": {
                    "line": "veeco",
                    "confidence": 0.96,
                    "role": "subject",
                    "evidence": "监控中 查看进度",
                },
            }, ensure_ascii=False)

        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": HOST_UI_2055_OCR}):
            res = agent_core.chat_turn(
                store, thread, "这个展示可以优化一下吗？", line_override="", page_context="bot",
                attachment_ids=[img1["id"], img2["id"]], cli_agent="codex",
                cli_qa_runner_fn=respond, inherit_project_exec=True, remember_selection=False, include_state=False,
            )

        msg = res["assistant_message"]
        self.assertEqual(len(calls), 1)
        self.assertEqual([c["kind"] for c in msg["cards"]], ["candidate"])
        with store.read() as db:
            row = db.execute("SELECT id, line, status FROM candidates WHERE id=?", (msg["cards"][0]["id"],)).fetchone()
            self.assertEqual((row["line"], row["status"]), ("veeco", "pending"))

    def test_2057_cold_session_visual_inspect_reads_veeco_directly_without_nagging(self):
        store, thread, _, _ = self._setup_store(with_veeco_profile=True, veeco_ui_files=True)
        with store.tx() as db:
            img = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "rail.png")
        calls = []

        def respond(**kwargs):
            payload = json.loads(kwargs["user_text"])
            calls.append(payload)
            if len(calls) == 1:
                return json.dumps({
                    "intent": "inspect",
                    "relation": "new",
                    "project": "veeco",
                    "terms": ["section-hdr", "border-top", "border-bottom"],
                    "vision": {"line": "veeco", "confidence": 0.96, "role": "subject"},
                }, ensure_ascii=False)
            return json.dumps({
                "intent": "chat",
                "answer": "已在 static/styles.css:1 确认，.section-hdr 的 border-top 与 .task-list .section-hdr 的 border-bottom 叠在一起。",
            }, ensure_ascii=False)

        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": VEECO_INSPECT_2057_OCR}):
            res = agent_core.chat_turn(
                store, thread, "这里为什么有两根横线", line_override="", page_context="bot",
                attachment_ids=[img["id"]], cli_agent="codex",
                cli_qa_runner_fn=respond, inherit_project_exec=True, remember_selection=False, include_state=False,
            )

        msg = res["assistant_message"]
        self.assertEqual(msg["cards"], [])
        self.assertIn("static/styles.css", msg["content"])
        self.assertNotIn("要查", msg["content"])
        self.assertEqual(len(calls), 2)
        self.assertTrue(any("border-top" in str(c.get("只读结果") or "") for c in calls))

    def test_negative_guards_block_false_host_ui_override_and_ungrounded_inspect(self):
        store, thread, _, _ = self._setup_store(with_veeco_profile=True, veeco_ui_files=True)
        with store.tx() as db:
            img = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "err.png")

        # Guard 1: Competing project has exclusive source-file match (`worker.py` + `dispatch_outreach_batch`)
        # Even if model falsely guesses `veeco`, host must emit `draft_project`.
        guest_err_ocr = (
            "Traceback in worker.py\n"
            "File vmeg-core/worker.py, line 1, in dispatch_outreach_batch\n"
            "监控中 查看进度 任务动态 旁路追踪\n"
        )
        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": guest_err_ocr}):
            res1 = agent_core.chat_turn(
                store, thread, "帮我修一下这个报错", line_override="", page_context="bot",
                attachment_ids=[img["id"]], cli_agent="codex",
                cli_qa_runner_fn=lambda **_: json.dumps({
                    "intent": "execute",
                    "request": "帮我修一下这个报错",
                    "summary": "修复 worker 报错",
                    "flow": "build",
                    "project": "veeco",
                    "vision": {"line": "veeco", "confidence": 0.96, "role": "subject", "evidence": "监控中 查看进度"},
                }, ensure_ascii=False),
                remember_selection=False, include_state=False,
            )
        self.assertEqual([c["kind"] for c in res1["assistant_message"]["cards"]], ["draft_project"])

        # Guard 2: Focused project contradicts visual host vote -> blocked (`draft_project`)
        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": HOST_UI_2055_OCR}):
            res2 = agent_core.chat_turn(
                store, thread, "这个展示可以优化一下吗？", line_override="", page_context="bot",
                focused_context={"line": "vmeg-core", "line_name": "vmeg-core"},
                attachment_ids=[img["id"]], cli_agent="codex",
                cli_qa_runner_fn=lambda **_: json.dumps({
                    "intent": "execute",
                    "request": "这个展示可以优化一下吗？",
                    "summary": "优化弹窗展示",
                    "flow": "build",
                    "project": "veeco",
                    "vision": {"line": "veeco", "confidence": 0.96, "role": "subject", "evidence": "监控中 查看进度"},
                }, ensure_ascii=False),
                remember_selection=False, include_state=False,
            )
        self.assertEqual([c["kind"] for c in res2["assistant_message"]["cards"]], ["draft_project"])

        # Guard 3: Bare competing label without profile or repo evidence -> blocked
        projects = [{"id": "veeco", "name": "veeco"}, {"id": "vmeg-core", "name": "vmeg-core"}]
        fake_route = {
            "line": "vmeg-core",
            "level": "low",
            "image_conflict": True,
            "all_candidate_signals": {
                "vmeg-core": [{"kind": "ocr_name", "score": 12.0}],
            },
        }
        res3 = harness._draft_image_target(
            fake_route,
            {"project": "veeco"},
            {"line": "veeco", "confidence": 0.96, "role": "subject", "evidence": "保存"},
            "vmeg-core 工作台\n保存\n请确认设置",
            projects, "", 1, base_route=fake_route, all_projects=projects, store=store,
        )
        self.assertIsNone(res3)


if __name__ == "__main__":
    unittest.main()
