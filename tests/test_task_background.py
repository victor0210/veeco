"""Exercise task activity via the authenticated API, including the state ETag cache."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib import request

from workbench import agents, artifacts, schedules, secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


class BackgroundActivityTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bg-test"), now() + 60))
            self.tid = create_candidate(db, dict(line="personal", title="分组采集", body="示例数据", flow="build"))
            confirm(db, [{"id": self.tid, "version": 1}])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (self.tid,))
            db.execute("INSERT INTO deliveries VALUES(?,?,?,?)", (self.tid, "监控中，每 30 秒检查", "", now()))
            self.file = artifacts.task_workspace(self.store.root, "personal", self.tid) / "sample-progress.json"
            self.file.write_text('{"completed":1}')
            self.aid = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", self.tid)[0]["id"]
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}/api/"
        self.client = request.build_opener(request.HTTPCookieProcessor())
        with self.client.open(request.Request(self.url + "pair", data=b'{"code":"bg-test","device":"test"}',
                                              headers={"Content-Type": "application/json"}), timeout=5):
            pass

    def task(self, path="state?lite=1", etag=""):
        headers = {"If-None-Match": etag} if etag else {}
        with self.client.open(request.Request(self.url + path, headers=headers), timeout=5) as res:
            self.etag = res.headers.get("ETag")
            obj = json.load(res)
        if path.startswith("task/"):
            return obj
        return next(t for t in obj["tasks"] if t["id"] == self.tid)

    def test_heartbeat_refresh_termination_and_scope(self):
        old = self.task()
        self.assertNotIn("background_activity", old)
        self.file.write_text(json.dumps(dict(status="running", heartbeat_at=now(), private="do not forward")))
        active = self.task(etag=self.etag)
        bg = active["background_activity"]
        self.assertEqual(bg["artifact_id"], self.aid)
        self.assertNotIn("private", bg)
        self.assertEqual(self.task("task/" + self.tid)["background_activity"], bg)
        self.assertEqual(self.task("state?scope=mobile&lite=1")["background_activity"], bg)
        self.task()
        self.file.write_text(json.dumps(dict(status="done", heartbeat_at=now())))
        ended = self.task(etag=self.etag)
        self.assertNotIn("background_activity", ended)
        self.assertEqual((ended["status"], ended["revision"]), ("done", old["revision"]))
        for beat in (now() - 100, now() + 200):
            self.file.write_text(json.dumps(dict(status="running", heartbeat_at=beat)))
            self.assertNotIn("background_activity", self.task())
        other = Path(self.store.root) / "other.json"
        other.write_text(json.dumps(dict(status="running", heartbeat_at=now())))
        self.file.unlink()
        self.file.symlink_to(other)
        self.assertNotIn("background_activity", self.task())

    def test_legacy_progress_after_delivery_and_expiry(self):
        with self.store.tx() as db:
            db.execute("UPDATE deliveries SET created=created-60 WHERE task=?", (self.tid,))
            db.execute("UPDATE task_artifacts SET updated=updated-60 WHERE task=?", (self.tid,))
        self.file.write_text('{"completed":2,"total":15}')
        activity = self.task()["background_activity"]
        self.assertEqual(activity["artifact_id"], self.aid)
        self.assertEqual((activity["completed"], activity["total"]), (2, 15))
        os.utime(self.file, (now()-120, now()-120))
        self.assertNotIn("background_activity", self.task(etag=self.etag))

    def test_long_running_unpinned_matter_survives_archive_limit(self):
        with self.store.tx() as db:
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            mat = secretary_store.find_matter_by_link(db, "task", self.tid)
            db.execute("UPDATE bot_matters SET bucket='archived', sub_bucket='done', updated_at=1 WHERE id=?",
                       (mat["id"],))
            for index in range(121):
                secretary_store.upsert_matter(db, source_fingerprint=f"manual:history-{index}", line="personal",
                                              title=f"历史事项 {index}", bucket="archived", sub_bucket="done",
                                              digest_md="结束")

            def archived_ids():
                ws = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=False)
                return {m["id"] for m in ws["archived_matters"]}

            self.assertNotIn(mat["id"], archived_ids())
            self.file.write_text(json.dumps(dict(status="running", heartbeat_at=now())))
            self.assertIn(mat["id"], archived_ids())
            self.file.write_text('{"status":"failed"}')
            self.assertNotIn(mat["id"], archived_ids())

    def test_recurring_schedule_pause(self):
        with self.store.tx() as db:
            schedules.mutate(db, "create", dict(line="personal", title="每小时检查", instructions="检查",
                             session_kind="task", session_id=self.tid, repeat_kind="hourly"))
        bg = self.task()["background_activity"]
        self.assertGreater(bg["next_run_at"], 0)
        with self.store.tx() as db:
            db.execute("UPDATE schedules SET status='paused' WHERE id=?", (bg["schedule_id"],))
        self.assertNotIn("background_activity", self.task())

    @unittest.skipUnless(hasattr(os, "killpg"), "POSIX process groups")
    def test_live_child_after_leader_exits(self):
        # Run the real one-shot executor with a local stand-in CLI and a real POSIX child.
        runner = self.store.root / "test-runner"
        runner.write_text("#!/bin/sh\nsleep 2 </dev/null >/dev/null 2>&1 &\necho ready\n")
        runner.chmod(0o700)
        job = dict(id=self.tid, line="personal", runner="codex", title="测试", body="示例任务",
                   phase="实现", stage=0, flow="build", criteria="输出进度", previous=[], materials=[],
                   notes=[], shared=[], workspace_dir=str(self.file.parent), _store_root=str(self.store.root))
        with patch.dict(os.environ, {"APLIOT_CODEX_APP_SERVER": "0", "APLIOT_CODEX_BIN": str(runner),
                                     "APLIOT_CODEX_PROVIDER": "openai", "CODEX_HOME": str(self.store.root)}), \
             patch.object(agents, "exec_mode", return_value="full"):
            self.assertIn("ready", agents.run_agent(job, lambda: True)["output"])
        self.assertEqual(self.task()["background_activity"]["process_groups"], 1)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            time.sleep(.2)
            if "background_activity" not in self.task():
                return
        self.fail("Exited process group remained visible")
