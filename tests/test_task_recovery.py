"""Real WAL contention, task recovery limits and ownership fencing."""
import tempfile
import unittest
from unittest.mock import patch

from workbench import agents, store


class TaskRecoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = store.Store(tmp.name)
        with self.store.tx() as db:
            self.tid = store.create_candidate(db, {
                "line": "personal", "title": "检查恢复", "body": "检查任务恢复",
                "flow": "quick", "agent": "codex",
            })
            store.confirm(db, [{"id": self.tid, "version": 1}])
            self.job = store.claim(db, ["codex"])

    def task(self, db):
        return store.one(db, "SELECT * FROM tasks WHERE id=?", (self.tid,))

    def retry(self, db, job, error):
        store.finish(db, job, error=error)
        row = self.task(db)
        self.assertEqual(row["status"], "queued")
        self.assertGreater(row["wake"], store.now())
        self.assertIsNone(store.claim(db, ["codex"]))
        db.execute("UPDATE tasks SET wake=0 WHERE id=?", (self.tid,))
        return store.claim(db, ["codex"])

    def test_two_locks_then_expiry_resumes_and_rejects_stale_results(self):
        with self.store.tx() as db:
            job = self.retry(db, self.job, "database is locked")
            job = self.retry(db, job, "SQLITE_BUSY_SNAPSHOT")
            self.assertEqual(self.task(db)["tries"], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM observations").fetchone()[0], 0)
            db.execute("UPDATE tasks SET expires=? WHERE id=?", (store.now(), self.tid))
            fresh = store.claim(db, ["codex"])
            self.assertTrue(fresh["recovering"])
            self.assertNotEqual(fresh["lease"], job["lease"])
            self.assertEqual(fresh["stage"], job["stage"])
            self.assertEqual(self.task(db)["tries"], 1)
            for result in ({"result": {"output": "过期结果"}}, {"error": "database is locked"}):
                with self.assertRaises(store.Problem) as err:
                    store.finish(db, job, **result)
                self.assertEqual(err.exception.status, 409)
            store.finish(db, fresh, {"output": "已恢复"})
            self.assertEqual(self.task(db)["status"], "done")
            self.assertIsNone(db.execute("SELECT * FROM task_recovery").fetchone())

    def test_lock_limit_survives_restart_and_manual_resume_resets(self):
        with self.store.tx() as db:
            job = self.retry(db, self.job, "database table is locked: tasks")
            self.assertEqual(store.recover_orphaned_leases(db), 1)
            self.assertEqual(store.recover_orphaned_leases(db), 0)
            job = store.claim(db, ["codex"])
            self.assertTrue(job["recovering"])
            for _ in range(4):
                job = self.retry(db, job, "database is locked")
            store.finish(db, job, error="SQLITE_LOCKED")
            row = self.task(db)
            self.assertEqual((row["status"], row["wake"], row["tries"]), ("blocked", 0, 0))
            self.assertIn("6/6", row["reason"])
            self.assertIsNone(store.claim(db, ["codex"]))
            store.task_action(db, self.tid, "resume", {"revision": row["revision"]})
            self.assertFalse(store.claim(db, ["codex"])["recovering"])

    def test_expiry_limit_and_normal_errors_are_independent(self):
        with self.store.tx() as db:
            job = self.retry(db, self.job, "connection reset")
            for _ in range(2):
                db.execute("UPDATE tasks SET expires=0 WHERE id=?", (self.tid,))
                job = store.claim(db, ["codex"])
                self.assertEqual(self.task(db)["tries"], 2)
            job = self.retry(db, job, "database is locked")
            self.assertEqual(self.task(db)["tries"], 2)
            db.execute("UPDATE tasks SET expires=0 WHERE id=?", (self.tid,))
            self.assertIsNone(store.claim(db, ["codex"]))
            row = self.task(db)
            self.assertIn("3/3", row["reason"])
            self.assertEqual(row["status"], "blocked")

    def test_permanent_failure_takes_precedence(self):
        with self.store.tx() as db:
            store.finish(db, self.job, error="permission denied: database is locked")
            self.assertEqual(self.task(db)["status"], "blocked")
            self.assertFalse(db.execute("SELECT 1 FROM task_recovery").fetchone())

    def test_wal_writer_does_not_abort_heartbeat_or_revive_paused_task(self):
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET expires=? WHERE id=?", (store.now()+40, self.tid))
        with self.store.tx() as writer:
            # A second connection really times out trying BEGIN IMMEDIATE.
            expires = self.task(writer)["expires"]
            self.assertTrue(agents._heartbeat(self.store, self.job))
            self.assertEqual(self.task(writer)["expires"], expires)
        self.assertTrue(agents._heartbeat(self.store, self.job))
        with self.store.tx() as db:
            self.assertGreater(self.task(db)["expires"], expires)
            store.task_action(db, self.tid, "pause", {"revision": self.task(db)["revision"]})
        self.assertFalse(agents._heartbeat(self.store, self.job))
        with patch.object(agents, "run_agent") as run:
            agents._execute_claimed_job(self.store, self.job)
            run.assert_not_called()

    def test_worker_recovers_with_workspace_snapshot_and_no_duplicate_delivery(self):
        with self.store.tx() as db:
            job = self.retry(db, self.job, "database is locked")
        job["project_context"] = {"root_path": str(self.store.root), "path_exists": True}

        def run(j, heartbeat):
            with patch.object(self.store, "tx", side_effect=AssertionError("unexpected write")):
                self.assertTrue(heartbeat())
            for prompt in (agents._build_prompt(j, True, False, []),
                           agents._build_continuation_prompt(j, True, False, [], session_plan={})):
                self.assertIn("中断恢复", prompt)
                self.assertIn("existing.py", prompt)
            return {"output": "已核对并完成"}

        snap = {"head": "abc", "status_map": {"existing.py": " M"}}
        with patch.object(agents.code_changes, "capture_before_snapshot", return_value=snap), \
             patch.object(agents.code_changes, "compute_turn_changes", return_value=None), \
             patch.object(agents, "run_agent", side_effect=run) as runner, \
             patch("workbench.followup_hints.schedule_followup_hint_async"), \
             patch("workbench.agent_quota.notify_task_completed"):
            agents._execute_claimed_job(self.store, job)
            agents._execute_claimed_job(self.store, job)
            runner.assert_called_once()
        with self.store.read() as db:
            row = self.task(db)
            self.assertEqual(row["status"], "done", row["reason"])
            self.assertEqual(db.execute("SELECT count(*) FROM deliveries").fetchone()[0], 1)
