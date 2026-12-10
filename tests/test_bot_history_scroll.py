"""Unit tests for continuous Bot session history pagination, ownership backfill, and cursor fallback."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from workbench import bot_group, bot_hub, secretary_prep, secretary_store
from workbench.store import Store, now, uid


def _add_msg(db, thread_id: str, role: str, content: str, created: int, runtime: str = "") -> str:
    mid = uid()
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (mid, thread_id, role, content, runtime, "", "[]", "[]", created),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (created, thread_id))
    return mid


class BotHistoryScrollTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="veeco-bot-hist-")
        self.root = Path(self.tmp.name) / "data"
        self.store = Store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_master_history_pagination_and_excludes_empty_and_matter_threads(self) -> None:
        with self.store.tx() as db:
            ts = now() - 1000
            # Session 1 (oldest, 4 messages)
            th1 = bot_hub.new_bot_thread(db, store_root=self.root)
            for i in range(4):
                _add_msg(db, str(th1["id"]), "user" if i % 2 == 0 else "assistant", f"S1-M{i}", ts + i * 5)

            # Empty intermediate thread (must be excluded from history)
            _empty_th = bot_hub.new_bot_thread(db, store_root=self.root)

            # Session 2 (6 messages)
            th2 = bot_hub.new_bot_thread(db, store_root=self.root)
            for i in range(6):
                _add_msg(db, str(th2["id"]), "user" if i % 2 == 0 else "assistant", f"S2-M{i}", ts + 100 + i * 5)

            # Matter thread (must be excluded from master chat history)
            matter = secretary_store.upsert_matter(
                db,
                line="personal",
                bucket="tracking",
                sub_bucket="running",
                title="关联事项",
                digest_md="摘要",
            )
            m_th = secretary_prep.ensure_matter_thread(db, matter, store_root=self.root)
            _add_msg(db, str(m_th["id"]), "user", "事项内讨论", ts + 150)

            # Active new session (session 3, fresh empty)
            th3 = bot_hub.new_bot_thread(db, store_root=self.root)
            active_tid = str(th3["id"])

            meta = bot_hub.read_bot_thread_history_meta(db, member_id="master", active_thread_id=active_tid)
            self.assertEqual(meta, {"has_more": True, "total_sessions": 2})

            # Page 1: limit=4 should return last 4 messages of S2 with partial_top=True
            p1 = bot_hub.read_bot_thread_history(db, member_id="master", active_thread_id=active_tid, limit=4)
            self.assertTrue(p1["has_more"])
            self.assertEqual(p1["total_sessions"], 2)
            self.assertEqual(len(p1["sessions"]), 1)
            self.assertEqual(p1["sessions"][0]["thread_id"], str(th2["id"]))
            self.assertTrue(p1["sessions"][0]["partial_top"])
            self.assertEqual([m["content"] for m in p1["sessions"][0]["messages"]], ["S2-M2", "S2-M3", "S2-M4", "S2-M5"])

            # Page 2: using next_cursor should fetch remaining 2 of S2 + last 2 of S1
            cur1 = p1["next_cursor"]
            self.assertIsNotNone(cur1)
            p2 = bot_hub.read_bot_thread_history(
                db,
                member_id="master",
                active_thread_id=active_tid,
                before_thread_id=cur1["before_thread_id"],
                before_msg_created=cur1["before_msg_created"],
                before_msg_rowid=cur1["before_msg_rowid"],
                limit=4,
            )
            self.assertTrue(p2["has_more"])
            self.assertEqual([s["thread_id"] for s in p2["sessions"]], [str(th1["id"]), str(th2["id"])])
            self.assertEqual([m["content"] for m in p2["sessions"][0]["messages"]], ["S1-M2", "S1-M3"])
            self.assertTrue(p2["sessions"][0]["partial_top"])
            self.assertEqual([m["content"] for m in p2["sessions"][1]["messages"]], ["S2-M0", "S2-M1"])
            self.assertFalse(p2["sessions"][1]["partial_top"])

            # Page 3: remaining 2 of S1, has_more becomes False
            cur2 = p2["next_cursor"]
            self.assertIsNotNone(cur2)
            p3 = bot_hub.read_bot_thread_history(
                db,
                member_id="master",
                active_thread_id=active_tid,
                before_thread_id=cur2["before_thread_id"],
                before_msg_created=cur2["before_msg_created"],
                before_msg_rowid=cur2["before_msg_rowid"],
                limit=10,
            )
            self.assertFalse(p3["has_more"])
            self.assertIsNone(p3["next_cursor"])
            self.assertEqual(len(p3["sessions"]), 1)
            self.assertEqual([m["content"] for m in p3["sessions"][0]["messages"]], ["S1-M0", "S1-M1"])

    def test_renamed_sub_bot_retains_legacy_history_after_new_session(self) -> None:
        with self.store.tx() as db:
            ts = now() - 500
            sub = bot_group.create_member(
                db,
                {"name": "Tiki", "shape": "cloud", "color": "green", "line": "", "ctx_mode": "rw"},
                store_root=self.root,
            )
            sub_id = str(sub["id"])
            old_tid = str(sub["thread_id"])
            _add_msg(db, old_tid, "user", "改名前的历史提问", ts)
            _add_msg(db, old_tid, "assistant", "改名前的历史回复", ts + 2)

            # Simulate legacy thread created before bot:thread_member:<tid> existed
            db.execute("DELETE FROM meta WHERE key=?", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + old_tid,))

            # Rename sub-bot, then open a new session
            bot_group.update_member(db, sub_id, {"name": "Tiki Pro"}, store_root=self.root)
            new_th = bot_group.new_member_thread(db, sub_id, store_root=self.root)
            new_tid = str(new_th["id"])

            # Old thread must still appear in sub-bot history (and NOT leak into master)
            sub_hist = bot_hub.read_bot_thread_history(db, member_id=sub_id, active_thread_id=new_tid, limit=20)
            self.assertEqual(sub_hist["total_sessions"], 1)
            self.assertEqual(sub_hist["sessions"][0]["thread_id"], old_tid)
            self.assertIn("改名前的历史提问", [m["content"] for m in sub_hist["sessions"][0]["messages"]])

            master_hist = bot_hub.read_bot_thread_history(db, member_id="master", active_thread_id="", limit=20)
            self.assertNotIn(old_tid, [s["thread_id"] for s in master_hist["sessions"]])

    def test_missing_before_thread_cursor_falls_back_gracefully(self) -> None:
        with self.store.tx() as db:
            ts = now() - 400
            th1 = bot_hub.new_bot_thread(db, store_root=self.root)
            _add_msg(db, str(th1["id"]), "user", "早期历史消息", ts)
            _add_msg(db, str(th1["id"]), "assistant", "早期历史回复", ts + 3)

            # Create an empty thread (excluded from hist_threads) and use it as before_thread_id cursor
            empty_th = bot_hub.new_bot_thread(db, store_root=self.root)
            active_th = bot_hub.new_bot_thread(db, store_root=self.root)

            res = bot_hub.read_bot_thread_history(
                db,
                member_id="master",
                active_thread_id=str(active_th["id"]),
                before_thread_id=str(empty_th["id"]),
                limit=20,
            )
            self.assertEqual(res["total_sessions"], 1)
            self.assertEqual(len(res["sessions"]), 1)
            self.assertEqual(res["sessions"][0]["thread_id"], str(th1["id"]))


if __name__ == "__main__":
    unittest.main()
