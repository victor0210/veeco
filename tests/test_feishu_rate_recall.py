import unittest
from unittest.mock import patch

from workbench import feishu_reply_research as research


class ReplyRateRecallTests(unittest.TestCase):
    def test_rate_in_question_or_in_answer_alone_is_not_evidence(self):
        claim = "每分钟收取 10 积分。"
        for quote in ('"question": "Is it 10 credits per minute?"\n"answer": "See your account."',
                      "Available credits can shorten a session.", "单次会话上限为10分钟。"):
            self.assertFalse(research._billing_supported(claim, [{"excerpt": quote}]))

    def test_unanswered_rate_retried_with_only_the_fee_schedule(self):
        quotes = ["Atlas 可免注册试用。", "Atlas 单次时长为10分钟。", "Atlas 转写每分钟收取5积分。"]
        sources = [dict(id=str(i), title="Atlas", excerpt=quote, tier="feishu_team")
                   for i, quote in enumerate(quotes)]
        responses = [
            {"topic": "Atlas"},
            {},
            {"Q1_1": {"answer": quotes[0], "refs": ["E1"]},
             "Q1_2": {"answer": quotes[1], "refs": ["E2"]}},
            {"Q1_1": True},
            {"Q1_2": {"answer": quotes[2], "refs": ["E3"]}},
            {"Q1_2": True},
        ]
        with patch.object(research, "_ask", side_effect=responses) as ask:
            result = research.research({}, "- 免费体验及计费方式", ["Atlas"], [], "",
                                       lambda *args, **kwargs: sources, {})
        self.assertEqual(ask.call_args_list[-2].args[2]["sources"], {"Atlas": {"E3": quotes[2]}})
        self.assertEqual(result["missing"], [])
        self.assertEqual([c["quote"] for c in result["citations"]], [quotes[0], quotes[2]])
