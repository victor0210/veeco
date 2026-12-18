"""Exercise the legacy dispatch HTTP envelope across changes to its turn receipt."""
from email.message import Message
from io import BytesIO
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, providers, secretary_pulse, server
from workbench.store import Store, confirm, create_candidate, digest, now


QUESTION = "请说明 FIRST_INPUT 代表的意思。"
ANSWER = "当时的答案 FIRST_REPLY。"
CHAT = (json.dumps({"intent": "chat", "answer": ANSWER}), "cli-light:stub", "demo")


class LegacyDispatchScope(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": root, "CODEX_HOME": root, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch.object(server.browser_pool, "prune_orphan_line_slots"))
        self.enterContext(patch.object(providers, "sync_runtime_overrides"))
        self.enterContext(patch.object(providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "demo"}))
        self.model = self.enterContext(patch.object(secretary_pulse, "run_cli_light_qa_turn", return_value=CHAT))
        self.store = Store(root)
        with self.store.tx() as db:
            from workbench import bot_hub
            bot_hub.update_config(db, {"approval_mode": "review"})
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("fixture"), now()+3600, "id", "本机桌面"))
            db.execute("INSERT INTO lines(id,name) VALUES('alpha','甲组'),('beta','乙组')")
            self.bot = bot_group.create_member(db, {"name": "助手", "line": "alpha"}, store_root=self.store.root)
            for line in ("alpha", "beta"):
                tid = create_candidate(db, {"line": line, "title": line + "_TASK", "agent": "codex"})
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))

        class Request(server.handler(self.store, local_desktop=True)):
            def __init__(self, body):
                self.command = "POST"
                self.path = "/api/bot/dispatch"
                self.client_address = ("127.0.0.1", 0)
                self.headers = Message()
                self.headers["Cookie"] = "apliot=fixture"
                self.headers["Content-Type"] = "application/json"
                payload = json.dumps(body).encode()
                self.headers["Content-Length"] = str(len(payload))
                self.rfile = BytesIO(payload)

            def reply(self, status, payload, mime=None, headers=None):
                self.status = status
                self.payload = json.loads(payload) if isinstance(payload, bytes) else payload

        self.request = Request

    def send(self, text=QUESTION):
        req = self.request({"text": text, "mode": "auto", "agent": "codex",
                            "bot_member_id": self.bot["id"], "thread_id": self.bot["thread_id"]})
        req.do_POST()
        self.assertEqual(req.status, 200)
        return req.payload

    def assert_stale(self, result):
        self.assertIs(result.get("superseded"), True)
        self.assertEqual(result["overview"], {})
        self.assertFalse(result.get("cards"))
        self.assertNotIn("candidate", result)
        for marker in ("alpha_TASK", "beta_TASK", "FIRST_INPUT", "FIRST_REPLY"):
            self.assertNotIn(marker, json.dumps(result))

    def test_bound_member_sees_its_own_overview_only(self):
        result = self.send()
        self.model.assert_called_once()
        self.assertEqual(result["line"], "alpha")
        self.assertEqual(result["reply"], ANSWER)
        self.assertEqual(result["prompt"], QUESTION)
        self.assertIn("alpha_TASK", str(result["overview"]))
        self.assertNotIn("beta_TASK", str(result))
        self.assertFalse(result.get("superseded"))

    def test_late_turn_does_not_fall_back_to_a_global_overview(self):
        newer = []

        def respond(*args, **kwargs):
            if json.loads(kwargs["user_text"])["当前消息"] == QUESTION:
                newer.append(self.send("改问最后一步。"))
            return CHAT

        self.model.side_effect = respond
        late = self.send()
        self.assertEqual([result["line"] for result in newer], ["alpha"])
        self.assert_stale(late)

    def change_before_response(self, change, text=QUESTION):
        original = agent_core.chat_turn

        def run(*args, **kwargs):
            result = original(*args, **kwargs)
            # The turn committed. The HTTP adapter has not opened its read snapshot yet.
            with self.store.tx() as db:
                change(db, result["assistant_message"])
            return result

        with patch.object(agent_core, "chat_turn", side_effect=run):
            self.assert_stale(self.send(text))

    def test_missing_receipt_cannot_expose_pending_card(self):
        text = "请起草 FIRST_INPUT 介绍文稿。"
        decision = {"intent": "execute", "request": text, "summary": text, "constraints": [], "flow": "brief"}
        self.model.return_value = (json.dumps(decision), "cli-light:stub", "demo")

        def remove_receipt(db, reply):
            self.assertEqual(reply["cards"][0]["kind"], "candidate")
            self.assertEqual(db.execute("DELETE FROM secretary_turns WHERE reply=?", (reply["id"],)).rowcount, 1)

        self.change_before_response(remove_receipt, text)

    def test_member_rebinding_cannot_replay_old_answer(self):
        def rebind(db, reply):
            self.assertEqual(reply["content"], ANSWER)
            bot_group.update_member(db, self.bot["id"], {"line": "beta"}, store_root=self.store.root)

        self.change_before_response(rebind)

    def test_rebinding_back_before_response_does_not_restore_authority(self):
        def change_twice(db, reply):
            for line in ("beta", "alpha"):
                bot_group.update_member(db, self.bot["id"], {"line": line}, store_root=self.store.root)

        self.change_before_response(change_twice)

    def test_new_user_message_after_commit_also_invalidates_response(self):
        def newer(db, reply):
            db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES(?,?,?,?,?)",
                       ("new-question", self.bot["thread_id"], "user", "换个问题。", now()))

        self.change_before_response(newer)
