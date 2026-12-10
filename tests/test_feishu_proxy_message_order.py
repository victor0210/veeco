import unittest

from workbench import feishu_proxy


class FeishuMessageOrderTest(unittest.TestCase):
    def test_peer_question_after_same_minute_reply_remains_actionable(self):
        def msg(mid, sender, position):
            return {"message_id": mid, "sender": {"id": sender}, "content": mid,
                    "create_time": "2026-12-01 12:10", "message_position": position}

        feed = [msg("z_old", "peer", 9), msg("m_self", "me", 10),
                msg("b_question", "peer", 11), msg("a_detail", "peer", 12)]
        for with_positions in (True, False):
            with self.subTest(with_positions=with_positions):
                messages = list(reversed(feed)) if with_positions else [
                    {k: v for k, v in row.items() if k != "message_position"} for row in feed
                ]
                stream = list(feishu_proxy._issue_stream(messages, "me", set()))
                ids = [u["reply"]["message_id"] if "reply" in u else u["last_message_id"] for u in stream]
                self.assertEqual(ids, ["z_old", "m_self", "b_question", "a_detail"])
