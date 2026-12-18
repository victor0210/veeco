"""R2. Independent authorization at the real secretary model boundary, without live models."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from routing_replay.model import IMAGE
from workbench import agent_core, bot_hub, line_context, line_routing, secretary_pulse, task_queue, uploads
from workbench import secretary_store as habits
from workbench.store import Store, confirm, create_candidate


CHAT = {"intent": "chat", "answer": "只讨论，不采取操作。"}
CLARIFY = {"intent": "clarify", "answer": "你要先讨论还是立即安排？"}
INSPECT = {"intent": "inspect", "relation": "new", "project": "甲组", "path": "card.js"}


def proposal(text, **extra):
    return {"intent": "execute", "request": text, "summary": "PRIMARY_SUMMARY",
            "constraints": [], "flow": "build", **extra}


def schedule(text):
    return {"intent": "workspace", "slots": ["schedule_proposal"], "request": text,
            "schedule": {"repeat_kind":"daily", "time_of_day":"09:00"}}


def append(text):
    return {"intent": "node_interject", "request": text}


def choose(text, project="甲组"):
    return {"intent": "select", "request": text, "project": project}


class SecondOpinionTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "HOME": root,
                                                 "CODEX_HOME": root, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("external connection")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("external process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.enterContext(patch.object(line_routing, "extract_image_ocr_text", return_value={"text": "OCR_MARK"}))
        self.seed()

    def seed(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            for line, name in (("alpha", "甲组"), ("beta", "乙组")):
                db.execute("INSERT INTO lines(id,name) VALUES(?,?)", (line, name))
                directory = self.store.root / line
                directory.mkdir()
                (directory / "card.js").write_text(f"function renderMessage(msg) {{ return markdown(msg); }} // {line}_SOURCE")
                line_context.save_line_context(db, {"line": line, "root_path": str(directory)})
            self.task = create_candidate(db, {"line": "alpha", "title": "TASK_SECRET", "agent": "codex"})
            confirm(db, [{"id": self.task, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (self.task,))
            rev = db.execute("SELECT revision FROM tasks WHERE id=?", (self.task,)).fetchone()[0]
            self.focus = {"focus_kind": "task", "linked_task_id": self.task, "line": "alpha", "revision": rev}

    def send(self, text, *responses, line="alpha", focus=None, attachment_ids=None, **kwargs):
        self.calls, self.reads = [], []
        real_open = Path.open

        def observe_open(path, *args, **kwargs):
            if path.name == "card.js":
                self.reads.append(path.parent.name)
            return real_open(path, *args, **kwargs)

        def respond(**kwargs):
            index = len(self.calls)
            self.calls.append(kwargs)
            if index >= len(responses):
                self.fail("模型得到的调用次数超过该场景预算")
            item = responses[index]
            if isinstance(item, Exception):
                raise item
            return item if isinstance(item, str) else json.dumps(item, ensure_ascii=False)

        with (patch.object(Path, "open", observe_open),
              patch.object(secretary_pulse, "run_cli_light_qa_turn", wraps=secretary_pulse.run_cli_light_qa_turn) as run):
            result = agent_core.chat_turn(
                self.store, self.thread, text, line_override=line, page_context="bot", focused_context=focus,
                attachment_ids=attachment_ids, cli_agent="codex", cli_qa_runner_fn=respond,
                include_state=False, remember_selection=False, **kwargs,
            )
        self.transport = [call.kwargs for call in run.call_args_list]
        self.assertEqual(len(self.transport), len(self.calls))
        self.assertGreater(len(self.calls), 0)
        return result["assistant_message"]

    def assert_idle(self):
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)
            self.assertFalse(task_queue.list_queue(db, self.task))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events WHERE kind='material'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'agent_proposal:%'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM schedules").fetchone()[0], 0)

    def assert_private_until_review(self):
        self.assertEqual(self.reads, [], "复核未通过就读取了源码")
        for req in self.calls:
            self.assertNotIn("alpha_SOURCE", req["prompt"])
            self.assertNotIn("beta_SOURCE", req["prompt"])
        self.assert_idle()

    def assert_review(self, text, count=2):
        self.assertEqual(len(self.calls), count)
        self.assertNotEqual(self.transport[0]["system_prompt"], self.transport[1]["system_prompt"])
        self.assertEqual(self.transport[0]["cli_agent"], self.transport[1]["cli_agent"])
        self.assertIn(text, self.calls[1]["prompt"])
        self.assertFalse(self.transport[1]["image_paths"])
        for marker in ("TASK_SECRET", "PRIMARY_SUMMARY", "LESSON_MARK", "TONE_MARK", "OCR_MARK",
                       "IMAGE_MARK", "alpha_SOURCE", "beta_SOURCE"):
            self.assertNotIn(marker, self.calls[1]["prompt"])

    def offer(self):
        reply = self.send("请查一下消息渲染实现。", INSPECT, line="")
        self.assertEqual(reply["cards"][0]["kind"], "inspect_project")
        self.assert_private_until_review()

    def test_chat_status_and_shortcut_are_single_call(self):
        for text, answer, extra in [
            ("看看这个想法怎么样？", CHAT, {}),
            ("有哪些在做的事情？", {"intent": "workspace", "slots": ["running"]}, {}),
            ("现在怎么样了？", {"intent": "status"}, {}),
            ("看一下进度", {"intent": "workspace", "slots": ["running"]}, {"workspace_action": "running"}),
        ]:
            with self.subTest(text=text):
                self.seed()
                self.send(text, answer, **extra)
                self.assertEqual(len(self.calls), 1)
                self.assert_idle()

    def test_execute_review_is_blind_and_only_creates_pending_draft(self):
        with self.store.tx() as db:
            habits.create_habit(db, {"bot_id": "master", "line": "alpha", "kind": "tone", "title": "TONE_MARK"})
            habits.record_habit_revision(db, habit_id="", bot_id="master", line="alpha",
                                         target_kind="intent", lesson_text="LESSON_MARK")
            img = uploads.save_upload_bytes(db, self.store.root, "alpha", IMAGE, "IMAGE_MARK.png")
        text = "删掉右侧提示，别改表格。"
        decision = proposal(text, constraints=["别改表格"])
        reply = self.send(text, decision, attachment_ids=[img["id"]])
        self.assertEqual(reply["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            row = db.execute("SELECT id,status,body FROM candidates WHERE id<>?", (self.task,)).fetchone()
            self.assertEqual((row["id"], row["status"]), (reply["cards"][0]["id"], "pending"))
            self.assertIn("别改表格", row["body"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)
            self.assertEqual([item["id"] for item in uploads.task_attachments(db, row["id"])], [img["id"]])
        self.assertTrue(self.transport[0]["image_paths"])
        self.assertEqual(len(self.calls), 1)
        for marker in ("TASK_SECRET", "LESSON_MARK", "TONE_MARK", "OCR_MARK", "IMAGE_MARK"):
            self.assertIn(marker, self.calls[0]["prompt"])

    def test_execution_denied_quoted_or_changed_mind(self):
        for text, decision in [
            ("先不要改动页面，只讨论方案。", CHAT),
            ("文档里的“请删除页面”是什么意思？", CLARIFY),
            ("我改主意了，刚才那个改动先不做。", CHAT),
            ("请改配色，先别动图标。", '{"intent":"execute","intent":"chat"}'),
            ("请调整标题。", TimeoutError()),
        ]:
            with self.subTest(text=text):
                self.seed()
                self.send(text, decision, CHAT)
                self.assert_idle()

    def test_review_cannot_authorize_another_action(self):
        text = "请把这项工作排进去。"
        self.send(text, append(text), schedule(text), focus=self.focus)
        self.assert_idle()
        self.assert_review(text)

    def test_failed_first_parse_plus_one_valid_does_not_authorize(self):
        text = "请把配色调整为灰色。"
        self.send(text, {"intent": "execute", "summary": "缺少原文"}, CHAT)
        self.assert_idle()
        self.assertEqual(len(self.calls), 2)

    def test_repaired_draft_requires_independent_confirmation(self):
        text = "请把配色调整为灰色。"
        reply = self.send(text, {"intent": "execute", "summary": "缺少原文"}, proposal(text))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(reply["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates WHERE status='pending'").fetchone()[0], 1)

    def test_repair_can_fall_back_to_discussion(self):
        text = "先看一下再说。"
        self.send(text, {"intent": "execute", "summary": "缺少原文"}, CHAT)
        self.assertEqual(len(self.calls), 2)
        self.assert_idle()

    def test_pinned_task_misread_must_not_queue(self):
        for text, second in [
            ("只想讨论风险，不要继续这项任务。", CHAT),
            ("如果我说继续做，会排队吗？", CLARIFY),
            ("继续核对，保持现有版本。", append("继续核对")),
            ("请继续核对。", "not json"),
            ("继续。", TimeoutError()),
        ]:
            with self.subTest(text=text):
                self.seed()
                self.send(text, append(text), second, focus=self.focus)
                self.assert_idle()
                self.assert_review(text)

    def test_pinned_task_double_agreement_enqueues_once(self):
        text = "把回归清单也补进去。"
        self.send(text, append(text), append(text), focus=self.focus)
        with self.store.read() as db:
            self.assertFalse(task_queue.list_queue(db, self.task))
            self.assertEqual(
                [r[0] for r in db.execute("SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id", (self.task,)).fetchall()],
                [text],
            )
        self.assert_review(text)

    def test_schedule_misread_cannot_save_a_proposal(self):
        for text, decision in [
            ("别设置每天早上 9 点的提醒。", CHAT),
            ("每天早上 9 点提醒这个示例如何理解？", CLARIFY),
            ("每天早上 9 点提醒我。", {"intent": "workspace", "slots": ["schedule_list"]}),
            ("每天早上 9 点巡检。", TimeoutError()),
        ]:
            with self.subTest(text=text):
                self.seed()
                self.send(text, decision)
                self.assert_idle()

    def test_schedule_double_agreement_only_proposes(self):
        text = "每天早上 9 点帮我巡检构建状态"
        msg = self.send(text, schedule(text))
        self.assertEqual(msg["cards"][0]["kind"], "schedule_proposal")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM schedules").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM meta WHERE key LIKE 'agent_proposal:%'").fetchone()[0], 1)

    def test_denied_or_misrouted_new_project_read(self):
        for text, decision in [
            ("不要读甲组资料，只谈设计。", CHAT),
            ("如果要查甲组，你会查哪些文件？", CLARIFY),
            ("查一下甲组消息渲染。", dict(INSPECT, project="乙组")),
            ("核对甲组的代码。", "not json"),
            ("读取甲组的组件。", TimeoutError()),
        ]:
            with self.subTest(text=text):
                self.seed()
                self.send(text, decision, CHAT, line="")
                self.assert_private_until_review()

    def test_agreed_new_project_read_waits_for_both_decisions(self):
        text = "请核对甲组的消息渲染。"
        reply = self.send(text, INSPECT, CHAT, line="")
        self.assertEqual(len(self.calls), 2)
        self.assertIn("alpha_SOURCE", self.calls[1]["prompt"])
        self.assertEqual(reply["content"], CHAT["answer"])
        self.assert_idle()

    def test_denied_or_conflicting_selection_does_not_read(self):
        for text, decision in [
            ("不，不要查任何项目。", CHAT),
            ("我改主意了，先不查。", CLARIFY),
            ("同意", choose("同意", "乙组")),
            ("查吧", TimeoutError()),
        ]:
            with self.subTest(text=text):
                self.seed()
                self.offer()
                self.send(text, decision, line="")
                self.assert_private_until_review()

    def test_confirmed_selection_replays_evidence_only_after_review(self):
        self.offer()
        reply = self.send("是的", choose("是的"), CHAT, line="")
        self.assertEqual(len(self.calls), 2)
        self.assertIn("alpha_SOURCE", self.calls[1]["prompt"])
        self.assertEqual(reply["content"], CHAT["answer"])
        self.assert_idle()
