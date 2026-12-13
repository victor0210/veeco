"""Cold Bot workspace requests through the GET handler, with no sockets or real profiles."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from email.message import Message
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_group, bot_hub, server
from workbench.store import Store, delete_item, digest, now


WORKSPACE = "/api/bot/v4/workspace"
GROUP = "/api/bot/group"


class SecretaryWorkspaceFirstOpen(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME": home, "CODEX_HOME": home, "PATH": ""}, clear=True))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch.object(server.browser_pool, "prune_orphan_line_slots"))
        self.enterContext(patch.object(server.providers, "sync_runtime_overrides"))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "fixture"}))
        self.store = Store(home)
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)",
                       (digest("fixture"), now() + 3600, "local-fixture", "本机桌面"))

        class Request(server.handler(self.store, local_desktop=True)):
            def __init__(self, path, *, authenticated=True, etag=""):
                self.path = path
                self.command = "GET"
                self.client_address = ("127.0.0.1", 0)
                self.headers = Message()
                if authenticated:
                    self.headers["Cookie"] = "apliot=fixture"
                if etag:
                    self.headers["If-None-Match"] = etag

            def reply(self, status, payload, mime=None, headers=None):
                self.status = status
                self.payload = json.loads(payload) if payload and isinstance(payload, bytes) else payload
                self.etag = (headers or {}).get("ETag", "")

        self.request = Request

    def get(self, path, **options):
        req = self.request(path, **options)
        req.do_GET()
        return req

    def assert_same_master(self, requests):
        with self.store.read() as db:
            self.assertTrue(bot_group.has_ready_master_member(db))
            master, = db.execute("SELECT thread_id FROM bot_group_members WHERE is_master=1").fetchall()
            thread, = db.execute("SELECT id FROM agent_threads").fetchall()
            self.assertEqual(master[0], thread[0])
            self.assertEqual(bot_hub.read_bot_thread(db)["id"], thread[0])
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())
        for response in requests:
            self.assertEqual(response.status, 200)
            member, = response.payload.get("bot_group", response.payload)["members"]
            self.assertEqual((member["id"], member["thread_id"]), ("master", thread[0]))
        return thread[0]

    def concurrent_first_open(self, paths):
        start = threading.Barrier(len(paths))

        def load(path):
            start.wait(timeout=10)
            return self.get(path)

        with ThreadPoolExecutor(max_workers=len(paths)) as pool:
            return self.assert_same_master(list(pool.map(load, paths)))

    def test_unauthenticated_request_creates_nothing(self):
        self.assertEqual(self.get(WORKSPACE, authenticated=False).status, 401)
        with self.store.read() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM bot_group_members").fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM agent_threads").fetchone())

    def test_concurrent_first_render_without_sync_persists_one_master(self):
        self.concurrent_first_open([WORKSPACE + "?sync=0"] * 8)

    def test_concurrent_rules_and_normal_workspace_share_group_thread(self):
        self.concurrent_first_open([WORKSPACE, WORKSPACE + "?rules=1", GROUP, WORKSPACE + "?sync=0"] * 2)

    def test_existing_thread_without_member_is_reused(self):
        with self.store.tx() as db:
            old = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            self.assertIsNone(db.execute("SELECT 1 FROM bot_group_members").fetchone())
        self.assertEqual(self.assert_same_master([self.get(WORKSPACE)]), old)

    def test_deleted_thread_is_repaired_before_reading_the_workspace(self):
        with self.store.tx() as db:
            old = bot_group.ensure_master_member(db, store_root=self.store.root)["thread_id"]
            delete_item(db, "thread", old)
        self.assertNotEqual(self.concurrent_first_open([WORKSPACE + "?sync=0"] * 4), old)

    def test_warm_reads_and_conditional_requests_need_no_lazy_writes(self):
        first = self.get(WORKSPACE)
        self.assert_same_master([first])
        self.assertTrue(first.etag)
        read = self.store.read

        @contextmanager
        def readonly():
            with read() as db:
                db.execute("PRAGMA query_only=ON")
                yield db

        with (patch.object(self.store, "read", readonly),
              patch.object(self.store, "tx", side_effect=AssertionError("unexpected write transaction")),
              patch.object(bot_group, "ensure_master_member", side_effect=AssertionError("lazy write"))):
            self.assertEqual(self.get(WORKSPACE, etag=first.etag).status, 304)
            # Search bypasses the workspace cache and exercises read-only rendering.
            self.assert_same_master([self.get(WORKSPACE + "?q=search")])
