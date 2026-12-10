import json
import tempfile
import unittest

from workbench import bot_hub
from workbench.store import Store


class BotDraftTests(unittest.TestCase):
    def test_proxy_items_are_visible_with_correct_line_draft_and_evidence(self):
        research = {"topic": "Alpha", "citations": [{"question": "导出", "quote": "TXT"}]}
        review = {"research": research, "key_points": ["导出"], "message_count": 2}
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            db.executemany(
                """INSERT INTO feishu_proxy_items
                   (id,chat_id,target_line_id,item_kind,status,summary,draft_body,self_review_json,created_at,updated_at)
                   VALUES(?,'chat',?,?,?,'核对资料',?,?,1,1)""",
                [
                    ("draft", "alpha", "reply_draft", "pending", "支持 TXT", json.dumps(review)),
                    ("task", "alpha", "task_proposal", "pending", "内部任务说明", '{"reply_draft":"可以跟进"}'),
                    ("done", "alpha", "reply_draft", "sent", "已确认", "{}"),
                    ("fyi", "alpha", "muted_digest", "pending", "", "{}"),
                    ("other", "beta", "reply_draft", "pending", "其他项目", "{}"),
                ],
            )
            buckets = bot_hub.overview(db, line="alpha", source="feishu")["buckets"]
            cards = {row["meta"]["proxy_item_id"]: row for row in buckets["action_required"]}
            self.assertEqual(set(cards), {"draft", "task"})
            self.assertEqual(cards["draft"]["draft"], "支持 TXT")
            self.assertEqual(cards["draft"]["meta"]["research"], research)
            self.assertEqual(cards["draft"]["meta"]["key_points"], ["导出"])
            self.assertEqual(cards["draft"]["group_count"], 2)
            self.assertEqual(cards["task"]["draft"], "可以跟进")
            self.assertEqual([row["meta"]["proxy_item_id"] for row in buckets["completed"]], ["done"])
            self.assertEqual([row["meta"]["proxy_item_id"] for row in buckets["inbox_digest"]], ["fyi"])
