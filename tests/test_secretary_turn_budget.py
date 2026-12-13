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
