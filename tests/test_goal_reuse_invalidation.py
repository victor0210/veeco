"""Real SQLite tests for goal_reuse SHA-256 manifest, all 4 P1 invalidation bugs, delegation mirror, and P2 cleanups."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import goal_chat, goal_reuse, goal_runs, goals_plans as gp
from workbench.store import Problem, Store, now


class GoalReuseAndInvalidationTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "APLIOT_ARTIFACTS_DIR": ""})
        env.start()
        self.addCleanup(env.stop)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = Store(td.name)

    def test_stage_manifest_propagates_changes_topologically(self):
        ms1 = [
            {"id": "a", "title": "A", "deps": [], "owner_type": "agent", "risk": "low", "playbook": {"input": "1"}},
            {"id": "b", "title": "B", "deps": ["a"], "owner_type": "agent", "risk": "low", "playbook": {"input": "2"}},
            {"id": "c", "title": "C", "deps": [], "owner_type": "agent", "risk": "low", "playbook": {"input": "3"}},
        ]
        m1 = goal_reuse.compute_stage_manifest({"due": "2026-12-31"}, ms1)
        ms2 = [
            {"id": "a", "title": "A-edited", "deps": [], "owner_type": "agent", "risk": "low", "playbook": {"input": "1"}},
            {"id": "b", "title": "B", "deps": ["a"], "owner_type": "agent", "risk": "low", "playbook": {"input": "2"}},
            {"id": "c", "title": "C", "deps": [], "owner_type": "agent", "risk": "low", "playbook": {"input": "3"}},
        ]
        m2 = goal_reuse.compute_stage_manifest({"due": "2026-12-31"}, ms2)
        diff = goal_reuse.diff_manifest(m1, m2)
        self.assertEqual(sorted(diff["rerun"]), ["a", "b"])
        self.assertEqual(diff["reusable"], ["c"])

    def test_p1_1_add_dep_reconciles_without_hiding_remaining_missing(self):
        with self.store.tx() as db:
            g = gp.launch_goal(
                db,
                {"line": "personal", "mode": "planning", "canvas": True, "title": "P1-1", "brief": "Test"},
            )["goal"]
            gid = g["id"]
            ms = [
                {"id": "M9", "title": "Node9", "deps": [], "status": "pending", "enabled": True, "owner_type": "agent", "risk": "low"},
                {"id": "M10", "title": "Node10", "deps": [], "status": "pending", "enabled": True, "owner_type": "agent", "risk": "low"},
                {"id": "M11", "title": "Node11", "deps": [], "status": "pending", "enabled": True, "owner_type": "agent", "risk": "low"},
            ]
            fp = goal_chat.goal_design_review.fingerprint("", [], [], ms, g["title"], "", "")
            goal_chat.save_context(
                db,
                gid,
                "personal",
                {"active": [], "confirmed_roots": [], "dismissed_edges": []},
                {
                    "latest": {
                        "fingerprint": fp,
                        "report": {
                            "state": "review",
                            "structure": {
                                "status": "error",
                                "missing": [{"task": "M11", "title": "Node11", "needs": ["M9", "M10"]}],
                                "extra": [],
                                "cycle": [],
                            },
                        },
                    }
                },
            )
            db.execute("UPDATE goal_specs SET milestones_json=? WHERE goal=?", (json.dumps(ms), gid))
            cur = gp.get_goal_detail(db, gid)
            res = gp.goal_action(
                db,
                {
                    "id": gid,
                    "action": "resolve_structure",
                    "operation": "add_dep",
                    "source": "M9",
                    "target": "M11",
                    "revision": cur["revision"],
                },
            )
            missing = res["goal"]["readiness"]["structure_missing"]
            self.assertEqual(len(missing), 1)
            self.assertEqual(missing[0]["task"], "M11")
            # M9 resolved, M10 preserved!
            self.assertEqual(missing[0]["needs"], ["M10"])

    def test_p1_2_3_4_and_delegation_mirror_and_p2_fixes(self):
        with self.store.tx() as db:
            g = gp.launch_goal(
                db,
                {"line": "personal", "mode": "planning", "canvas": True, "title": "Runtime Invariants", "brief": "Test"},
            )["goal"]
            gid = g["id"]
            # Canvas node tree: batch src (m1) -> window (m2) -> running once (m3) + done external once (m4)
            ms = [
                {"id": "m1", "phase_id": "p1", "title": "Batch Src", "deps": [], "cadence": {"mode": "batch"}, "owner_type": "me", "risk": "low"},
                {"id": "m2", "phase_id": "p1", "title": "Window", "deps": ["m1"], "cadence": {"mode": "window", "every": "day"}, "owner_type": "me", "risk": "low"},
                {"id": "m3", "phase_id": "p1", "title": "Once Running", "deps": ["m2"], "cadence": {"mode": "once"}, "owner_type": "me", "risk": "low"},
                {"id": "m4", "phase_id": "p1", "title": "Once Deleg Done", "deps": ["m1"], "cadence": {"mode": "once"}, "owner_type": "me", "risk": "low"},
            ]
            db.execute("UPDATE goal_specs SET milestones_json=?,status='active',revision=revision+1 WHERE goal=?", (json.dumps(ms), gid))

            # Seed batch b1 done, source_closed=1 on m1; window b1#final done on m2; running task t_m3 on m3; delegation on m4
            cur = gp.get_goal_detail(db, gid)
            # P2-1: invalid non-integer amount must raise Problem(..., 400), NOT raw ValueError
            with self.assertRaises(Problem) as ctx_err:
                gp.update_goal_node(
                    db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "amount": "abc", "revision": cur["revision"]}
                )
            self.assertEqual(ctx_err.exception.status, 400)

            r1 = gp.update_goal_node(
                db, {"goal_id": gid, "node_id": "m1", "op": "add_batch", "run_key": "b1", "label": "B1", "amount": 10, "revision": cur["revision"]}
            )
            rev = r1["goal"]["revision"]
            gp.update_goal_node(db, {"goal_id": gid, "node_id": "m1", "op": "close_source", "revision": rev})
            # Mark b1 batch done manually, trigger #final window on m2, then mark it done
            db.execute("UPDATE goal_node_runs SET status='done' WHERE goal=? AND node='m1' AND run_key='b1'", (gid,))
            cur = gp.get_goal_detail(db, gid)
            ms_cur = cur["milestones"]
            for x in ms_cur:
                if x["id"] in ("m1", "m2"):
                    x["status"] = "done"
                elif x["id"] == "m3":
                    x["status"] = "running"
                    x["task_id"] = "t_old_m3"
                    x["delegation_id"] = "del_old_m3"
                    x["delegation_status"] = "accepted"
                elif x["id"] == "m4":
                    x["status"] = "done"
                    x["task_id"] = "t_old_m4"
                    x["delegation_id"] = "del_old_m4"
                    x["delegation_status"] = "completed"
            db.execute(
                """INSERT INTO candidates(id,line,goal,title,body,source,flow,status,created)
                   VALUES('t_old_m3','personal',?,'Old M3','b','goal','ops','confirmed',?)""",
                (gid, now()),
            )
            db.execute(
                "INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('t_old_m3','personal','running',?,?,0)",
                (now(), now()),
            )
            db.execute("UPDATE goal_specs SET milestones_json=?,status='review' WHERE goal=?", (json.dumps(ms_cur), gid))
            goal_runs.create_window_run(db, gid, "personal", "m2", "2026-12-16#final", label="Closing")
            db.execute("UPDATE goal_node_runs SET status='done' WHERE goal=? AND node='m2' AND run_key='2026-12-16#final'", (gid,))

            # P1-2 & P1-3 via late add_batch after close_source!
            cur = gp.get_goal_detail(db, gid)
            late = gp.update_goal_node(
                db,
                {"goal_id": gid, "node_id": "m1", "op": "add_batch", "run_key": "b2", "label": "Late B2", "revision": cur["revision"]},
            )
            self.assertIn("t_old_m3", late["cancel_ids"])
            # Window #final row must be stale
            win_row = db.execute(
                "SELECT status FROM goal_node_runs WHERE goal=? AND node='m2' AND run_key='2026-12-16#final'", (gid,)
            ).fetchone()
            self.assertEqual(win_row["status"], "stale")
            # Running downstream once m3 must be pending with task_id AND delegation_id cleared!
            m3_after = next(m for m in late["goal"]["milestones"] if m["id"] == "m3")
            self.assertEqual(m3_after["status"], "pending")
            self.assertEqual(m3_after.get("task_id"), "")
            self.assertEqual(m3_after.get("delegation_id"), "")
            self.assertIn("t_old_m3", m3_after.get("superseded_task_ids") or [])
            self.assertIn("del_old_m3", m3_after.get("superseded_delegation_ids") or [])

            # Stale completion of t_old_m3 MUST be ignored by on_goal_task_finished!
            db.execute("UPDATE tasks SET status='done' WHERE id='t_old_m3'")
            gp.on_goal_task_finished(db, "t_old_m3")
            m3_still = next(m for m in gp.get_goal_detail(db, gid)["milestones"] if m["id"] == "m3")
            self.assertEqual(m3_still["status"], "pending")

            # Stale delegation callback on m3 MUST be ignored!
            self.assertTrue(goal_reuse.is_stale_delegation_update(m3_still, "del_old_m3"))

            # P1-4: review_rework card for m4 must clear BOTH task_id AND delegation_id + delegation_status!
            ap_m4 = next(a for a in late["goal"]["pending_approvals"] if a.get("kind") == "review_rework" and a.get("node_id") == "m4")
            ap_res = gp.handle_goal_approval(db, {"goal_id": gid, "approval_id": ap_m4["id"], "decision": "approve"})
            m4_after = next(m for m in ap_res["goal"]["milestones"] if m["id"] == "m4")
            self.assertEqual(m4_after["status"], "pending")
            self.assertEqual(m4_after.get("task_id"), "")
            self.assertEqual(m4_after.get("delegation_id"), "")
            self.assertEqual(m4_after.get("delegation_status"), "")
            self.assertIn("del_old_m4", m4_after.get("prev_delegation_ids") or [])

            # P2-2: complete goal must succeed even when superseded once task `t_paused_sup` remains `paused` (no SQL hack!),
            # and must dismiss any remaining pending review_rework cards
            cur = gp.get_goal_detail(db, gid)
            ms_done = []
            for m in cur["milestones"]:
                item = dict(m, status="done")
                if item["id"] == "m3":
                    item["superseded_task_ids"] = list(dict.fromkeys([*(item.get("superseded_task_ids") or []), "t_paused_sup"]))
                ms_done.append(item)
            db.execute(
                "INSERT INTO candidates(id,line,goal,title,body,source,flow,status,created) VALUES('t_paused_sup','personal',?,'Superseded Paused','b','goal','ops','confirmed',?)",
                (gid, now()),
            )
            db.execute(
                "INSERT INTO tasks(id,line,status,created,updated,wake) VALUES('t_paused_sup','personal','paused',?,?,0)",
                (now(), now()),
            )
            aps = list(cur["pending_approvals"])
            aps.append({"id": "rr_leftover", "kind": "review_rework", "node_id": "m4", "status": "pending", "title": "Leftover"})
            db.execute("UPDATE tasks SET status='done' WHERE id IN (SELECT id FROM candidates WHERE goal=?) AND id!='t_paused_sup'", (gid,))
            db.execute("UPDATE goal_node_runs SET status='done' WHERE goal=? AND status IN ('pending','running','blocked')", (gid,))
            db.execute(
                "UPDATE goal_specs SET status='review',milestones_json=?,pending_approvals_json=? WHERE goal=?",
                (json.dumps(ms_done), json.dumps(aps), gid),
            )
            done_res = gp.goal_action(db, {"id": gid, "action": "complete", "revision": cur["revision"]})
            self.assertEqual(done_res["goal"]["status"], "done")
            rr_after = next(a for a in done_res["goal"]["pending_approvals"] if a.get("id") == "rr_leftover")
            self.assertEqual(rr_after["status"], "dismissed")

    def test_cycle_detection_open_window_nonabort_rework_cascade_and_200_nodes(self):
        import time as _time
        from workbench import goal_canvas, goal_runs, goals_plans as gp

        # 1. Exact 3-color cycle detection catches self-loops, 2-cycles, and 3-cycles
        self.assertEqual(goal_reuse.detect_cycles([{"id": "A", "deps": ["A"]}]), ["A"])
        self.assertEqual(goal_reuse.detect_cycles([{"id": "A", "deps": ["B"]}, {"id": "B", "deps": ["A"]}, {"id": "C", "deps": []}]), ["A", "B"])
        self.assertEqual(goal_reuse.detect_cycles([{"id": "A", "deps": ["C"]}, {"id": "B", "deps": ["A"]}, {"id": "C", "deps": ["B"]}]), ["A", "B", "C"])

        with self.store.tx() as db:
            # 2. Normal add_batch on open source does NOT abort active daily window; review_rework cascades downstream once
            g_launch = gp.launch_goal(db, {"line": "personal", "mode": "planning", "canvas": True, "title": "Cycle Window Test", "brief": "B"})["goal"]
            gid = g_launch["id"]
            init_ms = [
                {"id": "b1", "phase_id": "p1", "title": "Batch", "cadence": {"mode": "batch"}, "deps": [], "status": "running", "owner_type": "agent", "risk": "low"},
                {"id": "w1", "phase_id": "p1", "title": "Window", "cadence": {"mode": "window", "every": "day", "at": "18:00"}, "deps": ["b1"], "status": "running", "owner_type": "agent", "risk": "low"},
                {"id": "o1", "phase_id": "p1", "title": "Once 1", "cadence": {"mode": "once"}, "deps": [], "status": "done", "task_id": "to1", "owner_type": "agent", "risk": "low"},
                {"id": "o2", "phase_id": "p1", "title": "Once 2", "cadence": {"mode": "once"}, "deps": ["o1"], "status": "done", "task_id": "to2", "owner_type": "agent", "risk": "low"},
            ]
            init_ap = [{"id": "ap_o1", "kind": "review_rework", "node_id": "o1", "status": "pending", "title": "Rework o1"}]
            db.execute(
                "UPDATE goal_specs SET milestones_json=?,pending_approvals_json=?,status='active',revision=revision+1 WHERE goal=?",
                (json.dumps(init_ms), json.dumps(init_ap), gid),
            )
            goal_runs.create_window_run(db, gid, "personal", "w1", "2026-12-16", label="Daily")
            cur = gp.get_goal_detail(db, gid)
            gp.update_goal_node(
                db,
                {"goal_id": gid, "node_id": "b1", "op": "add_batch", "run_key": "batch2", "label": "B2", "revision": cur["revision"]},
            )
            w_row = db.execute("SELECT status FROM goal_node_runs WHERE goal=? AND node='w1' AND run_key='2026-12-16'", (gid,)).fetchone()
            self.assertEqual(w_row["status"], "pending")

            # Approving review_rework on o1 must enqueue rework card for downstream done o2
            rw = gp.handle_goal_approval(db, {"goal_id": gid, "approval_id": "ap_o1", "decision": "approve"})
            self.assertTrue(any(a.get("kind") == "review_rework" and a.get("node_id") == "o2" and a.get("status") == "pending" for a in rw["goal"]["pending_approvals"]))

        # 3. 200-node DAG scalability benchmark (< 1s)
        nodes_200 = [
            {
                "id": f"N{i}",
                "phase_id": f"P{(i // 10) + 1}",
                "title": f"Node {i}",
                "deps": [f"N{i - 1}"] if i > 0 and i % 10 != 0 else [],
                "cadence": {"mode": "once"},
                "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"},
            }
            for i in range(200)
        ]
        t0 = _time.monotonic()
        goal_canvas.check_graph(nodes_200)
        self.assertEqual(goal_reuse.detect_cycles(nodes_200), [])
        manifest = goal_reuse.compute_stage_manifest({"due": ""}, nodes_200)
        self.assertEqual(len(manifest), 200)
        with self.store.tx() as db:
            g200 = gp.launch_goal(db, {"line": "personal", "mode": "planning", "canvas": True, "title": "Scale200", "brief": "B"})["goal"]
            goal_reuse.invalidate_downstream(db, g200["id"], nodes_200, "N0", reason="scale")
        self.assertLess(_time.monotonic() - t0, 1.0)
        with self.assertRaises(Exception):
            goal_canvas.check_graph(nodes_200 + [{"id": "N200", "title": "Overflow", "deps": []}])

    def test_heal_plan_graph_rewires_window_to_batch_and_preserves_cycles(self):
        phases = [{"id": "p1", "title": "Execution"}]
        ms = [
            {"id": "M1", "phase_id": "p1", "title": "Batch Produce", "deps": [], "cadence": {"mode": "batch"}},
            {"id": "M2", "phase_id": "p1", "title": "Daily Summary", "deps": ["M1"], "cadence": {"mode": "window", "at": "18:00"}},
            {"id": "M3", "phase_id": "p_missing", "title": "Biweekly Review", "deps": ["M2", "M3", "MISSING"], "cadence": {"mode": "batch"}},
        ]
        hp, hm, notes = goal_reuse.heal_plan_graph(phases, ms)
        self.assertNotIn("short_title", hp[0])
        hp_named, _, _ = goal_reuse.heal_plan_graph(
            [{"id": "p1", "title": "Execution", "short_title": "执行"}], ms[:1]
        )
        self.assertEqual(hp_named[0]["short_title"], "执行")
        by_id = {m["id"]: m for m in hm}
        self.assertEqual(by_id["M3"]["phase_id"], "p1")
        # Window M2 bypassed onto M1, self-loop M3 and MISSING stripped cleanly!
        self.assertEqual(by_id["M3"]["deps"], ["M1"])
        self.assertEqual(by_id["M3"]["cadence"]["mode"], "batch")
        self.assertTrue(any("rewired" in n for n in notes))

        # Genuine multi-node cycle MUST still be caught, never silently dropped
        cyclic = [
            {"id": "A", "phase_id": "p1", "title": "A", "deps": ["B"]},
            {"id": "B", "phase_id": "p1", "title": "B", "deps": ["A"]},
        ]
        _, h_cyc, _ = goal_reuse.heal_plan_graph(phases, cyclic)
        self.assertEqual(goal_reuse.detect_cycles(h_cyc), ["A", "B"])


if __name__ == "__main__":
    unittest.main()
