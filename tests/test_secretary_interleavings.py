"""Threaded versions of frozen R2d races X01, X10, X12 and X18 and their controls."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import tempfile
from threading import Barrier, Event
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, harness, line_context, line_routing, project_inspection
from workbench.store import Problem, Store, now, uid


def answer(text):
    return {"intent": "chat", "answer": text}


INSPECT = {"intent": "inspect", "relation": "new", "project": "甲组", "path": "panel.js"}
SELECT = {"intent": "select", "request": "可以", "project": "甲组", "choice": 1}


class SecretaryInterleavings(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "HOME": home, "CODEX_HOME": home, "APLIOT_AGENT_MODE": "local", "PATH": "",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1", "APLIOT_DISABLE_UPDATE_CHECK": "1",
        }, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("subprocess")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store = Store(home)
        self.directory = self.store.root / "alpha"
        self.directory.mkdir()
        (self.directory / "panel.js").write_text("function renderMessage() {} // MARK_alpha")
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.master = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            db.execute("INSERT INTO lines(id,name,share,learn) VALUES('alpha','甲组',0,1)")
            line_context.save_line_context(db, {"line": "alpha", "root_path": str(self.directory)})
            self.child = bot_group.create_member(db, {"name": "示例", "line": "alpha"},
                                                 store_root=self.store.root)["thread_id"]

    def send(self, text, *decisions, hook=None, thread=None, line=""):
        prompts = []

        def respond(**req):
            prompts.append(req["prompt"])
            if hook:
                hook(len(prompts))
            return json.dumps(decisions[len(prompts)-1], ensure_ascii=False)

        try:
            result = agent_core.chat_turn(
                self.store, thread or self.master, text, line_override=line, page_context="bot",
                cli_agent="codex", cli_qa_runner_fn=respond, remember_selection=False, include_state=False,
            )
        except Problem as exc:
            if exc.status not in (403, 404, 409):
                raise
            result = {"rejected": exc.status}
        return result, prompts

    def interrupt(self, at, start, change):
        """Hold one model reply while an independent writer completes. No timing sleeps."""
        reached, resume = Event(), Event()

        def hook(step):
            if step == at:
                reached.set()
                self.assertTrue(resume.wait(6), "second operation was blocked by in-flight model call")

        with ThreadPoolExecutor(max_workers=2) as pool:
            pending = pool.submit(start, hook)
            try:
                self.assertTrue(reached.wait(6), "model did not reach the specified pause")
                pool.submit(change).result(timeout=5)
            finally:
                resume.set()
            return pending.result(timeout=5)

    def test_x01_late_response_cannot_replace_answer_or_teach(self):
        self.interrupt(
            1, lambda hook: self.send("旧话题。", answer("STALE_ANSWER"), hook=hook),
            lambda: self.send("取消刚才的问题。", answer("NEWEST_ANSWER")),
        )
        self.store = Store(self.store.root)
        with self.store.read() as db:
            latest = db.execute("SELECT content FROM agent_messages WHERE thread=? AND role='assistant' "
                                "ORDER BY rowid DESC LIMIT 1", (self.master,)).fetchone()
            self.assertEqual(latest[0], "NEWEST_ANSWER")
            for table, column in (("bot_group_members", "private_context_json"), ("bot_shared_memories", "summary")):
                self.assertFalse(db.execute(f"SELECT 1 FROM {table} WHERE instr({column},'STALE_ANSWER')").fetchone())
        _, prompts = self.send("继续讨论。", answer("好的。"))
        self.assertIn("NEWEST_ANSWER", prompts[0])
        self.assertNotIn("STALE_ANSWER", prompts[0])

    def test_x01_separate_threads_keep_both_replies(self):
        old, _ = self.interrupt(
            1, lambda hook: self.send("第一个话题。", answer("FIRST_ANSWER"), hook=hook),
            lambda: self.send("另一个问题。", answer("SECOND_ANSWER"), thread=self.child, line="alpha"),
        )
        self.assertEqual(old["assistant_message"]["content"], "FIRST_ANSWER")
        _, prompts = self.send("仍在讨论第一件事。", answer("收到。"))
        self.assertIn("FIRST_ANSWER", prompts[0])
        self.assertNotIn("SECOND_ANSWER", prompts[0])

    def inspect(self, hook=None):
        return self.send("检查甲组的消息组件。", INSPECT, INSPECT, answer("核对完毕。"), hook=hook)

    def test_x10_named_root_replaced_before_authorization(self):
        for step in (1, 2):
            with self.subTest(step=step):
                def replace():
                    self.directory.rename(self.store.root / f"previous-{step}")
                    self.directory.mkdir()
                    (self.directory / "panel.js").write_text(f"function renderMessage() {{}} // SWAPPED_{step}")
                _, prompts = self.interrupt(step, self.inspect, replace)
                self.assertFalse(any(f"SWAPPED_{step}" in prompt for prompt in prompts))

    def test_x10_stable_named_root_supplies_evidence(self):
        result, prompts = self.inspect()
        self.assertIn("MARK_alpha", prompts[-1])
        self.assertEqual(result["assistant_message"]["content"], "核对完毕。")

    def review_offer(self, final_age):
        result, _ = self.send("查一下组件。", INSPECT)
        offer = result["assistant_message"]
        self.assertEqual(offer["cards"][0]["kind"], "inspect_project")
        self.store = Store(self.store.root)
        clock = [offer["created"] + 1799]

        def change():
            clock[0] = offer["created"] + final_age

        with patch.object(project_inspection, "now", side_effect=lambda: clock[0]):
            return self.interrupt(1, lambda hook: self.send("可以", SELECT, answer("已查。"), hook=hook),
                                  change)

    def test_x12_offer_expires_during_second_opinion(self):
        _, prompts = self.review_offer(1801)
        self.assertFalse(any("MARK_alpha" in p for p in prompts))
        with self.store.read() as db:
            self.assertFalse(db.execute("SELECT 1 FROM meta WHERE key=?",
                                        ("secretary:inspection:" + self.master,)).fetchone())

    def test_x12_offer_at_inclusive_deadline_after_reopen(self):
        result, prompts = self.review_offer(1800)
        self.assertIn("MARK_alpha", prompts[-1])
        self.assertEqual(result["assistant_message"]["content"], "已查。")

    def test_x18_same_user_message_concurrent_draft_replay(self):
        question = uid()
        with self.store.tx() as db:
            db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES(?,?,?,?,?)",
                       (question, self.master, "user", "同一条请求。", now()))
        gate = Barrier(2, timeout=6)

        def replay():
            draft = harness.Draft(dict(line="alpha", title="同一条请求。", body="同一条请求。",
                                       agent="codex", reviewer="auto", flow="brief", model_params={}, attachments=[]))
            gate.wait()
            try:
                with self.store.tx() as db:
                    return draft.persist(db, self.master, question)[1]
            except Problem as exc:
                if exc.status != 409:
                    raise
                return []

        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [pool.submit(replay) for _ in range(2)]
            cards = [card for job in jobs for card in job.result(timeout=8)]
        with self.store.read() as db:
            pending = db.execute("SELECT id FROM candidates WHERE status='pending'").fetchall()
            self.assertEqual(len(pending), 1)
            self.assertEqual({c["id"] for c in cards}, {pending[0][0]})
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)

    def test_x19_two_independent_messages_with_identical_text_are_distinct(self):
        text = "请起草同一条需求。"
        decision = {"intent": "execute", "request": text, "summary": text, "constraints": [], "flow": "brief"}
        results = [self.send(text, decision, decision, line="alpha")[0] for _ in range(2)]
        self.assertEqual(len({r["user_message"]["id"] for r in results}), 2)
        self.assertEqual(len({r["assistant_message"]["cards"][0]["id"] for r in results}), 2)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates WHERE status='pending'").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 0)
