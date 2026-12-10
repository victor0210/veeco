"""Keep unresolved product questions out of unscoped knowledge lookup."""
import unittest
from unittest.mock import Mock, patch

from workbench import feishu_reply_research as research


class MissingProductTests(unittest.TestCase):
    def test_unresolved_product_cannot_pick_another_products_answer(self):
        for plan in ({}, {"topic": "", "product_independent": False},
                     {"topic": "Unmentioned", "product_independent": True}):
            with self.subTest(plan=plan), patch.object(research, "_ask", return_value=plan):
                recall = Mock()
                result = research.research({}, "要统一这六页的计费方式。", [], [], None, recall, {})
                recall.assert_not_called()
                self.assertTrue(result["clarification"])
                self.assertFalse(result["reply"])

    def test_product_independent_question_can_use_line_notes(self):
        source = dict(id="minutes", title="例会记录", tier="line_note", excerpt="周会定在周五下午。")
        recall = Mock(return_value=[source])
        with patch.object(research, "_ask", side_effect=[
            {"topic": "", "product_independent": True},
            {"Q1": {"answer": source["excerpt"], "refs": ["E1"]}}, {"Q1": True},
        ]):
            result = research.research({}, "周会是哪天？", [], [], None, recall, {})
        self.assertEqual(result["reply"], source["excerpt"])
        self.assertEqual(result["citations"][0]["source"], "minutes")
