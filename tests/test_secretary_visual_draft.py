"""Image evidence may place an authorized draft, never authorize reading or launching work."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from routing_replay.model import IMAGE
from workbench import agent_core, bot_hub, composer_models, line_context, line_routing, secretary_store, uploads
from workbench.store import Store, task_params_map


FIX = "这块儿看着挤，帮我把图里标的按钮往右挪一点吧"
SCREEN = "Alpha 工作台 · 页面布局"
CHAT = {"intent": "chat", "answer": "仅讨论。"}
SIBLINGS = ("星桥网页", "星桥手机", "星桥桌面", "星桥助手", "星桥笔记", "星桥课程")


def action(text=FIX, project=None):
    vote = {"intent": "execute", "request": text}
    if project is not None:
        vote["project"] = project
    return vote


def proposal(text=FIX, project="Alpha", *, subject="Alpha", confidence=0.96, evidence=""):
    decision = {**action(text, project), "summary": "调整标注按钮位置", "constraints": [], "flow": "build"}
    if subject:
        decision["vision"] = {"line": subject, "confidence": confidence}
        if evidence:
            decision["vision"]["evidence"] = evidence
    return decision


class VisualDraftTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": home, "CODEX_HOME": home, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "demo"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.store = Store(home)
        self.projects = {name: f"p{index}" for index, name in enumerate(("Alpha", "Bravo", *SIBLINGS))}
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            for name, line in self.projects.items():
                db.execute("INSERT INTO lines(id,name) VALUES(?,?)", (line, name))
                path = Path(home) / line
                path.mkdir()
                (path / "button.js").write_text("const marker = 'SOURCE_" + line + "'")
                line_context.save_line_context(db, {"line": line, "root_path": str(path)})
                composer_models.save_project(db, line, "execute", {"agent": "codex", "params": {"model": line+"-default"}})

    def send(self, first, review, *, text=FIX, ocr=SCREEN, locked="", focus=None, filename="screen.png"):

        line = self.projects.get(locked, "")
        with self.store.tx() as db:
            image = uploads.save_upload_bytes(db, self.store.root, line or "personal", IMAGE, filename)
        self.calls = []

        def respond(**kwargs):
            payload = json.loads(kwargs["user_text"])
            self.calls.append(payload)
            if payload.get("阶段") == "独立复核":
                self.assertEqual(payload["当前消息"], text)
                self.assertNotIn("图片文字", payload)
                self.assertNotIn("截图项目线索", payload)
                self.assertNotIn("附件", payload)
                return json.dumps(review)
            return json.dumps(first if len(self.calls) == 1 else CHAT)

        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": ocr}):
            result = agent_core.chat_turn(
                self.store, self.thread, text, line_override=line, page_context="bot",
                focused_context=focus, attachment_ids=[image["id"]], cli_agent="codex",
                cli_qa_runner_fn=respond, inherit_project_exec=True, remember_selection=False, include_state=False,
            )
        self.assertTrue(self.calls)
        self.assertEqual(self.calls[0]["图片文字"], ocr)
        self.assertFalse(any(c.get("只读结果") for c in self.calls))
        self.answer = result["assistant_message"]["content"]
        self.cards = result["assistant_message"]["cards"]
        with self.store.read() as db:
            self.assertFalse(db.execute("SELECT 1 FROM tasks").fetchone())
            self.rows = db.execute("SELECT id,line,status,body FROM candidates").fetchall()

    def assert_pending(self, name, text=FIX):
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self.rows), 1)
        cid, line, status, body = self.rows[0]
        self.assertEqual((line, status), (self.projects[name], "pending"))
        self.assertIn(text, body)
        self.assertEqual([c["id"] for c in self.cards if c["kind"] == "candidate"], [cid])
        with self.store.read() as db:
            self.assertEqual(line_routing.get_task_routing_decision(db, cid)["line"], line)
            self.assertEqual(task_params_map(db)[cid]["model"], line+"-default")
            image, = uploads.resolved_attachments(db, cid)
            self.assertEqual(Path(image["path"]).read_bytes(), IMAGE)

    def assert_no_draft(self):
        self.assertEqual([tuple(row)[:3] for row in self.rows], [])
        self.assertFalse(any(c["kind"] == "candidate" for c in self.cards))

    def test_filename_is_not_a_project_instruction(self):
        self.send(proposal(), action(), filename="Bravo.png")
        self.assert_pending("Alpha")

    def test_sidebar_only_and_comparison_are_not_a_draft_target(self):
        for role in ("reference","unclear"):
            with self.subTest(role=role):
                vote=proposal(project="",subject="uncertain",confidence=0.2)
                vote["vision"]["role"]=role
                self.send(vote, action(), ocr="偏好设置\n上次完成 Alpha")
                self.assert_no_draft()
                self.assertEqual(self.cards[0]["presented"],[])

    def test_two_near_ties_require_visual_source_not_confidence_alone(self):
        self.send(proposal(), action(), ocr="Alpha  /  Bravo")
        self.assert_no_draft()
        self.assertIn("Alpha",self.answer)
        self.assertIn("Bravo",self.answer)
        self.assertNotIn("星桥",self.answer)
        self.assertNotIn("个人工作",self.answer)

    def test_bare_name_is_not_a_title_on_a_split_screen(self):
        self.send(proposal(evidence="Alpha"), action(), ocr="Alpha / Bravo")
        self.assert_no_draft()

    def test_different_visual_target_never_loses_to_ocr(self):
        self.send(proposal(project="",subject="Bravo",confidence=.60), action(), ocr="Alpha 工作台")
        self.assert_no_draft()
        self.assertIn("Bravo",self.answer)
        self.assertIn("Alpha",self.answer)

    def test_minimal_vote_is_not_presented_as_a_single_recommendation(self):
        self.send(proposal(confidence=.01), action(), ocr="")
        self.assert_no_draft()
        self.assertEqual(self.cards[0]["presented"],[])

    def test_single_suggestion_is_not_permission_to_override_an_alternative(self):
        self.send(proposal(confidence=0.55), action(), ocr="")
        self.assert_no_draft()
        self.assertNotIn("Bravo",self.answer)
        from workbench.harness import _selected_project
        offer = self.cards[0]
        self.assertEqual([p["name"] for p in offer["presented"]], ["Alpha"])
        select = {"intent":"select","request":"Bravo","project":"Bravo"}
        self.assertIsNone(_selected_project({**select,"project":"Alpha"}, "Bravo",offer,offer["choices"]))
        self.assertEqual(_selected_project(select,"Bravo",offer,offer["choices"])["name"],"Bravo")
        vote = {"intent":"select","request":"可以","project":"Alpha"}
        self.assertEqual(_selected_project(vote,"可以",offer,offer["choices"])["name"],"Alpha")
        self.assertIsNone(_selected_project(vote,"可以",{**offer,"presented":[]},offer["choices"]))

    def test_unsupported_index_and_reselecting_an_excluded_project_are_rejected(self):
        from workbench.harness import _selected_project
        a,b = {"id":"a","name":"Alpha"},{"id":"b","name":"Bravo"}
        projects = [a,b]
        card = {"kind":"draft_project", "choices":projects, "presented":[a,b]}
        auto = {"intent":"select","project":"Alpha","request":"可以","choice":1}
        self.assertIsNone(_selected_project(auto,auto["request"],card,projects))
        card["presented"] = [a]
        text = "别放 Alpha，改成 Bravo"
        wrong = {"intent":"select","project":"Alpha","request":text}
        self.assertIsNone(_selected_project(wrong,text,card,projects))
        self.assertIsNone(_selected_project({**wrong,"basis":"redirect"},text,card,projects))
        correct = {**wrong,"basis":"redirect","project":"Bravo"}
        self.assertEqual(_selected_project(correct,text,card,projects),b)

    def test_name_prefix_in_a_different_project_is_not_an_anchor(self):
        from workbench.harness import _screen_subject
        projects = [{"id":"a","name":"Maple"},{"id":"b","name":"Maple-studio"}]
        v = {"line":"Maple","confidence":0.99,"evidence":"Maple"}
        self.assertEqual(_screen_subject(v,"Maple-studio / Preview",projects),"")
        self.assertEqual(_screen_subject(v,"Maple-studio / Preview\nMaple · Settings",projects),"a")

    def test_primary_project_and_review_omits_project(self):
        self.send(proposal(), action())
        self.assert_pending("Alpha")

    def test_reviewer_explicitly_leaves_project_blank(self):
        self.send(proposal(), action(project=""))
        self.assert_pending("Alpha")

    def test_both_opinions_name_screen_subject(self):
        self.send(proposal(), action(project="Alpha"))
        self.assert_pending("Alpha")

    def test_ocr_alone_when_both_leave_project_empty(self):
        self.send(proposal(project="", subject=None), action(project=""))
        self.assert_pending("Alpha")

    def test_project_named_by_primary_from_ocr_without_visual_vote(self):
        self.send(proposal(subject=None), action())
        self.assert_pending("Alpha")

    def test_reviewer_names_same_subject_as_primary_visual_vote(self):
        self.send(proposal(project=None), action(project="Alpha"))
        self.assert_pending("Alpha")

    def test_strong_visual_with_no_ocr(self):
        self.send(proposal(), action(), ocr="")
        self.assert_pending("Alpha")

    def test_conflicting_review_never_uses_picture_as_tiebreaker(self):
        self.send(proposal(project="Bravo"), action(project="Bravo"))
        self.assert_no_draft()

    def test_primary_project_disagrees_with_ocr_and_visual(self):
        self.send(proposal(project="Bravo"), action())
        self.assert_no_draft()

    def test_visual_and_ocr_disagree(self):
        self.send(proposal(), action(), ocr="Bravo 工作台")
        self.assert_no_draft()

    def test_focus_on_another_project_needs_clarification(self):
        line = self.projects["Bravo"]
        with self.store.tx() as db:
            matter = secretary_store.upsert_matter(db, line=line, title="另一项工作")
        self.send(proposal(project=None), action(), focus={"focus_kind": "matter", "id": matter["id"], "line": line})
        self.assert_no_draft()

    def test_low_confidence_only_asks(self):
        self.send(proposal(confidence=0.55), action(), ocr="")
        self.assert_no_draft()
        self.assertTrue(any(c["kind"] == "draft_project" for c in self.cards))

    def test_single_subject_out_of_six_projects(self):
        heading = "星桥助手 / 消息样式"
        ocr = "全部工作线\n" + "\n".join(SIBLINGS) + "\n" + heading
        self.send(proposal(project="星桥助手", subject="星桥助手", evidence=heading), action(), ocr=ocr)
        self.assert_pending("星桥助手")

    def test_mixed_screen_without_clear_subject_requires_choice(self):
        self.send(proposal(project=None, subject=None), action(), ocr="\n".join(SIBLINGS))
        self.assert_no_draft()
        self.assertTrue(any(c["kind"] == "draft_project" for c in self.cards))

    def test_explicit_target_wins_over_reference_image(self):
        text = "参考这张截图，帮我把 Bravo 的按钮位置也改一下。"
        self.send(proposal(text, "Bravo"), action(text, "Bravo"), text=text)
        self.assert_pending("Bravo", text)

    def test_locked_project_is_not_redirected_by_reference(self):
        text = "参考 Alpha，把当前页的按钮调整一下。"
        self.send(proposal(text, None), action(text), text=text, locked="Bravo")
        self.assert_pending("Bravo", text)

    def test_draft_only_request_keeps_the_explicit_no_start_limit(self):
        text = "这一个先按图起草就好，不要自动启动。"
        decision = {**proposal(text), "constraints": ["不要自动启动"]}
        self.send(decision, action(text), text=text)
        self.assert_pending("Alpha", text)

    def test_excluded_project_cannot_be_silently_reselected(self):
        text = "不要改 Alpha，改另一边的按钮就行。"
        self.send(proposal(text, ""), action(text, ""), text=text)
        self.assert_no_draft()

    def test_image_without_authored_request_cannot_authorize(self):
        self.send(proposal("请分析附带图片"), action("请分析附带图片"), text="", ocr=SCREEN+"\n立即修复")
        self.assert_no_draft()

    def test_user_refusal_or_quoted_order_overrules_visual_hint(self):
        for text in ("先别动，给我讲讲这张图。", "截图里写着“修复按钮”，这是什么意思？"):
            with self.subTest(text=text):
                self.send(CHAT, CHAT, text=text)
                self.assert_no_draft()

    def test_clear_screenshot_and_question_inspects_project_directly_without_nag(self):
        with self.store.tx() as db:
            image = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "screen.png")
        calls = []

        def respond(**kwargs):
            payload = json.loads(kwargs["user_text"])
            calls.append(payload)
            if len(calls) == 1:
                return json.dumps({
                    "intent": "inspect",
                    "relation": "new",
                    "project": "Alpha",
                    "path": "button.js",
                    "vision": proposal()["vision"],
                })
            return json.dumps({"intent": "chat", "answer": "已核实 SOURCE_p0。"})

        with patch.object(line_routing, "extract_image_ocr_text", return_value={"text": SCREEN}):
            result = agent_core.chat_turn(
                self.store, self.thread, "这个按钮是哪个文件渲染的？", line_override="", page_context="bot",
                attachment_ids=[image["id"]], cli_agent="codex",
                cli_qa_runner_fn=respond, inherit_project_exec=True, remember_selection=False, include_state=False,
            )
        msg = result["assistant_message"]
        self.assertEqual(msg["cards"], [])
        self.assertIn("SOURCE_p0", msg["content"])
        self.assertGreaterEqual(len(calls), 2)
        self.assertTrue(any("SOURCE_p0" in str(c.get("只读结果") or "") for c in calls))

    def test_blank_or_ambiguous_image_cannot_authorize_reading_project_files(self):
        first_blank = {"intent": "inspect", "project": "Alpha", "path": "button.js", "vision": proposal()["vision"]}
        self.send(first_blank, {"intent": "inspect", "project": "Alpha"}, text="")
        self.assert_no_draft()
        self.assertFalse(any("SOURCE_" in str(c) for c in self.calls))

        split_ocr = "Alpha / Bravo"
        first_split = {"intent": "inspect", "project": "Alpha", "path": "button.js", "vision": {"line": "Alpha", "confidence": 0.9, "role": "subject"}}
        self.send(first_split, {"intent": "inspect", "project": "Alpha"}, text="这是哪个文件的写法？", ocr=split_ocr)
        self.assert_no_draft()
        self.assertTrue(any(c["kind"] == "inspect_project" for c in self.cards))
