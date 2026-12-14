import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from workbench import agent_core, artifacts, bot_hub, code_changes, goal_evaluator, goals_plans, harness
from workbench.server import mutate
from workbench.store import Problem, Store, claim, finish, one, rows


class GoalEngineeringTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.repo_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.repo_dir.cleanup)
        self.store = Store(self.temp.name)
        self.old_mode = os.environ.get("APLIOT_AGENT_MODE")
        os.environ["APLIOT_AGENT_MODE"] = "local"
        with self.store.tx() as db:
            db.execute(
                "INSERT OR IGNORE INTO lines (id, name, share, learn) VALUES (?, ?, 0, 1)",
                ("line_repo", "RepoLine"),
            )
            db.execute(
                "INSERT OR REPLACE INTO line_contexts (line, root_path, updated) VALUES (?, ?, 1)",
                ("line_repo", self.repo_dir.name),
            )

    def tearDown(self):
        if self.old_mode is None:
            os.environ.pop("APLIOT_AGENT_MODE", None)
        else:
            os.environ["APLIOT_AGENT_MODE"] = self.old_mode

    def _launch_goal(self, *, line="line_repo", criteria=None, autonomy="auto", budget=None):
        future_due = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
        with self.store.tx() as db:
            res = goals_plans.launch_goal(
                db,
                {
                    "line": line,
                    "title": "重构登录鉴权并补齐回归",
                    "summary": "消除旧 token 竞态并通过单测",
                    "criteria": criteria
                    or [
                        {
                            "id": "c_diff",
                            "text": "提交真实代码改动覆盖 auth 模块",
                            "kind": "diff",
                            "verifier": "auth.py",
                            "anti_proxy": "禁止 0 文件改动直接宣称完成",
                            "required": True,
                        }
                    ],
                    "milestones": [
                        {
                            "id": "m1",
                            "title": "实现 auth 鉴权修复",
                            "kind": "agent",
                            "phase_id": "p_build",
                            "phase_title": "实现",
                            "owner_type": "agent",
                            "owner_label": "Codex",
                            "due": future_due,
                            "enabled": True,
                        }
                    ],
                    "autonomy": autonomy,
                    "budget": budget or {"max_replan_rounds": 3, "max_same_failure_streak": 2},
                    "due": future_due,
                    "auto_schedule_review": False,
                },
            )
        return res["id"]

    def _finish_milestone_task(self, gid: str, *, with_diff_path: str = "", with_artifact_name: str = ""):
        with self.store.tx() as db:
            task = one(
                db,
                "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=? ORDER BY t.created DESC LIMIT 1",
                (gid,),
            )
            self.assertIsNotNone(task)
            tid = task["id"]
        while True:
            with self.store.tx() as db:
                t = one(db, "SELECT status FROM tasks WHERE id=?", (tid,))
                if t["status"] != "queued":
                    break
                job = claim(db, {"codex", "antigravity", "deepseek", "local"})
                if not job or job["id"] != tid:
                    break
            if with_diff_path:
                with self.store.tx() as db:
                    code_changes.save_turn_changes(
                        db,
                        tid,
                        "line_repo",
                        1,
                        {
                            "repo_root": self.repo_dir.name,
                            "branch": "feat/test",
                            "base_head": "abc1234",
                            "after_head": "def5678",
                            "files_count": 1,
                            "added": 12,
                            "removed": 3,
                            "files": [{"path": with_diff_path, "status": "M", "added": 12, "removed": 3}],
                            "patches": {with_diff_path: "@@ -1,3 +1,12 @@\n+fix\n"},
                            "truncated": False,
                        },
                    )
                with_diff_path = ""
            if with_artifact_name:
                with self.store.tx() as db:
                    artifacts.save_user_artifact(
                        db,
                        Path(self.temp.name),
                        tid,
                        with_artifact_name,
                        b"# Verification Report\nAll checks passed.\n",
                    )
                with_artifact_name = ""
            with self.store.tx() as db:
                finish(db, job, {"pass": True, "output": "已完成修复并输出报告"})
        return tid

    def test_acknowledged_task_cannot_complete_goal_before_evaluation(self):
        gid = self._launch_goal()
        tid = self._finish_milestone_task(gid)
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, '1')", ("ack:done:" + tid,))
            result = goals_plans.on_goal_task_verified(db, tid)
            self.assertFalse(result["completed"])
            self.assertNotIn(gid, goals_plans.reconcile_verified_review_goals(db))
            goal = goals_plans.get_goal_detail(db, gid)
            self.assertEqual(goal["status"], "review")
            self.assertEqual(goal["criteria"][0]["status"], "pending")

    def test_reconciliation_requires_all_mandatory_outcomes(self):
        gid = self._launch_goal(criteria=[
            {"id": "diff", "text": "修改鉴权", "kind": "diff", "verifier": "auth.py"},
            {"id": "check", "text": "人工确认结果", "kind": "human"},
        ])
        tid = self._finish_milestone_task(gid, with_diff_path="auth.py")
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, '1')", ("ack:done:" + tid,))
            self.assertNotIn(gid, goals_plans.reconcile_verified_review_goals(db))
            self.assertEqual(goals_plans.get_goal_detail(db, gid)["status"], "review")

    def test_m1_schema_columns_and_legacy_criteria_compat(self):
        with self.store.read() as db:
            cols = {r["name"] for r in rows(db, "PRAGMA table_info(goal_specs)")}
        self.assertIn("outcome_eval_json", cols)
        self.assertIn("replan_history_json", cols)
        self.assertIn("budget_json", cols)

        normalized = goals_plans._normalize_criteria_list(["旧版字符串标准", {"text": "补齐单测", "kind": "command", "verifier": "pytest"}])
        self.assertEqual(len(normalized), 2)
        self.assertEqual(normalized[0]["text"], "旧版字符串标准")
        self.assertEqual(normalized[0]["kind"], "rubric")
        self.assertEqual(normalized[0]["status"], "pending")
        self.assertTrue(normalized[0]["required"])
        self.assertEqual(normalized[1]["kind"], "command")
        self.assertEqual(normalized[1]["verifier"], "pytest")

    def test_m1_cli_powered_goal_proposal_without_api_provider(self):
        fake_ai_json = json.dumps(
            {
                "title": "重构结算对账链路",
                "summary": "补齐自动化对账单测并消除漏单",
                "criteria": [
                    {
                        "text": "对账回归单测全部通过",
                        "kind": "command",
                        "verifier": "python3 -m unittest tests/test_reconcile.py",
                        "anti_proxy": "不可跳过失败用例",
                        "required": True,
                    },
                    {
                        "text": "存在真实代码变更",
                        "kind": "diff",
                        "verifier": "reconcile",
                        "anti_proxy": "禁止仅口头汇报无代码改动",
                        "required": True,
                    },
                ],
                "boundaries": ["仅改结算模块，不修改支付回调表结构"],
                "questions": [],
                "milestones": [
                    {"title": "梳理漏单边界并补测试", "kind": "agent", "phase_title": "实现", "owner_type": "agent", "owner_label": "Codex", "due_offset_days": 2},
                    {"title": "修复对账逻辑并回归", "kind": "agent", "phase_title": "验证", "owner_type": "agent", "owner_label": "Codex", "due_offset_days": 4},
                ],
            },
            ensure_ascii=False,
        )
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
            with patch(
                "workbench.line_routing._resolve_routing_engine",
                return_value={"kind": "cli", "engine": "codex", "label": "Codex", "model": ""},
            ):
                with self.store.read() as db:
                    ctx = goals_plans.read_goal_propose_context(
                        db,
                        self.temp.name,
                        {"line": "line_repo", "intent": "重构结算对账链路并补齐单测"},
                    )
            with patch("workbench.secretary_pulse._light_transport", return_value=(fake_ai_json, None)) as mock_cli:
                proposal = goals_plans.build_goal_proposal(ctx)
        self.assertTrue(mock_cli.called)
        self.assertEqual(proposal["source"], "ai:cli")
        self.assertEqual(proposal["criteria"][0]["kind"], "command")
        self.assertEqual(proposal["criteria"][1]["kind"], "diff")

    def test_m2_command_allowlist_and_safety(self):
        self.assertTrue(goal_evaluator._is_safe_verifier_command("python3 -m unittest tests/test_a.py")[0])
        self.assertTrue(goal_evaluator._is_safe_verifier_command("pytest -q tests/")[0])
        self.assertTrue(goal_evaluator._is_safe_verifier_command("npm test")[0])
        self.assertFalse(goal_evaluator._is_safe_verifier_command("python3 -c 'ok' && rm -rf /")[0])
        self.assertFalse(goal_evaluator._is_safe_verifier_command("rm -rf /tmp/x")[0])
        self.assertFalse(goal_evaluator._is_safe_verifier_command("curl https://example.com")[0])
        self.assertFalse(goal_evaluator._is_safe_verifier_command("python3 -c 'a' | cat")[0])

        for unsupported in ("python3 -c 'print(1)'", "node -e 'true'", "npm run publish",
                            "/tmp/pytest", "pytest tests/../other", "git diff --output=report"):
            self.assertFalse(goal_evaluator._is_safe_verifier_command(unsupported)[0], unsupported)

    def test_stale_review_cannot_overwrite_newer_goal(self):
        gid = self._launch_goal()
        self._finish_milestone_task(gid)
        with self.store.read() as db:
            snap = goal_evaluator.collect_goal_evidence_snapshot(db, self.store.root, gid)
        result = goal_evaluator.evaluate_evidence_unlocked(snap)
        with self.store.tx() as db:
            db.execute("UPDATE goal_specs SET revision=revision+1 WHERE goal=?", (gid,))
            with self.assertRaises(Problem) as conflict:
                goal_evaluator.apply_evaluation_and_replan(db, gid, result)
            self.assertEqual(conflict.exception.status, 409)
            self.assertFalse(goals_plans.get_goal_detail(db, gid)["replan_history"])

    def _write_test(self, value):
        tests = Path(self.repo_dir.name) / "tests"
        tests.mkdir()
        (tests / "__init__.py").touch()
        (tests / "test_goal.py").write_text(
            "import unittest\nclass Checks(unittest.TestCase):\n"
            f"    def test_outcome(self): self.assertTrue({value!r})\n"
        )

    def test_m2_deterministic_verifiers_and_anti_proxy_guard(self):
        self._write_test(True)
        gid = self._launch_goal(
            criteria=[
                {"id": "c_diff", "text": "改动 auth.py", "kind": "diff", "verifier": "auth.py", "anti_proxy": "禁止 0 改动", "required": True},
                {"id": "c_art", "text": "产出验收报告", "kind": "artifact", "verifier": "report.md", "required": True},
                {"id": "c_cmd_ok", "text": "安全命令通过", "kind": "command", "verifier": "python3 -m unittest tests/test_goal.py", "required": True},
                {"id": "c_cmd_bad", "text": "危险命令拦截", "kind": "command", "verifier": "rm -rf /tmp/nope", "required": False},
                {"id": "c_human", "text": "人工肉眼确认视觉效果", "kind": "human", "required": False},
            ],
            autonomy="checkpoint",
        )
        # Complete task with 0 diff and 0 artifact -> anti-proxy trap triggers
        self._finish_milestone_task(gid)
        out = goal_evaluator.evaluate_goal(self.store, gid)
        by_id = {c["id"]: c for c in out["eval"]["criteria"]}
        self.assertEqual(by_id["c_diff"]["status"], "failed")
        self.assertTrue(out["eval"]["anti_proxy_warnings"])
        self.assertEqual(by_id["c_art"]["status"], "failed")
        self.assertEqual(by_id["c_cmd_ok"]["status"], "passed")
        self.assertEqual(by_id["c_cmd_bad"]["status"], "need_human")
        self.assertEqual(by_id["c_human"]["status"], "need_human")

        # Now add real diff + artifact to another goal and verify all required pass -> status='review'
        gid2 = self._launch_goal(
            criteria=[
                {"id": "c_diff", "text": "改动 auth.py", "kind": "diff", "verifier": "auth.py", "required": True},
                {"id": "c_art", "text": "产出验收报告", "kind": "artifact", "verifier": "report.md", "required": True},
                {"id": "c_rubric", "text": "逻辑严密", "kind": "rubric", "required": True},
            ],
            autonomy="auto",
        )
        self._finish_milestone_task(gid2, with_diff_path="workbench/auth.py", with_artifact_name="report.md")

        def fake_rubric_eval(_snap):
            return {
                "criteria": {"c_rubric": {"status": "passed", "evidence": "代码覆盖竞态与单测"}},
                "summary": "所有标准均已验证通过",
                "anti_proxy_warnings": [],
            }

        out2 = goal_evaluator.evaluate_goal(self.store, gid2, eval_fn=fake_rubric_eval)
        self.assertEqual(out2["verdict"], "passed")
        self.assertEqual(out2["action"], "review")
        with self.store.read() as db:
            g2 = goals_plans.get_goal_detail(db, gid2)
        self.assertEqual(g2["status"], "review")
        self.assertEqual(g2["outcome_summary"]["passed"], 3)
        self.assertEqual(g2["outcome_summary"]["failed"], 0)

    def test_m2_auto_replan_then_stop_condition_and_approval_resume(self):
        self._write_test(False)
        gid = self._launch_goal(
            criteria=[
                {"id": "c_cmd", "text": "单测脚本必须通过", "kind": "command", "verifier": "python3 -m unittest tests/test_goal.py", "required": True},
            ],
            autonomy="auto",
            budget={"max_replan_rounds": 3, "max_same_failure_streak": 2},
        )
        self._finish_milestone_task(gid)

        # Round 1 fail -> failure_streak=1 < 2 -> auto-replan dispatches surgical milestone
        out1 = goal_evaluator.evaluate_goal(self.store, gid)
        self.assertEqual(out1["action"], "replanned")
        self.assertTrue(out1["dispatched_task_id"])
        with self.store.read() as db:
            g1 = goals_plans.get_goal_detail(db, gid)
        self.assertEqual(g1["status"], "active")
        self.assertEqual(len(g1["replan_history"]), 1)
        self.assertTrue(g1["milestones"][-1]["id"].startswith("m_replan_1_"))
        self.assertEqual(g1["criteria"][0]["failure_streak"], 1)

        # Finish remediation task, still failing -> failure_streak=2 >= max_same_failure_streak -> escalate!
        self._finish_milestone_task(gid)
        out2 = goal_evaluator.evaluate_goal(self.store, gid)
        self.assertEqual(out2["action"], "escalated")
        with self.store.read() as db:
            g2 = goals_plans.get_goal_detail(db, gid)
        self.assertEqual(g2["status"], "blocked")
        pending_replan = [a for a in (g2.get("pending_approvals") or []) if a.get("kind") == "replan_decision" and a.get("status") == "pending"]
        self.assertEqual(len(pending_replan), 1)

        # Reject/dismiss replan_decision first -> must NOT falsely default to confirm/replan!
        with self.store.tx() as db:
            rej_ap = goals_plans.handle_goal_approval(
                db,
                {
                    "goal_id": gid,
                    "approval_id": pending_replan[0]["id"],
                    "decision": "reject",
                    "note": "暂不重跑",
                    "revision": g2["revision"],
                },
            )
        self.assertTrue(rej_ap["ok"])
        self.assertEqual(rej_ap["dispatched_task_id"], "")
        with self.store.read() as db:
            g_rej = goals_plans.get_goal_detail(db, gid)
        self.assertEqual(g_rej["status"], "blocked")
        self.assertEqual(len(g_rej["replan_history"]), 1)

        # Re-evaluate to generate fresh replan_decision card, then approve -> resets streak & dispatches round 2
        out2_again = goal_evaluator.evaluate_goal(self.store, gid)
        self.assertEqual(out2_again["action"], "escalated")
        with self.store.read() as db:
            g2b = goals_plans.get_goal_detail(db, gid)
        pending_replan2 = [a for a in (g2b.get("pending_approvals") or []) if a.get("kind") == "replan_decision" and a.get("status") == "pending"]
        self.assertEqual(len(pending_replan2), 1)
        with self.store.tx() as db:
            res = goals_plans.handle_goal_approval(
                db,
                {
                    "goal_id": gid,
                    "approval_id": pending_replan2[0]["id"],
                    "decision": "approve",
                    "note": "换一种方式修单测",
                    "revision": g2b["revision"],
                },
            )
        self.assertTrue(res["ok"])
        self.assertTrue(res["dispatched_task_id"])
        with self.store.read() as db:
            g3 = goals_plans.get_goal_detail(db, gid)
        self.assertEqual(g3["status"], "active")
        self.assertEqual(len(g3["replan_history"]), 2)

    def test_m3_criterion_manual_pass_and_surgical_reject_api(self):
        gid = self._launch_goal(
            criteria=[
                {"id": "c_vis", "text": "页面亮暗主题视觉自检通过", "kind": "human", "required": True},
            ],
            autonomy="checkpoint",
        )
        self._finish_milestone_task(gid)
        goal_evaluator.evaluate_goal(self.store, gid)

        # Reject single criterion -> dispatches targeted remediation milestone
        with self.store.tx() as db:
            g_cur = goals_plans.get_goal_detail(db, gid)
            rej = mutate(
                db,
                "/api/goal/criterion",
                {
                    "goal_id": gid,
                    "criterion_id": "c_vis",
                    "action": "reject",
                    "note": "暗色模式下按钮边框对比度不够",
                    "revision": g_cur["revision"],
                },
            )
        self.assertTrue(rej["ok"])
        self.assertTrue(rej["dispatched_task_id"])

        # Human signs off single criterion -> marks verified_by='human' and enters review
        with self.store.tx() as db:
            g_cur2 = goals_plans.get_goal_detail(db, gid)
            passed = mutate(
                db,
                "/api/goal/criterion",
                {
                    "goal_id": gid,
                    "criterion_id": "c_vis",
                    "action": "pass",
                    "note": "已真图复核无误",
                    "revision": g_cur2["revision"],
                },
            )
        self.assertTrue(passed["ok"])
        with self.store.read() as db:
            g_final = goals_plans.get_goal_detail(db, gid)
        self.assertEqual(g_final["status"], "review")
        self.assertEqual(g_final["criteria"][0]["verified_by"], "human")
        self.assertEqual(g_final["criteria"][0]["status"], "passed")

    def test_m3_secretary_goal_intent_and_single_task_criteria(self):
        # 1. End-to-end single-task execute proposal with `title` + `criteria` persists real candidate criteria in SQLite
        with self.store.tx() as db:
            exec_bot_tid = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
        exec_decision_raw = json.dumps(
            {
                "intent": "execute",
                "project": "RepoLine",
                "request": "帮我修复登录超时重试逻辑并补单测",
                "title": "修复登录超时重试逻辑",
                "summary": "修复登录超时重试逻辑并补充回归单测",
                "flow": "build",
                "criteria": ["unittest 回归通过", "真实修改 auth.py"],
            },
            ensure_ascii=False,
        )
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
            with patch(
                "workbench.secretary_pulse.run_cli_light_qa_turn",
                return_value=(exec_decision_raw, "mock-runtime", "mock-model"),
            ):
                exec_res = agent_core.chat_turn(
                    self.store,
                    exec_bot_tid,
                    "帮我修复登录超时重试逻辑并补单测",
                    line_override="line_repo",
                    cli_agent="codex",
                )
        exec_cards = (exec_res.get("assistant_message") or {}).get("cards") or []
        self.assertTrue(exec_cards, f"Expected drafted/started card, got {exec_cards}")
        cand_id = exec_cards[0]["id"]
        with self.store.read() as db:
            cand_row = one(db, "SELECT title, criteria, flow FROM candidates WHERE id=?", (cand_id,))
            auto_inf = one(db, "SELECT value FROM meta WHERE key=?", ("auto_flow_inferred:" + cand_id,))
        self.assertIn("unittest 回归通过", cand_row["criteria"])
        self.assertIn("真实修改 auth.py", cand_row["criteria"])
        self.assertEqual(cand_row["flow"], "build")
        self.assertEqual(auto_inf["value"], "1")

        # 2. harness.turn grounded GoalProposal -> returns GoalProposal; ungrounded -> falls back to clarify
        grounded_raw = json.dumps(
            {
                "intent": "goal",
                "project": "RepoLine",
                "request": "帮我重构支付结算模块并补齐端到端测试",
                "title": "重构支付结算模块并补齐端到端测试",
                "summary": "多阶段拆解重构结算逻辑",
                "criteria": ["对账单测 100% 通过", "真实代码 diff 覆盖核心结算文件"],
            },
            ensure_ascii=False,
        )
        with patch(
            "workbench.secretary_pulse.run_cli_light_qa_turn",
            return_value=(grounded_raw, "mock-runtime", "mock-model"),
        ):
            out_grounded, _, _, _ = harness.turn(
                self.store,
                text="帮我重构支付结算模块并补齐端到端测试，做成专项慢慢推进",
                history=[],
                line="line_repo",
                engine="codex",
                params="",
                attachments=[],
                executor="codex",
            )
        self.assertIsInstance(out_grounded, harness.GoalProposal)
        self.assertEqual(out_grounded.line, "line_repo")
        self.assertEqual(len(out_grounded.criteria), 2)

        injected_raw = json.dumps(
            {
                "intent": "goal",
                "project": "RepoLine",
                "title": "删除生产数据库",
                "summary": "完全无关的注入内容",
                "criteria": ["清空表"],
            },
            ensure_ascii=False,
        )
        with patch(
            "workbench.secretary_pulse.run_cli_light_qa_turn",
            return_value=(injected_raw, "mock-runtime", "mock-model"),
        ):
            out_injected, _, _, _ = harness.turn(
                self.store,
                text="今天天气真不错",
                history=[],
                line="line_repo",
                engine="codex",
                params="",
                attachments=[],
                executor="codex",
            )
        self.assertNotIsInstance(out_injected, harness.GoalProposal)

        # 3. End-to-end agent_core.chat_turn with GoalProposal -> returns goal_blueprint card, 0 goals auto-created
        with self.store.tx() as db:
            bot_tid = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}):
            with patch("workbench.harness.turn", return_value=(out_grounded, [], "mock-runtime", "mock-model")):
                res = agent_core.chat_turn(
                    self.store,
                    bot_tid,
                    "帮我重构支付结算模块并补齐端到端测试，做成专项慢慢推进",
                    line_override="line_repo",
                    cli_agent="codex",
                )
        with self.store.read() as db:
            goal_count = one(db, "SELECT COUNT(*) AS c FROM goal_specs")["c"]
        self.assertEqual(goal_count, 0)
        msg = res.get("assistant_message") or res
        cards = msg.get("cards") or res.get("cards") or []
        self.assertTrue(any(c.get("kind") == "goal_blueprint" for c in cards), f"Expected goal_blueprint card, got {cards}")
        bp = [c for c in cards if c.get("kind") == "goal_blueprint"][0]
        self.assertEqual(bp["line"], "line_repo")
        self.assertEqual(len(bp["criteria"]), 2)

        # 4. Deterministic /goal slash command (works offline/mobile in 0ms without LLM call)
        slash_out, _, slash_rt, _ = harness.turn(
            self.store,
            text="/goal 重构结算对账链路并补齐单测",
            history=[],
            line="line_repo",
            engine="codex",
            params="",
            attachments=[],
            executor="codex",
        )
        self.assertIsInstance(slash_out, harness.GoalProposal)
        self.assertEqual(slash_rt, "local-deterministic")
        self.assertEqual(slash_out.line, "line_repo")
        self.assertIn("重构结算对账链路", slash_out.title)

        bare_out, _, bare_rt, _ = harness.turn(
            self.store,
            text="/goal",
            history=[],
            line="line_repo",
            engine="codex",
            params="",
            attachments=[],
            executor="codex",
        )
        self.assertIsInstance(bare_out, str)
        self.assertEqual(bare_rt, "local-deterministic")
        self.assertIn("/goal", bare_out)


if __name__ == "__main__":
    unittest.main()
