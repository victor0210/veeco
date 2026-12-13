"""HTTP regression tests for Bot member isolation and mobile engine aliases."""
import unittest
from unittest.mock import patch

from routing_replay.clients import _client
from routing_replay.model import IMAGE
from workbench import agent_core, uploads


class SecretaryClientScopeTests(unittest.TestCase):
    def test_explicit_member_mismatch_cannot_read_or_write_another_thread(self):
        with _client() as (store, master, member, model, send):
            with store.read() as db:
                before = db.execute("SELECT count(*) FROM agent_messages").fetchone()[0]
            for mid, tid in ((member["id"], master), ("master", member["thread_id"])):
                with self.subTest(member=mid), self.assertRaisesRegex(RuntimeError, "HTTP 409"):
                    send(thread_id=tid, bot_member_id=mid)
            with self.assertRaisesRegex(RuntimeError, "HTTP 404"):
                send(bot_member_id="unknown", create_new=True)
            model.assert_not_called()
            with store.read() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM agent_messages").fetchone()[0], before)

    def test_legacy_bot_without_member_id_keeps_original_thread_selection(self):
        with _client() as (_, master, member, model, send):
            self.assertEqual(send(line="")["thread"]["id"], master)
            reply = send(thread_id=member["thread_id"], line="personal", agent="claude")
            self.assertEqual(reply["thread"]["id"], member["thread_id"])
            self.assertEqual(reply["thread"]["line"], member["line"])
            self.assertEqual(model.call_args.kwargs["cli_agent"], "claude")

    def test_canonical_cli_wins_and_legacy_android_provider_keeps_its_model(self):
        with _client() as (_, master, _, model, send):
            send(thread_id=master, cli_agent="codex", exec_agent="claude", agent="antigravity")
            self.assertEqual(model.call_args.kwargs["cli_agent"], "codex")
            with patch.object(agent_core, "chat_turn", return_value={}) as turn:
                send(thread_id=master, provider_id="demo", runtime="chat", exec_agent="claude")
                self.assertIsNone(turn.call_args.kwargs["cli_agent"])
                self.assertIsNone(turn.call_args.kwargs["runtime_override"])
                self.assertEqual(turn.call_args.kwargs["provider_id"], "demo")

    def test_non_bot_chat_ignores_mobile_bot_aliases(self):
        with _client() as (store, _, member, _, send):
            with store.tx() as db:
                thread = agent_core.create_thread(db, line="personal", title="普通会话",
                                                  store_root=store.root, include_briefing=False)
            with patch.object(agent_core, "chat_turn", return_value={}) as turn:
                send(page_context="agent", thread_id=thread["id"], bot_member_id=member["id"],
                     exec_agent="codex", runtime="chat")
                self.assertEqual(turn.call_args.args[1], thread["id"])
                self.assertIsNone(turn.call_args.kwargs["cli_agent"])
                self.assertEqual(turn.call_args.kwargs["runtime_override"], "chat")

    def test_member_binding_rejects_personal_upload_before_model_call(self):
        with _client() as (store, _, member, model, send):
            with store.tx() as db:
                photo = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "demo.png")
            with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
                send(bot_member_id=member["id"], line="", attachment_ids=[photo["id"]])
            model.assert_not_called()
