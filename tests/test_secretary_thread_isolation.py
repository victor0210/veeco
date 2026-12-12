"""Regression tests ensuring Veeco Secretary matter threads never leak into project sidebars, search, or work tracks."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from workbench import agent_core, chat_search, secretary_prep, secretary_store, work_tracks
from workbench.store import Store, confirm, create_candidate, now


class SecretaryThreadIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "data"
        self.store = Store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_matter_thread_marked_and_hidden_from_sidebar_search_and_tracks(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('line_tkp','vmeg-tkp')")
            cid = create_candidate(
                db,
                {
                    "line": "line_tkp",
                    "title": "寄样升级",
                    "body": "检查商家提审与达人统计逻辑",
                    "criteria": "给出结论",
                    "flow": "brief",
                },
            )
            confirmed = confirm(db, [{"id": cid, "version": 1}])
            task_id = confirmed[0]["id"] if confirmed else cid
            matter = secretary_store.upsert_matter(
                db,
                line="line_tkp",
                bucket="tracking",
                sub_bucket="running",
                title="寄样升级",
                digest_md="秘书已汇总寄样升级进度",
            )
            thread = secretary_prep.ensure_matter_thread(db, matter, store_root=self.root)
            tid = str(thread["id"])

            # 1. Marked as bot:thread:<tid> and still readable via get_thread()
            meta_row = db.execute("SELECT value FROM meta WHERE key=?", ("bot:thread:" + tid,)).fetchone()
            self.assertIsNotNone(meta_row)
            self.assertEqual(meta_row["value"], "1")
            fetched = agent_core.get_thread(db, tid)
            self.assertEqual(fetched["id"], tid)
            self.assertGreaterEqual(len(fetched["messages"]), 1)

            # 2. Hidden from list_threads() and ensure_thread()
            listed_ids = {t["id"] for t in agent_core.list_threads(db)}
            self.assertNotIn(tid, listed_ids)
            scoped_ids = {t["id"] for t in agent_core.list_threads(db, line="line_tkp")}
            self.assertNotIn(tid, scoped_ids)
            ensured = agent_core.ensure_thread(db, line="line_tkp", store_root=self.root)
            self.assertNotEqual(ensured["id"], tid)

            # 3. Excluded from global chat search (only the original task should match)
            search_res = chat_search.search_chats(db, "寄样升级", line="line_tkp")
            hit_kinds_ids = {(h["kind"], h["id"]) for h in search_res["items"]}
            self.assertIn(("task", task_id), hit_kinds_ids)
            self.assertNotIn(("thread", tid), hit_kinds_ids)

            # 4. Excluded from work_tracks periodic radar sweep
            work_tracks.sweep_new_sessions_in_db(db, store_root=self.root, now_ts=now() + 5)
            tr = db.execute(
                "SELECT id FROM work_tracks WHERE entity_kind='thread' AND entity_id=?",
                (tid,),
            ).fetchone()
            self.assertIsNone(tr)

    def test_legacy_unmarked_matter_thread_hidden_and_backfilled_on_store_open(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('line_core','vmeg-core')")
            matter = secretary_store.upsert_matter(
                db,
                line="line_core",
                bucket="tracking",
                sub_bucket="running",
                title="live translation",
                digest_md="秘书进度摘要",
            )
            # Simulate a pre-fix matter thread without the bot:thread:<id> meta marker
            raw_th = agent_core.create_thread(
                db,
                line="line_core",
                title="live translation",
                store_root=self.root,
                include_briefing=False,
            )
            legacy_tid = str(raw_th["id"])
            db.execute("UPDATE bot_matters SET thread_id=? WHERE id=?", (legacy_tid, matter["id"]))
            db.execute("DELETE FROM meta WHERE key=?", ("bot:thread:" + legacy_tid,))

            # Defense-in-depth: even before Store reopen, list_threads() and search_chat() exclude it
            self.assertNotIn(legacy_tid, {t["id"] for t in agent_core.list_threads(db)})
            search_res = chat_search.search_chats(db, "live translation", line="line_core")
            self.assertNotIn(legacy_tid, {h["id"] for h in search_res["items"]})

        # Reopening Store backfills meta bot:thread:<legacy_tid> = '1'
        reopened = Store(self.root)
        with reopened.read() as db:
            meta_row = db.execute("SELECT value FROM meta WHERE key=?", ("bot:thread:" + legacy_tid,)).fetchone()
            self.assertIsNotNone(meta_row)
            self.assertEqual(meta_row["value"], "1")


if __name__ == "__main__":
    unittest.main()
