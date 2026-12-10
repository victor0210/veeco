import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import feishu_reply_research as research


class ProductSourceTests(unittest.TestCase):
    def test_same_name_prefix_in_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Atlas-Pro"
            for product in ("Atlas", "Atlas-Pro", "Atlases"):
                (root / product).mkdir(parents=True)
                (root / product / "config.py").write_text("duration = 600")
            (root / "config.py").write_text("duration = 30")
            hits = research.workspace_sources(root, "Atlas", {"Q1": ["duration"]}, time.monotonic() + 2)
        self.assertEqual([hit["id"] for hit in hits], ["Atlas/config.py:1"])

    def test_product_checkout_with_nested_edition(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "Atlas"
            (root / "atlas-pro").mkdir(parents=True)
            (root / "atlas-pro" / "settings.py").write_text("duration = 90")
            (root / "settings.py").write_text("duration = 30")
            hits = research.workspace_sources(root, "Atlas", {"Q1": ["duration"]}, time.monotonic() + 2)
        self.assertEqual([hit["id"] for hit in hits], ["settings.py:1"])

    def test_language_count_cross_checks_source_omitted_by_writer(self):
        sources = [dict(id=str(i), title="Atlas " + str(i), tier="feishu_team", excerpt=quote)
                   for i, quote in enumerate(("Atlas 支持 33 种语言。", "Atlas offers 70+ languages."))]
        responses = [{"topic": "Atlas"}, {"Q1": {"answer": "支持 33 种语言。", "refs": ["E1"]}},
                     {"Q1": True}, {"conflict": True}]
        with patch.object(research, "_ask", side_effect=responses):
            result = research.research({}, "- 支持的语言数量", ["Atlas 六个页面"], [], "",
                                       lambda *args, **kwargs: sources, {})
        self.assertEqual(result["conflicts"], ["支持的语言数量"])
        self.assertEqual([c["source"] for c in result["citations"]], ["0", "1"])
        self.assertIn("支持多种语言", result["reply"])

    def test_lower_bounds_scope_and_questions(self):
        for other in ("Atlas offers 30+ languages.", "免费套餐支持 10 种语言。",
                      "Atlas supports 7 languages per session.", "是否支持 50 种语言？"):
            with self.subTest(other=other):
                refs = {"E1": {"excerpt": "Atlas offers 33 languages."}, "E2": {"excerpt": other}}
                self.assertIsNone(research._language_count_conflict("支持的语言数量", refs))
