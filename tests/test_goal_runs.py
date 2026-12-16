"""Tests for per-node cadence runs and salted cross-batch identity ledger."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import artifacts, goal_journey as gj, goal_repeat, goal_runs, goals_plans as gp
from workbench.store import Problem, Store, digest, now


class GoalLedgerAndRepeatTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "APLIOT_ARTIFACTS_DIR": ""})
        env.start()
        self.addCleanup(env.stop)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = Store(td.name)

    def _csv_artifact(self, db, gid, node_id, filename, csv_text, *, line="personal"):
        g = gp.get_goal_detail(db, gid)
        tid = g["tasks"][0]["id"]
        db.execute("UPDATE tasks SET status='done' WHERE id=?", (tid,))
        path = artifacts.task_workspace(self.store.root, line, tid) / filename
        path.write_text(csv_text, encoding="utf-8")
        artifacts.scan_and_sync_artifacts(db, self.store.root, line, tid)
        files = gj.detail(db, gid)["files"]
        return next(f["id"] for f in files if f["name"] == filename)

    def test_salt_lifecycle_namespace_chunking_cap_and_excluded_upgrade(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Salt & Ledger", "brief": "Test ledger",
            })["goal"]
            gid = g["id"]
            salt = goal_runs.get_salt(db, gid)
            self.assertEqual(len(salt), 32)
            # Namespace isolation: same literal string under 'c' vs 'i' hashes differently.
            hc = goal_runs.hash_identity(salt, "c", "alex@example.com")
            hi = goal_runs.hash_identity(salt, "i", "alex@example.com")
            self.assertNotEqual(hc, hi)

            # Chunked lookup (>400 hashes) & current_run_key exclusion & line isolation.
            entries = [(goal_runs.hash_identity(salt, "i", f"id_{k}"), "contacted") for k in range(450)]
            goal_runs.commit_ledger(db, gid, "personal", "m9", "b1", entries)
            probe = [e[0] for e in entries]
            hits_other_run = goal_runs.check_ledger(db, gid, "personal", probe, current_run_key="b2")
            self.assertEqual(len(hits_other_run), 450)
            hits_same_run = goal_runs.check_ledger(db, gid, "personal", probe, current_run_key="b1")
            self.assertEqual(len(hits_same_run), 0)
            self.assertEqual(goal_runs.check_ledger(db, gid, "other_line", probe), {})

            # Excluded upgrade works and never downgrades back to contacted.
            goal_runs.commit_ledger(db, gid, "personal", "m9", "b2", [(entries[0][0], "excluded")])
            self.assertEqual(goal_runs.check_ledger(db, gid, "personal", [entries[0][0]])[entries[0][0]]["status"], "excluded")
            goal_runs.commit_ledger(db, gid, "personal", "m9", "b3", [(entries[0][0], "contacted")])
            self.assertEqual(goal_runs.check_ledger(db, gid, "personal", [entries[0][0]])[entries[0][0]]["status"], "excluded")

            # Cap guard raises Problem instead of truncating.
            with patch.object(goal_runs, "MAX_IDENTITY_ROWS", 452):
                with self.assertRaises(Problem):
                    goal_runs.commit_ledger(db, gid, "personal", "m9", "b4", [
                        (goal_runs.hash_identity(salt, "i", f"new_{k}"), "contacted") for k in range(5)
                    ])

            # Deleting goal removes salt and cascades ledger.
            gp.goal_action(db, {"id": gid, "action": "delete", "revision": g["revision"]})
            self.assertEqual(goal_runs.get_salt(db, gid), "")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM goal_identity_index WHERE goal=?", (gid,)).fetchone()[0], 0)

    def test_dry_run_vs_commit_ledger_and_legacy_detail_compat(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Two Batch CSV", "brief": "Check cross-batch ledger",
                "phases": [{"id": "p1", "title": "Collect"}],
                "milestones": [{"id": "m1", "phase_id": "p1", "title": "Outreach", "deps": [], "owner_type": "agent", "risk": "low"}],
                "criteria": [{"id": "c1", "text": "Count unique", "kind": "human", "verifier": "CSV", "anti_proxy": "No dups"}],
            })["goal"]
            gid = g["id"]
            gp.goal_action(db, {"id": gid, "action": "finalize", "revision": g["revision"]})
            g = gp.get_goal_detail(db, gid)
            csv1 = "id,email,ok,sent,optout\nu1,a@ex.com,yes,yes,no\nu2,b@ex.com,yes,yes,no\n"
            aid1 = self._csv_artifact(db, gid, "m1", "b1.csv", csv1)
            # Simulate an older trial report saved without "ledger" key.
            _, _, fp = gj._plan(db, gid)
            old_rep = {"status": "checked", "advice": "legacy_run", "checks": [], "measure": {"sha": digest(csv1)}}
            db.execute(
                "INSERT INTO goal_trials(goal,line,request,fingerprint,phase,revision,created,report) VALUES(?,?,?,?,?,?,?,?)",
                (gid, "personal", "legacy_req", fp, "", g["revision"], now(), json.dumps(old_rep)),
            )

        rule_base = {
            "identity": "id", "contact": "email", "eligible": "ok", "eligible_yes": "yes",
            "contacted": "sent", "contacted_yes": "yes", "excluded": "optout", "excluded_yes": "yes",
            "repeat_policy": "once", "minimum": 0,
        }
        # 1. Dry-run (commit_ledger=False) must NOT write to goal_identity_index.
        with self.store.read() as db:
            cur_rev = gp.get_goal_detail(db, gid)["revision"]
            t_dry = gj.prepare(db, self.store.root, {
                "id": gid, "revision": cur_rev, "request_id": "dry1", "confirmed": True,
                "source": {**rule_base, "artifact": aid1},
            })
        rep_dry = gj.exercise(t_dry)
        with self.store.tx() as db:
            gj.record(db, t_dry, rep_dry)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM goal_identity_index WHERE goal=?", (gid,)).fetchone()[0], 0)

        # 2. Committed run_key="b1" writes ledger, and both this report + legacy report remain current!
        with self.store.read() as db:
            t_b1 = gj.prepare(db, self.store.root, {
                "id": gid, "revision": cur_rev, "request_id": "com1", "confirmed": True,
                "commit_ledger": True, "run_key": "b1",
                "source": {**rule_base, "artifact": aid1},
            })
        rep_b1 = gj.exercise(t_b1)
        with self.store.tx() as db:
            gj.record(db, t_b1, rep_b1)
            self.assertGreater(db.execute("SELECT COUNT(*) FROM goal_identity_index WHERE goal=?", (gid,)).fetchone()[0], 0)
            runs = gj.detail(db, gid)["runs"]
            legacy = next(r for r in runs if r.get("advice") == "legacy_run")
            b1_run = next(r for r in runs if (r.get("ledger") or {}).get("run_key") == "b1")
            self.assertTrue(b1_run["current"])
            self.assertTrue(legacy["current"])

            # Add second batch CSV sharing u1/a@ex.com plus new u3/c@ex.com.
            csv2 = "id,email,ok,sent,optout\nu1,a@ex.com,yes,no,no\nu3,c@ex.com,yes,yes,no\n"
            aid2 = self._csv_artifact(db, gid, "m1", "b2.csv", csv2)
        with self.store.read() as db:
            t_b2 = gj.prepare(db, self.store.root, {
                "id": gid, "revision": cur_rev, "request_id": "com2", "confirmed": True,
                "commit_ledger": True, "run_key": "b2",
                "source": {**rule_base, "artifact": aid2},
            })
        rep_b2 = gj.exercise(t_b2)
        self.assertEqual(rep_b2["measure"]["prior_batch_duplicates"], 1)
        self.assertEqual(rep_b2["measure"]["usable"], 0)  # u1 rejected by cross-batch once, u3 already contacted
        with self.store.tx() as db:
            gj.record(db, t_b2, rep_b2)
            runs = gj.detail(db, gid)["runs"]
            b2_run = next(r for r in runs if (r.get("ledger") or {}).get("run_key") == "b2")
            b1_run2 = next(r for r in runs if (r.get("ledger") or {}).get("run_key") == "b1")
            legacy2 = next(r for r in runs if r.get("advice") == "legacy_run")
            self.assertTrue(b2_run["current"])
            self.assertFalse(b1_run2["current"])  # invalidated by newer b2 ledger entries
            self.assertTrue(legacy2["current"])  # legacy report without ledger key stays current

    def test_goal_repeat_rejects_non_once_cadence(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Batch + Repeat", "brief": "Disallow mix",
                "phases": [{"id": "p1", "title": "P"}],
                "milestones": [{"id": "m1", "phase_id": "p1", "title": "Batch step", "deps": [],
                                "owner_type": "agent", "risk": "low", "cadence": {"mode": "batch"}}],
                "criteria": [{"id": "c1", "text": "Done", "kind": "human", "verifier": "Log", "anti_proxy": "No"}],
            })["goal"]
            spec = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (g["id"],)).fetchone())
            with self.assertRaises(Problem):
                goal_repeat._template(db, g, spec)


if __name__ == "__main__":
    unittest.main()
