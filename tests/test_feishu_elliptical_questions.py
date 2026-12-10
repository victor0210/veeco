"""A short follow-up must identify what was measured before selecting evidence."""
import unittest
from unittest.mock import Mock, patch

from workbench import feishu_reply_research as research


class EllipticalQuestionTests(unittest.TestCase):
    def test_latency_followup_reaches_retrieval_and_review_with_original_label(self):
        point = "那是多少秒？"
        source = {"id": "obs", "title": "Atlas 测试", "tier": "line_note", "excerpt": "字幕首字延迟实测 0.5 秒。"}
        recall = Mock(return_value=[source])
        responses = [{"topic": "Atlas", "subjects": {"Q1": "字幕首字延迟"}},
                     {"Q1": {"answer": "0.5 秒", "refs": ["E1"]}}, {"Q1": True}]
        with patch.object(research, "_ask", side_effect=responses) as ask:
            result = research.research({}, point, ["Atlas 的试用时长也要核对。"], [], None, recall, {},
                                       quoted="我指的是字幕首字延迟。")
        self.assertIn("字幕首字延迟", recall.call_args.args[0])
        self.assertIn("字幕首字延迟", ask.call_args_list[-1].args[2]["Q1"]["question"])
        self.assertEqual(result["citations"][0]["question"], point)
        self.assertIn("字幕首字延迟：0.5 秒", result["reply"])

    def test_unrelated_metric_from_history_cannot_override_direct_quote(self):
        recall = Mock()
        with patch.object(research, "_ask", return_value={"topic": "Atlas", "subjects": {"Q1": "试用时长"}}):
            result = research.research({}, "具体多久？", ["Atlas 的试用时长。"], [], None, recall, {},
                                       quoted="字幕首字延迟还没确认。")
        self.assertEqual(result["reply"], "")
        self.assertTrue(result["clarification"])
        recall.assert_not_called()
