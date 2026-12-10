import unittest
from unittest.mock import Mock, patch

from workbench import feishu_reply_research as research


class TopicGroundingTests(unittest.TestCase):
    def run_question(self, topic, message, history, *, quoted=""):
        recall = Mock(return_value=[])
        with patch.object(research, "_ask", return_value={"topic": topic}):
            result = research.research({}, message, history, [], None, recall, {}, quoted=quoted)
        return result, recall

    def test_attribute_is_not_a_product_identity(self):
        result, recall = self.run_question("导出格式", "这六个页面支持哪些导出格式？", [])
        recall.assert_not_called()
        self.assertTrue(result["clarification"])

    def test_two_product_antecedent_needs_a_choice(self):
        result, recall = self.run_question("Atlas", "这两个里面，刚才那个支持哪些导出格式？",
                                           ["Atlas 和 Nova 两个产品都要更新。"])
        recall.assert_not_called()
        self.assertIn("Atlas", result["clarification"])
        self.assertIn("Nova", result["clarification"])

    def test_quoted_pair_also_needs_a_choice(self):
        result, recall = self.run_question("Nova", "刚才那个可以导出吗？", [],
                                           quoted="Atlas 和 Nova 两个产品都要更新。")
        recall.assert_not_called()
        self.assertIn("Nova", result["clarification"])

    def test_single_product_turn_or_quote_resolves_pair(self):
        for history, quoted in [(["现在先改 Atlas 的六个页面。"], ""), ([], "先看 Atlas。")]:
            with self.subTest(history=history, quoted=quoted):
                result, recall = self.run_question("Atlas", "那个支持什么导出格式？",
                                                   ["Atlas 和 Nova 两个产品都要更新。", *history], quoted=quoted)
                self.assertEqual(result["topic"], "Atlas")
                recall.assert_called_once()
