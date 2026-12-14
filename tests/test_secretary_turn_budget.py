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

        timeouts: list[float] = []
        replies = [
            (32, {"intent": "inspect", "search": "snippet"}),
            (10, {"intent": "chat", "answer": "done"}),
        ]

        def model(*args, **kw):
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
                attachment_ids=[up["id"]],
                include_state=False,
            )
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
