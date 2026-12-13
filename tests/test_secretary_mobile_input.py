"""The Bot transcript may show an attachment prompt, but only typed text can authorize work."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from routing_replay.clients import _client
from routing_replay.model import IMAGE
from workbench import uploads


class SecretaryMobileInputTests(unittest.TestCase):
    def test_native_bot_composers_keep_the_optimistic_label_off_the_wire(self):
        root = Path(__file__).resolve().parents[1]
        for path in ("ios/VeecoMobile/Sources/WorkbenchStore.swift",
                     "android/VeecoMobile/app/src/main/java/com/veeco/mobile/data/WorkbenchStore.kt"):
            with self.subTest(client=path):
                method = (root / path).read_text(encoding="utf-8").split(" sendBotMessage(", 1)[1].split("\n    }", 1)[0]
                before, request = method.split("api.sendAgentChat(", 1)
                self.assertIn("TextClean.defaultAttachmentPrompt", before)
                self.assertRegex(before, r"content\s*[:=]\s*effectiveMsg\b")
                self.assertRegex(request, r"message\s*[:=]\s*trimmed\s*,")
                self.assertRegex(request, r"attachmentIDs\s*[:=]\s*attachments\.map")
                self.assertRegex(request, r'pageContext\s*[:=]\s*"bot"')

    def test_attachment_alone_cannot_become_a_draft_even_if_the_model_requests_one(self):
        """Run the real chat handler and storage against an intentionally incorrect model vote."""
        with _client() as (store, thread, _, model, send):
            with store.tx() as db:
                photo = uploads.save_upload_bytes(db, store.root, "personal", IMAGE, "sheet.png")

            def propose(_store, **kwargs):
                text = json.loads(kwargs["user_text"])["当前消息"]
                vote = {"intent": "execute", "request": text, "summary": "更改表格", "constraints": []}
                return json.dumps(vote, ensure_ascii=False), "cli-light:stub", "demo"

            model.side_effect = propose
            fields = dict(thread_id=thread, bot_member_id="master", state_scope="mobile",
                          attachment_ids=[photo["id"]], inherit_project_exec=True)
            with patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "修复表格"}):
                for lite in (True, False):
                    reply = send(**fields, message="", state_lite=lite)
                    self.assertEqual(reply["user_message"]["content"], "请分析附带图片")
                    self.assertFalse(any(card["kind"] == "candidate" for card in reply["assistant_message"]["cards"]))
                with store.read() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)
                sent = send(**fields, message="请照图修改当前表格的行高")
                self.assertTrue(any(card["kind"] == "candidate" for card in sent["assistant_message"]["cards"]))
                with store.read() as db:
                    self.assertEqual([r[0] for r in db.execute("SELECT status FROM candidates")], ["pending"])
                    self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
