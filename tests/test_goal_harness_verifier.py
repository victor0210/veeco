"""Tests for goal_verifier (RevFactory parallel review.js) and goal_harness."""
from __future__ import annotations

import json
import os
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

    def test_goal_pm_cli_json_actions_and_parallel_verifier(self):
        from workbench import goals_plans

        step = {"n": 0, "verifier_calls": 0}

        def fake_goal_model(ctx_bundle, sys_prompt, user_ctx_str):
            if "independent review finder" in user_ctx_str:
                step["verifier_calls"] += 1
                return '{"findings": []}'
            step["n"] += 1
            if step["n"] == 1:
                return (
                    '{"tool_calls": [{"name": "submit_goal_plan", "arguments": {"operation": "replace_plan", "reply": "已按 CLI harness 生成双节点方案。", '
                    '"phases": [{"id": "p1", "title": "执行", "short_title": "执行"}], '
                    '"milestones": ['
                    '{"id": "M1", "phase_id": "p1", "title": "准备数据", "short_title": "准备", "owner_type": "agent", "risk": "low", "deps": [], "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"}}, '
                    '{"id": "M2", "phase_id": "p1", "title": "确认发送", "short_title": "确认", "owner_type": "external", "risk": "external", "deps": ["M1"], "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"}}'
                    '], "criteria": [{"id": "c1", "text": "完成核验", "definition_basis": "given", "verifier": "agent", "anti_proxy": "ok"}]}}], "final_answer": ""}'
                )
            return '{"tool_calls": [], "final_answer": "已按 CLI harness 生成双节点方案。"}'

        ctx_bundle = {
            "goal_id": "g_cli",
            "action": "draft_plan",
            "text": "出一版方案",
            "user_input": "出一版方案",
            "draft_notes": {},
            "skipped_choices": [],
            "selected_choices": [],
            "auto_review": True,
            "goal_detail": {
                "id": "g_cli",
                "title": "CLI 测试专项",
                "brief": "CLI 测试专项",
                "line": "a",
                "status": "planning",
                "canvas": True,
                "phases": [],
                "milestones": [],
                "nodes": [],
                "boundaries": [],
                "criteria": [],
                "due": "",
                "summary": "",
            },
            "fast_provider_cfg": None,
            "has_deepseek_key": False,
            "cli_routing_spec": {"kind": "cli", "cli_id": "antigravity"},
            "store_root": "/tmp",
            "model_params": {},
        }
        rev_stub = goal_design_review.Review(original="", changes={}, report={"state": "simulated"})
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": "1"}):
            with patch.object(goals_plans, "_goal_model_text", side_effect=fake_goal_model):
                with patch("workbench.goal_design_review.run", return_value=rev_stub) as rev_run:
                    res = goals_plans.compute_goal_pm_chat_turn(ctx_bundle)
        self.assertEqual(res.get("operation"), "replace_plan")
        self.assertEqual(len(res.get("milestones") or []), 2)
        self.assertEqual(step["verifier_calls"], 3)
        passed_ctx = rev_run.call_args.args[0]
        self.assertEqual((passed_ctx.get("verifier_result") or {}).get("status"), "complete")


if __name__ == "__main__":
    unittest.main()
