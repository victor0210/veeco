import unittest
from unittest.mock import patch

from workbench import feishu_reply_research as research


class SpeakerEvidenceTests(unittest.TestCase):
    def test_turn_taking_and_labels_survive_unverified_code_switching(self):
        point = "多说话人及混合语言识别"
        source = dict(id="faq", title="Atlas", tier="workspace",
                      excerpt="Take turns in the two selected languages. Speaker labels are unavailable.")
        proposed = {
            "Q1_1": {"answer": "可以轮流使用两种选定语言。", "refs": ["E1"]},
            "Q1_2": {"answer": "字幕不标注说话人。", "refs": ["E1"]},
            "Q1_3": {"answer": "支持句内混语识别。", "refs": ["E1"]},
        }
        with patch.object(research, "_ask", side_effect=[
            {"topic": "Atlas"}, {}, proposed, {key: True for key in proposed},
        ]):
            result = research.research({}, "- " + point, ["这周在做 Atlas"], [], None,
                                       lambda *args, **kwargs: [source], {})

        self.assertEqual(result["total"], 1)
        self.assertEqual(result["partial"], {point: ["句内混合语言识别效果"]})
        self.assertIn("可以轮流使用两种选定语言。 字幕不标注说话人。", result["reply"])
        self.assertNotIn("支持句内混语识别。", result["reply"])
        self.assertEqual([(c["question"], c["quote"]) for c in result["citations"]],
                         [(point, source["excerpt"])])
