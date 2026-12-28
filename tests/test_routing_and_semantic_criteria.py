"""Regression tests for Track 1: lightweight ask + L1 routing and task-semantic criteria."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import agents, composer_models, harness, line_routing, providers, secretary_tools, smart_routing
from workbench.store import Store, confirm, create_candidate, infer_flow, task_phases


class RoutingAndSemanticCriteriaTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = Store(self.root)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('patrol', '日常巡检')")
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('demo', 'Demo 项目')")
            db.execute(
                """INSERT OR REPLACE INTO line_contexts(line, root_path, git_mode, instructions, auto_docs, default_flow, default_agent, default_model_params, updated)
                   VALUES('patrol', '', 'direct', '每周巡检必须输出本周风险清单和周报摘要。', 1, 'build', '', '{}', 1)"""
            )
            repo_dir = self.root / "repo"
            repo_dir.mkdir(exist_ok=True)
            db.execute(
                """INSERT OR REPLACE INTO line_contexts(line, root_path, git_mode, instructions, auto_docs, default_flow, default_agent, default_model_params, updated)
                   VALUES('demo', ?, 'direct', '默认开发流程。', 1, 'build', '', '{}', 1)""",
                (str(repo_dir),),
            )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_runtime(self, *, text: str, locked_line: str = "", offer: dict | None = None):
        projects = [
            {"id": "personal", "name": "个人工作"},
            {"id": "patrol", "name": "日常巡检"},
            {"id": "demo", "name": "Demo 项目"},
        ]
        audit: dict = {}
        return secretary_tools.SecretarySessionRuntime(
            self.store,
            text=text,
            history=[],
            line=locked_line,
            executor="auto",
            projects=projects,
            all_projects=projects,
            focus=None,
            references=[],
            attachments=[],
            offer=offer,
            inspection=None,
            audit=audit,
            ctx_obj={},
            model_label="test-model",
        )

    def test_ask_with_omitted_tier_stays_l1_under_project_reviewer_and_role_stages(self) -> None:
        with self.store.tx() as db:
            composer_models.save_project(db, "patrol", "review", {"agent": "claude", "params": {}})
            role_cfg = {
                "mode": "role",
                "executor": "codex",
                "reviewer": "claude",
                "brief_plan": True,
                "stages": [
                    {"id": "s1", "name": "思考规划", "role": "plan", "agent": "claude"},
                    {"id": "s2", "name": "执行", "role": "execute", "agent": "codex"},
                    {"id": "s3", "name": "独立验收", "role": "review", "agent": "claude"},
                ],
            }
            providers.save_routing_policy(db, self.root, role_cfg)

        rt = self._make_runtime(text="帮我用同一段文本对比两个 TTS 模型并给试听判断")
        out = rt._tool_propose_task_draft({
            "project": "patrol",
            "title": "同输入对比两个 TTS 模型",
            "summary": "生成相同文本的两段音频并比较自然度与停顿",
            "flow": "ask",
            "criteria": "产出同输入对比样本、可打开音频及真实试听判断",
        })
        self.assertTrue(out["ok"])
        draft = rt.result_obj
        self.assertIsInstance(draft, harness.Draft)
        self.assertEqual(draft.route["suggested_flow"], "ask")
        self.assertEqual(draft.route["suggested_tier"], "L1")
        self.assertEqual(draft.data["criteria"], "产出同输入对比样本、可打开音频及真实试听判断")

        with self.store.tx() as db:
            cid = create_candidate(db, draft.data, source="Agent 起草", external="agent-test-ask-1")
            line_routing.save_task_routing_decision(db, cid, draft.route)
            confirm(db, [{"id": cid, "version": 1}])
            crow = db.execute("SELECT flow, criteria FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual(crow["flow"], "brief")
            self.assertEqual(crow["criteria"], "产出同输入对比样本、可打开音频及真实试听判断")
            self.assertEqual(task_phases(db, cid, crow["flow"]), ["直接回复"])
            disp = smart_routing.get_task_dispatch(db, cid)
            self.assertEqual(disp["tier"], "L1")
            self.assertFalse(disp["cross_review"])

    def test_ambiguous_project_offer_preserves_ask_and_criteria_after_selection(self) -> None:
        rt1 = self._make_runtime(text="查一下模型响应时间")
        res1 = rt1._tool_propose_task_draft({
            "project": "",
            "candidate_projects": ["patrol", "demo"],
            "title": "查模型响应时间",
            "summary": "查询当前配置模型的首字延迟",
            "flow": "ask",
            "criteria": "给出真实查询到的首字延迟与采样口径",
        })
        self.assertTrue(res1["awaiting_project_choice"])
        offer = rt1.cards[0]
        self.assertEqual(offer["draft"]["_raw_flow"], "ask")
        self.assertEqual(offer["draft"]["_suggested_tier"], "L1")
        self.assertEqual(offer["draft"]["criteria"], "给出真实查询到的首字延迟与采样口径")

        rt2 = self._make_runtime(text="patrol", offer=offer)
        res2 = rt2._tool_select_pending_choice({"project": "patrol"})
        self.assertTrue(res2["draft_prepared"])
        draft = rt2.result_obj
        self.assertEqual(draft.route["suggested_flow"], "ask")
        self.assertEqual(draft.route["suggested_tier"], "L1")
        self.assertEqual(draft.data["criteria"], "给出真实查询到的首字延迟与采样口径")

    def test_explicit_reviewer_build_and_high_risk_keep_independent_review(self) -> None:
        with self.store.tx() as db:
            # 1) Explicit per-task reviewer overrides light ask shortcut
            cid_rev = create_candidate(db, {
                "line": "patrol",
                "title": "查模型配置并复核",
                "body": "查询模型参数",
                "flow": "ask",
                "agent": "codex",
                "reviewer": "claude",
            })
            line_routing.save_task_routing_decision(db, cid_rev, {
                "semantic_used": True,
                "suggested_flow": "ask",
                "suggested_tier": "L1",
            })
            confirm(db, [{"id": cid_rev, "version": 1}])
            self.assertEqual(task_phases(db, cid_rev, "brief"), ["交付草稿", "验收"])

            # 2) High-risk safety floor still promotes ask to L2
            cid_hi = create_candidate(db, {
                "line": "patrol",
                "title": "删除生产数据库并确认",
                "body": "rm -rf / and drop production table",
                "flow": "ask",
                "agent": "codex",
                "reviewer": "auto",
            })
            line_routing.save_task_routing_decision(db, cid_hi, {
                "semantic_used": True,
                "suggested_flow": "ask",
                "suggested_tier": "L1",
            })
            confirm(db, [{"id": cid_hi, "version": 1}])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_hi)["tier"], "L2")

            # 3) Explicit build flow stays build
            cid_b = create_candidate(db, {
                "line": "demo",
                "title": "修复登录接口报错",
                "body": "修复 login.py 的 500 报错并补单测",
                "flow": "build",
                "agent": "codex",
                "reviewer": "auto",
            })
            confirm(db, [{"id": cid_b, "version": 1}])
            self.assertEqual(db.execute("SELECT flow FROM candidates WHERE id=?", (cid_b,)).fetchone()["flow"], "build")

    def test_infer_flow_readonly_does_not_fall_through_to_default_build(self) -> None:
        flow_ro = infer_flow(
            "看看当前模型列表",
            "查看一下目前配了哪些可用模型",
            line_ctx={"default_flow": "build", "root_path": "", "path_exists": False},
        )
        self.assertEqual(flow_ro, "brief")
        flow_build = infer_flow(
            "修复报错",
            "修改 login.py 修复 500 报错",
            line_ctx={"default_flow": "build", "root_path": str(self.root / "repo"), "path_exists": True},
        )
        self.assertEqual(flow_build, "build")

    def test_line_routing_accepts_ask_and_defaults_l1(self) -> None:
        self.assertIn("ask", line_routing._VALID_SUGGESTED_FLOWS)
        self.assertEqual(line_routing._FLOW_SYNONYMS.get("ask"), "ask")
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "patrol",
                "title": "查一下当前业务指标",
                "body": "查一下当前业务指标",
                "flow": "ask",
                "agent": "codex",
                "reviewer": "auto",
            })
            line_routing.save_task_routing_decision(db, cid, {
                "semantic_used": True,
                "suggested_flow": "ask",
                "suggested_tier": "",
            })
            confirm(db, [{"id": cid, "version": 1}])
            self.assertEqual(task_phases(db, cid, "brief"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid)["tier"], "L1")

    def test_direct_ask_without_routing_decision_and_role_brief_preservation(self) -> None:
        # P1 #1: prompt explicitly advertises "ask"
        sys_p, _ = line_routing._build_routing_prompts(
            catalog=[{"id": "patrol", "name": "日常巡检", "brief": ""}],
            line_names={"patrol": "日常巡检"},
            recent_thread=("", ""),
            user_text="查模型列表",
            ocr_text="",
        )
        self.assertIn('"ask"', sys_p)
        self.assertIn("quick|ask|brief|build|research", sys_p)

        with self.store.tx() as db:
            composer_models.save_project(db, "patrol", "review", {"agent": "claude", "params": {}})
            providers.save_routing_policy(db, self.root, {
                "mode": "role",
                "executor": "codex",
                "reviewer": "claude",
                "brief_plan": True,
                "stages": [
                    {"id": "s1", "name": "规划", "role": "plan", "agent": "claude"},
                    {"id": "s2", "name": "执行", "role": "execute", "agent": "codex"},
                    {"id": "s3", "name": "验收", "role": "review", "agent": "claude"},
                ],
            })
            # P1 #2: direct flow="ask" with NO pre-saved routing_decision still stays L1
            cid_direct = create_candidate(db, {
                "line": "patrol",
                "title": "查模型列表",
                "body": "查看可用模型",
                "flow": "ask",
                "agent": "auto",
                "reviewer": "auto",
            })
            confirm(db, [{"id": cid_direct, "version": 1}])
            self.assertEqual(task_phases(db, cid_direct, "brief"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_direct)["tier"], "L1")
            self.assertFalse(smart_routing.get_task_dispatch(db, cid_direct)["cross_review"])

            # P1 #3: ordinary non-ask brief deliverable STILL respects role custom_stages
            cid_brief = create_candidate(db, {
                "line": "patrol",
                "title": "整理周报",
                "body": "整理本周周报",
                "flow": "auto",
                "agent": "auto",
                "reviewer": "auto",
            })
            line_routing.save_task_routing_decision(db, cid_brief, {
                "semantic_used": True,
                "suggested_flow": "brief",
                "suggested_tier": "L1",
            })
            confirm(db, [{"id": cid_brief, "version": 1}])
            self.assertEqual(task_phases(db, cid_brief, "brief"), ["规划", "执行", "验收"])

    def test_agents_prompt_includes_project_scoping_and_empirical_review_gate(self) -> None:
        base_job = {
            "id": "t1",
            "title": "同输入模型试听对比",
            "body": "比较两段 WAV 输出",
            "criteria": "附可播放 WAV 与真实试听判断",
            "flow": "brief",
            "phase": "直接回复",
            "previous": [],
            "materials": [],
            "notes": [],
            "shared": [],
            "workspace_dir": "/tmp/ws",
            "project_context": {"name": "日常巡检", "instructions": "每周输出周报"},
        }
        # 1) Unbound project (Mac mini case)
        p_unbound = agents._build_prompt(base_job, True, False, [])
        self.assertIn("勿机械套用无关巡检/周报/构建模板", p_unbound)
        self.assertIn("相对路径链接", p_unbound)
        # 2) Writable repo cwd
        p_cwd = agents._build_prompt(
            {**base_job, "project_context": {"name": "Demo", "root_path": str(self.root / "repo"), "path_exists": True, "git_mode": "direct"}},
            True, False, [],
        )
        self.assertIn("勿机械套用无关巡检/周报/构建模板", p_cwd)
        # 3) Read-only repo reference
        p_ro = agents._build_prompt(
            {**base_job, "project_context": {"name": "Demo", "root_path": str(self.root / "repo"), "path_exists": False}},
            False, False, [],
        )
        self.assertIn("勿机械套用无关巡检/周报/构建模板", p_ro)
        # 4) Quick flow prompt
        p_quick = agents._build_prompt({**base_job, "flow": "quick"}, True, False, [])
        self.assertIn("项目级 `instructions` 或巡检/周报模板仅在匹配本任务真实目标时适用", p_quick)
        # 5) Review prompts (full_local, offline sandbox, and continuation review_recheck)
        p_rev_local = agents._build_prompt(base_job, True, True, [])
        p_rev_sbx = agents._build_prompt(base_job, False, True, [])
        p_rev_cont = agents._build_continuation_prompt(
            base_job, True, True, [], session_plan={"resume_reason": "review_recheck", "can_resume": True}
        )
        for rp in (p_rev_local, p_rev_sbx, p_rev_cont):
            self.assertIn("任务语义与实证验收门禁", rp)
            self.assertIn("pass=false", rp)


if __name__ == "__main__":
    unittest.main()
