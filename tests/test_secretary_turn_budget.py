"""Time, late-result and writer isolation at the secretary turn boundary."""
import json
import tempfile
import threading
import time
from unittest import TestCase
from unittest.mock import patch

from workbench import agent_core, bot_hub, harness, secretary_pulse
from workbench.store import Store


class TurnBudgetTests(TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        with self.store.tx() as db:
            self.tid = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "fixture"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.clock = 100.
        self.enterContext(patch.object(harness, "monotonic", side_effect=lambda: self.clock))

    def _neon(self, text, *answers, inherit=False):
        calls = []
        responses = iter(answers)
        def model(*args, **kwargs):
            calls.append(kwargs)
            result = next(responses)
            return json.dumps(result), "cli-light:antigravity", (
                "gemini-4-hydrogen-low" if kwargs.get("fast_text") else "gemini-4-neon-low")
        with patch.object(secretary_pulse, "run_cli_light_qa_turn", side_effect=model):
            res = agent_core.chat_turn(self.store, self.tid, text, page_context="bot", cli_agent="antigravity",
                                       model_params={"model":"gemini-pro-orchestrator-neon","effort":"high"},
                                       inherit_project_exec=inherit, remember_selection=False, include_state=False)
        return res["assistant_message"], calls

    def test_neon_chat_and_tasks_share_a_single_intent_protocol(self):
        msg, calls = self._neon("没事，忽略吧，我问错了", {"intent":"chat","answer":"好的。","topic":{"op":"cancel"}})
        self.assertEqual(msg["content"], "好的。")
        self.assertEqual(msg["model"], "gemini-4-hydrogen-low")
        self.assertEqual(len(calls), 1)
        self.assertTrue(calls[0]["fast_text"])
        self.assertIn('"intent":"execute"', calls[0]["system_prompt"])
        self.assertIn('"intent":"chat"', calls[0]["system_prompt"])
        self.assertEqual(json.loads(calls[0]["user_text"])["当前消息"], "没事，忽略吧，我问错了")
        with self.store.read() as db:
            self.assertFalse(db.execute("SELECT 1 FROM candidates").fetchone())
            row = db.execute("SELECT calls,detail_json FROM secretary_turn_traces WHERE reply=?", (msg["id"],)).fetchone()
            self.assertEqual((row[0],json.loads(row[1])["path"]), (1,"light_intent"))

    def test_private_short_and_delegated_messages_never_enter_next_history(self):
        for marker, answers in (
            ("PRIVATE_FIRST", [{"intent":"chat","answer":"Received","private":True}]),
            ("PRIVATE_SECOND", [{"intent":"delegate","private":True},
                                {"intent":"chat","answer":"Understood","private":False}]),
        ):
            msg, calls = self._neon(marker, *answers)
            self.assertEqual(len(calls),len(answers))
            with self.store.read() as db:
                self.assertEqual(db.execute("SELECT outcome FROM secretary_turn_traces WHERE reply=?",
                                            (msg["id"],)).fetchone()[0], "private")
            _, calls = self._neon("Hello",{"intent":"chat","answer":"Hi"})
            self.assertNotIn(marker,str(calls))

    def test_user_can_disable_light_text_without_changing_execution_preferences(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"fast_text":False})
            bot_hub.update_config(db, {"auto_start_feedback":True})
            self.assertFalse(bot_hub.get_config(db)["fast_text"])
        msg, calls = self._neon("Thanks", {"intent":"chat","answer":"Sure"})
        self.assertEqual(msg["model"],"gemini-4-neon-low")
        self.assertEqual(len(calls),1)
        self.assertFalse(calls[0].get("fast_text"))
        self.assertEqual(calls[0]["model_params"]["effort"],"high")

    def test_short_timeout_does_not_spend_another_model_call(self):
        def timeout(*args, **kwargs):
            self.clock += kwargs["timeout_sec"] + 1
            return None
        with patch.object(secretary_pulse,"run_cli_light_qa_turn",side_effect=timeout) as ask:
            msg = agent_core.chat_turn(self.store,self.tid,"PRIVATE_TIMEOUT",page_context="bot",
                                       cli_agent="antigravity",model_params={"model":"gemini-pro-orchestrator-neon"},
                                       include_state=False)["assistant_message"]
        self.assertEqual(ask.call_count,1)
        self.assertIn("超时",msg["content"])
        self.assertFalse(msg["cards"])

        with self.store.read() as db:
            row = db.execute("SELECT outcome,detail_json FROM secretary_turn_traces WHERE reply=?",
                             (msg["id"],)).fetchone()
            self.assertEqual((row[0], json.loads(row[1])["path"]), ("private", "light_timeout"))
        _, calls = self._neon("Hello", {"intent":"chat","answer":"Hi"})
        self.assertNotIn("PRIVATE_TIMEOUT", str(calls))

    def test_incomplete_light_action_cannot_create_a_task_or_change_executor(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('alpha','Alpha')")
        for text, flags in (("Not that one", {"auto_start":True}),
                            ("Alpha 进度弹窗只要草案，先不要开始", {"draft_only":True}),
                            ("Alpha 弹窗只评估不改", {"impact":"read_only"})):
            incomplete = {"intent":"execute","request":text,"summary":"调整弹窗","project":"Alpha",**flags}
            msg, calls = self._neon(text, incomplete)
            self.assertEqual(len(calls), 1)
            self.assertFalse(msg["cards"])
        text = "Alpha 进度弹窗只要草案"
        msg, calls = self._neon(text, {"intent":"delegate","draft_only":True},
            {"intent":"execute","request":text,"summary":"调整弹窗","project":"Alpha","flow":"build","auto_start":True})
        self.assertEqual([c.get("fast_text") for c in calls], [True,True])
        self.assertFalse(msg["cards"])
        with self.store.read() as db:
            self.assertFalse(db.execute("SELECT 1 FROM candidates").fetchone())

    def test_explicit_executor_retains_neon_high_and_project_inherits_when_requested(self):
        from workbench import composer_models
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('alpha','Alpha')")
            composer_models.save_project(db,"alpha","execute",{"agent":"codex","params":{"model":"example-code"}})
        for inherit, text, agent, model in (
            (False,"Alpha: align the two headings","antigravity","gemini-pro-orchestrator-neon"),
            (True,"Alpha: optimize import performance","codex","example-code"),
        ):
            msg, calls = self._neon(text,{"intent":"prepare","request":text,"summary":text,
                "project":"Alpha","flow":"build","auto_start":True},inherit=inherit)
            self.assertEqual([c.get("fast_text") for c in calls], [True])
            self.assertEqual(msg["cards"][0]["kind"], "candidate")
            with self.store.read() as db:
                row = db.execute("""SELECT agent,value FROM candidates JOIN meta
                    ON key='task_params:'||id WHERE id=?""",(msg["cards"][0]["id"],)).fetchone()
                self.assertEqual((row[0],json.loads(row[1])["model"]),(agent,model))
                if not inherit:
                    self.assertEqual(json.loads(row[1])["effort"],"high")

    def test_light_intent_switches_projects_and_claim_keeps_selected_model(self):
        from workbench import agents, line_context, store
        with self.store.tx() as db:
            for line, name, brief in [("a", "Alpha", "任务进度弹窗与侧边栏"),
                                      ("b", "Beta", "泰国达人合作与寄样申请同步")]:
                db.execute("INSERT INTO lines(id,name) VALUES(?,?)", (line, name))
                line_context.save_line_context(db, dict(line=line, routing_brief=brief))
        self._neon("Alpha 的进度弹窗", {"intent":"chat","answer":"这里显示当前任务进度。"})
        text = "核对泰国寄样申请同步情况"
        with patch.object(agents, "wake_workers"):
            msg, calls = self._neon(text, {"intent":"execute", "request":text, "summary":text,
                "flow":"research", "impact":"read_only", "project":"Beta",
                "project_basis":"current", "topic":{"op":"new"}, "auto_start":True})
        self.assertEqual([c.get("fast_text") for c in calls], [True])
        self.assertIn("项目定位", json.loads(calls[0]["user_text"]))
        self.assertIn("Alpha", str(calls[0]["history"]))
        self.assertEqual(msg["cards"][0]["kind"], "task")
        with self.store.tx() as db:
            job = store.claim(db, ["antigravity"])
            self.assertEqual(job["id"], msg["cards"][0]["id"])
            self.assertEqual(job["line"], "b")
            self.assertIn(text, job["body"])
            self.assertEqual(job["model_params"]["model"], "gemini-pro-orchestrator-neon")
            self.assertEqual(job["model_params"]["effort"], "high")

    def test_light_read_only_review_cannot_expand_scope(self):
        from workbench import line_context
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('b','Beta')")
            line_context.save_line_context(db, dict(line="b", routing_brief="视频翻译付费转化率与配音"))
        text = "帮我统计昨天视频翻译付费转化率"
        msg, calls = self._neon(text, {"intent":"execute","request":text,"summary":text,
            "project":"Beta","project_basis":"current","topic":{"op":"new"},"flow":"research",
            "impact":"read_only","auto_start":True}, {"effect":"write"})
        self.assertEqual([c.get("fast_text") for c in calls], [True, True])
        self.assertIn("只审查动作", calls[1]["system_prompt"])
        self.assertFalse(any(c["kind"] == "task" for c in msg["cards"]))
        with self.store.read() as db:
            self.assertFalse(db.execute("SELECT 1 FROM tasks").fetchone())

    def run_turn(self, replies):
        self.timeouts = []

        def model(*args, **kw):
            self.timeouts.append(kw["timeout_sec"])
            duration, answer = replies.pop(0)
            with self.store.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES('independent-writer', 'ok')")
            self.clock += duration
            return json.dumps(answer), "cli-light:fixture", "test"

        with patch.object(secretary_pulse, "run_cli_light_qa_turn", side_effect=model):
            msg = agent_core.chat_turn(self.store, self.tid, "试验输入", page_context="bot",
                                       line_override="personal", cli_agent="codex", include_state=False)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)
            receipt = db.execute("SELECT * FROM secretary_turns WHERE reply=?",
                                 (msg["assistant_message"]["id"],)).fetchone()
        self.assertEqual(receipt["calls"], len(self.timeouts))
        self.assertEqual(receipt["elapsed_ms"], int((self.clock-100)*1000))
        self.assertNotIn("试验输入", str(dict(receipt)))
        return msg["assistant_message"], receipt["result"]

    def test_shared_budget_and_writer_available(self):
        inspect = {"intent": "inspect", "search": "snippet"}
        msg, result = self.run_turn([(20, inspect), (20, inspect), (10, {"intent":"chat", "answer":"done"})])
        self.assertEqual(self.timeouts, [28, 28, 15])
        self.assertEqual((msg["content"], result), ("done", "ok"))

    def test_late_first_reply_cannot_save_a_draft(self):
        msg, result = self.run_turn([(29, {"intent":"execute","summary":"试验输入",
                                         "request":"试验输入","constraints":[]})])
        self.assertEqual(result, "timeout")
        self.assertFalse(msg["cards"])

    def test_late_final_reply_not_used(self):
        inspect = {"intent": "inspect", "search": "snippet"}
        msg, result = self.run_turn([(20, inspect), (20, inspect), (16, {"intent":"chat", "answer":"too late"})])
        self.assertEqual(self.timeouts, [28, 28, 15])
        self.assertEqual(result, "timeout")
        self.assertNotIn("too late", msg["content"])

    def test_stalled_worker_retains_slot_until_cleanup(self):
        started, release = threading.Event(), threading.Event()
        slots = threading.BoundedSemaphore(1)
        def stall():
            started.set()
            release.wait(2)
            return "late"
        with patch.object(secretary_pulse, "_TRANSPORT_SLOTS", slots):
            try:
                self.assertIsNone(secretary_pulse._wait_for_transport(time.monotonic()+0.15, stall))
                self.assertTrue(started.is_set())
                self.assertIsNone(secretary_pulse._wait_for_transport(time.monotonic()+1, self.fail))
            finally:
                release.set()
            self.assertTrue(slots.acquire(timeout=2))
            slots.release()
            self.assertEqual(secretary_pulse._wait_for_transport(time.monotonic()+1, lambda: "ok"), "ok")

    def test_exhausted_clock_prevents_more_calls(self):
        audit = {}
        session = harness.ModelSession(self.store, "test", {}, None, audit)
        self.clock += 54.5
        with patch.object(secretary_pulse, "run_cli_light_qa_turn") as model:
            self.assertIsNone(session.ask("system", {}))
            model.assert_not_called()
        self.assertEqual(audit["result"], "timeout")

    def test_multimodal_turn_uses_extended_budget_and_timeout_copy_distinguished(self):
        from workbench import uploads

        with self.store.tx() as db:
            up = uploads.save_upload_bytes(
                db, self.store.root, "personal", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32, "screen.png"
            )
            db.execute("INSERT INTO lines(id,name,share,learn) VALUES('l_veeco','veeco',0,1)")

        timeouts, sent = [], []
        replies = [
            (32, {"intent": "inspect", "search": "snippet"}),
            (10, {"intent": "chat", "answer": "done"}),
        ]

        def model(*args, **kw):
            sent.append(kw)
            timeouts.append(kw["timeout_sec"])
            duration, answer = replies.pop(0)
            self.clock += duration
            return json.dumps(answer), "cli-light:fixture", "test"

        with patch.object(secretary_pulse, "run_cli_light_qa_turn", side_effect=model):
            res = agent_core.chat_turn(
                self.store,
                self.tid,
                "帮我看一下审批模式和任务状态",
                page_context="bot",
                line_override="personal",
                cli_agent="antigravity",
                model_params={"model":"gemini-pro-orchestrator-neon","effort":"high"},
                attachment_ids=[up["id"]],
                include_state=False,
            )
        self.assertEqual([q.get("fast_text") for q in sent], [True, True])
        self.assertEqual([len(q["image_paths"]) for q in sent], [1, 0])
        self.assertIn("图片文字", json.loads(sent[0]["user_text"]))
        self.assertEqual(timeouts, [50, 28])
        self.assertEqual(res["assistant_message"]["content"], "done")

        # Hard timeout beyond 50s returns explicit timeout copy (never "无法连接所选模型").
        with patch.object(secretary_pulse, "run_cli_light_qa_turn", side_effect=lambda *a, **kw: (self.clock.__add__(0), None)[1]):
            def _slow(*args, **kw):
                self.clock += kw["timeout_sec"] + 1
                return json.dumps({"intent": "chat", "answer": "late"}), "cli-light:fixture", "test"

            with patch.object(secretary_pulse, "run_cli_light_qa_turn", side_effect=_slow):
                res_to = agent_core.chat_turn(
                    self.store,
                    self.tid,
                    "再试一次",
                    page_context="bot",
                    line_override="personal",
                    cli_agent="antigravity",
                    attachment_ids=[up["id"]],
                    include_state=False,
                )
        self.assertEqual(res_to["assistant_message"]["content"], "所选模型响应超时，本次未执行任何改动；请稍后重试。")
        self.assertEqual(res_to["assistant_message"]["cards"], [])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

        # Immediate transport connection failure (result != "timeout") retains connection error copy.
        with patch.object(secretary_pulse, "run_cli_light_qa_turn", return_value=None):
            res_conn = agent_core.chat_turn(
                self.store,
                self.tid,
                "纯文字连接失败",
                page_context="bot",
                line_override="personal",
                cli_agent="antigravity",
                include_state=False,
            )
        self.assertEqual(res_conn["assistant_message"]["content"], "暂时无法连接所选模型，请稍后重试。")

    def test_p1_2_early_transport_504_surfaces_timeout_copy(self):
        from workbench import acp_client, line_routing
        from workbench.store import Problem

        def _early_504(**_kwargs):
            self.clock += 27.6
            raise Problem("antigravity (ACP) 执行超时", 504)

        with patch.object(
            line_routing,
            "_resolve_routing_engine",
            return_value={"kind": "cli", "cli_id": "antigravity", "agent": "antigravity", "bin": "agy", "model": "gemini-4-neon-low"},
        ), patch.object(acp_client, "is_agy_acp_enabled", return_value=True), patch.object(
            acp_client, "run_agy_acp_turn", side_effect=_early_504
        ):
            res = agent_core.chat_turn(
                self.store,
                self.tid,
                "帮我总结一下当前进度",
                page_context="bot",
                line_override="personal",
                cli_agent="antigravity",
                include_state=False,
            )
        self.assertEqual(res["assistant_message"]["content"], "所选模型响应超时，本次未执行任何改动；请稍后重试。")
        with self.store.read() as db:
            receipt = db.execute(
                "SELECT result FROM secretary_turns WHERE reply=?", (res["assistant_message"]["id"],)
            ).fetchone()
        self.assertEqual(receipt["result"], "timeout")
