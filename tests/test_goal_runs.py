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


class GoalNodeCadenceRunTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "APLIOT_ARTIFACTS_DIR": ""})
        env.start()
        self.addCleanup(env.stop)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = Store(td.name)

    def _finish_task(self, db, tid: str, excerpt: str = "done") -> None:
        db.execute("INSERT OR REPLACE INTO deliveries(task,body) VALUES(?,?)", (tid, excerpt))
        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))
        gp.on_goal_task_finished(db, tid)

    def _create_batch_pipeline(self, db):
        g = gp.launch_goal(db, {
            "line": "personal", "mode": "planning", "canvas": True,
            "title": "Batch Pipeline", "brief": "Multi-batch test",
            "phases": [
                {"id": "p0", "title": "Setup"},
                {"id": "p1", "title": "Source"},
                {"id": "p2", "title": "Consume"},
                {"id": "p3", "title": "Rollup"},
                {"id": "p4", "title": "Final"},
            ],
            "milestones": [
                {"id": "m0", "phase_id": "p0", "title": "Seed setup", "deps": [], "owner_type": "agent", "risk": "low"},
                {"id": "m1", "phase_id": "p1", "title": "Batch source", "deps": ["m0"], "owner_type": "agent", "risk": "low",
                 "cadence": {"mode": "batch"}},
                {"id": "m2", "phase_id": "p2", "title": "Batch verify", "deps": ["m1"], "owner_type": "agent", "risk": "low",
                 "cadence": {"mode": "batch"}},
                {"id": "m3", "phase_id": "p3", "title": "Daily rollup", "deps": ["m2"], "owner_type": "agent", "risk": "low",
                 "cadence": {"mode": "window", "at": "09:00"}},
                {"id": "m4", "phase_id": "p4", "title": "Final ledger", "deps": ["m2", "m3"], "owner_type": "agent", "risk": "low"},
            ],
            "criteria": [{"id": "c1", "text": "Finish all batches", "kind": "human", "verifier": "Run ledger", "anti_proxy": "No gap"}],
        })["goal"]
        gp.goal_action(db, {"id": g["id"], "action": "finalize", "revision": g["revision"]})
        g = gp.get_goal_detail(db, g["id"])
        m0_tid = next(n for n in g["nodes"] if n["id"] == "m0")["task_id"]
        self._finish_task(db, m0_tid, "m0 setup ready")
        return gp.get_goal_detail(db, g["id"])

    def test_out_of_order_batches_partial_window_and_final_close(self):
        with self.store.tx() as db:
            g = self._create_batch_pipeline(db)
            gid = g["id"]
            # Cannot close before finishing once dep (m0 is already done so m1 can add batches).
            r1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "label": "批一", "amount": 200, "revision": g["revision"]})
            t_m1_b1 = r1["task_id"]
            g = r1["goal"]
            r2 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "label": "批二", "amount": 300, "revision": g["revision"]})
            t_m1_b2 = r2["task_id"]
            self.assertNotEqual(t_m1_b1, t_m1_b2)
            # No phantom extra_tasks created for batch tasks!
            g = r2["goal"]
            self.assertEqual([n["id"] for n in g["nodes"]], ["m0", "m1", "m2", "m3", "m4"])
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m1")["run_summary"]["total"], 2)

            # Finish b2 BEFORE b1 -> downstream m2 immediately gets b2 while b1 is still running.
            self._finish_task(db, t_m1_b2, "m1 b2 ready")
            g = gp.get_goal_detail(db, gid)
            m2 = next(n for n in g["nodes"] if n["id"] == "m2")
            self.assertEqual([r["run_key"] for r in m2["runs"]], ["b2"])
            t_m2_b2 = m2["runs"][0]["task_id"]
            self._finish_task(db, t_m2_b2, "m2 b2 done")

            # tick_windows BEFORE activated_ts does NOT trigger daily run yet.
            act_ts = int(db.execute("SELECT value FROM meta WHERE key=?", (f"goal_activated:{gid}",)).fetchone()[0])
            db.execute("UPDATE meta SET value=? WHERE key=?", (str(act_ts + 3600), f"goal_activated:{gid}"))
            self.assertEqual(goal_runs.tick_windows(db, stamp=act_ts + 60), 0)

            # Set activated_ts safely in the past & tick at 09:05 local time -> triggers daily window reading partial m2 (1 done, 0 open; or with b1 still running).
            from datetime import datetime
            base_dt = datetime.fromtimestamp(act_ts).replace(hour=9, minute=5, second=0, microsecond=0)
            tick_ts = int(base_dt.timestamp())
            db.execute("UPDATE meta SET value=? WHERE key=?", (str(tick_ts - 7200), f"goal_activated:{gid}"))
            self.assertEqual(goal_runs.tick_windows(db, stamp=tick_ts), 1)
            # Same day tick is idempotent.
            self.assertEqual(goal_runs.tick_windows(db, stamp=tick_ts + 120), 0)

            g = gp.get_goal_detail(db, gid)
            m3 = next(n for n in g["nodes"] if n["id"] == "m3")
            self.assertEqual(len(m3["runs"]), 1)
            self.assertFalse(m3["runs"][0]["run_key"].endswith("#final"))
            snap = goal_runs.window_snapshot_context(db, gid, m3, g["milestones"])
            self.assertIn("已到 1 批", snap)
            # Finish daily window run; m3 remains open ('running') because deps haven't closed.
            self._finish_task(db, m3["runs"][0]["task_id"], "daily ok")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m3")["status"], "running")

            # Finish m1 b1 -> auto dispatches m2 b1; finish m2 b1 -> m1 & m2 still open until close_source.
            self._finish_task(db, t_m1_b1, "m1 b1 ready")
            g = gp.get_goal_detail(db, gid)
            m2 = next(n for n in g["nodes"] if n["id"] == "m2")
            r_b1 = next(r for r in m2["runs"] if r["run_key"] == "b1")
            self._finish_task(db, r_b1["task_id"], "m2 b1 done")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m1")["status"], "running")

            # Close source -> cascades m1 done -> m2 done -> auto-creates m3 #final window run!
            cs_res = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "close_source", "revision": g["revision"]})
            g = cs_res["goal"]
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m1")["status"], "done")
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m2")["status"], "done")
            m3 = next(n for n in g["nodes"] if n["id"] == "m3")
            final_run = next(r for r in m3["runs"] if r["run_key"].endswith("#final"))
            self._finish_task(db, final_run["task_id"], "final window ok")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m3")["status"], "done")
            # Upstream m2+m3 both closed -> m4 (once) auto-dispatched!
            m4 = next(n for n in g["nodes"] if n["id"] == "m4")
            self.assertEqual(m4["status"], "running")
            self.assertTrue(m4["task_id"])

            # Verify list_enriched_goals batch summary works cleanly with no N+1 crash.
            listed = gp.list_enriched_goals(db)
            lg = next(x for x in listed if x["id"] == gid)
            self.assertEqual(len(lg["nodes"]), 5)

    def test_multi_parent_batch_intersection_avoids_deadlock(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Diamond Batch", "brief": "Intersection join",
                "phases": [{"id": "p1", "title": "A"}, {"id": "p2", "title": "B"}, {"id": "p3", "title": "Join"}],
                "milestones": [
                    {"id": "a", "phase_id": "p1", "title": "Left", "deps": [], "owner_type": "agent", "risk": "low", "cadence": {"mode": "batch"}},
                    {"id": "b", "phase_id": "p2", "title": "Right", "deps": [], "owner_type": "agent", "risk": "low", "cadence": {"mode": "batch"}},
                    {"id": "j", "phase_id": "p3", "title": "Join", "deps": ["a", "b"], "owner_type": "agent", "risk": "low", "cadence": {"mode": "batch"}},
                ],
                "criteria": [{"id": "c1", "text": "Joined cleanly", "kind": "human", "verifier": "Run check", "anti_proxy": "No"}],
            })["goal"]
            gid = g["id"]
            gp.goal_action(db, {"id": gid, "action": "finalize", "revision": g["revision"]})
            g = gp.get_goal_detail(db, gid)
            ta1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "a", "op": "add_batch", "run_key": "b1", "revision": g["revision"]})
            g = ta1["goal"]
            ta2 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "a", "op": "add_batch", "run_key": "b2", "revision": g["revision"]})
            g = ta2["goal"]
            tb1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "b", "op": "add_batch", "run_key": "b1", "revision": g["revision"]})

            self._finish_task(db, ta1["task_id"])
            self._finish_task(db, ta2["task_id"])
            self._finish_task(db, tb1["task_id"])
            g = gp.get_goal_detail(db, gid)
            join_runs = next(n for n in g["nodes"] if n["id"] == "j")["runs"]
            # Only intersection 'b1' dispatched on join; 'b2' absent on b does not deadlock!
            self.assertEqual([r["run_key"] for r in join_runs], ["b1"])
            self._finish_task(db, join_runs[0]["task_id"])

            g = gp.get_goal_detail(db, gid)
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "a", "op": "close_source", "revision": g["revision"]})["goal"]
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "b", "op": "close_source", "revision": g["revision"]})["goal"]
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "j")["status"], "done")

    def test_redo_cascade_stale_cancel_review_rework_and_complete(self):
        with self.store.tx() as db:
            g = self._create_batch_pipeline(db)
            gid = g["id"]
            r1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "label": "批一", "revision": g["revision"]})
            self._finish_task(db, r1["task_id"], "b1 m1 v1")
            g = gp.get_goal_detail(db, gid)
            m2_r1 = next(r for r in next(n for n in g["nodes"] if n["id"] == "m2")["runs"] if r["run_key"] == "b1")
            self._finish_task(db, m2_r1["task_id"], "b1 m2 v1")
            g = gp.get_goal_detail(db, gid)
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "close_source", "revision": g["revision"]})["goal"]
            m3_fin = next(r for r in next(n for n in g["nodes"] if n["id"] == "m3")["runs"] if r["run_key"].endswith("#final"))
            self._finish_task(db, m3_fin["task_id"], "window v1")
            g = gp.get_goal_detail(db, gid)
            m4_tid1 = next(n for n in g["nodes"] if n["id"] == "m4")["task_id"]
            self._finish_task(db, m4_tid1, "final v1")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(g["status"], "review")

            # Seed fake prior outcome_eval_json to confirm redo clears it & reverts review -> active.
            db.execute("UPDATE goal_specs SET outcome_eval_json='{\"verdict\":\"passed\"}' WHERE goal=?", (gid,))
            g = gp.get_goal_detail(db, gid)

            # Redo m1 b1 -> attempt 2, m2 b1 marked stale, m4 keeps verdict & generates review_rework card.
            rd = gp.update_goal_node(db, {
                "goal_id": gid, "node_id": "m1", "op": "redo_run", "run_key": "b1",
                "reason": "补充过滤退订域名", "revision": g["revision"],
            })
            self.assertEqual(rd["attempt"], 2)
            self.assertEqual(rd["rework_once_count"], 1)
            g = rd["goal"]
            self.assertEqual(g["status"], "active")
            self.assertEqual(g["outcome_eval"], {})
            m2 = next(n for n in g["nodes"] if n["id"] == "m2")
            self.assertEqual(m2["runs"][0]["status"], "stale")
            m4 = next(n for n in g["nodes"] if n["id"] == "m4")
            self.assertEqual(m4["status"], "done")  # verdict preserved until user confirms rework!
            rw_ap = next(a for a in g["pending_approvals"] if a["kind"] == "review_rework")
            self.assertEqual(rw_ap["node_id"], "m4")

            # Stale / superseded task callback must be ignored!
            stale_m2_tid = m2_r1["task_id"]
            gp.on_goal_task_blocked(db, stale_m2_tid, "should ignore stale")
            self.assertEqual(gp.get_goal_detail(db, gid)["status"], "active")

            # Confirm review_rework while upstream is still redoing -> m4 reopens to pending without error.
            ap_res = gp.handle_goal_approval(db, {
                "id": gid, "approval_id": rw_ap["id"], "action": "confirm", "revision": g["revision"],
            })
            g = ap_res["goal"]
            # Upstream reopened m1/m2/m3 so reopened m4 displays 'waiting' until dependencies close again.
            self.assertEqual(next(n for n in g["nodes"] if n["id"] == "m4")["status"], "waiting")
            self.assertEqual(next(m for m in g["milestones"] if m["id"] == "m4")["status"], "pending")

            # Now finish m1 b1 a2 -> triggers m2 b1 a2; test canceling active a2 by redoing again (b1 a3).
            m1_a2_tid = next(n for n in g["nodes"] if n["id"] == "m1")["runs"][0]["task_id"]
            rd2 = gp.update_goal_node(db, {
                "goal_id": gid, "node_id": "m1", "op": "redo_run", "run_key": "b1",
                "reason": "再次修正阈值", "revision": g["revision"],
            })
            self.assertIn(m1_a2_tid, rd2["cancel_ids"])
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (m1_a2_tid,)).fetchone()[0], "paused")

            # Finish m1 b1 a3 -> m2 b1 a2 -> auto-creates m3 #final (attempt 2) -> m4 auto-dispatches & finishes -> complete succeeds!
            self._finish_task(db, rd2["task_id"], "m1 a3 ok")
            g = gp.get_goal_detail(db, gid)
            m2_a2 = next(r for r in next(n for n in g["nodes"] if n["id"] == "m2")["runs"] if r["run_key"] == "b1")
            self.assertEqual(m2_a2["attempt"], 2)
            self._finish_task(db, m2_a2["task_id"], "m2 a2 ok")
            g = gp.get_goal_detail(db, gid)
            m3_fin2 = next(r for r in next(n for n in g["nodes"] if n["id"] == "m3")["runs"] if r["run_key"].endswith("#final"))
            self.assertEqual(m3_fin2["attempt"], 2)
            self._finish_task(db, m3_fin2["task_id"], "window a2 ok")
            g = gp.get_goal_detail(db, gid)
            m4_tid2 = next(n for n in g["nodes"] if n["id"] == "m4")["task_id"]
            self.assertTrue(m4_tid2)
            self.assertNotEqual(m4_tid2, m4_tid1)
            self._finish_task(db, m4_tid2, "final v2")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(g["status"], "review")
            # Complete succeeds despite superseded paused m1_a2_tid!
            comp = gp.goal_action(db, {"id": gid, "action": "complete", "revision": g["revision"]})
            self.assertEqual(comp["goal"]["status"], "done")

    def test_manual_me_external_runs_caps_hold_and_progress_isolation(self):
        from workbench import goal_canvas, goal_progress
        with self.store.tx() as db:
            # 1. Me + External batch/window flow (non-canvas for external delegation test).
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": False,
                "title": "Human + External Batches", "brief": "Per-run approvals",
                "phases": [{"id": "p1", "title": "S"}, {"id": "p2", "title": "Ext"}, {"id": "p3", "title": "Win"}],
                "milestones": [
                    {"id": "ms", "phase_id": "p1", "title": "Me batch", "deps": [], "owner_type": "me", "risk": "low",
                     "cadence": {"mode": "batch"},
                     "progress_plan": {"mode": "count", "label": "已整理条数", "unit": "条", "target": 100}},
                    {"id": "mx", "phase_id": "p2", "title": "Ext batch", "deps": ["ms"], "owner_type": "external",
                     "owner_label": "运营同学", "risk": "external", "cadence": {"mode": "batch"}},
                    {"id": "mw", "phase_id": "p3", "title": "Me daily", "deps": ["mx"], "owner_type": "me",
                     "risk": "low", "cadence": {"mode": "window", "at": "09:00"}},
                ],
                "criteria": [{"id": "c1", "text": "Done", "kind": "human", "verifier": "Check", "anti_proxy": "No"}],
            })["goal"]
            gid = g["id"]
            gp.goal_action(db, {"id": gid, "action": "finalize", "revision": g["revision"]})
            g = gp.get_goal_detail(db, gid)
            r1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "ms", "op": "add_batch", "label": "第一批", "amount": 50, "revision": g["revision"]})
            self.assertEqual(r1["run"]["status"], "pending")
            r2 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "ms", "op": "add_batch", "label": "第二批", "amount": 60, "revision": r1["goal"]["revision"]})
            g = r2["goal"]

            # Per-run progress_report isolated by (run_key, attempt).
            goal_progress.manual(db, g, gp.one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)), {
                "node_id": "ms", "run_key": "b1", "value": 45, "revision": g["revision"],
            })
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(g["nodes"][0]["progress_report"]["value"], 45)

            # Confirm ONLY b1 on `ms`; b2 stays untouched & mx materializes pending run + delegate card for b1 only.
            done1 = gp.update_goal_node(db, {"goal_id": gid, "node_id": "ms", "run_key": "b1", "status": "done", "revision": g["revision"]})
            g = done1["goal"]
            ms_runs = {r["run_key"]: r for r in next(n for n in g["nodes"] if n["id"] == "ms")["runs"]}
            self.assertEqual(ms_runs["b1"]["status"], "done")
            self.assertEqual(ms_runs["b2"]["status"], "pending")
            mx_runs = {r["run_key"]: r for r in next(n for n in g["nodes"] if n["id"] == "mx")["runs"]}
            self.assertEqual(list(mx_runs.keys()), ["b1"])
            del_ap = next(a for a in g["pending_approvals"] if a["kind"] == "delegate" and a.get("run_key") == "b1")

            # Confirm delegation for b1 -> unbound fallback dispatches local task for b1 run only.
            ap_ok = gp.handle_goal_approval(db, {"id": gid, "approval_id": del_ap["id"], "action": "confirm", "revision": g["revision"]})
            self.assertTrue(ap_ok["dispatched_task_id"])
            self._finish_task(db, ap_ok["dispatched_task_id"], "ext b1 done")

            # Complete b2 on `ms` + close source -> mx gets b2 + new delegate card (never auto-approved by b1!).
            g = gp.get_goal_detail(db, gid)
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "ms", "run_key": "b2", "status": "done", "revision": g["revision"]})["goal"]
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "ms", "op": "close_source", "revision": g["revision"]})["goal"]
            del_b2 = next(a for a in g["pending_approvals"] if a["kind"] == "delegate" and a.get("run_key") == "b2" and a["status"] == "pending")
            ap2 = gp.handle_goal_approval(db, {"id": gid, "approval_id": del_b2["id"], "action": "confirm", "revision": g["revision"]})
            self._finish_task(db, ap2["dispatched_task_id"], "ext b2 done")

            # Now ms & mx are closed -> `mw` (`me` window node) materialized `#final` as pending!
            g = gp.get_goal_detail(db, gid)
            mw = next(n for n in g["nodes"] if n["id"] == "mw")
            self.assertEqual(len(mw["runs"]), 1)
            self.assertTrue(mw["runs"][0]["run_key"].endswith("#final"))
            self.assertEqual(mw["runs"][0]["status"], "pending")
            # Confirm mw #final -> mw closes and whole goal reaches review!
            fin = gp.update_goal_node(db, {"goal_id": gid, "node_id": "mw", "run_key": mw["runs"][0]["run_key"], "status": "done", "revision": g["revision"]})
            self.assertEqual(fin["goal"]["status"], "review")

        # 2. Verify caps (MAX_CONCURRENT_RUNS=5) & hold_phase pausing run tasks.
        with self.store.tx() as db:
            g = self._create_batch_pipeline(db)
            gid = g["id"]
            tids = []
            for k in range(5):
                res = gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "revision": g["revision"]})
                tids.append(res["task_id"])
                g = res["goal"]
            with self.assertRaises(Problem):
                gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "revision": g["revision"]})

            # hold_phase pauses active batch tasks & blocks add_batch until resumed!
            ms_raw = gp._safe_json_loads(gp.one(db, "SELECT milestones_json FROM goal_specs WHERE goal=?", (gid,))["milestones_json"], [])
            spec_raw = dict(gp.one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
            paused = goal_canvas.hold_phase(db, gid, spec_raw, ms_raw, "p1", True)
            self.assertEqual(len(paused), 5)
            for tid in tids:
                self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()[0], "paused")
            with self.assertRaises(Problem):
                gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "revision": gp.get_goal_detail(db, gid)["revision"]})


if __name__ == "__main__":
    unittest.main()
