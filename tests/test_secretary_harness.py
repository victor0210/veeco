import json
from pathlib import Path
import tempfile
import unittest

from workbench import agent_core, bot_hub
from workbench.store import Store


class SecretaryHarnessTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(Path(temp.name))
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
        self.prompts = []

    def send(self, text, responses, engine="codex"):
        def run(**request):
            self.prompts.append(request["prompt"])
            if json.loads(request["user_text"]).get("阶段") == "独立复核":
                return json.dumps({"intent": "execute", "request": text}, ensure_ascii=False)
            response = responses.pop(0)
            return json.dumps(response, ensure_ascii=False) if isinstance(response, dict) else response

        result = agent_core.chat_turn(
            self.store, self.thread, text, page_context="bot", line_override="personal",
            cli_agent=engine, cli_qa_runner_fn=run, remember_selection=False, include_state=False,
        )
        self.assertEqual(responses, [])
        return result["assistant_message"]

    def test_yes_resumes_only_the_offered_inspection_and_original_image(self):
        from unittest.mock import patch
        from workbench import line_context, uploads
        root = Path(self.store.root) / "project"
        root.mkdir()
        source = ("// sample code\n" * 12000) + "function renderMessage(msg) { return markdown(msg); }"
        (root / "messages.js").write_text(source)
        (root / ".hidden.py").write_text("markdown(hidden)")
        (root / "link.py").symlink_to(root / ".hidden.py")
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('demo','veeco')")
            line_context.save_line_context(db, {"line": "demo", "root_path": str(root)})
            photo = uploads.save_upload_bytes(db, self.store.root, "personal", b"\x89PNG\r\n\x1a\npicture", "sample.png")
        original = "这些信息渲染有什么组件吗？纯文本吗？样式规范有吗？"
        options = dict(page_context="bot", cli_agent="codex", line_override="", include_state=False)
        def respond(text, **kwargs):
            return agent_core.chat_turn(self.store, self.thread, text, **options, **kwargs)["assistant_message"]
        with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "sample OCR"}):
            first = respond(original, attachment_ids=[photo["id"]], cli_qa_runner_fn=lambda **kw:
                            '{"intent":"inspect","relation":"new","project":"Veeco"}')
            self.assertEqual(first["cards"][0]["kind"], "inspect_project")
            requests = []
            def run(**req):
                observed = json.loads(req["user_text"])
                if observed.get("阶段") == "独立复核":
                    self.assertNotIn("图片文字", observed)
                    return '{"intent":"select","request":"是的","project":"veeco"}'
                requests.append(observed)
                return ['{"intent":"select","request":"是的","project":"veeco"}',
                        '{"intent":"inspect","path":"messages.js","line":12001}',
                        '{"intent":"chat","answer":"已核实 Markdown"}'][len(requests)-1]
            result = respond("是的", cli_qa_runner_fn=run)
            self.assertEqual(result["content"], "已核实 Markdown")
            self.assertEqual(requests[0]["当前消息"], "是的")
            self.assertEqual(requests[0]["只读结果"], [])
            first_ctx = requests[1]
            self.assertEqual(first_ctx["项目"], "veeco")
            self.assertEqual(first_ctx["当前消息"], original)
            self.assertEqual(first_ctx["图片文字"], "sample OCR")
            self.assertIn("messages.js:12001", str(first_ctx["只读结果"]))
            self.assertNotIn("hidden", str(first_ctx["只读结果"]))
            self.assertIn("12001: function renderMessage", requests[2]["只读结果"][-1])
            self.assertEqual(result["cards"], [])
            respond("再查一下", cli_qa_runner_fn=lambda **kw: '{"intent":"inspect","project":"veeco"}')
            def unrelated(**req):
                ctx = json.loads(req["user_text"])
                self.assertEqual(ctx["只读结果"], [])
                self.assertNotIn("附件", ctx)
                return '{"intent":"chat","answer":"好的"}'
            respond("不用了", cli_qa_runner_fn=unrelated)
            respond("是的", cli_qa_runner_fn=unrelated)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_selected_project_can_reference_only_the_submitted_personal_attachment(self):
        from workbench import uploads
        from workbench.store import Problem
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('demo','veeco')")
            doc = uploads.save_upload_bytes(db, self.store.root, "personal", b"demo", "sample.txt", allow_file=True)
            other = uploads.save_upload_bytes(db, self.store.root, "personal", b"other", "other.txt", allow_file=True)
        options = dict(page_context="bot", cli_agent="codex", line_override="", include_state=False)
        first = agent_core.chat_turn(self.store, self.thread, "请检查附件并交付报告", **options,
            attachment_ids=[doc["id"]], cli_qa_runner_fn=lambda **kw: '{"intent":"execute","request":"请检查附件并交付报告","summary":"交付报告","constraints":[]}')
        self.assertEqual(first["assistant_message"]["cards"][0]["kind"], "draft_project")
        result = agent_core.chat_turn(self.store, self.thread, "Veeco", **options, cli_qa_runner_fn=lambda **kw:
                                      '{"intent":"select","request":"Veeco","project":"veeco"}' )
        cid = result["assistant_message"]["cards"][0]["id"]
        with self.store.read() as db:
            attachment = uploads.resolved_attachments(db, cid)[0]
            self.assertNotEqual(attachment["id"], doc["id"])
            self.assertEqual(uploads.load_upload(db, self.store.root, attachment["id"])[2]["line"], "demo")
            self.assertEqual(uploads.load_upload(db, self.store.root, doc["id"])[2]["line"], "personal")
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
            with self.assertRaises(Problem):
                uploads.draft_attachment_ids(db, self.thread, first["user_message"]["id"], "demo", [other["id"]])

    def test_context_and_confirm_boundary(self):
        self.send("聊聊登录改版", [{"intent": "chat", "answer": "方案二是短信登录"}])
        reply = self.send("按第二种改", [{"intent": "execute", "summary": "实现短信登录", "request": "按第二种改", "constraints": []}])
        self.assertIn("方案二是短信登录", self.prompts[-1])
        self.assertEqual(reply["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            row = db.execute("SELECT status,agent,body FROM candidates").fetchone()
            self.assertEqual((row["status"], row["agent"]), ("pending", "codex"))
            self.assertIn("短信登录", row["body"])
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_codex_image_reaches_both_cli_transports(self):
        import os
        from unittest.mock import patch
        from workbench import codex_client, uploads
        fake = Path(self.store.root) / "codex"
        fake.write_text("""#!/usr/bin/env python3
import json, sys
from pathlib import Path
args = sys.argv
assert args[1] == "exec" and args[args.index("-m")+1] == "selected-model"
assert Path(args[args.index("-i")+1]).read_bytes().endswith(b"picture")
assert args[args.index("--sandbox")+1] == "read-only"
Path(args[args.index("-o")+1]).write_text(json.dumps({"intent":"chat","answer":"exec"}))
""")
        fake.chmod(0o700)
        with self.store.tx() as db:
            img = uploads.save_upload_bytes(db, self.store.root, "personal", b"\x89PNG\r\n\x1a\npicture", "pic.png")
        env = {"APLIOT_AGENT_MODE": "auto", "APLIOT_ENABLED_AGENTS": "codex", "APLIOT_CODEX_BIN": str(fake),
               "CODEX_HOME": str(self.store.root), "VEECO_LIGHT_QA_STUB_REPLY": ""}
        with patch.dict(os.environ, env), patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": ""}):
            for app_server in (True, False):
                with patch.object(codex_client, "is_enabled", return_value=app_server), \
                     patch.object(codex_client, "supports_app_server", return_value=True), \
                     patch.object(codex_client, "run_codex_app_server_turn",
                                  return_value={"text": '{"intent":"chat","answer":"server"}'}) as run:
                    reply = agent_core.chat_turn(
                        self.store, self.thread, "这张图是什么", page_context="bot", line_override="personal",
                        cli_agent="codex", model_params={"model": "selected-model"}, attachment_ids=[img["id"]],
                        remember_selection=False, include_state=False,
                    )["assistant_message"]
                    self.assertEqual(reply["content"], "server" if app_server else "exec")
                    self.assertEqual((reply["runtime"], reply["model"]), ("cli-light:codex", "selected-model"))
                    if app_server:
                        self.assertEqual(run.call_args.kwargs["model"], "selected-model")
                        self.assertTrue(Path(run.call_args.kwargs["image_paths"][0]).read_bytes().endswith(b"picture"))
                        self.assertFalse(run.call_args.kwargs["full_local"])

    def test_bot_draft_defaults_follow_project_but_explicit_turn_wins(self):
        from workbench import composer_models, line_routing
        from workbench.store import task_params_map, confirm, claim
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('demo','示例项目')")
            for line in ("demo", "personal"):
                composer_models.save_project(db, line, "execute", {"agent": "codex", "params": {"model": line}})
        for inherit in (True, False):
            reply = agent_core.chat_turn(
                self.store, self.thread, "请修改样例", page_context="bot", line_override="personal",
                cli_agent="codex", model_params={"model": "turn"}, inherit_project_exec=inherit,
                cli_qa_runner_fn=lambda **kw: '{"intent":"execute","summary":"修改样例","request":"请修改样例","constraints":[]}', include_state=False,
            )["assistant_message"]
            cid = reply["cards"][0]["id"]
            with self.store.tx() as db:
                self.assertEqual(task_params_map(db)[cid]["model"], "personal" if inherit else "turn")
                confirm(db, [{"id": cid, "version": 1}])
                line_routing.reassign_task_line(db, cid, "demo", record_learning=False)
                job = claim(db, {"codex"})
                self.assertEqual(job["id"], cid)
                self.assertEqual(job["model_params"]["model"], "demo" if inherit else "turn")

    def test_fail_closed(self):
        for engine in ("claude", "codex"):
            for output in (None, "{bad", {"intent": "execute", "summary": "建个任务"},
                           {"intent": "control", "answer": "请指定任务"}):
                self.send("先别创建任务，只想听听你的看法。", [output, None] if output == "{bad" or (isinstance(output, dict) and output.get("intent") == "execute") else [output], engine)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_bounded_inspection(self):
        request = {"intent": "inspect", "path": "../secret"}
        self.send("看看文件", [request, request, {"intent": "chat", "answer": "此路径不可用"}])
        self.assertIn("请指定当前项目的普通文件", self.prompts[-1])
        self.send("核实这个文件", [request, {"intent": "execute", "summary": "覆盖文件"}, None])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_read_project_and_return_evidence(self):
        from workbench import line_context
        project = Path(self.store.root) / "demo"
        project.mkdir()
        (project / "sample.py").write_text("retry_limit = 19", encoding="utf8")
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "personal", "root_path": str(project)})
        reply = self.send("看看重试逻辑", [
            {"intent": "inspect", "search": "sample"},
            {"intent": "inspect", "path": "sample.py"},
            {"intent": "chat", "answer": "最多重试 19 次"},
        ])
        self.assertIn("sample.py", self.prompts[1])
        self.assertIn("retry_limit = 19", self.prompts[2])
        self.assertEqual(reply["content"], "最多重试 19 次")
        self.assertEqual(reply["cards"], [])

    def test_quoted_action_and_stale_reply(self):
        from workbench.harness import Draft
        self.send("解释下协议", ['示例 {"intent":"execute","summary":"新任务"}'])
        with self.store.tx() as db:
            _, cards = Draft({}).persist(db, self.thread, "outdated")
            self.assertEqual(cards, [])
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_attachment_in_draft_and_read_only_question(self):
        from workbench import uploads
        with self.store.tx() as db:
            upload = uploads.save_upload_bytes(db, self.store.root, "personal", b"demo sample", "sample.txt", allow_file=True)
        for decision, text in (
            ({"intent": "chat", "answer": "文件里有样例"}, "这里面是什么"),
            ({"intent": "execute", "summary": "修改样例", "request": "请修改样例", "constraints": []}, "请修改样例"),
        ):
            reply = agent_core.chat_turn(
                self.store, self.thread, text, page_context="bot", line_override="personal",
                cli_agent="codex", cli_qa_runner_fn=lambda **kwargs: json.dumps(decision),
                attachment_ids=[upload["id"]], include_state=False,
            )["assistant_message"]
            if decision["intent"] == "chat":
                self.assertEqual(reply["cards"], [])
        cid = reply["cards"][0]["id"]
        with self.store.read() as db:
            saved = db.execute("SELECT value FROM meta WHERE key=?", ("cand_attachments:" + cid,)).fetchone()
            self.assertEqual(json.loads(saved[0])[0]["id"], upload["id"])
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 1)

    def test_ambiguous_project_keeps_request_until_exact_choice(self):
        from unittest.mock import patch
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('demo','示例项目')")
        options = dict(page_context="bot", line_override="", cli_agent="codex", include_state=False)
        with patch("workbench.line_routing.analyze_line_routing_outside_tx", return_value={"needs_confirmation": True}):
            result = agent_core.chat_turn(
                self.store, self.thread, "请修复登录入口", **options,
                cli_qa_runner_fn=lambda **kw: '{"intent":"execute","summary":"修复登录入口","request":"请修复登录入口","constraints":[]}',
            )
        self.assertEqual(result["assistant_message"]["cards"][0]["kind"], "draft_project")
        result = agent_core.chat_turn(self.store, self.thread, "示例项目", **options, cli_qa_runner_fn=lambda **kw:
                                      '{"intent":"select","request":"示例项目","project":"示例项目"}' )
        self.assertEqual(result["assistant_message"]["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            candidates = db.execute("SELECT line,status,body FROM candidates").fetchall()
            self.assertEqual(len(candidates), 1)
            self.assertEqual(candidates[0]["line"], "demo")
            self.assertEqual(candidates[0]["status"], "pending")
            self.assertIn("请修复登录入口", candidates[0]["body"])
