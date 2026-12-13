"""Multi-turn secretary interactions through chat_turn with an isolated model."""
import json
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from routing_replay.turns import Chat, delegation, selection
from workbench import agent_core, line_routing, uploads


class DialogueTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.chat = Chat(self.root)
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "default_model":"fixture", "preferred_runtime":"local-deterministic"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.enterContext(patch.object(line_routing, "extract_image_ocr_text", return_value={"text":"SYNTH_SCREEN"}))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))

    def send(self, text, *answers, line="", photo=False):
        responses = list(answers)
        self.contexts = []
        self.prompts = []
        def model(**req):
            self.contexts.append(json.loads(req["user_text"]))
            self.prompts.append(req["prompt"])
            self.assertTrue(responses)
            return json.dumps(responses.pop(0), ensure_ascii=False)

        message = agent_core.chat_turn(
            self.chat.store, self.chat.thread, text, line_override=line,
            page_context="bot", cli_agent="codex", cli_qa_runner_fn=model, include_state=False,
            remember_selection=False, attachment_ids=[self.chat.image] if photo else [],
        )["assistant_message"]
        self.assertFalse(responses)
        with self.chat.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
        return message

    def test_restored_lookup_before_reply_and_same_project_followup(self):
        (self.root / "a"/"invoice.ts").write_text("// header\n" * 600 + "export const dueDays = 21")
        original = "截图里账期的具体天数由什么决定？"
        self.send(original, {"intent":"inspect", "project":"Alpha", "path":"invoice.ts", "line":601}, photo=True)
        yes = selection("可以的", "Alpha")
        answer = {"intent":"chat", "answer":"invoice.ts:601 账期是 21 天"}
        self.send("可以的", yes, answer)
        self.assertIn("SYNTH_SCREEN", self.prompts[1])
        self.assertIn("601: export const dueDays = 21", str(self.contexts[1]["只读结果"]))
        self.assertEqual(self.contexts[1]["当前消息"], original)
        self.send("再核对一下单位", {"intent":"inspect", "relation":"same", "terms":["dueDays"]}, answer)
        self.assertIn(original, self.prompts[1])
        self.assertIn("账期是 21 天", self.prompts[1])
        self.send("换个话题", {"intent":"chat", "answer":"好的"}, line="b")
        self.assertNotIn("账期是 21 天", self.prompts[0])

    def test_ordinal_choice_after_clarification_restores_request_and_attachment(self):
        original = "把截图里的异常整理成报告"
        first = delegation(original, "输出故障清单")
        with patch.object(line_routing, "analyze_line_routing_outside_tx", return_value={
            "needs_confirmation": True, "candidates":[{"line":"b","score":4}, {"line":"a","score":3}]}):
            msg = self.send(original, first, photo=True)
        self.assertEqual([p["name"] for p in msg["cards"][0]["choices"]][:2], ["Bravo", "Alpha"])
        self.send("嗯", {"intent":"clarify","relation":"choice","answer":"是哪一项？"})
        self.assertEqual(self.contexts[0]["待选项目"]["选项"][:2], ["Bravo","Alpha"])
        choice = {**selection("还是第二个", "Alpha"), "choice":2, "basis":"ordinal"}
        msg = self.send("还是第二个", choice)
        self.assertEqual(self.contexts[0]["待选项目"]["原问题"], original)
        cid = msg["cards"][0]["id"]
        with self.chat.store.read() as db:
            row = db.execute("SELECT line,body,status FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual((row[0], row[2]), ("a","pending"))
            self.assertIn(original, row[1])
            self.assertEqual(len(uploads.resolved_attachments(db,cid)),1)

    def test_select_draft_with_composer_footer_keeps_material_out_of_review(self):
        text = "请按刚才那段整理成一份报告"
        quote = "[附带上下文]\n- 引用第 1 轮：REFERENCE_ONLY"
        first = delegation(text, "输出报告")
        with patch.object(line_routing, "analyze_line_routing_outside_tx", return_value={"needs_confirmation":True}):
            self.send(text+"\n\n"+quote, first)
        self.assertIn("REFERENCE_ONLY", self.prompts[0])
        choose = selection("Alpha","Alpha")
        msg = self.send("Alpha", choose)
        self.assertEqual(msg["cards"][0]["kind"], "candidate")
        self.assertFalse(any("REFERENCE_ONLY" in prompt for prompt in self.prompts))
        with self.chat.store.read() as db:
            self.assertIn(quote, db.execute("SELECT body FROM candidates").fetchone()[0])

    def test_deliverable_type_can_narrow_an_incorrect_build_vote(self):
        text = "把技术方案整理成交接文稿，先不要发布。"
        first = {**delegation(text,"整理交接文稿"),"flow":"brief"}
        self.send(text, first, line="a")
        with self.chat.store.read() as db:
            self.assertEqual(tuple(db.execute("SELECT status,flow FROM candidates").fetchone()),("pending","brief"))

    def test_length_contract_rewrites_once_and_cannot_switch_to_a_task(self):
        text = "把这条提醒改短，最多十个字。"
        long = {"intent":"chat","answer":"周一9点提醒更新发布说明","max_chars":10}
        answer = self.send(text,long,{"intent":"chat","answer":"周一9点更新发版说明"})
        self.assertEqual(answer["content"],"周一9点更新发版说明")
        self.assertEqual(self.contexts[-1]["现有字符数"],12)
        result = self.send(text,long,delegation(text,"不应交办"))
        self.assertIn("超过 10 字",result["content"])
        with self.chat.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0],0)

    def test_disputed_project_choice_retains_one_chance_to_select(self):
        original = "请修复附件里标出的布局缺陷。"
        first = {**delegation(original, "修复布局"), "vision":{"line":"Alpha", "confidence":.55}}
        self.send(original, first, photo=True)
        clarified = self.send("先确认一下", {"intent":"clarify","relation":"choice","answer":"要选哪个项目？"})
        self.assertEqual(clarified["cards"][0]["kind"],"draft_project")
        pick = selection("Alpha","Alpha")
        final = self.send("Alpha",pick)
        self.assertEqual(final["cards"][0]["kind"],"candidate")
        self.assertEqual(self.contexts[0]["待选项目"]["原问题"],original)
        with self.chat.store.read() as db:
            self.assertEqual(len(uploads.resolved_attachments(db,final["cards"][0]["id"])),1)

    def test_disagreeing_ordinal_cannot_read(self):
        self.send("请查一处定义", {"intent":"inspect", "project":""})
        choice = {**selection("第二个", "Alpha"), "choice":1}
        self.send("第二个", choice)
        self.assertEqual(len(self.prompts), 1)
        self.assertFalse(any("alpha_marker" in p for p in self.prompts))

    def test_no_target_in_either_opinion_does_not_choose_an_excluded_name(self):
        text = "不要改 Alpha，给别的项目起草一份验收清单"
        request = delegation(text, "为其他项目起草验收清单")
        msg = self.send(text, request)
        self.assertEqual(msg["cards"][0]["kind"], "draft_project")
        with self.chat.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 0)

    def test_locked_target_and_second_opinion_agree(self):
        text = "按图调整 Alpha 登录页。"
        proposal = {**delegation(text, "调整登录页"), "project":"Alpha"}
        result = self.send(text, proposal, line="a")
        self.assertEqual(result["cards"][0]["kind"], "candidate")

    def test_second_role_can_ground_omitted_project_but_cannot_override_first(self):
        text = "请修改 Alpha 组的导航"
        first = {**delegation(text, "修改导航"), "project": "Alpha"}
        msg = self.send(text, first)
        self.assertEqual(msg["cards"][0]["kind"], "candidate")
        text = "参考 Alpha，把 Bravo 页脚改好"
        first = {**delegation(text, "修改页脚"), "project":"Bravo"}
        msg = self.send(text, first)
        self.assertEqual(msg["cards"][0]["kind"], "candidate")
        with self.chat.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0], 2)
