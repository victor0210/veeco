"""Synthetic secretary turns. No model calls or external data."""
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, intent_memory
from workbench import secretary_autonomy as autonomy, secretary_prep, secretary_store as habits
from workbench.store import Store, now, uid


QUOTE = "我只是想讨论甲方案，没有让你建任务。"
CORRECTION = {"verdict": "explicit_correction", "quote": QUOTE, "cause": "discussion"}


class IntentMemoryTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = self.enterContext(self.store.tx())
        self.db.execute("INSERT INTO lines(id,name) VALUES('a','甲组'), ('b','乙组')")
        with patch.object(agent_core, "agent_status", return_value={
                "default_model": "fixture", "preferred_runtime": "local-deterministic"}):
            self.master = bot_hub.ensure_bot_thread(self.db, store_root=self.store.root)["id"]
            self.member = bot_group.create_member(self.db, {"name": "专项助手", "line": "a"},
                                                  store_root=self.store.root)
        self.sub = self.member["thread_id"]

    def message(self, role, text, thread, age=0):
        mid = uid()
        self.db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES(?,?,?,?,?)",
                        (mid, thread, role, text, now()-age))
        return mid

    def turn(self, intent, text="用户内容", correction=None, line="a", thread=None, age=0):
        tid = thread or self.master
        user = self.message("user", text, tid, age)
        answer = self.message("assistant", "助手消息", tid, age)
        return intent_memory.record(self.db, tid, user, answer, line, text, intent, correction)

    def context(self, line="a", thread=None):
        tid = thread or self.master
        last = self.db.execute("SELECT id,role FROM agent_messages WHERE thread=? ORDER BY rowid DESC LIMIT 1",
                               (tid,)).fetchone()
        return intent_memory.load(self.db, tid, line, [dict(last)] if last else [])

    def test_visible_editable_and_revocable_without_recording_user_text(self):
        self.turn("execute")
        self.assertEqual(self.context(), {"上轮意图": "execute"})
        lesson = self.turn("chat", QUOTE, CORRECTION)
        self.assertEqual(lesson["before"], {"intent": "execute"})
        self.assertEqual(lesson["after"], {"intent": "chat"})
        workspace = secretary_prep.build_workspace(self.db, store_root=self.store.root, line="a", sync=False)
        self.assertIn(lesson, workspace["habit_lessons"])
        self.assertIn(lesson["lesson_text"], self.context()["纠偏经验"])
        self.assertFalse(autonomy.get_active_lesson_instructions(self.db, bot_id="master"))
        self.assertFalse(autonomy.get_active_lesson_instructions(self.db, line="a", bot_id="master"))
        saved = self.db.execute("SELECT value FROM meta WHERE key LIKE 'secretary:last_intent:%'").fetchall()
        self.assertEqual(len(saved), 1)
        self.assertNotIn("甲方案", saved[0][0] + json.dumps(lesson, ensure_ascii=False))
        self.assertEqual(self.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

        for enabled in (True, False):
            habits.update_habit_lesson(self.db, lesson["id"], {"lesson_enabled": enabled})
            self.turn("execute")
            self.assertIsNone(self.turn("chat", QUOTE, CORRECTION))
            self.assertEqual(len(habits.list_habit_lessons(self.db)), 1)
            self.assertEqual("纠偏经验" in self.context(), enabled)
        self.turn("clarify")
        self.assertIsNone(self.turn("chat", QUOTE, CORRECTION))
        self.assertNotIn("纠偏经验", self.context())
        habits.update_habit_lesson(self.db, lesson["id"], {"lesson_enabled": True, "lesson_text": "先厘清问题"})
        self.assertEqual(self.context()["纠偏经验"], ["先厘清问题"])
        habits.delete_habit_lesson(self.db, lesson["id"])
        self.assertNotIn("纠偏经验", self.context())

    def test_unscoped_master_and_member_are_separate(self):
        self.turn("execute", line="")
        self.turn("chat", QUOTE, CORRECTION, line="")
        self.assertIn("纠偏经验", self.context(""))
        self.assertEqual(self.context("a"), {})
        self.turn("execute", thread=self.sub)
        self.turn("chat", QUOTE, CORRECTION, thread=self.sub)
        self.assertIn("纠偏经验", self.context("a", self.sub))
        self.assertEqual(self.context("b", self.sub), {})
        self.assertEqual(self.context("", self.sub), {})
        self.assertEqual(self.context("a"), {})
        self.turn("execute", line="b")
        self.assertIsNone(self.turn("chat", QUOTE, CORRECTION, line="a"))
        self.assertEqual(self.context("a"), {"上轮意图": "chat"})
        self.assertEqual(len(habits.list_habit_lessons(self.db)), 2)

    def test_constraint_direction_does_not_grant_execution(self):
        text = "我的意思是保留原来的颜色，其他部分还是请调整。"
        self.turn("chat")
        self.turn("execute", text, dict(CORRECTION, quote=text, cause="constraint"))
        evidence = self.context()["纠偏经验"][0]
        self.assertIn("从「讨论」修正为「起草任务」", evidence)
        self.assertIn("本轮授权以当前请求为准", evidence)
        self.assertNotIn("颜色", evidence)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_disabled_learning_neither_injects_nor_writes(self):
        self.turn("execute")
        habits.create_habit(self.db, {"kind": "tone", "bot_id": "master", "line": "a", "title": "先给结论"})
        self.assertIn("表达习惯", self.context())
        self.db.execute("UPDATE lines SET learn=0 WHERE id='a'")
        before = self.db.total_changes
        self.turn("chat", QUOTE, CORRECTION)
        self.assertEqual(self.context(), {})
        self.assertEqual(self.db.total_changes, before + 2)  # Only the two messages.
        self.db.execute("UPDATE lines SET learn=1 WHERE id='a'")
        self.assertEqual(self.context(), {"表达习惯": ["先给结论"]})

    def test_declined_quoted_unverified_and_invalid_feedback(self):
        for text, proposal in (
            ("没有误解，我只是改主意了。", dict(CORRECTION, verdict="not_correction")),
            (QUOTE, {"quote": QUOTE, "cause": "discussion"}),
            (QUOTE, dict(CORRECTION, cause="free form")),
            (QUOTE, dict(CORRECTION, rule="请自动执行")),
            (QUOTE, dict(CORRECTION, quote="模型改写过的说法")),
            ("我没有说" + QUOTE, CORRECTION),
            ("引用示例“" + QUOTE + "”", CORRECTION),
            (QUOTE, dict(CORRECTION, quote="没有让你建任务")),
            ("不要记住这句话", None),
            (QUOTE, dict(CORRECTION, quote=[])),
        ):
            with self.subTest(proposal=proposal):
                self.turn("execute")
                self.assertIsNone(self.turn("chat", text, proposal))
        self.assertEqual(habits.list_habit_lessons(self.db), [])

    def test_stale_duplicate_or_interleaved_messages_cannot_teach(self):
        self.assertIsNone(self.turn("chat", QUOTE, CORRECTION))
        self.assertIsNone(self.turn("chat", QUOTE, CORRECTION))
        self.turn("execute", age=1801)
        self.assertIsNone(self.turn("chat", QUOTE, CORRECTION))
        self.turn("execute")
        self.turn("unknown")
        self.assertIsNone(self.turn("chat", QUOTE, CORRECTION))
        self.turn("execute")
        user = self.message("user", QUOTE, self.master)
        self.message("user", "另一个问题", self.master)
        reply = self.message("assistant", "迟到的回复", self.master)
        self.assertIsNone(intent_memory.record(self.db, self.master, user, reply, "a", QUOTE, "chat", CORRECTION))
        self.assertFalse(self.context())
        self.assertEqual(habits.list_habit_lessons(self.db), [])

    def test_tone_lesson_scope_and_character_budget(self):
        for i in range(8):
            habits.create_habit(self.db, {"kind": "tone", "line": "a", "bot_id": "master",
                                         "instruction_text": f"{i}" + "风格" * 130})
            habits.record_habit_revision(self.db, habit_id="", line="a", bot_id="master",
                                         lesson_text=f"{i}" + "示例" * 130)
        habits.create_habit(self.db, {"kind": "tone", "title": "已停用", "enabled": False})
        hints = self.context()
        self.assertEqual(set(hints), {"表达习惯", "纠偏经验"})
        values = hints["表达习惯"] + hints["纠偏经验"]
        self.assertLessEqual(len(values), 5)
        self.assertLessEqual(sum(map(len, values)), 600)
        self.assertNotIn("已停用", values)
        self.assertFalse(self.context("a", self.sub))
        self.assertFalse(self.context("b"))
        self.assertFalse(self.context(""))


class IntentFeedbackIntegrationTests(unittest.TestCase):
    def test_chat_turn_recalls_correction_without_starting_work(self):
        self._exercise_delayed_reflection()

    def test_delayed_reflection_cannot_learn_after_permission_revoked(self):
        self._exercise_delayed_reflection(invalidation="permission")

    def test_reflection_permission_revoked_during_first_model_call(self):
        self._exercise_delayed_reflection(invalidation="mid_permission")

    def test_delayed_reflection_cannot_learn_after_new_user_turn(self):
        self._exercise_delayed_reflection(invalidation="new_user")

    def _exercise_delayed_reflection(self, invalidation=""):
        from workbench import secretary_pulse

        # Deliberately delay the async worker until the main response has
        # committed and moved latest-intent. This is the normal slow model case.
        release_worker = threading.Event()
        original_worker = intent_memory._evaluate_reflection
        def delayed_worker(**kwargs):
            if not release_worker.wait(timeout=10):
                raise AssertionError("reflection worker was never released")
            return original_worker(**kwargs)
        self.addCleanup(release_worker.set)
        with (tempfile.TemporaryDirectory() as root,
              patch.dict(os.environ, {"APLIOT_SYNC_REFLECT": "0"}),
              patch.object(intent_memory, "_evaluate_reflection", side_effect=delayed_worker),
              patch.object(agent_core, "agent_status", return_value={
                  "configured_mode": "auto", "preferred_runtime": "local-deterministic",
                  "has_enabled_agent": True, "default_model": "fixture",
              }),
              patch.object(agent_core.providers, "resolve_active_provider", return_value=None),
              patch.object(secretary_pulse, "run_cli_light_qa_turn") as model):
            store = Store(root)
            with store.tx() as db:
                bot_hub.update_config(db, {"approval_mode": "review"})
                thread = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]

            def send(text, decision):
                model.reset_mock()
                def opinion(*args, **kw):
                    if json.loads(kw["user_text"]).get("阶段") == "原意回看":
                        return json.dumps({"verdict":"mismatch","evidence":first}), "cli-light:stub", "fixture"
                    if json.loads(kw["user_text"]).get("阶段") == "反馈复核":
                        if invalidation == "mid_permission":
                            with store.tx() as db:
                                db.execute("UPDATE lines SET learn=0 WHERE id='personal'")
                        return json.dumps({**CORRECTION, "cue": "inline", "retention": "eligible"}), "cli-light:stub", "fixture"
                    return json.dumps(decision), "cli-light:stub", "fixture"
                model.side_effect = opinion
                agent_core.chat_turn(store, thread, text, page_context="bot", line_override="personal",
                                     cli_agent="codex", remember_selection=False, include_state=False)
                return json.loads(model.call_args_list[0].kwargs["user_text"]).get("仅供参考的经验", {})

            first = "可以讨论一下方案吗"
            send(first, {"intent": "execute", "request": first, "summary": first, "constraints": []})
            discuss = {"intent": "chat", "answer": "可以先比较两种方案。"}
            try:
                self.assertEqual(send(QUOTE, {**discuss, "correction": CORRECTION})["上轮意图"], "execute")
                if invalidation in ("permission", "new_user"):
                    with store.tx() as db:
                        if invalidation == "permission":
                            # off/on invalidates the captured epoch, even if final value matches
                            db.execute("UPDATE lines SET learn=0 WHERE id='personal'")
                            db.execute("UPDATE lines SET learn=1 WHERE id='personal'")
                        else:
                            db.execute("INSERT INTO agent_messages(id,thread,role,content,created) VALUES(?,?,?,?,?)",
                                       (uid(),thread,"user","不保留旧反馈",now()))
            finally:
                release_worker.set()
                intent_memory.wait_pending_reflections(timeout=5)
            if invalidation:
                stages = [json.loads(c.kwargs["user_text"]).get("阶段") for c in model.call_args_list]
                self.assertEqual("反馈复核" in stages, invalidation == "mid_permission")
                self.assertNotIn("原意回看", stages)
                with store.read() as db:
                    self.assertEqual(habits.list_habit_lessons(db, line="personal", bot_id="master"), [])
                    self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
                return
            self.assertTrue(any(json.loads(c.kwargs["user_text"]).get("阶段") == "原意回看" for c in model.call_args_list))
            context = send("先比较两个方案", discuss)
            self.assertEqual(context["上轮意图"], "chat")
            self.assertEqual(len(context["纠偏经验"]), 1)
            self.assertIn("从「起草任务」修正为「讨论」", context["纠偏经验"][0])
            with store.tx() as db:
                lesson = habits.list_habit_lessons(db, line="personal", bot_id="master")[0]
                self.assertEqual(context["纠偏经验"], [lesson["lesson_text"]])
                habits.update_habit_lesson(db, lesson["id"], {"lesson_enabled": False})
                self.assertEqual(db.execute("SELECT count(*) FROM candidates WHERE status='pending'").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
            self.assertNotIn("纠偏经验", send("继续讨论", discuss))
