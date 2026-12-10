"""Grounding regressions for the personal inbox worker."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workbench import feishu_reply_research as research


class ReplyResearchTests(unittest.TestCase):
    def test_inline_followups_keep_qualifications_with_their_question(self):
        message = "导出支持哪些格式？如果选 SRT，能保留时间轴吗？"
        expected = ["导出支持哪些格式？", "如果选 SRT，能保留时间轴吗？"]
        self.assertEqual(research.questions(message), expected)
        self.assertEqual(research.questions("- " + message + "\n- 输入方式"), [*expected, "输入方式"])

    def test_list_keeps_plain_followup_questions_in_original_order(self):
        message = "之前支持导出吗？\n3. 统一产品事实\n以下口径要统一：\n- 输入方式\n- 目标语言数量\n补充，如何计费？"
        self.assertEqual(research.questions(message), ["之前支持导出吗？", "输入方式", "目标语言数量", "补充，如何计费？"])

    def test_latency_requires_matching_observation_in_cited_text(self):
        def checked(answer, quote):
            refs = {"E1": dict(id="bench", title="报告", tier="item_document", excerpt=quote)}
            with patch.object(research, "_ask", side_effect=[
                {"Q1": {"answer": answer, "refs": ["E1"]}}, {"Q1": True},
            ]):
                return research._checked_answers({}, "Atlas", {"Q1": "字幕延迟是多少？"}, refs, 0, 1000)
        self.assertFalse(checked("字幕随讲话显示。", "字幕随讲话显示，延迟受网络影响。"))
        self.assertFalse(checked("字幕延迟60秒。", "试用时长实测60秒。字幕延迟因网络而异。"))
        self.assertFalse(checked("字幕延迟3秒。", "字幕延迟实测为 300 毫秒。"))
        self.assertIn("Q1", checked("字幕延迟为0.3秒。", "Measured caption latency was 300 ms."))

    def test_read_budget_includes_original_answers_beyond_the_document_lead(self):
        from workbench.feishu_kb import recall_for_query
        from workbench.store import Store

        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            lead = "概览背景。" * 50
            facts = ["本版支持导出 TXT 和 SRT。", "浏览器使用麦克风输入。"]
            for line in ("demo", "other"):
                db.execute("""INSERT INTO kb_entries(id,tier,line_id,title,content_md,created_at,updated_at)
                              VALUES(?,'feishu_team',?,'Atlas',?,1,1)""", (line, line, lead + "".join(facts)))
            hits = recall_for_query(db, "Atlas", line_id="demo", questions=["支持的导出格式", "输入方式"])
        self.assertEqual([hit["id"] for hit in hits], ["demo"])
        self.assertEqual(hits[0]["excerpt"].splitlines(), facts)

    def test_inferred_product_survives_newer_near_names_and_other_lines(self):
        from workbench.feishu_kb import recall_for_query
        from workbench.store import Store

        with tempfile.TemporaryDirectory() as tmp, Store(tmp).tx() as db:
            def add(key, title, line="demo", tier="feishu_team", stamp=3):
                db.execute("""INSERT INTO kb_entries(id,tier,line_id,title,content_md,created_at,updated_at)
                              VALUES(?,?,?,?,?,1,?)""", (key, tier, line, title, "导出支持 CSV。", stamp))
            add("original", "Atlas的导出说明", stamp=1)
            add("private", "Atlas 私密", tier="local_private")
            add("outside", "Atlas 说明", line="other")
            for i in range(85):
                add(str(i), "Atlas-Pro 导出说明")
            hits = recall_for_query(db, "支持哪些导出格式？", line_id="demo", topic="Atlas")
        self.assertEqual([h["id"] for h in hits], ["original"])

    def test_ambiguous_products_require_grounded_clarification(self):
        recall = Mock()
        with patch.object(research, "_ask", return_value={"topic": "", "candidates": ["Atlas", "Nova"]}):
            result = research.research({}, "- 支持哪些语言？", ["上次比较了 Atlas 和 Nova。"], [], "", recall, {})
        recall.assert_not_called()
        self.assertEqual(result["reply"], "")
        self.assertIn("Atlas", result["clarification"])
        self.assertEqual(result["missing"], ["支持哪些语言？"])

    def test_source_check_rejects_trial_quota_as_latency(self):
        context = ["昨天讨论的是 atlas。"]
        source = {"id": "quota", "title": "atlas 体验", "excerpt": "开发版体验额度为60秒。", "tier": "feishu_team"}
        calls = [{"topic": "atlas"}, {"Q1": {"answer": "延迟60秒。", "refs": ["E1"]}}, {"Q1": False}, {}]
        with patch.object(research, "_ask", side_effect=calls):
            result = research.research({}, "- 字幕延迟？", context, [], "", lambda _, **kwargs: [source], {})
        self.assertEqual(result["missing"], ["字幕延迟？"])
        self.assertFalse(result["reply"])
        self.assertEqual(result["clue"], context[0])

    def test_source_citation_uses_bound_working_copy_only(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "atlas"
            root.mkdir()
            (root / "limits.py").write_text("duration = 600")
            outside = Path(tmp) / "external.py"
            outside.write_text("duration = 99")
            (root / "link.py").symlink_to(outside)
            sources = research.workspace_sources(root, "atlas", {"Q1": ["duration"]}, time.monotonic() + 3)
        self.assertEqual([s["id"] for s in sources], ["limits.py:1"])
        self.assertEqual(sources[0]["excerpt"], "duration = 600")
        self.assertEqual(len(sources[0]["sha256"]), 64)

    def test_generic_filename_cannot_match_a_different_product(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for product in ("atlas", "nova"):
                (root / product).mkdir()
                (root / product / "duration.py").write_text("duration = 600")
            sources = research.workspace_sources(root, "atlas", {"Q1": ["duration"]}, time.monotonic() + 2)
            self.assertEqual([s["id"] for s in sources], ["atlas/duration.py:1"])

    def test_config_includes_units_and_skips_obsolete_defaults_and_fixtures(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "atlas"
            root.mkdir()
            (root / "limits.java").write_text("/** 付费单次时长（秒） */\nint duration = 1800;\n"
                                               "/** 历史兼容，无效 */\nint oldDuration = 4;")
            (root / "tests").mkdir()
            (root / "tests" / "cases.py").write_text("duration = 5")
            terms = research._search_terms({"Q-1": ["duration"]}, {"Q1": "单次时长"})
            sources = research.workspace_sources(root, "atlas", terms, time.monotonic() + 2)
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]["excerpt"], "/** 付费单次时长（秒） */\nint duration = 1800;")

    def test_empty_initial_search_retries_in_the_same_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "atlas"
            root.mkdir()
            (root / "config.py").write_text("session_duration_seconds = 600")
            responses = [
                {"topic": "atlas", "terms": {"Q1": ["deadline"]}},
                {"Q1": ["duration"]},
                {"Q1": {"answer": "单次会话上限为 600 秒。", "refs": ["E1"]}},
                {"Q1": True},
            ]
            with patch.object(research, "_ask", side_effect=responses):
                result = research.research({}, "- 单次时长？", ["讨论 atlas"], [], root, lambda _, **kwargs: [], {})
        self.assertEqual(result["missing"], [])
        self.assertEqual(result["citations"][0]["source"], "config.py:1")
        self.assertIn("开发工作副本", result["reply"])

    def test_general_limit_preserves_sibling_defaults_units_and_conditions(self):
        refs = {}
        for ref, field, label, value in (
            ("E1", "freeMaxDurationSec", "免费账户单次时长上限", 600),
            ("E2", "paidMaxDurationSec", "付费账户单次时长上限", 1800),
            ("E3", "freeDailyLimitSec", "免费账户当日时长上限", 60),
        ):
            refs[ref] = dict(id="Limits.java:" + ref[1:], title="Limits", tier="workspace",
                             excerpt=f"/** {label}（秒，受余额约束） */\nprivate int {field} = {value};")
        with patch.object(research, "_ask", side_effect=[
            {"Q1": {"answer": "单次时长上限600秒。", "refs": ["E1"]}}, {"Q1": True},
        ]):
            answer, citations, _ = research._checked_answers({}, "atlas", {"Q1": "单次时长？"}, refs, 0, 1000)["Q1"]
        self.assertEqual(citations, ["E1", "E2"])
        self.assertIn("付费账户单次时长上限为 1800 秒（受余额约束）", answer)

    def test_rate_preserves_denominator(self):
        quote = "识别每分钟收取5积分。"
        refs = {"E1": dict(id="r", title="费率", tier="feishu_team", excerpt=quote)}
        with patch.object(research, "_ask", side_effect=[
            {"Q1": {"answer": "识别收取5积分。", "refs": ["E1"]}}, {"Q1": True},
        ]):
            self.assertEqual(research._checked_answers({}, "atlas", {"Q1": "怎么计费？"}, refs, 0, 1000)["Q1"][0], quote)

    def test_free_session_limit_cannot_fill_in_for_billing(self):
        quote = "免费账户单次最长10分钟。"
        refs = {"E1": dict(id="limit", title="时长", tier="feishu_team", excerpt=quote)}
        with patch.object(research, "_ask", return_value={"Q1": {"answer": quote, "refs": ["E1"]}}):
            checked = research._checked_answers({}, "atlas", {"Q1": "免费体验政策及计费方式"}, refs, 0, 1000)
        self.assertFalse(checked)

    def test_translated_workspace_rate_keeps_billing_period(self):
        refs = {"E1": dict(id="faq.json:8", title="FAQ", tier="workspace",
                           excerpt="Translation uses 10 credits per minute.")}
        def verify(answer):
            with patch.object(research, "_ask", side_effect=[
                {"Q4_2": {"answer": answer, "refs": ["E1"]}}, {"Q4_2": True},
            ]):
                return research._checked_answers({}, "Atlas", {"Q4_2": "计费方式"}, refs, 0, 1000)

        self.assertIn("Q4_2", verify("翻译收取 10 信用/分钟。"))
        self.assertIn("Q4_2", verify("翻译每分钟收取 10 积分。"))
        self.assertFalse(verify("翻译收取 10 积分。"))
        self.assertFalse(verify("翻译每小时收取 10 积分。"))

    def test_duplex_audio_does_not_answer_speaker_identification(self):
        refs = {"E1": dict(id="mode", title="语音模式", tier="feishu_team",
                           excerpt="可以自动识别两种输入语言。")}
        with patch.object(research, "_ask", side_effect=[
            {"Q1": {"answer": "可以识别双语输入。", "refs": ["E1"]}},
            {"Q1": True, "Q1.1": False, "Q1.2": True},
        ]) as ask:
            checked = research._checked_answers({}, "atlas", {"Q1": "多说话人及混合语言识别"}, refs, 0, 1000)
        self.assertEqual(ask.call_args.args[2]["Q1.1"]["aspect"], "多说话人")
        self.assertEqual(checked, {})

    def test_faq_slug_requires_matching_product_and_keeps_question_with_answer(self):
        import time
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            faq = '{"productType":{"value":"schedule-translation"},\n"question":"How quickly?",\n"answer":"Latency varies."\n}'
            (root / "schedule-translator.json").write_text(faq)
            (root / "schedule-translate.json").write_text(faq.replace("schedule-translation", "another-product"))
            found = research.workspace_sources(root, "schedule-translation", {"Q1": ["quickly", "latency"]}, time.monotonic()+3)
            self.assertEqual(len(found), 1)
            self.assertEqual(found[0]["id"], "schedule-translator.json:3")
            self.assertIn("How quickly?", found[0]["excerpt"])

    def test_neighboring_faq_capabilities_do_not_prove_recognition(self):
        for point, adjacent, direct in (
            ("混合语言识别", '"question": "Can it handle mixed-language speech?"\n'
             '"answer": "Speakers can take turns in either language."',
             "Code-switching within one sentence is supported."),
            ("专业词汇识别", "Edit the saved transcript to correct names or technical terms.",
             "The recognizer can recognize technical terms in this domain."),
        ):
            with self.subTest(point=point):
                self.assertFalse(research._recognition_supported(point, [{"excerpt": adjacent}]))
                self.assertTrue(research._recognition_supported(point, [{"excerpt": direct}]))
