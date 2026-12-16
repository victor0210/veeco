"""Tests for goal_verifier (RevFactory parallel review.js) and goal_harness."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import goal_chat, goal_design_review, goal_harness, goal_verifier


class GoalVerifierAndHarnessTest(unittest.TestCase):
    def test_parallel_verifier_reports_missing_dimension_and_blocks_simulated_promotion(self):
        plan = {
            "title": "Test Goal",
            "summary": "Summary",
            "due": "2026-12-31",
            "milestones": [
                {
                    "id": "m1",
                    "title": "Step 1",
                    "deps": [],
                    "owner_type": "me",
                    "risk": "low",
                    "playbook": {"input": "a", "method": "b", "output": "c", "resource": "r1", "test": "t1", "stop": "s1"},
                }
            ],
            "criteria": [{"id": "c1", "text": "Done", "definition_basis": "given", "verifier": "human", "anti_proxy": "ok"}],
        }

        def invoke_angle(dim, prompt, _p):
            if dim == "contract_and_feasibility":
                raise TimeoutError("simulated timeout")
            return {"findings": [{"node_id": "m1", "defect_type": "minor_check", "severity": "medium", "reason": "check"}]}

        def invoke_verifier(prompt, _p, findings):
            return {"verdicts": [{"node_id": f["node_id"], "defect_type": f["defect_type"], "verdict": "refuted", "evidence": "ok"} for f in findings]}

        rep = goal_verifier.verify_goal_plan(
            {"design_notes": []}, plan, invoke_angle=invoke_angle, invoke_verifier=invoke_verifier, timeout_budget_sec=5.0
        )
        self.assertEqual(rep["status"], "partial")
        self.assertEqual(rep["missing_dimensions"], ["contract_and_feasibility"])

        # G5 honesty: passing missing_dimensions into goal_design_review.run must block promotion to "simulated"
        detail = {
            "id": "g1", "line": "", "title": "Test Goal", "summary": "Summary", "brief": "Brief",
            "due": "2026-12-31", "boundaries": [], "milestones": plan["milestones"], "criteria": plan["criteria"],
            "design_notes": [],
        }

        def sim_invoke(_ctx, _prompt, _payload):
            return {
                "example": "ex",
                "observed": "obs",
                "counterexample": "ce",
                "advice": "looks good",
                "steps": [
                    {
                        "id": "m1",
                        "requires": [],
                        "path": "r1",
                        "action": "b",
                        "probe": "t1",
                        "basis": "given",
                        "result": "ok",
                        "check": "ok",
                        "output": "out",
                    }
                ],
                "policy_questions": [],
            }

        import time
        rev = goal_design_review.run(
            {
                "goal_detail": detail,
                "text": "review this plan",
                "locale": "zh",
                "_deadline": time.monotonic() + 30,
                "verifier_result": rep,
            },
            plan,
            None,
            sim_invoke,
        )
        self.assertNotEqual(rev.report.get("state"), "simulated")
        self.assertEqual(rev.report.get("missing_dimensions"), ["contract_and_feasibility"])

        # Surface missing_dimensions in goal_chat._readiness
        rd = goal_chat._readiness(
            {"milestones": plan["milestones"], "criteria": plan["criteria"]},
            {"status": "planning"},
            {},
            rev.report,
            False,
        )
        self.assertEqual(rd["verifier_missing_dims"], ["contract_and_feasibility"])
        self.assertGreaterEqual(rd["unverified_count"], 1)

    def test_goal_harness_rejects_underdecomposed_hybrid_and_gate_downgrade(self):
        existing_ms = [
            {
                "id": "M6",
                "title": "外部联系",
                "owner_type": "external",
                "risk": "external",
                "deps": [],
                "cadence": {"mode": "batch"},
                "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"},
            }
        ]
        ctx_payload = {
            "用户消息": "改一下",
            "当前专项": {"title": "Hybrid", "brief": "B", "milestones": existing_ms},
        }
        rt = goal_harness.GoalHarnessRuntime({"goal_detail": {"id": "g1"}}, ctx_payload)
        bad_submit = rt.execute(
            "submit_goal_plan",
            {
                "operation": "replace_plan",
                "reply": "ok",
                "milestones": [{"id": "M6", "title": "外部联系", "owner_type": "agent", "risk": "external", "deps": []}],
            },
        )
        self.assertFalse(bad_submit["ok"])
        self.assertIn("M6", bad_submit["preserved_gate_violations"])

        # Also test new hybrid DAG compression warning in validate_plan_draft
        rt2 = goal_harness.GoalHarnessRuntime({"goal_detail": {"id": "g2"}}, {"用户消息": "设计多渠道按批+每日汇总方案", "当前专项": {"milestones": []}})
        compressed = rt2.execute(
            "validate_plan_draft",
            {
                "milestones": [
                    {"id": "n1", "title": "收集", "owner_type": "agent", "risk": "low", "deps": [], "cadence": {"mode": "batch"}, "playbook": {"input": "a", "method": "b", "output": "c", "test": "t", "stop": "s"}},
                    {"id": "n2", "title": "外发", "owner_type": "external", "risk": "external", "deps": ["n1"], "playbook": {"input": "a", "method": "b", "output": "c", "test": "t", "stop": "s"}},
                ]
            },
        )
        self.assertFalse(compressed["ok"])
        self.assertTrue(compressed["decomposition_warnings"])


if __name__ == "__main__":
    unittest.main()
