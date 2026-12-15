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

    def test_active_report_beyond_file_limit_agrees_with_workspace_and_recall(self):
        from workbench import bot_hub, secretary_pulse, secretary_scope, task_recall
        bulk = self.file.parent / "a-data"
        bulk.mkdir()
        for i in range(110):
            (bulk / str(i)).write_text("output")
        live = self.file.parent / "z-job" / "monitor" / "progress.json"
        live.parent.mkdir(parents=True)
        live.write_text(json.dumps(dict(status="running", heartbeat_at=now(), qualified=12, target=50)))
        with self.store.tx() as db:
            indexed = artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", self.tid)
            self.assertEqual(len(indexed), artifacts.MAX_SCAN_FILES)
            thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            scope = secretary_scope.TurnScope.capture(db,thread,"probe","")
            entries,_ = task_recall.recall(db,scope,[],"后台进度",self.store.root)
            self.assertEqual(entries[self.tid]["状态"],"监控中")
            self.assertEqual(entries[self.tid]["进度"],"12/50")
            result = secretary_pulse.execute_workspace_pulse(db, text="", store_root=self.store.root,
                request=secretary_pulse.WorkspaceRequest(("running","deliverables")))
            self.assertIn("监控中",result["summary_md"])
            self.assertNotIn("暂无进行中",result["summary_md"])
            self.assertEqual([c["props"]["id"] for c in result["cards"]], [self.tid])
            other = secretary_pulse.execute_workspace_pulse(db, text="", line="other", store_root=self.store.root,
                request=secretary_pulse.WorkspaceRequest(("running",)))
            self.assertNotIn("监控中",other["summary_md"])
        self.assertEqual(self.task()["background_activity"]["completed"],12)
        live.write_text(json.dumps(dict(status="failed", heartbeat_at=now())))
        self.assertNotIn("background_activity",self.task())

    def test_followup_does_not_hide_an_unindexed_worker_or_multiply_its_monitor(self):
        from workbench import store as jobs
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (self.tid,))
            jobs.event(db,self.tid,"turn_user","{}")
            db.execute("UPDATE events SET created=? WHERE task=? AND kind='turn_user'",(now()-12,self.tid))
        batch = self.file.parent / "batch"
        (batch / "monitor").mkdir(parents=True)
        paths = [batch/"progress.json", batch/"monitor"/"progress.json"]
        for file in paths:
            file.write_text(json.dumps(dict(status="running",monitor_pid=211,qualified=33,target=89,heartbeat_at=now())))
        current = self.task()
        self.assertEqual(current["status"], "running")
        self.assertEqual(len(current["background_reports"]), 1)
        activity = current["background_activity"]
        self.assertGreater(activity["updated_at"],current["background_instruction_at"])
        self.assertNotIn("monitor_pid",activity)
        self.assertEqual(activity["completed"],33)
        from workbench import task_background, secretary_pulse
        with self.store.read() as db:
            evidence = task_background.task_evidence(db, self.store.root)[self.tid]
            self.assertEqual(evidence["turn_status"], "running")
            self.assertEqual(evidence["进度"], "33/89")
            view = secretary_pulse.execute_workspace_pulse(db, text="", store_root=self.store.root,
                request=secretary_pulse.WorkspaceRequest(("running",)))
            self.assertEqual(len(view["cards"]),1)
        for state, stamp, label in [("running",now()-130,"stale"), ("failed",now(),"failed")]:
            for file in paths:
                file.write_text(json.dumps(dict(status=state,heartbeat_at=stamp,monitor_pid=211)))
            report=self.task(etag=self.etag)
            self.assertNotIn("background_activity",report)
            self.assertEqual(report["background_reports"][0]["state"],label)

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

    def test_recurring_schedule_never_appears_as_background_activity(self):
        with self.store.tx() as db:
            schedules.mutate(db, "create", dict(line="personal", title="每小时检查", instructions="检查",
                             session_kind="task", session_id=self.tid, repeat_kind="hourly"))
        self.assertNotIn("background_activity", self.task())
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT status FROM schedules WHERE session_id=?", (self.tid,)).fetchone()[0], "active")
        self.file.write_text(json.dumps(dict(status="running",heartbeat_at=now())))
        activity=self.task()["background_activity"]
        self.assertNotIn("schedule_id",activity)
        self.assertEqual(activity["artifact_id"],self.aid)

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
