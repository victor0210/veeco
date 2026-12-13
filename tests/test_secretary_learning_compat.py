"""Old SQLite shapes, direct legacy writes and current secretary turns on synthetic data."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_hub, line_context, line_routing, secretary_store as habits
from workbench.store import Store, delete_item, now


# Both tables predate per-Bot settings. Later v5 clients added bot_id independently.
LEGACY = """
PRAGMA user_version=5;
CREATE TABLE bot_habits(
    id TEXT PRIMARY KEY, line TEXT DEFAULT '', kind TEXT DEFAULT 'tone', title TEXT DEFAULT '',
    match_json TEXT DEFAULT '{}', instruction_text TEXT DEFAULT '', origin TEXT DEFAULT 'user_explicit',
    hit_count INTEGER DEFAULT 0, enabled INTEGER DEFAULT 1, created_at INTEGER, updated_at INTEGER
);
CREATE TABLE bot_habit_revisions(
    id TEXT PRIMARY KEY, habit_id TEXT DEFAULT '', target_kind TEXT DEFAULT 'habit',
    line TEXT DEFAULT '', op TEXT DEFAULT 'edit', source_origin TEXT DEFAULT 'user_explicit',
    before_json TEXT DEFAULT '{}', after_json TEXT DEFAULT '{}', reason TEXT DEFAULT '',
    lesson_text TEXT DEFAULT '', prevent_pattern TEXT DEFAULT '', lesson_enabled INTEGER DEFAULT 1,
    created_at INTEGER
);
"""


def chat(**fields):
    return {"intent": "chat", "answer": "只讨论移动端。", **fields}


class SecretaryLearningCompat(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = self.home / "work"
        self.root.mkdir()
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(self.home), "CODEX_HOME": str(self.home), "PATH": "",
            "APLIOT_AGENT_MODE": "local", "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        }, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "fixture"}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))

    def open_store(self):
        self.store = Store(self.home)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('alpha','甲组')")
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.home)["id"]

    def bind(self, path):
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "alpha", "root_path": str(path)})

    def send(self, text, decision, vote=None):
        calls = []

        def respond(**req):
            payload = json.loads(req["user_text"])
            calls.append(payload)
            if payload.get("阶段") == "反馈复核":
                return json.dumps(vote)
            if payload.get("阶段") == "原意回看":
                return json.dumps({"verdict": "mismatch", "evidence": "不要查询正在运行的任务"})
            return json.dumps(decision)

        agent_core.chat_turn(self.store, self.thread, text, line_override="alpha", page_context="bot",
                             cli_agent="codex", cli_qa_runner_fn=respond, remember_selection=False,
                             include_state=False)
        self.assertTrue(calls)
        if decision.get("feedback") == "correction":
            self.assertEqual([c.get("阶段") for c in calls[1:]], ["反馈复核", "原意回看"])
        return calls[0].get("仅供参考的经验", {})

    def correct(self, cue="scope"):
        self.send("请讨论移动端，不要查询正在运行的任务。", {"intent": "workspace", "slots": ["running"]})
        text = "我原本只想讨论移动端，没让你查进度。"
        self.send(text, chat(feedback="correction"),
                  {"retention":"eligible","verdict": "explicit_correction", "quote": text, "cause": "scope", "cue": cue})

    def active(self):
        with self.store.read() as db:
            return habits.list_habit_lessons(db, bot_id="master", line="alpha", enabled_only=True)

    def assert_no_old_lesson(self):
        self.assertFalse(self.active())
        # An older client reads the original flag directly, without lifecycle joins.
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertIsNone(db.execute("""SELECT 1 FROM bot_habit_revisions WHERE bot_id='master'
                AND line='alpha' AND target_kind='intent' AND lesson_enabled=1""").fetchone())

    def use(self):
        self.open_store()
        self.correct()
        self.assertTrue(self.send("再讨论移动端。", chat(used_lesson=1))["纠偏经验"])
        row, = self.active()
        self.assertEqual(row["learning"]["applied"], 1)
        return row

    def accept(self):
        text = "这次你准确理解了我的意思。"
        return self.send(text, chat(feedback="accepted"), {"retention":"eligible","verdict": "accepted", "quote": text})

    def test_pre_bot_tables_upgrade_and_reopen_without_data_loss(self):
        for first in (None, "bot_habits", "bot_habit_revisions"):
            with self.subTest(first=first):
                path = self.home / (first or "neither")
                path.mkdir()
                with closing(sqlite3.connect(path / "workbench.sqlite3")) as db, db:
                    db.executescript(LEGACY)
                    if first:
                        db.execute(f"ALTER TABLE {first} ADD COLUMN bot_id TEXT NOT NULL DEFAULT ''")
                    db.execute("INSERT INTO bot_habits(id,title,hit_count,created_at,updated_at) "
                               "VALUES('old','简要',3,10,10)")
                    db.execute("INSERT INTO bot_habit_revisions(id,habit_id,lesson_text,lesson_enabled,created_at) "
                               "VALUES('rev','old','先给结论',0,12)")
                store = Store(path)
                with closing(sqlite3.connect(store.path)) as db, db:
                    db.execute("UPDATE bot_habit_revisions SET reason='旧端备注' WHERE id='rev'")
                with Store(path).read() as db:
                    self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
                    self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                    self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
                    tone = db.execute("SELECT bot_id,title,hit_count FROM bot_habits WHERE id='old'").fetchone()
                    item = db.execute("SELECT bot_id,habit_id,lesson_text,lesson_enabled,reason "
                                      "FROM bot_habit_revisions WHERE id='rev'").fetchone()
                    self.assertEqual(tuple(tone), ("", "简要", 3))
                    self.assertEqual(tuple(item), ("", "old", "先给结论", 0, "旧端备注"))

    def test_old_intent_survives_reopen_but_not_rebinding(self):
        with closing(sqlite3.connect(self.home / "workbench.sqlite3")) as db, db:
            db.executescript(LEGACY + """
                ALTER TABLE bot_habit_revisions ADD COLUMN bot_id TEXT NOT NULL DEFAULT '';
                CREATE TABLE lines(id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL,
                                   share INTEGER DEFAULT 0,learn INTEGER DEFAULT 1);
                INSERT INTO lines(id,name) VALUES('alpha','甲组');
                INSERT INTO bot_habit_revisions(id,line,bot_id,target_kind,source_origin,op,
                                                prevent_pattern,lesson_text,lesson_enabled,created_at)
                VALUES('a','alpha','master','intent','auto_learned','correct','intent:scope','旧项目约定',1,20),
                      ('b','alpha','master','intent','auto_learned','correct','intent:other','已停用',0,21);
            """ + line_context.SCHEMA)
            db.execute("INSERT INTO line_contexts(line,root_path) VALUES('alpha',?)", (str(self.root),))
        self.open_store()
        self.open_store()
        self.assertEqual(self.send("新讨论。", chat())["纠偏经验"], ["旧项目约定"])
        other = self.home / "other"
        other.mkdir()
        self.bind(other)
        self.open_store()
        self.assertNotIn("纠偏经验", self.send("继续讨论。", chat()))
        self.assert_no_old_lesson()

    def legacy_change(self, toggle):
        before = self.use()
        self.accept()
        self.send("继续讨论移动端。", chat(used_lesson=1))
        current, = self.active()
        self.assertEqual((current["learning"]["applied"], current["learning"]["accepted"]), (2, 1))
        with closing(sqlite3.connect(self.store.path)) as db, db:
            # The old client knew only these three columns and no lifecycle table.
            text = before["lesson_text"] if toggle else "人工编辑的新说明"
            for enabled in ((0, 1) if toggle else (1,)):
                db.execute("UPDATE bot_habit_revisions SET lesson_enabled=?,lesson_text=?,reason=? WHERE id=?",
                           (enabled, text, before["reason"], before["id"]))
        self.open_store()
        self.assertEqual(self.accept()["纠偏经验"], [text])
        row, = self.active()
        status = row["learning"]
        self.assertGreater(status["revision"], before["learning"]["revision"])
        self.assertEqual(status["phase"], "manual")
        self.assertEqual((status["applied"], status["accepted"], status["rejected"]), (0, 0, 0))

    def test_old_text_edit_cannot_inherit_credit(self):
        self.legacy_change(False)

    def test_old_off_on_cycle_retires_the_previous_application(self):
        self.legacy_change(True)

    def changed_directory(self, mode):
        self.open_store()
        if mode != "first":
            self.bind(self.root)
        self.correct()
        lesson, = self.active()
        with self.store.tx() as db:
            habits.update_habit_lesson(db, lesson["id"], {"lesson_text": "仅旧目录适用"})
            habits.create_habit(db, {"kind": "tone", "line": "alpha", "bot_id": "master",
                                     "instruction_text": "请简要回答"})
        self.assertEqual(self.send("确认原先的范围。", chat())["纠偏经验"], ["仅旧目录适用"])
        if mode == "replace":
            self.root.rename(self.home / "previous")
            self.root.mkdir()
        elif mode == "first":
            self.bind(self.root)
        else:
            new = self.home / "new"
            new.mkdir()
            self.bind(new)
        with self.store.tx() as db:
            self.thread = bot_hub.new_bot_thread(db, store_root=self.home)["id"]
        hints = self.send("看下当前项目。", chat())
        self.assertEqual(hints.get("表达习惯"), ["请简要回答"])
        self.assertNotIn("纠偏经验", hints)
        self.assert_no_old_lesson()

    def test_first_binding_ends_unbound_directory_lessons(self):
        self.changed_directory("first")

    def test_changing_directory_keeps_tone_only(self):
        self.changed_directory("change")

    def test_replaced_directory_at_same_path_in_new_conversation(self):
        self.changed_directory("replace")

    def test_global_inspection_after_directory_replacement_does_not_mix_old_advice(self):
        self.open_store()
        self.bind(self.root)
        self.correct()
        lesson, = self.active()
        with self.store.tx() as db:
            habits.update_habit_lesson(db, lesson["id"], {"lesson_text": "仅旧目录适用"})
            self.thread = bot_hub.new_bot_thread(db, store_root=self.home)["id"]
        self.root.rename(self.home / "previous")
        self.root.mkdir()
        (self.root / "dashboard.js").write_text("function renderMessage(){ return 'NEW_DIRECTORY'; }")
        calls = []

        def inspect(**req):
            payload = json.loads(req["user_text"])
            calls.append(payload)
            if payload.get("只读结果"):
                return json.dumps(chat())
            return json.dumps({"intent": "inspect", "relation": "new", "project": "甲组", "path": "dashboard.js"})

        agent_core.chat_turn(self.store, self.thread, "查看甲组 dashboard.js 的消息渲染逻辑。", line_override="",
                             page_context="bot", cli_agent="codex", cli_qa_runner_fn=inspect,
                             remember_selection=False, include_state=False)
        self.assertIn("NEW_DIRECTORY", str(calls[-1].get("只读结果")))
        for payload in calls:
            self.assertNotIn("仅旧目录适用", payload.get("仅供参考的经验", {}).get("纠偏经验", []))

    def test_stopped_cause_cannot_be_relearned_by_changing_cue(self):
        self.open_store()
        self.correct()
        row, = self.active()
        with self.store.tx() as db:
            habits.update_habit_lesson(db, row["id"], {"lesson_enabled": False})
        for cue in ("other", "exclusion"):
            with self.subTest(cue=cue):
                self.correct(cue)
                self.assert_no_old_lesson()
                self.assertNotIn("纠偏经验", self.send("接着讨论。", chat()))

    def test_expired_lesson_needs_new_correction_for_another_trial(self):
        row = self.use()
        with self.store.tx() as db:
            db.execute("UPDATE secretary_adaptations SET expires=? WHERE lesson=?", (now()-1, row["id"]))
        self.assertFalse(self.active())
        self.assertNotIn("纠偏经验", self.send("先只讨论。", chat()))
        self.assert_no_old_lesson()
        self.correct()
        fresh, = self.active()
        state = fresh["learning"]
        self.assertEqual(state["phase"], "trial")
        self.assertEqual((state["observations"], state["applied"], state["accepted"], state["rejected"]),
                         (1, 0, 0, 0))
        self.assertEqual(self.send("继续讨论。", chat())["纠偏经验"], [fresh["lesson_text"]])

    def test_delete_thread_drops_diagnostics_and_receipts_but_keeps_statistics(self):
        self.use()
        self.accept()
        key = "secretary:last_intent:" + self.thread
        with self.store.tx() as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM meta WHERE key=?", (key,)).fetchone())
            self.assertEqual(db.execute("SELECT feedback FROM secretary_applications").fetchone()[0], "accepted")
            delete_item(db, "thread", self.thread)
        with Store(self.home).read() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?", (key,)).fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM secretary_turns").fetchone())
            self.assertFalse(db.execute("SELECT 1 FROM secretary_applications").fetchone())
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        row, = self.active()
        self.assertEqual((row["learning"]["applied"], row["learning"]["accepted"]), (1, 1))
