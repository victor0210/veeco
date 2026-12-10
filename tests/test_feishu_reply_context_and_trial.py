import unittest
from unittest.mock import patch

from workbench import feishu_proxy as proxy
from workbench import feishu_reply_research as research


class ReplyContextAndTrialTests(unittest.TestCase):
    def test_topic_setting_and_relevant_turn_survive_unrelated_updates(self):
        context = "这周开发重点是 Atlas。"
        format_note = "导出格式需要同步给文档组。"
        history = [context, format_note, *[f"第{i}组明早到会场签到。" for i in range(10)]]
        turns = proxy._reply_history(history, "支持的导出格式有哪些？")
        self.assertEqual(turns, [context, format_note, *history[-6:]])

    def test_account_cap_cannot_supply_trial_minutes(self):
        refs = {"E1": {"title": "帮助中心", "excerpt": (
            '"question": "Is the free trial 10 minutes?"\n'
            '"answer": "Your free trial uses the time shown on the page. '
            'Free accounts have a 10 minute session cap."')}}
        proposal = {"Q1": {"answer": "免费时长为10分钟。", "refs": ["E1"]}}
        with patch.object(research, "_ask", side_effect=[proposal, {"Q1": True}]):
            result = research._checked_answers({}, "Atlas", {"Q1": "免费体验政策"}, refs, 0, 1000)
        self.assertEqual(result, {})

    def test_trial_duration_from_explicit_terms_can_be_converted(self):
        source = {"excerpt": "You can use the free trial for 60 seconds without an account."}
        self.assertTrue(research._trial_duration_supported("免费体验政策", "可免费体验1分钟。", [source]))
        self.assertFalse(research._trial_duration_supported("免费体验政策", "可免费体验10分钟。", [source]))
