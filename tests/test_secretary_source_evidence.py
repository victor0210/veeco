"""Bounded source inspection using only synthetic workspaces."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import project_inspection as project


class SecretarySourceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "fixture"
        self.root.mkdir()
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("subprocess")))

    def put(self, name, body):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(body, encoding="utf-8")
        return file

    def test_initial_evidence_uses_general_symbols_even_for_unrelated_question(self):
        self.put("src/chat.js", "// placeholder\n" * 12000 + "function renderMessage(input) { return input; }\n")
        self.put("service/limits.py", "RETRIES_AFTER_EXPIRY = 82")
        self.put("theme.css", ".panel {\n  line-height: 1.62;\n  margin: 12px;\n}")
        self.put("docs/design.md", "# 比例说明\n")
        for question in ("这个呢？", "How is this structured?", "图里的字距怎么来的？"):
            evidence = "\n".join(project.initial_evidence(self.root, question))
            for expected in ("src/chat.js:12001", "renderMessage", "RETRIES_AFTER_EXPIRY = 82",
                             "line-height: 1.62", "比例说明"):
                self.assertIn(expected, evidence)
            self.assertNotIn(str(self.root), evidence)

    def test_model_terms_and_plain_text_queries_have_real_line_numbers(self):
        self.put("docs/guide.txt", "指南\n账户过期后重试三次\n")
        self.put("src/app.js", "function RetryRequest() {}\n")
        self.put("alternate.py", "DIFFERENT = 77\n")
        self.assertIn("docs/guide.txt:2", project.search(self.root, "过期后重试")[0])
        result = project.initial_evidence(self.root, "看看这里", terms=["retryRequest", "过期后重试"])
        self.assertEqual({s.split(":")[0] for s in result}, {"docs/guide.txt", "src/app.js"})
        self.assertEqual(project.search(self.root, ["DIFFERENT"], "src/app.js"), [])
        self.assertEqual(project.search(self.root, [".*"]), [])
        self.assertEqual(project.search(self.root, []), [])
        self.assertIn("src/app.js:1", project.initial_evidence(self.root, "查 RetryRequest 的声明")[0])

    def test_preview_uses_requested_line_not_start_of_file(self):
        self.put("src/log.py", "# sample\n" * 12000 + "last_value = 97\n")
        snippet = project.preview(self.root, "src/log.py", 12001)
        self.assertIn("12001: last_value = 97", snippet)
        self.assertNotIn("\n1: ", snippet)
        self.assertLessEqual(len(snippet), 6000)
        self.assertNotIn("last_value", project.preview(self.root, "src/log.py", 50000))

    def test_hidden_ignored_links_sensitive_and_oversize_are_excluded(self):
        outside = self.base / "outside.py"
        outside.write_text("PRIVATE_MARKER = 77")
        forbidden = [".hidden.py", ".config/settings.js", "node_modules/a.js", "credentials.py",
                     "secrets/keys.py", "secret.env.md", "notes.bin"]
        for name in forbidden:
            self.put(name, "PRIVATE_MARKER = 88")
        (self.root / "alias.py").symlink_to(outside)
        (self.root / "folder").symlink_to(self.base, target_is_directory=True)
        os.link(outside, self.root / "mirror.py")
        with self.put("huge.js", "const PRIVATE_MARKER = 1").open("ab") as stream:
            stream.truncate(8 * 1024 * 1024)
        forbidden += ["alias.py", "mirror.py", "huge.js", "folder/outside.py", "../outside.py",
                      str(outside), "abc/../outside.py", "secret\x00.py"]
        for name in forbidden:
            with self.subTest(name=name):
                self.assertIsNone(project.safe_source_path(self.root, name))
                self.assertEqual(project.preview(self.root, name, 1), "请指定当前项目的普通文件。")
                self.assertEqual(project.search(self.root, "PRIVATE_MARKER", relative=name), [])
        self.assertFalse(project.search(self.root, ["PRIVATE_MARKER"]))
        self.assertFalse(project.initial_evidence(self.root, "看一下实现"))

    def test_credentials_and_binary_payload_never_enter_evidence(self):
        self.put("regular.py", "RETRY = 3\nAPI_KEY = 'PRIVATE_MARKER'\n")
        self.put("raw.txt", "PRIVATE_MARKER\x00 binary")
        self.put("guide.md", "-----BEGIN PRIVATE KEY-----\nPRIVATE_MARKER\n-----END PRIVATE KEY-----")
        self.assertFalse(project.search(self.root, ["PRIVATE_MARKER"]))
        self.assertNotIn("PRIVATE_MARKER", str(project.initial_evidence(self.root, "看一下")))
        self.assertIn("RETRY = 3", project.preview(self.root, "regular.py", 1))
        for name in ("regular.py", "raw.txt", "guide.md"):
            self.assertNotIn("PRIVATE_MARKER", project.preview(self.root, name, 1))

    def test_bounded_ranked_search_and_matching_excerpt(self):
        self.put("src/target.py", ("# comment targetValue\n" * 5000)
                 + "def targetValue(): pass\n" + " " + ("prefix " * 80) + "targetValue()\n")
        self.put("src/long.py", "x" * 700 + "targetValue()\n")
        for n in range(25):
            self.put(f"tests/fixture{n}.py", "def targetValue(): pass\n")
        results = project.search(self.root, "targetValue")
        self.assertIn("src/target.py:5001", results[0])
        self.assertLessEqual(len(results), 14)
        self.assertTrue(all("targetValue" in text for text in results))
        self.assertIn("targetValue", project.search(self.root, "targetValue", "src/long.py")[0])
        self.assertLessEqual(len("\n".join(results)), 6000)

    def test_css_and_document_matches_are_selected_by_model_terms(self):
        self.put("src/theme.css", ".row {\n  padding-left: 18px;\n  line-height: 1.5;\n}\n")
        self.put("docs/rule.md", "# 段落节奏\n行内小图标居中。\n")
        self.put("competing.py", "DO_NOT_INCLUDE = 42")
        for language in ("间距和行高怎么定义？", "Where are spacing and typography defined?"):
            query = project.lookup({"terms": ["padding-left", "line-height", "段落节奏"]})
            data = project.initial_evidence(self.root, language, terms=query["terms"])
            for value in ("padding-left: 18px", "line-height: 1.5", "段落节奏"):
                self.assertIn(value, str(data))
            self.assertNotIn("DO_NOT_INCLUDE", str(data))

    def test_unmatched_terms_give_bounded_outline_without_arbitrary_prose(self):
        self.put("ordinary.txt", "The following prose does not match the supplied keyword.")
        self.put("helper.py", "def summarize(value): pass")
        self.put("config.py", "AWS_SECRET_ACCESS_KEY = 'PRIVATE_MARKER'")
        result = project.initial_evidence(self.root, "查一下", terms="not_found")
        self.assertIn("仅供定位", result[0])
        self.assertIn("summarize", str(result))
        self.assertNotIn("following prose", str(result))
        self.assertNotIn("PRIVATE_MARKER", str(result))

    def test_unsafe_root_and_linked_parent_cannot_be_used_for_direct_preview(self):
        self.put("inner/safe.py", "REGULAR = 17")
        self.put(".vault/notes.txt", "SECRET_MARK = 42")
        (self.root / "linked").symlink_to(self.root / "inner", target_is_directory=True)
        for root, name in ((self.root / ".vault", "notes.txt"), (self.root, "linked/safe.py"),
                           (self.root / "linked", "safe.py")):
            self.assertIsNone(project.safe_source_path(root, name))
            self.assertEqual(project.preview(root, name), "请指定当前项目的普通文件。")
        self.assertIn("REGULAR", project.preview(self.root, "inner/safe.py"))

    def test_media_query_brings_its_rule_and_deduplicates_nearby_hits(self):
        self.put("components/card.css", """@media (max-width: 640px) {
  .card {
    margin-block: 9px;
    padding-left: 13px;
    line-height: 1.45;
  }
}
.unrelated { height: 9999px; }
""")
        self.put("other.css", ".unrelated { color: red; }")
        self.put("notes.txt", "PRIVATE_MARKER")
        result = project.initial_evidence(self.root, "", terms=["@media", ".card"])
        text = "\n".join(result)
        for number, token in ((1, "@media"), (2, ".card"), (3, "9px"), (4, "13px"), (5, "1.45")):
            self.assertEqual(text.count(f"components/card.css:{number} "), 1)
            self.assertIn(token, text)
        self.assertNotIn("9999px", text)
        self.assertNotIn("other.css", text)
        self.assertNotIn("PRIVATE_MARKER", text)

    def test_variable_reference_finds_distinct_theme_definitions_and_local_aliases(self):
        self.put("components/layout.css", ".pane {\n  row-gap: var(--pane-gap);\n}\n")
        self.put("tokens.css", """:root {
  --pane-gap: var(--base-gap);
  --other-gap: 900px;
  --base-gap: 8px;
}
[data-mode='dark'] {
  --pane-gap: 14px;
}
@media (max-width: 600px) {
  :root {
    --pane-gap: 4px;
  }
}
/* --pane-gap: 111px; */
""")
        self.put("unrelated.css", ":root { --pane-gap-large: 22px; --Pane-Gap: 23px; }")
        self.put("notes.md", "Sample only: --pane-gap: 777px;")
        self.put(".hidden.css", ":root { --pane-gap: 66px; }")
        result = project.initial_evidence(self.root, "", terms=[".pane"])
        text = "\n".join(result)
        for number, token in ((1, ":root"), (2, "--base-gap"), (4, "8px"), (6, "dark"),
                              (7, "14px"), (9, "max-width"), (11, "4px")):
            self.assertEqual(text.count(f"tokens.css:{number} "), 1)
            self.assertIn(token, text)
        numbers = [int(entry.split(":", 1)[1].split()[0]) for entry in result if entry.startswith("tokens.css:")]
        self.assertEqual(numbers, sorted(numbers))
        for noise in ("900px", "111px", "unrelated.css", "777px", "66px"):
            self.assertNotIn(noise, text)

    def test_inline_definitions_and_cycles_are_safe_and_bounded(self):
        self.put("view.css", ".chip { padding: var(--a, 18px) }\n")
        self.put("aliases.css", ":root { --a: var(--b); --b: var(--a); }\n.dark { --a: 12px; }\n")
        self.put("unsafe.css", ":root { --a: 777px; --api-key: 'PRIVATE_MARKER'; }\n")
        result = project.initial_evidence(self.root, "inspect", terms=[".chip"])
        text = "\n".join(result)
        self.assertIn("12px", text)
        self.assertIn("var(--b)", text)
        self.assertEqual(text.count("aliases.css:1 "), 1)
        self.assertNotIn("PRIVATE_MARKER", text)
        self.assertLessEqual(len(text), 6000)

    def test_symbol_context_keeps_first_result_relevant_and_excludes_sensitive_lines(self):
        self.put("logic.py", "def load_setting():\n    API_KEY = 'PRIVATE_MARKER'\n    return 36\n")
        self.put("extra.py", "IGNORED = 119\n")
        result = project.initial_evidence(self.root, "", terms=["load_setting"])
        text = "\n".join(result)
        self.assertIn("logic.py:1", result[0])
        self.assertIn("logic.py:3 return 36", text)
        self.assertNotIn("PRIVATE_MARKER", text)
        self.assertNotIn("extra.py", text)
        self.assertEqual(project.search(self.root, "load_setting"), ["logic.py:1 def load_setting():"])

    def test_css_without_trailing_semicolon_and_no_reference_from_comments(self):
        self.put("component.css", ".panel {\n  margin: var(--spacing);\n  /* padding: var(--legacy); */\n"
                 "  content: 'var(--literal)';\n}\n")
        self.put("theme.css", ":root {\n  --spacing: 7px\n}\n.dark {\n  --spacing: 11px\n}\n")
        self.put("obsolete.css", ":root { --legacy: 999px; --literal: 888px; }\n")
        result = "\n".join(project.initial_evidence(self.root, "", terms=".panel"))
        self.assertIn("theme.css:2 --spacing: 7px", result)
        self.assertIn("theme.css:5 --spacing: 11px", result)
        self.assertNotIn("obsolete.css", result)

    def test_css_property_enclosing_breakpoint_survives_longer_rule(self):
        self.put("wide.css", "@media (min-width: 888px) {\n  .wide {\n    display: grid;\n"
                 "    color: navy;\n    padding: 0;\n    gap: 16px;\n  }\n}\n")
        result = "\n".join(project.initial_evidence(self.root, "", terms="gap:"))
        for token in ("wide.css:1 @media (min-width: 888px)", "wide.css:2 .wide {", "wide.css:6 gap: 16px"):
            self.assertIn(token, result)
        self.assertNotIn("color: navy", result)
