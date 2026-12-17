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

        # Verify advisory warning without false-blocking valid small hybrid plans or keyworded roots
        rt2 = goal_harness.GoalHarnessRuntime({"goal_detail": {"id": "g2"}}, {"用户消息": "设计多渠道按批+每日汇总方案", "当前专项": {"milestones": []}})
        compressed = rt2.execute(
            "validate_plan_draft",
            {
                "phases": [{"id": "p1", "title": "阶段1", "short_title": "阶段1"}],
                "milestones": [
                    {"id": "n1", "phase_id": "p1", "title": "汇总现有客户名单", "owner_type": "agent", "risk": "low", "deps": [], "cadence": {"mode": "batch"}, "playbook": {"input": "a", "method": "b", "output": "c", "test": "t", "stop": "s"}},
                    {"id": "n2", "phase_id": "p1", "title": "外发", "owner_type": "external", "risk": "external", "deps": ["n1"], "playbook": {"input": "a", "method": "b", "output": "c", "test": "t", "stop": "s"}},
                ],
            },
        )
        self.assertTrue(compressed["ok"])
        self.assertEqual(compressed["orphan_synthesis_roots"], [])
        self.assertTrue(compressed["decomposition_warnings"])

        # Criteria kind="human" and cadence.at are valid in schema & host check
        human_crit = goal_harness._PLAN_CRITERIA_SCHEMA["items"]["properties"]["kind"]["enum"]
        self.assertIn("human", human_crit)

    def test_confirmed_findings_block_simulated_and_nonblocking_timeout(self):
        import time as _time
        plan = {
            "title": "Confirmed Defect Goal",
            "summary": "S",
            "due": "",
            "milestones": [
                {"id": "m1", "title": "Step 1", "deps": [], "owner_type": "me", "risk": "external", "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}}
            ],
            "criteria": [{"id": "c1", "text": "Done", "kind": "human", "definition_basis": "given", "verifier": "human", "anti_proxy": "ok"}],
        }
        # Confirmed finding forces state="review" even with verifier status="complete" (and makes 0 extra invoke calls!)
        calls = {"n": 0}
        rev = goal_design_review.run(
            {
                "text": "review",
                "goal_detail": {"id": "g1", "line": "personal", "brief": "B", "boundaries": [], "milestones": plan["milestones"], "criteria": plan["criteria"], "title": "T", "summary": "S", "due": "", "design_notes": []},
                "locale": "zh",
                "_deadline": _time.monotonic() + 30,
                "verifier_result": {
                    "status": "complete",
                    "missing_dimensions": [],
                    "confirmed_count": 1,
                    "findings": [{"node_id": "m1", "defect_type": "unsafe_gate", "verdict": "confirmed", "reason": "Missing explicit approval criterion"}],
                },
            },
            plan,
            None,
            lambda *a: calls.__setitem__("n", calls["n"] + 1),
        )
        self.assertEqual(calls["n"], 0)
        self.assertEqual(rev.report.get("state"), "review")
        self.assertEqual(rev.report.get("confirmed_count"), 1)
        rd = goal_chat._readiness({"milestones": plan["milestones"], "criteria": plan["criteria"]}, {"status": "planning"}, {}, rev.report, False)
        self.assertGreaterEqual(rd["needs_count"], 1)
        self.assertEqual(len(rd["verifier_findings"]), 1)

        # Non-blocking ThreadPoolExecutor must exit within ~2.3s even when a worker sleeps 10s
        t0 = _time.monotonic()
        rep_to = goal_verifier.verify_goal_plan(
            {},
            plan,
            invoke_angle=lambda d, p, pl: (_time.sleep(6.0) if d == "contract_and_feasibility" else {"findings": []}),
            invoke_verifier=lambda p, pl, f: {"verdicts": []},
            timeout_budget_sec=2.0,
        )
        self.assertLess(_time.monotonic() - t0, 3.0)
        self.assertIn("contract_and_feasibility", rep_to["missing_dimensions"])

    def test_patch_plan_nodes_scales_cleanly_to_60_nodes(self):
        phases = [{"id": f"p{i}", "title": f"Phase {i}", "short_title": f"P{i}"} for i in range(1, 7)]
        ms_60 = [
            {
                "id": f"M{i}",
                "phase_id": f"p{((i - 1) // 10) + 1}",
                "title": f"Step {i}",
                "short_title": f"S{i}",
                "owner_type": "agent",
                "risk": "low",
                "deps": [f"M{i - 1}"] if i > 1 and (i - 1) % 10 != 0 else [],
                "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"},
            }
            for i in range(1, 61)
        ]
        rt = goal_harness.GoalHarnessRuntime(
            {"goal_detail": {"id": "g60"}},
            {"当前专项": {"phases": phases, "milestones": ms_60, "criteria": []}},
        )
        out = rt.execute(
            "patch_plan_nodes",
            {
                "reply": "已局部更新 M10 并追加收尾节点 M61。",
                "task_edits": [{"id": "M10", "title": "Updated Step 10"}],
                "add_milestones": [
                    {
                        "id": "M61",
                        "phase_id": "p6",
                        "title": "Final Wrapup",
                        "short_title": "Wrap",
                        "owner_type": "me",
                        "risk": "external",
                        "deps": ["M60"],
                        "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"},
                    }
                ],
            },
        )
        self.assertTrue(out["ok"])
        self.assertEqual(out["node_count"], 61)
        self.assertEqual(len(rt.submitted["milestones"]), 61)
        self.assertEqual(next(m for m in rt.submitted["milestones"] if m["id"] == "M10")["title"], "Updated Step 10")

    def test_goal_pm_cli_json_actions_and_parallel_verifier(self):
        from workbench import goals_plans

        step = {"n": 0, "verifier_calls": 0}

        def fake_goal_model(ctx_bundle, sys_prompt, user_ctx_str):
            if "independent multi-angle Goal plan reviewer" in user_ctx_str:
                step["verifier_calls"] += 1
                return '{"dimensions": {"dag_topology_and_joins": [], "contract_and_feasibility": [], "human_gates_and_epistemic_honesty": []}}'
            step["n"] += 1
            return (
                '{"tool_calls": [{"name": "submit_goal_plan", "arguments": {"operation": "replace_plan", "reply": "已按 CLI harness 生成双节点方案。", '
                '"phases": [{"id": "p1", "title": "执行", "short_title": "执行"}], '
                '"milestones": ['
                '{"id": "M1", "phase_id": "p1", "title": "准备数据", "short_title": "准备", "owner_type": "agent", "risk": "low", "deps": [], "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"}}, '
                '{"id": "M2", "phase_id": "p1", "title": "确认发送", "short_title": "确认", "owner_type": "external", "risk": "external", "deps": ["M1"], "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s"}}'
                '], "criteria": [{"id": "c1", "text": "完成核验", "kind": "human", "definition_basis": "given", "verifier": "agent", "anti_proxy": "ok"}]}}], "final_answer": ""}'
            )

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
        # Terminal tool exited in 1 planning call, single-pass CLI verifier ran 1 merged call!
        self.assertEqual(step["n"], 1)
        self.assertEqual(step["verifier_calls"], 1)
        passed_ctx = rev_run.call_args.args[0]
        self.assertEqual((passed_ctx.get("verifier_result") or {}).get("status"), "complete")

        # 1-hop discuss on fresh planning goal with structured decisions
        disc_calls = {"n": 0}

        def fake_discuss(ctx_bundle, sys_prompt, user_ctx_str):
            disc_calls["n"] += 1
            return json.dumps({
                "tool_calls": [{
                    "name": "submit_goal_plan",
                    "arguments": {
                        "operation": "discuss",
                        "reply": "先对齐口径再出计划。",
                        "decisions": [{
                            "question": "口径？",
                            "options": ["A", "B"],
                            "reason": "决定下游结构",
                            "impact": "outcome",
                            "owner": "user",
                            "resolved": False,
                            "safe_default": False,
                        }],
                    },
                }],
                "final_answer": "",
            }, ensure_ascii=False)

        ctx_disc = dict(ctx_bundle, action="chat", text="我想建连 10 万外部 leads", user_input="我想建连 10 万外部 leads", auto_review=False)
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": "1"}):
            with patch.object(goals_plans, "_goal_model_text", side_effect=fake_discuss):
                dres = goals_plans.compute_goal_pm_chat_turn(ctx_disc)
        self.assertEqual(disc_calls["n"], 1)
        self.assertEqual(dres.get("operation"), "discuss")
        self.assertEqual(len(dres.get("decisions") or []), 1)

    def test_tight_budget_after_draft_sets_partial_verifier_and_skips_extra_llm_sim(self):
        from workbench import goals_plans

        clock = [1000.0]
        calls = {"n": 0}

        def fake_tight_draft(ctx_bundle, sys_prompt, user_ctx_str):
            calls["n"] += 1
            # Simulate 285s elapsed on the real wall clock during draft CLI generation (only 15s left of 300s!)
            clock[0] += 285.0
            return (
                '{"tool_calls": [{"name": "submit_goal_plan", "arguments": {"operation": "replace_plan", "reply": "已起草完成。", '
                '"phases": [{"id": "p1", "title": "执行", "short_title": "执行"}], '
                '"milestones": [{"id": "M1", "phase_id": "p1", "title": "准备数据", "short_title": "准备", "owner_type": "me", "risk": "low", "deps": [], "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}}], '
                '"criteria": [{"id": "c1", "text": "完成", "kind": "human", "definition_basis": "given", "verifier": "human", "anti_proxy": "ok"}]}}], "final_answer": ""}'
            )

        ctx_bundle = {
            "goal_id": "g_tight",
            "action": "draft_plan",
            "text": "出一版方案",
            "user_input": "出一版方案",
            "draft_notes": {},
            "skipped_choices": [],
            "selected_choices": [],
            "auto_review": True,
            "goal_detail": {
                "id": "g_tight",
                "title": "Tight Budget",
                "brief": "Tight Budget",
                "line": "personal",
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
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": "1"}):
            with patch("time.monotonic", side_effect=lambda: clock[0]):
                with patch.object(goals_plans, "_goal_model_text", side_effect=fake_tight_draft):
                    res = goals_plans.compute_goal_pm_chat_turn(ctx_bundle)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(res.get("operation"), "replace_plan")
        self.assertEqual(len(res.get("milestones") or []), 1)
        self.assertEqual((res.get("_review") or {}).report.get("state"), "unchecked")


if __name__ == "__main__":
    unittest.main()
