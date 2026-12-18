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
                from workbench import brain_harness
                self.assertEqual(brain_harness.TurnBudget().started_at, clock[0])
                with patch.object(goals_plans, "_goal_model_text", side_effect=fake_tight_draft):
                    res = goals_plans.compute_goal_pm_chat_turn(ctx_bundle)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(res.get("operation"), "replace_plan")
        self.assertEqual(len(res.get("milestones") or []), 1)
        self.assertEqual((res.get("_review") or {}).report.get("state"), "unchecked")

    def test_async_skeleton_draft_returns_without_blocking_and_enriches_without_revision_bump(self):
        from workbench import goal_jobs, goals_plans, task_plans
        from workbench.store import Store

        # Verify task_plans extraction & re-export intact
        self.assertIs(goals_plans.confirm_task_plan, task_plans.confirm_task_plan)
        self.assertIs(goals_plans.init_task_plan, task_plans.init_task_plan)

        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            with store.tx() as db:
                goals_plans.ensure_schema_columns(db)
                g_res = goals_plans.launch_goal(
                    db,
                    {"line": "personal", "mode": "planning", "canvas": True, "title": "Async Skeleton", "brief": "B"},
                )
                gid = g_res["goal"]["id"]

            req = {"goal_id": gid, "revision": g_res["goal"]["revision"], "action": "draft_plan", "auto_review": True, "text": "出方案", "request_id": "skel1"}
            with store.read() as db:
                ctx = dict(goals_plans.read_goal_pm_chat_context(db, store.root, req), async_post_jobs=True)
            ctx["cli_routing_spec"] = {"kind": "cli", "cli_id": "antigravity"}

            calls = {"n": 0}

            def fake_skeleton_draft(_ctx_bundle, _sys, _usr):
                calls["n"] += 1
                return (
                    '{"tool_calls": [{"name": "submit_goal_plan", "arguments": {"operation": "replace_plan", '
                    '"reply": "已按阶段拆解出 2 节点骨架。", '
                    '"phases": [{"id": "p1", "title": "执行阶段", "short_title": "执行"}], '
                    '"milestones": ['
                    '{"id": "M1", "phase_id": "p1", "title": "采集样本", "short_title": "采集", "owner_type": "agent", "risk": "low", "deps": [], "cadence": {"mode": "window", "at": "18:00"}}, '
                    '{"id": "M2", "phase_id": "p1", "title": "批量清洗", "short_title": "清洗", "owner_type": "agent", "risk": "low", "deps": ["M1"], "cadence": {"mode": "batch"}}'
                    '], '
                    '"criteria": [{"id": "c1", "text": "净新增 10 万条", "kind": "human", "definition_basis": "given", "verifier": "CRM", "anti_proxy": "去重"}], '
                    '"decisions": [{"question": "口径", "options": ["A", "B"], "reason": "影响范围", "impact": "scope", "owner": "user", "resolved": false, "safe_default": false}]'
                    '}}], "final_answer": ""}'
                )

            with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_CLI": "1"}):
                with patch.object(goals_plans, "_goal_model_text", side_effect=fake_skeleton_draft):
                    turn = goals_plans.compute_goal_pm_chat_turn(ctx)

            # Skeleton draft finishes in ONE call, auto-heals M1(window)->M2(batch), and skips blocking sync verifier
            self.assertEqual(calls["n"], 1)
            self.assertEqual(turn.get("operation"), "replace_plan")
            self.assertEqual((turn.get("_review") or {}).report.get("state"), "pending")
            self.assertEqual(len(turn.get("_bg_enrichment", {}).get("skeleton_node_ids") or []), 2)

            with store.tx() as db:
                applied = goals_plans.apply_goal_pm_chat_turn(db, req, turn)
            rev_before = applied["goal"]["revision"]
            self.assertEqual(applied["goal"]["bg_enrichment"]["status"], "pending")
            self.assertTrue(applied["goal"]["bg_enrichment"]["hydrating"])
            self.assertEqual(applied["goal"]["bg_enrichment"]["total_phases"], 1)
            self.assertEqual(len(applied["goal"]["pm_feed"][-1].get("decisions") or []), 1)

            # Simulate Stage 2 hydration + Stage 3 verification WITHOUT bumping revision
            job = applied["_bg_enrichment_job"]
            merged_ms = list(applied["goal"]["milestones"])
            for m in merged_ms:
                m["playbook"] = {**m["playbook"], "method": "使用 Playwright 公开采集"}
            with store.tx() as db:
                ok, nh = goal_jobs._sync_plan_artifacts_in_tx(
                    db,
                    gid,
                    "personal",
                    rev_before,
                    updated_ms=merged_ms,
                    review_report={"state": "simulated", "verifier_status": "complete", "count": 2, "confirmed_count": 0},
                )
                self.assertTrue(ok)
                db.execute(
                    "UPDATE goal_verifications SET plan_hash=?, status='done', stage='done', hydrating=0, verifying=0, hydrated_phases=1, report_json=? WHERE goal=? AND plan_hash=?",
                    (nh, json.dumps({"state": "simulated", "verifier_status": "complete"}), gid, job["plan_hash"]),
                )
            with store.read() as db:
                after = goals_plans.get_goal_detail(db, gid, store_root=store.root)
            self.assertEqual(after["revision"], rev_before)
            self.assertEqual(after["draft_review"]["state"], "simulated")
            self.assertEqual(len(after["pm_feed"][-1].get("decisions") or []), 1)

    def test_answer_plan_preserves_bg_enrichment_in_draft_response(self) -> None:
        from workbench import goal_chat

        turn = {
            "operation": "replace_plan",
            "reply": "ok",
            "phases": [],
            "milestones": [],
            "_bg_enrichment": {"verifying": True, "hydrating": False, "skeleton_node_ids": []},
        }
        kept = goal_chat.draft_response("answer_plan", turn)
        self.assertIn("_bg_enrichment", kept)
        self.assertEqual(kept["operation"], "replace_plan")
        self.assertEqual(kept["_bg_enrichment"]["verifying"], True)

        clarified = goal_chat.draft_response(
            "clarify_plan",
            {"operation": "replace_plan", "reply": "ok", "_bg_enrichment": {"verifying": True}},
        )
        self.assertNotIn("_bg_enrichment", clarified)
        self.assertEqual(clarified["operation"], "discuss")

    def test_get_goal_detail_reads_done_and_failed_bg_enrichment(self) -> None:
        from workbench import goals_plans
        from workbench.store import Store

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                goals_plans.ensure_schema_columns(db)
                g_res = goals_plans.launch_goal(
                    db,
                    {"line": "personal", "mode": "planning", "canvas": True, "title": "测试异步复核状态读取", "brief": "B"},
                )
                gid = g_res["goal"]["id"]
                rev = g_res["goal"]["revision"]

            turn = {
                "operation": "replace_plan",
                "reply": "已生成方案。",
                "phases": [{"id": "p1", "title": "第一阶段", "short_title": "阶段1", "date_range": "W1"}],
                "milestones": [
                    {
                        "id": "M1",
                        "phase_id": "p1",
                        "title": "收集名单",
                        "short_title": "收集",
                        "owner_type": "agent",
                        "risk": "low",
                        "deps": [],
                        "cadence": {"mode": "batch"},
                        "playbook": {"output": "名单", "method": "筛选", "resource": "公开库", "test": "抽检", "stop": "报错"},
                    }
                ],
                "criteria": [{"id": "c1", "text": "交付有效样本", "kind": "human", "definition_basis": "given"}],
                "_bg_enrichment": {"hydrating": False, "verifying": True, "skeleton_node_ids": []},
            }
            req = {"goal_id": gid, "revision": rev, "action": "draft_plan", "text": "出方案", "request_id": "req-bg-1"}
            with store.tx() as db:
                applied = goals_plans.apply_goal_pm_chat_turn(db, req, turn)
            plan_hash = applied["_bg_enrichment_job"]["plan_hash"]

            # Done status should remain visible even when tree_view enriches phases with pct/done/total
            with store.tx() as db:
                db.execute(
                    """UPDATE goal_verifications
                       SET status='done', stage='done', hydrating=0, verifying=0, report_json=?
                       WHERE goal=? AND plan_hash=?""",
                    (json.dumps({"state": "simulated", "advice": "ok"}), gid, plan_hash),
                )
            with store.read() as db:
                done_detail = goals_plans.get_goal_detail(db, gid, store_root=store.root)
            self.assertEqual((done_detail.get("bg_enrichment") or {}).get("status"), "done")
            self.assertEqual((done_detail.get("draft_review") or {}).get("state"), "simulated")

            # Failed status should remain visible so UI exits pending verification cleanly
            with store.tx() as db:
                db.execute(
                    """UPDATE goal_verifications
                       SET status='failed', stage='verify_angles', hydrating=0, verifying=0, report_json='{}'
                       WHERE goal=? AND plan_hash=?""",
                    (gid, plan_hash),
                )
            with store.read() as db:
                fail_detail = goals_plans.get_goal_detail(db, gid, store_root=store.root)
            self.assertEqual((fail_detail.get("bg_enrichment") or {}).get("status"), "failed")

    def test_answer_plan_forces_patch_and_strips_criteria_and_removals(self) -> None:
        from workbench import brain_harness, goal_harness

        # 1. Terminal tools stay visible on is_last_step when not policy-blocked
        router = brain_harness.ToolRouter(goal_harness.GOAL_TOOL_SPECS)
        vis_last = [s.name for s in router.visible_specs(readonly_only=True)]
        self.assertIn("patch_plan_nodes", vis_last)
        self.assertIn("submit_goal_plan", vis_last)
        router.force_readonly_remaining = True
        self.assertEqual(router.visible_specs(readonly_only=True), [])

        # 2. answer_plan strips criteria & remove_milestone_ids and routes exclusively to patch_plan_nodes
        existing = {
            "phases": [{"id": "p1", "title": "阶段一", "short_title": "阶段1"}],
            "milestones": [
                {
                    "id": "M1",
                    "phase_id": "p1",
                    "title": "定标准",
                    "short_title": "定标准",
                    "owner_type": "me",
                    "risk": "low",
                    "deps": [],
                    "playbook": {"input": "i", "method": "m", "output": "o", "test": "t", "stop": "s", "resource": "r"},
                }
            ],
            "criteria": [{"id": "c1", "text": "旧标准", "definition_basis": "assumed"}],
        }
        seen_sys: list[str] = []

        def fake_cli(sys_txt: str, _usr_txt: str, _dl=None) -> str:
            seen_sys.append(sys_txt)
            return json.dumps({
                "tool_calls": [{
                    "name": "patch_plan_nodes",
                    "arguments": {
                        "reply": "已按选择更新。",
                        "task_edits": [{"id": "M1", "title": "定标准（实际发出 10 万次）"}],
                        "remove_milestone_ids": ["M1"],
                        "criteria": [{"id": "c1", "text": "试图改写标准", "definition_basis": "given"}],
                        "decisions": [],
                    },
                }],
                "final_answer": "",
            })

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": ""}):
            out = goal_harness.plan_with_harness(
                {"action": "answer_plan", "goal_detail": {"id": "g1", "canvas": True, "status": "planning"}},
                {"当前专项": existing},
                prov=None,
                text_invoke=fake_cli,
            )
        self.assertIsNotNone(out)
        self.assertNotIn("submit_goal_plan", seen_sys[0].split("=== TOOL TRANSPORT MODE")[1])
        self.assertIn("patch_plan_nodes", seen_sys[0].split("=== TOOL TRANSPORT MODE")[1])
        self.assertNotIn("criteria", out)
        self.assertEqual(len(out["milestones"]), 1)
        self.assertEqual(out["milestones"][0]["title"], "定标准（实际发出 10 万次）")

    def test_v3_refined_g1_g2_g3_contracts_and_test_stop_protection(self):
        # G1: initial submit_goal_plan rejects empty criteria and <6-node compressed hybrid DAG
        rt_g1 = goal_harness.GoalHarnessRuntime(
            {"goal_detail": {"id": "g1_init"}},
            {"当前专项": {"title": "Multi-channel outreach", "brief": "B", "milestones": [], "criteria": []}},
        )
        no_crit = rt_g1.execute(
            "submit_goal_plan",
            {
                "operation": "replace_plan",
                "reply": "ok",
                "phases": [{"id": "p1", "title": "执行", "short_title": "执行"}],
                "milestones": [
                    {"id": "M1", "phase_id": "p1", "title": "准备", "short_title": "准备", "owner_type": "agent", "risk": "low", "deps": [], "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}},
                ],
                "criteria": [],
            },
        )
        self.assertFalse(no_crit["ok"])
        self.assertTrue(any("criteria" in e for e in no_crit["contract_errors"]))

        under_hyb = rt_g1.execute(
            "submit_goal_plan",
            {
                "operation": "replace_plan",
                "reply": "ok",
                "phases": [{"id": "p1", "title": "执行", "short_title": "执行"}],
                "milestones": [
                    {"id": "M1", "phase_id": "p1", "title": "按批处理", "short_title": "批处理", "owner_type": "agent", "risk": "low", "deps": [], "cadence": {"mode": "batch"}, "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}},
                    {"id": "M2", "phase_id": "p1", "title": "发送邮件", "short_title": "发邮件", "owner_type": "me", "risk": "external", "deps": ["M1"], "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}},
                ],
                "criteria": [{"id": "c1", "text": "达标", "definition_basis": "assumed"}],
            },
        )
        self.assertFalse(under_hyb["ok"])
        self.assertTrue(under_hyb["under_decomposed_hybrid"])

        under_scale = rt_g1.execute(
            "submit_goal_plan",
            {
                "operation": "replace_plan",
                "reply": "ok",
                "scale": {"target": 100000, "unit": "leads"},
                "phases": [{"id": "p1", "title": "执行", "short_title": "执行"}],
                "milestones": [
                    {"id": "M1", "phase_id": "p1", "title": "搜集", "short_title": "搜集", "owner_type": "me", "risk": "low", "deps": [], "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}},
                    {"id": "M2", "phase_id": "p1", "title": "触达", "short_title": "触达", "owner_type": "me", "risk": "external", "deps": ["M1"], "playbook": {"input": "i", "method": "m", "output": "o", "resource": "r", "test": "t", "stop": "s"}},
                ],
                "criteria": [{"id": "c1", "text": "达标", "definition_basis": "assumed"}],
            },
        )
        self.assertFalse(under_scale["ok"])
        self.assertTrue(under_scale["under_decomposed_hybrid"])

        # G2 + G3: patch_plan_nodes surfaces upstream handoff mismatch AND protects test/stop by default
        phases = [{"id": "p1", "title": "P1", "short_title": "P1"}]
        ms_existing = [
            {
                "id": "M6",
                "phase_id": "p1",
                "title": "发布评论",
                "short_title": "评论",
                "owner_type": "me",
                "risk": "external",
                "deps": [],
                "playbook": {"input": "清单", "method": "旧方式", "output": "评论发布回执", "resource": "账号", "test": "ORIGINAL_TEST_RULE", "stop": "ORIGINAL_STOP_RULE"},
            },
            {
                "id": "M9",
                "phase_id": "p1",
                "title": "按批回收评论",
                "short_title": "回收",
                "owner_type": "agent",
                "risk": "low",
                "deps": ["M6"],
                "cadence": {"mode": "batch"},
                "playbook": {"input": "带批号 batch_id 的评论发布回执", "method": "登记", "output": "明细", "resource": "台账", "test": "有批号", "stop": "缺批号"},
            },
        ]
        rt_g23 = goal_harness.GoalHarnessRuntime(
            {"goal_detail": {"id": "g23"}},
            {"当前专项": {"phases": phases, "milestones": ms_existing, "criteria": [{"id": "c1", "text": "达标", "definition_basis": "given"}]}},
        )
        # Patching M6 method WITHOUT fixing M6.output (missing batch_id) -> rejected due to handoff_mismatches!
        bad_patch = rt_g23.execute(
            "patch_plan_nodes",
            {
                "reply": "改了 M6 方法",
                "task_edits": [{"id": "M6", "playbook": {"method": "礼貌署名发布", "test": "CHANGED_TEST", "stop": "CHANGED_STOP"}}],
            },
        )
        self.assertFalse(bad_patch["ok"])
        self.assertTrue(bad_patch["handoff_mismatches"])

        # Unknown task id in task_edits -> rejected instead of silent no-op!
        bad_id = rt_g23.execute("patch_plan_nodes", {"reply": "x", "task_edits": [{"id": "M999", "title": "x"}]})
        self.assertFalse(bad_id["ok"])
        self.assertEqual(bad_id["unknown_task_ids"], ["M999"])

        # Fixing M6.output with batch_id succeeds AND preserves ORIGINAL_TEST_RULE / ORIGINAL_STOP_RULE!
        ok_patch = rt_g23.execute(
            "patch_plan_nodes",
            {
                "reply": "已修补 M6 产出并保留规则。",
                "task_edits": [{"id": "M6", "playbook": {"method": "礼貌署名发布", "output": "带批号 batch_id 的评论发布回执", "test": "DRIFTED_TEST", "stop": "DRIFTED_STOP"}}],
            },
        )
        self.assertTrue(ok_patch["ok"])
        m6_after = next(m for m in rt_g23.submitted["milestones"] if m["id"] == "M6")
        self.assertIn("batch_id", m6_after["playbook"]["output"])
        self.assertEqual(m6_after["playbook"]["method"], "礼貌署名发布")
        self.assertEqual(m6_after["playbook"]["test"], "ORIGINAL_TEST_RULE")
        self.assertEqual(m6_after["playbook"]["stop"], "ORIGINAL_STOP_RULE")

        # Explicit allow_test_stop_edit=True allows updating test/stop
        _, ms_explicit = goal_harness._compile_plan_patch(
            phases,
            ms_existing,
            {"task_edits": [{"id": "M6", "allow_test_stop_edit": True, "playbook": {"test": "EXPLICIT_NEW_TEST"}}]},
        )
        self.assertEqual(next(m for m in ms_explicit if m["id"] == "M6")["playbook"]["test"], "EXPLICIT_NEW_TEST")


if __name__ == "__main__":
    unittest.main()
