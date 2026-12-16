"""Real-path tests for goal planning readiness, scale funnel, cadence rules, and M-A..M-E."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import goal_canvas as gc, goals_plans as gp, secretary_pulse
from workbench.store import Problem, Store


class ReadinessAndScaleTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"})
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)

    def test_check_graph_rejects_window_to_batch_and_bad_cadence(self):
        with self.assertRaises(Problem):
            gc.check_graph([
                {"id": "w1", "title": "Daily rollup", "deps": [], "cadence": {"mode": "window", "every": "day", "at": "18:00"}},
                {"id": "b1", "title": "Batch follow", "deps": ["w1"], "cadence": {"mode": "batch"}},
            ])
        with self.assertRaises(Problem):
            gc.check_graph([
                {"id": "m1", "title": "Bad time", "deps": [], "cadence": {"mode": "window", "every": "day", "at": "25:99"}},
            ])
        with self.assertRaises(Problem):
            gc.check_graph([
                {"id": "m1", "title": "Hourly", "deps": [], "cadence": {"mode": "window", "every": "hour", "at": "12:00"}},
            ])
        # Valid batch -> window -> once works cleanly.
        gc.check_graph([
            {"id": "b1", "title": "Batch", "deps": [], "cadence": {"mode": "batch"}},
            {"id": "w1", "title": "Daily", "deps": ["b1"], "cadence": {"mode": "window", "every": "day", "at": "18:00"}},
            {"id": "o1", "title": "Final", "deps": ["b1"], "cadence": {"mode": "once"}},
        ])

    def test_scale_funnel_parallel_siblings_zero_yield_and_units(self):
        milestones = [
            {"id": "m1", "title": "Extract", "deps": []},
            {"id": "m2", "title": "YT outreach", "deps": ["m1"], "cadence": {"mode": "batch"}},
            {"id": "m3", "title": "Email outreach", "deps": ["m1"], "cadence": {"mode": "batch"}},
            {"id": "m4", "title": "Settle", "deps": ["m2", "m3"], "cadence": {"mode": "once"}},
        ]
        # Parallel branches m2 (0.1 yield) and m3 (0.5 yield) feed m4 (0.5 yield).
        # m2 path yield must be 0.1 * 0.5 = 0.05 (NOT 0.1 * 0.5 * 0.5).
        raw_scale = {
            "target": 1000,
            "unit": "leads",
            "steps": [
                {"task_id": "m2", "batch_size": 100, "batches_per_day": 2, "yield": 0.1, "basis": "assumed"},
                {"task_id": "m3", "per_day_capacity": 500, "yield": 0.5, "basis": "given"},
                {"task_id": "m4", "per_day_capacity": 2000, "yield": 0.5, "basis": "given"},
            ],
        }
        norm = gc.normalize_scale(raw_scale, milestones)
        summary = gc.compute_scale_summary(norm, milestones)
        self.assertEqual(summary["status"], "assumed")
        self.assertFalse(summary["committable"])
        self.assertTrue(summary["assumed"])
        m2_step = next(s for s in summary["steps"] if s["task_id"] == "m2")
        self.assertEqual(m2_step["required_total"], 20000.0)
        self.assertEqual(m2_step["days"], 100.0)
        self.assertEqual(summary["bottleneck"]["task_id"], "m2")

        # yield <= 0 must not raise ZeroDivisionError; marks unassessed.
        bad_yield = gc.normalize_scale({
            "target": 1000, "unit": "leads",
            "steps": [{"task_id": "m2", "per_day_capacity": 100, "yield": 0, "basis": "given"}],
        }, milestones)
        bad_summary = gc.compute_scale_summary(bad_yield, milestones)
        self.assertEqual(bad_summary["status"], "unassessed")
        self.assertIsNone(bad_summary["days"])

        # Unit mismatch refuses calculation.
        mismatch = gc.normalize_scale({
            "target": 1000, "unit": "leads",
            "steps": [{"task_id": "m2", "per_day_capacity": 100, "yield": 0.5, "unit": "emails", "basis": "given"}],
        }, milestones)
        self.assertEqual(gc.compute_scale_summary(mismatch, milestones)["status"], "unit_mismatch")

        # Missing steps -> unassessed.
        empty_steps = gc.normalize_scale({"target": 1000, "unit": "leads"}, milestones)
        self.assertEqual(gc.compute_scale_summary(empty_steps, milestones)["status"], "unassessed")

    def test_planning_turn_preserves_cadence_basis_and_scale(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Lookalike 100k", "brief": "Connect 100k external leads via Lookalike",
            })["goal"]
        req = {
            "goal_id": g["id"], "revision": g["revision"],
            "action": "draft_plan", "auto_review": False, "text": "Draft", "request_id": "r1",
        }
        plan = {
            "operation": "replace_plan",
            "reply": "Start with batch outreach and daily rollup.",
            "summary": "Two channels in batches.",
            "criteria": [{
                "id": "c1", "text": "100k verified leads connected",
                "kind": "human", "definition_basis": "assumed",
                "verifier": "Lead log", "anti_proxy": "Do not count unverified comments",
            }],
            "phases": [{"id": "p1", "title": "Outreach"}, {"id": "p2", "title": "Rollup"}],
            "milestones": [
                {"id": "m1", "phase_id": "p1", "title": "Batch send", "deps": [],
                 "owner_type": "me", "risk": "external", "cadence": {"mode": "batch"}},
                {"id": "m2", "phase_id": "p2", "title": "Daily rollup", "deps": ["m1"],
                 "owner_type": "agent", "risk": "low", "cadence": {"mode": "window", "every": "day", "at": "18:00"}},
            ],
            "scale": {
                "target": 100000, "unit": "leads",
                "steps": [{"task_id": "m1", "per_day_capacity": 50, "yield": 0.1, "basis": "assumed"}],
            },
        }
        with self.store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, req)
        ctx.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport", return_value=(json.dumps(plan), None)):
            turn = gp.compute_goal_pm_chat_turn(ctx)
        with self.store.tx() as db:
            out = gp.apply_goal_pm_chat_turn(db, req, turn)["goal"]
        self.assertEqual(out["milestones"][0]["cadence"], {"mode": "batch"})
        self.assertEqual(out["milestones"][1]["cadence"], {"mode": "window", "every": "day", "at": "18:00"})
        self.assertEqual(out["criteria"][0]["definition_basis"], "assumed")
        self.assertEqual(out["scale"]["target"], 100000)
        self.assertEqual(out["scale_summary"]["status"], "assumed")
        self.assertFalse(out["scale_summary"]["committable"])
        self.assertEqual(out["scale_summary"]["steps"][0]["days"], 20000.0)

    def test_structure_ancestor_closure_and_full_diffs(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Ancestor & Snapshot", "brief": "Run outreach and daily rollup",
            })["goal"]
        # m1 -> m2 -> m3 (inherited ancestor m1 is NOT missing on m3), plus root m11 missing m2.
        plan = {
            "operation": "replace_plan",
            "reply": "Drafted.",
            "summary": "Chain plus snapshot.",
            "criteria": [{"id": "c1", "text": "Connected", "kind": "human", "definition_basis": "assumed",
                          "verifier": "Log", "anti_proxy": "No fakes"}],
            "phases": [{"id": "p1", "title": "Work"}],
            "milestones": [
                {"id": "m1", "phase_id": "p1", "title": "Profile", "deps": [],
                 "owner_type": "agent", "risk": "low",
                 "playbook": {"input": "Samples", "method": "Extract", "output": "Criteria",
                              "resource": "Sample sheet", "test": "Check rows", "stop": "Empty"}},
                {"id": "m2", "phase_id": "p1", "title": "Collect", "deps": ["m1"],
                 "owner_type": "agent", "risk": "low",
                 "playbook": {"input": "Criteria", "method": "Collect", "output": "Batch",
                              "resource": "Channel page", "test": "Verify link", "stop": "Blocked"}},
                {"id": "m3", "phase_id": "p1", "title": "Settle", "deps": ["m2"],
                 "owner_type": "me", "risk": "external",
                 "playbook": {"input": "Batch", "method": "Dedup", "output": "Total",
                              "resource": "Register", "test": "Count unique", "stop": "Conflict"}},
                {"id": "m11", "phase_id": "p1", "title": "Daily rollup", "deps": [],
                 "owner_type": "me", "risk": "low",
                 "playbook": {"input": "Cutoff", "method": "Summarize", "output": "Daily report",
                              "resource": "Ledger", "test": "List gaps", "stop": "Missing cutoff"}},
            ],
        }
        # Part 1: m3 requires ["m2", "m1"] (inherited ancestor m1) passes cleanly!
        # m11 requires ["m2"] (missing!) -> flagged in structure.missing, passes == 1 (not 0).
        review_missing = {
            "steps": [
                {"id": "m1", "requires": [], "input": "S", "output": "C", "check": "ok",
                 "result": "ok", "path": "Sample sheet", "action": "Extract", "probe": "Check rows", "basis": "given"},
                {"id": "m2", "requires": ["m1"], "input": "C", "output": "B", "check": "ok",
                 "result": "ok", "path": "Channel page", "action": "Collect", "probe": "Verify link", "basis": "assumed"},
                {"id": "m3", "requires": ["m2", "m1"], "input": "B", "output": "T", "check": "ok",
                 "result": "ok", "path": "Register", "action": "Dedup", "probe": "Count unique", "basis": "derived"},
                {"id": "m11", "requires": ["m2"], "input": "Cut", "output": "Rep", "check": "ok",
                 "result": "ok", "path": "Ledger", "action": "Summarize", "probe": "List gaps", "basis": "assumed"},
            ],
            "counterexample": "Missing batch", "observed": "Listed gap",
        }
        req = {"goal_id": g["id"], "revision": g["revision"], "action": "draft_plan",
               "auto_review": True, "text": "Draft", "request_id": "s1"}
        with self.store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, req)
        ctx.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport",
                          return_value=(json.dumps({**plan, "design_review": review_missing}), None)):
            turn = gp.compute_goal_pm_chat_turn(ctx)
        with self.store.tx() as db:
            goal = gp.apply_goal_pm_chat_turn(db, req, turn)["goal"]
        rep = goal["pm_feed"][-1]["design_review"]
        self.assertEqual(rep["passes"], 1)
        self.assertEqual(rep["structure"]["status"], "error")
        self.assertEqual(len(rep["structure"]["missing"]), 1)
        self.assertEqual(rep["structure"]["missing"][0]["task"], "m11")
        self.assertEqual(rep["structure"]["missing"][0]["needs"], ["m2"])
        self.assertEqual([r["id"] for r in rep["structure"]["roots"]], ["m1", "m11"])
        # Readiness reflects structure_missing (1) + assumed criterion (1).
        self.assertEqual(goal["readiness"]["needs_count"], 2)
        self.assertEqual(goal["readiness"]["criteria_unconfirmed"][0]["id"], "c1")

        # Confirm criterion -> clears assumed criterion without breaking review.
        with self.store.tx() as db:
            goal = gp.goal_action(db, {
                "id": goal["id"], "action": "confirm_criterion", "criterion_id": "c1", "revision": goal["revision"]
            })["goal"]
        self.assertEqual(goal["readiness"]["criteria_unconfirmed"], [])
        self.assertEqual(goal["readiness"]["needs_count"], 1)

        # Resolve structure via add_dep -> adds m2 -> m11 and marks review stale.
        with self.store.tx() as db:
            goal = gp.goal_action(db, {
                "id": goal["id"], "action": "resolve_structure", "operation": "add_dep",
                "source": "m2", "target": "m11", "revision": goal["revision"],
            })["goal"]
        m11 = next(m for m in goal["milestones"] if m["id"] == "m11")
        self.assertEqual(m11["deps"], ["m2"])
        self.assertTrue(goal["draft_review_stale"])

    def test_bidirectional_upstream_pull_and_descendant_invalidation(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Batch tag flow", "brief": "Send and collect with batch tags",
            })["goal"]
        def mk_node(nid, deps, inp="Receipt", out="Recorded"):
            return {
                "id": nid, "phase_id": "p1", "title": f"Task {nid}", "deps": deps,
                "owner_type": "agent", "risk": "low",
                "playbook": {"input": inp, "method": f"Do {nid}", "output": out,
                             "resource": f"Src {nid}", "test": f"Test {nid}", "stop": f"Stop {nid}"},
            }
        plan1 = {
            "operation": "replace_plan", "reply": "Init", "summary": "Two consumers",
            "criteria": [{"id": "c1", "text": "Done", "verifier": "Log", "anti_proxy": "No fakes"}],
            "phases": [{"id": "p1", "title": "Flow"}],
            "milestones": [mk_node("m6", []), mk_node("m9", ["m6"]), mk_node("m_sib", ["m6"])],
        }
        def audit_for(ids, repair_m6=None):
            steps = []
            for nid in ids:
                deps = {"m6": [], "m9": ["m6"], "m_sib": ["m6"]}[nid]
                st = {"id": nid, "requires": deps, "input": "S", "output": f"out-{nid}", "check": "ok",
                      "result": "ok", "path": f"Src {nid}", "action": f"Do {nid}",
                      "probe": f"Test {nid}", "basis": "assumed"}
                if nid == "m6" and repair_m6:
                    st.update(result="revise", check="Missing batch tag", repair=repair_m6)
                steps.append(st)
            return {"steps": steps, "counterexample": "No batch tag", "observed": "Pending"}

        req1 = {"goal_id": g["id"], "revision": g["revision"], "action": "draft_plan",
                "auto_review": True, "text": "Draft", "request_id": "b1"}
        with self.store.read() as db:
            ctx1 = gp.read_goal_pm_chat_context(db, self.store.root, req1)
        ctx1.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport",
                          return_value=(json.dumps({**plan1, "design_review": audit_for(["m6", "m9", "m_sib"])}), None)):
            t1 = gp.compute_goal_pm_chat_turn(ctx1)
        with self.store.tx() as db:
            g = gp.apply_goal_pm_chat_turn(db, req1, t1)["goal"]

        # Turn 2: m9 changes playbook.input -> must pull direct upstream m6 into review!
        # When m6 is repaired, sibling descendant m_sib must be invalidated out of kept and retested!
        plan2 = json.loads(json.dumps(plan1))
        plan2["milestones"][1]["playbook"]["input"] = "Receipt with batch_id"
        req2 = {"goal_id": g["id"], "revision": g["revision"], "action": "chat",
                "auto_review": True, "text": "Require batch_id on m9", "request_id": "b2"}
        with self.store.read() as db:
            ctx2 = gp.read_goal_pm_chat_context(db, self.store.root, req2)
        ctx2.update(fast_provider_cfg={"model": "synthetic"})
        seen_scopes = []
        def mock_transport(_root, _route, _deadline, user_p, *_rest, **_kw):
            payload = json.loads(user_p)
            if "tasks" in payload:
                ids = [t["id"] for t in payload["tasks"]]
                seen_scopes.append(ids)
                if len(seen_scopes) == 1:
                    return (json.dumps(audit_for(ids, repair_m6={"output": "Sent receipt with batch_id"})), None)
                return (json.dumps(audit_for(ids)), None)
            return (json.dumps(plan2), None)
        with patch.object(secretary_pulse, "_light_transport", side_effect=mock_transport):
            t2 = gp.compute_goal_pm_chat_turn(ctx2)
        with self.store.tx() as db:
            g = gp.apply_goal_pm_chat_turn(db, req2, t2)["goal"]
        # Pass 1 pulled m6 alongside m9; after m6 repair, Pass 2 retested m_sib too!
        self.assertEqual(seen_scopes[0], ["m6", "m9"])
        self.assertEqual(seen_scopes[1], ["m6", "m9", "m_sib"])
        rep2 = g["pm_feed"][-1]["design_review"]
        self.assertEqual(rep2["state"], "simulated")
        self.assertEqual(rep2["pulled_upstreams"], ["Task m6"])
        self.assertEqual(next(m for m in g["milestones"] if m["id"] == "m6")["playbook"]["output"],
                         "Sent receipt with batch_id")
        self.assertEqual(rep2["evidence"]["assumed"], 3)

    def test_defaults_extracted_and_promoted(self):
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Defaults test", "brief": "Test defaults",
            })["goal"]
        req = {"goal_id": g["id"], "revision": g["revision"], "action": "chat",
               "auto_review": False, "text": "Discuss", "request_id": "d1"}
        reply = {
            "operation": "discuss",
            "reply": "Proceeding with defaults.",
            "decisions": [
                {"question": "Default format?", "options": ["CSV", "TSV"], "reason": "Export format",
                 "impact": "scope", "owner": "user", "resolved": False, "safe_default": True},
            ],
        }
        with self.store.read() as db:
            ctx = gp.read_goal_pm_chat_context(db, self.store.root, req)
        ctx.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport", return_value=(json.dumps(reply), None)):
            turn = gp.compute_goal_pm_chat_turn(ctx)
        with self.store.tx() as db:
            g = gp.apply_goal_pm_chat_turn(db, req, turn)["goal"]
        self.assertNotIn("decisions", g["pm_feed"][-1])
        self.assertEqual(len(g["readiness"]["defaults"]), 1)
        self.assertEqual(g["readiness"]["unverified_count"], 1)
        with self.store.tx() as db:
            g = gp.goal_action(db, {
                "id": g["id"], "action": "promote_default",
                "question": "Default format?", "revision": g["revision"],
            })["goal"]
        self.assertEqual(len(g["readiness"]["defaults"]), 0)
        self.assertEqual(g["pm_feed"][-1]["decisions"][0]["question"], "Default format?")

    def test_budget_guard_excludes_unretested_descendants_and_keeps_outcome_question(self):
        import time as _time
        with self.store.tx() as db:
            g = gp.launch_goal(db, {
                "line": "personal", "mode": "planning", "canvas": True,
                "title": "Budget & Outcome", "brief": "Budget test",
            })["goal"]
        def mk_node(nid, deps, inp="In"):
            return {
                "id": nid, "phase_id": "p1", "title": f"Task {nid}", "deps": deps,
                "owner_type": "agent", "risk": "low",
                "playbook": {"input": inp, "method": f"Do {nid}", "output": "Out",
                             "resource": f"Src {nid}", "test": f"Test {nid}", "stop": f"Stop {nid}"},
            }
        plan1 = {
            "operation": "replace_plan", "reply": "Init", "summary": "Fork",
            "criteria": [{"id": "c1", "text": "Done", "verifier": "Log", "anti_proxy": "No fakes"}],
            "phases": [{"id": "p1", "title": "Flow"}],
            "milestones": [mk_node("u", []), mk_node("k", ["u"]), mk_node("sib", ["u"])],
        }
        def audit_for(ids, repair_u=None, outcome_q=False):
            steps = []
            for nid in ids:
                deps = {"u": [], "k": ["u"], "sib": ["u"]}[nid]
                st = {"id": nid, "requires": deps, "input": "S", "output": f"out-{nid}", "check": "ok",
                      "result": "ok", "path": f"Src {nid}", "action": f"Do {nid}",
                      "probe": f"Test {nid}", "basis": "assumed"}
                if nid == "u" and repair_u:
                    st.update(result="revise", check="Fix u", repair=repair_u)
                steps.append(st)
            res = {"steps": steps, "counterexample": "Missing tag", "observed": "Held"}
            if outcome_q:
                res["policy_questions"] = [{
                    "question": "What counts as connected?", "options": ["Reply", "Delivered"],
                    "reason": "Defines success unit", "impact": "outcome",
                    "owner": "user", "resolved": False, "safe_default": False,
                }]
            return res

        req1 = {"goal_id": g["id"], "revision": g["revision"], "action": "draft_plan",
                "auto_review": True, "text": "Draft", "request_id": "bg1"}
        with self.store.read() as db:
            ctx1 = gp.read_goal_pm_chat_context(db, self.store.root, req1)
        ctx1.update(fast_provider_cfg={"model": "synthetic"})
        with patch.object(secretary_pulse, "_light_transport",
                          return_value=(json.dumps({**plan1, "design_review": audit_for(["u", "k", "sib"])}), None)):
            t1 = gp.compute_goal_pm_chat_turn(ctx1)
        with self.store.tx() as db:
            g = gp.apply_goal_pm_chat_turn(db, req1, t1)["goal"]

        # Turn 2: k input changes, u is repaired, then deadline < 12s triggers before sib retest!
        plan2 = json.loads(json.dumps(plan1))
        plan2["milestones"][1]["playbook"]["input"] = "In with tag"
        req2 = {"goal_id": g["id"], "revision": g["revision"], "action": "chat",
                "auto_review": True, "text": "Need tag", "request_id": "bg2"}
        with self.store.read() as db:
            ctx2 = gp.read_goal_pm_chat_context(db, self.store.root, req2)
        ctx2.update(fast_provider_cfg={"model": "synthetic"})
        start_mono = _time.monotonic()
        calls = [0]
        def mock_t(_r, _rt, _dl, user_p, *_a, **_kw):
            calls[0] += 1
            payload = json.loads(user_p)
            if "tasks" in payload:
                ids = [t["id"] for t in payload["tasks"]]
                return (json.dumps(audit_for(ids, repair_u={"output": "Out with tag"}, outcome_q=True)), None)
            return (json.dumps(plan2), None)
        with patch("workbench.goal_design_review.time") as timer, \
             patch.object(secretary_pulse, "_light_transport", side_effect=mock_t):
            # 1st check (while loop deadline check after pass 1) returns start+80 (<12s left of +90)
            timer.monotonic.side_effect = [start_mono, start_mono + 10, start_mono + 10, start_mono + 82]
            ctx2["_deadline"] = start_mono + 90
            t2 = gp.compute_goal_pm_chat_turn(ctx2)
        with self.store.tx() as db:
            g = gp.apply_goal_pm_chat_turn(db, req2, t2)["goal"]
            from workbench import goal_chat
            _, cp = goal_chat.context(db, g["id"], "personal")
        self.assertEqual(t2["_review"].report.get("unreviewed"), ["Task sib"])
        self.assertNotIn("sib", (cp.get("reuse") or {}).get("steps", {}))
        self.assertEqual(g["pm_feed"][-1]["decisions"][0]["question"], "What counts as connected?")


if __name__ == "__main__":
    unittest.main()
