"""Separate transcript and translation measurements within one original question."""
import unittest
from unittest.mock import patch

from workbench import feishu_reply_research as research


class PairedLatencyTests(unittest.TestCase):
    def test_only_transcription_measured(self):
        question = "实时转写和翻译的延迟"
        source = dict(id="report", title="Atlas 回放", excerpt="实测转写延迟 300 毫秒。")
        # The writer tries using the same observation for both stages on both passes.
        answers = {key: {"answer": "300 毫秒", "refs": ["E1"]} for key in ("Q1_1", "Q1_2")}
        with patch.object(research, "_ask", side_effect=[
            {"topic": "Atlas"}, {"Q1": {"answer": "都是 300 毫秒", "refs": ["E1"]}},
            answers, {"Q1_1": True, "Q1_2": True},
        ]):
            result = research.research({}, question, ["核对 Atlas"], [], None,
                                       lambda *args, **kwargs: [source], {})
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["partial"], {question: ["翻译延迟"]})
        self.assertIn("实时转写延迟：300 毫秒", result["reply"])
        self.assertEqual([c["question"] for c in result["citations"]], [question])

    def test_two_values_in_one_report(self):
        sources = [{"excerpt": "字幕首字延迟实测 300 毫秒，译文延迟实测 2 秒。"}]
        self.assertFalse(research._has_latency_measurement("300 毫秒", sources, "翻译延迟"))
        self.assertTrue(research._has_latency_measurement("2 秒", sources, "翻译延迟"))
        self.assertTrue(research._has_latency_measurement("0.3 秒", sources, "转写延迟"))
