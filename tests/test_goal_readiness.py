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


if __name__ == "__main__":
    unittest.main()
