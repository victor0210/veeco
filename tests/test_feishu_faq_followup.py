import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import feishu_reply_research as research


class FaqFollowupTests(unittest.TestCase):
    def test_translated_subquestion_can_select_an_original_faq_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("Atlas", "Nova"):
                folder = Path(tmp, name)
                folder.mkdir()
                document = {"question": f"Can {name} import a glossary?",
                            "answer": "Custom glossaries are unavailable."}
                (folder / "help.json").write_text(json.dumps(document, indent=2))

            def ask(engine, prompt, data, deadline, tokens):
                if "recent_tasks" in data:
                    return {"topic": "Atlas", "terms": {"Q1": ["terminology"]}}
                if "faq_headings" in data:
                    self.assertEqual(set(data["questions"]), {"Q1_1", "Q1_2"})
                    self.assertEqual(list(data["faq_headings"]), ["F1"])
                    self.assertIn("Atlas", data["faq_headings"]["F1"])
                    return {"Q1_1": ["F1"], "Q1_2": ["F999"]}
                if "sources" in data:
                    self.assertIn("Custom glossaries are unavailable.", data["sources"]["help.json"]["E1"])
                    return {"Q1_1": {"answer": "当前不支持自定义术语表。", "refs": ["E1"]}}
                return {"Q1_1": True}

            with patch.object(research, "_ask", side_effect=ask):
                result = research.research({}, "- 术语表及专业词汇识别", ["Atlas"], [], tmp,
                                           lambda *args, **kwargs: [], {})

        self.assertEqual(result["partial"], {"术语表及专业词汇识别": ["专业词汇识别"]})
        self.assertIn("当前不支持自定义术语表。", result["reply"])
        self.assertEqual([r["source"] for r in result["citations"]], ["Atlas/help.json:3"])
