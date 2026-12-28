"""Tests for P0 shadow steps + single-task live view and P1 L0-L3 adaptive dispatch & project attribution."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from workbench import (
    line_context,
    secretary_graph as sg,
    secretary_prep as sp,
    secretary_store as ss,
    smart_routing,
    stream_bus,
    task_todolist,
)
from workbench.store import Store, claim, confirm, create_candidate, finish, infer_flow, task_phases


class P0P1ShadowDispatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")

    def test_infer_flow_colloquial_engineering_and_tier_classification(self) -> None:
        # Colloquial engineering expressions map to build (unless advice-only)
        self.assertEqual(infer_flow("", "针对这个问题实际做修改并初步验收"), "build")
        self.assertEqual(infer_flow("", "排查一下登录接口超时原因并修一下"), "build")
        self.assertNotEqual(infer_flow("", "先别改代码，只分析建议一下方案"), "build")

        # L0 / L1 / L2 / L3 tier classification
        l0 = smart_routing.classify_dispatch_tier("今天北京天气怎么样", flow="quick")
        self.assertEqual(l0["tier"], "L0")
        self.assertFalse(l0["shadow_steps"])

        l1 = smart_routing.classify_dispatch_tier("修一下按钮闪烁的问题", flow="build")
        self.assertEqual(l1["tier"], "L1")
        self.assertTrue(l1["shadow_steps"])
        self.assertEqual(l1["phases"], ["直接回复"])

        l2 = smart_routing.classify_dispatch_tier("重构支付回调并补齐单元测试和独立验收", flow="build")
        self.assertEqual(l2["tier"], "L2")
        self.assertTrue(l2["cross_review"])
        self.assertEqual(l2["phases"], ["研发与实现", "独立验收"])

        l3 = smart_routing.classify_dispatch_tier("跨端全链路架构重构，覆盖桌面端、移动端与后端同步", flow="build")
        self.assertEqual(l3["tier"], "L3")
        self.assertEqual(l3["phases"], ["调研", "设计", "研发", "测试与验收"])

    def test_default_smart_routing_uses_capability_affinity_and_cross_review(self) -> None:
        with self.store.tx() as db:
            pool = {"codex", "claude", "antigravity"}
            r_code = smart_routing.resolve_route(
                db, text="修复 Python 后端 SQL 查询并补单测", flow="build", stage=0, stage_kind="execute",
                line="personal", pool=pool,
            )
            self.assertEqual(r_code["agent"], "codex")

            r_browser = smart_routing.resolve_route(
                db, text="打开飞书网页检查未读消息", flow="brief", stage=0, stage_kind="execute",
                line="personal", pool=pool,
            )
            self.assertEqual(r_browser["agent"], "antigravity")

            r_analysis = smart_routing.resolve_route(
                db, text="撰写季度产品架构评审与策略复盘报告", flow="research", stage=0, stage_kind="execute",
                line="personal", pool=pool,
            )
            self.assertEqual(r_analysis["agent"], "claude")

            # L2/L3 review stage avoids repeating the same executor when another agent exists
            r_rev = smart_routing.resolve_route(
                db, text="修复 Python 后端 SQL 查询并补单测", flow="build", stage=1, stage_kind="review",
                line="personal", pool=pool, exclude_runner="codex",
            )
            self.assertNotEqual(r_rev["agent"], "codex")
            self.assertIn("交叉验收", r_rev["reason"])

    def test_auto_inferred_l1_and_l2_phase_shaping_and_cross_review_claim(self) -> None:
        with self.store.tx() as db:
            # Scoped small fix with auto flow -> L1 single continuous phase + shadow steps
            cid_l1 = create_candidate(db, {
                "line": "personal",
                "title": "修一下按钮点击样式",
                "body": "把提交按钮的悬停背景调柔和一点",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid_l1, "version": 1}])
            self.assertEqual(task_phases(db, cid_l1, "build"), ["直接回复"])
            disp_l1 = smart_routing.get_task_dispatch(db, cid_l1)
            self.assertEqual(disp_l1["tier"], "L1")
            todo_l1 = task_todolist.get_todolist(db, cid_l1)
            self.assertIsNotNone(todo_l1)
            self.assertEqual(todo_l1["mode"], "shadow")

            # Medium task asking for verification with auto flow + auto agent -> L2 2-phase heterogeneous cross-review
            cid_l2 = create_candidate(db, {
                "line": "personal",
                "title": "实际做修改并初步验收",
                "body": "针对登录鉴权重构做修改并补充单元测试与初步验收",
                "flow": "auto",
                "agent": "auto",
                "reviewer": "auto",
            })
            confirm(db, [{"id": cid_l2, "version": 1}])
            self.assertEqual(task_phases(db, cid_l2, "build"), ["研发与实现", "独立验收"])
            disp_l2 = smart_routing.get_task_dispatch(db, cid_l2)
            self.assertEqual(disp_l2["tier"], "L2")

            avail = {"codex", "claude", "antigravity"}
            # Drain cid_l1 first if queued ahead
            jobs = []
            while True:
                j = claim(db, avail)
                if not j:
                    break
                jobs.append(j)
                if j["id"] == cid_l2 and j["stage"] == 0:
                    exec_runner = j["runner"]
                    finish(db, j, {"output": "已完成登录鉴权重构与单测"})
                    j_rev = claim(db, avail)
                    self.assertIsNotNone(j_rev)
                    self.assertEqual(j_rev["id"], cid_l2)
                    self.assertEqual(j_rev["phase"], "独立验收")
                    self.assertNotEqual(j_rev["runner"], exec_runner)
                    finish(db, j_rev, {"pass": True, "output": "交叉验收通过"})
                else:
                    finish(db, j, {"output": "done"})

    def test_single_task_live_snapshot_stream_signals_project_attribution_and_l2_upgrade(self) -> None:
        proj_dir = self.root / "projects" / "demo-repo"
        proj_dir.mkdir(parents=True)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('demo', 'DemoApp')")
            line_context.save_line_context(db, {"line": "demo", "root_path": str(proj_dir), "name": "DemoApp"})
            cid = create_candidate(db, {
                "line": "demo",
                "title": "修一下设置页按钮样式",
                "body": "把设置页顶部按钮间距调齐",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex", "claude"})
            self.assertIsNotNone(job)

            # Simulate live stream_bus tools + text delta (Tier-1 zero-cost signal sync)
            stream_bus.start_stage(cid, phase="直接回复", runner="codex")
            stream_bus.publish(cid, "tool_start", {"call_id": "c1", "name": "read_file", "label": "读取 static/app.css", "path": "static/app.css"})
            stream_bus.publish(cid, "tool_end", {"call_id": "c1", "name": "read_file", "label": "读取 static/app.css"})
            stream_bus.publish(cid, "tool_start", {"call_id": "c2", "name": "edit_file", "label": "修改 static/app.css", "path": "static/app.css", "added": 6, "removed": 2})
            stream_bus.publish(cid, "text_delta", {"delta": "已定位按钮样式并完成间距对齐调整。"})

            # Tier-1 zero-cost sync advances step 0 -> done, step 1 -> in_progress
            synced = task_todolist.sync_from_stream_signals(db, cid, stage=0, runner="codex")
            self.assertEqual(synced["items"][0]["status"], "done")
            self.assertEqual(synced["items"][1]["status"], "in_progress")

            # Workspace carries subtle project directory & shadow progress instead of opaque "单任务"
            ws = sp.build_workspace(db, tab="tracking", sync=True)
            demo_line = next(l for l in ws["lines"] if l["id"] == "demo")
            self.assertTrue(demo_line["short_path"].endswith("projects/demo-repo"))

            mat = next(m for m in ws["matters"] if m["source_fingerprint"] == f"task:{cid}")
            self.assertFalse(mat["is_multi_task"])
            self.assertEqual(mat["line_name"], "DemoApp")
            self.assertTrue(mat["line_short_path"].endswith("projects/demo-repo"))
            self.assertEqual(mat["dispatch_tier"], "L1")
            self.assertIn("1/3", mat["one_line_meta"])
            self.assertNotEqual(mat["one_line_meta"], "单任务")

            # Matter detail returns live single-task snapshot with stream output & shadow milestones
            det = sp.get_matter_detail(db, mat["id"])
            tl = det["task_live"]
            self.assertIsNotNone(tl)
            self.assertEqual(tl["task_id"], cid)
            self.assertTrue(tl["live_active"])
            self.assertTrue(tl["can_upgrade_verify"])
            self.assertIn("已定位按钮样式", tl["result_summary"])
            self.assertGreaterEqual(len(tl["milestones"]), 2)
            self.assertEqual(tl["diff_summary"]["files"], 1)
            self.assertEqual(tl["diff_summary"]["additions"], 6)

            # One-click L1 -> L2 upgrade appends "独立验收"
            up_res = sp.execute_matter_action(db, mat["id"], {"action": "upgrade_l2_verify", "revision": mat["revision"], "task_id": cid})
            self.assertTrue(up_res["ok"])
            self.assertEqual(task_phases(db, cid, "build")[-1], "独立验收")
            self.assertEqual(smart_routing.get_task_dispatch(db, cid)["tier"], "L2")
            stream_bus.reset(cid)

    def test_independent_review_phase_recognized_by_agents_runner(self) -> None:
        from workbench import agents
        from workbench.store import REVIEW_PHASES

        for phase in REVIEW_PHASES:
            self.assertTrue(
                agents.is_review_job({"phase": phase, "stage_role": ""}),
                f"REVIEW_PHASES member {phase!r} must be treated as review by run_agent",
            )
        self.assertTrue(agents.is_review_job({"phase": "自定义复核", "stage_role": "review"}))
        for non_rev in ("调研", "研发与实现", "直接回复", "制定方案"):
            self.assertFalse(agents.is_review_job({"phase": non_rev, "stage_role": ""}))

    def test_short_research_auto_flow_lands_on_l1_and_todolist_avoids_double_prefix(self) -> None:
        with self.store.tx() as db:
            # 1) Short mechanism / analysis question -> research + L1 single step (not L3 3-stage fallback)
            for body in (
                "智能调度策略看起来还是会有些问题，这些都没有被分配到应该有的项目里，在分配之前有一个初步的判断分析吗现在？",
                "一会儿看看这个步骤是怎么拆分出来的？有点小疑惑，只有调研和验收？没有研发？我不确定是否合理哈",
            ):
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": body[:36],
                    "body": body,
                    "flow": "auto",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                })
                confirm(db, [{"id": cid, "version": 1}])
                crow = db.execute("SELECT flow FROM candidates WHERE id=?", (cid,)).fetchone()
                self.assertEqual(crow["flow"], "research")
                self.assertEqual(task_phases(db, cid, "research"), ["直接回复"])
                disp = smart_routing.get_task_dispatch(db, cid)
                self.assertIsNotNone(disp)
                self.assertEqual(disp["tier"], "L1")

            # 2) Explicit verification research -> L2 ["调研", "独立验收"] without "独立独立验收"
            cid_l2 = create_candidate(db, {
                "line": "personal",
                "title": "调研智能调度策略并做独立验收",
                "body": "调研一下当前智能调度策略并帮我做独立验收",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": cid_l2, "version": 1}])
            self.assertEqual(task_phases(db, cid_l2, "research"), ["调研", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_l2)["tier"], "L2")
            todo_l2 = task_todolist.get_todolist(db, cid_l2)
            self.assertIsNotNone(todo_l2)
            titles_l2 = [it["title"] for it in todo_l2["items"]]
            self.assertFalse(any("独立独立" in t for t in titles_l2), f"Unexpected duplicate prefix in {titles_l2}")
            self.assertTrue(any("独立验收" in t for t in titles_l2))

            # 3) Deep multi-competitor research -> L3 ["调研", "撰写报告", "验收"]
            cid_l3 = create_candidate(db, {
                "line": "personal",
                "title": "竞品定价深度调研",
                "body": "深度调研竞品 A/B/C 三款产品的定价策略并输出分析报告",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": cid_l3, "version": 1}])
            self.assertEqual(task_phases(db, cid_l3, "research"), ["调研", "撰写报告", "验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_l3)["tier"], "L3")

            # 4) Ultra-short L0 research ("一句话分析...") must NOT fall through into 3-stage L3
            cid_l0 = create_candidate(db, {
                "line": "personal",
                "title": "一句话分析一下为什么会这样",
                "body": "一句话分析一下为什么会这样",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": cid_l0, "version": 1}])
            crow_l0 = db.execute("SELECT flow FROM candidates WHERE id=?", (cid_l0,)).fetchone()
            self.assertEqual(crow_l0["flow"], "research")
            self.assertEqual(task_phases(db, cid_l0, "research"), ["直接回复"])
            self.assertIn(smart_routing.get_task_dispatch(db, cid_l0)["tier"], ("L0", "L1"))

    def test_continue_task_escalates_research_to_build_without_round1_title_leak(self) -> None:
        from workbench.store import continue_task

        with self.store.tx() as db:
            # Round 1: research question whose title mentions "验收"
            cid = create_candidate(db, {
                "line": "personal",
                "title": "只有调研和验收？没有研发？",
                "body": "一会儿看看这个步骤是怎么拆分出来的？有点小疑惑，只有调研和验收？没有研发？",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "auto",
            })
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex"})
            self.assertIsNotNone(job)
            finish(db, job, {"output": "已完成机制分析。"})

            # Round 2a: advice-only follow-up must NOT escalate to build
            continue_task(db, cid, {"prompt": "[节点追问 · 调研] 先别改代码，只补充分析一下原因"})
            crow = db.execute("SELECT flow FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual(crow["flow"], "research")
            job2 = claim(db, {"codex"})
            finish(db, job2, {"output": "补充分析完成。"})

            # Round 2b: "设计并且实现一下" escalates research -> build L2 ["研发与实现", "独立验收"]
            continue_task(db, cid, {"prompt": "[节点追问 · 调研] 那就设计并且实现一下？"})
            crow2 = db.execute("SELECT flow, criteria FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual(crow2["flow"], "build")
            self.assertIn("构建验证", crow2["criteria"])
            self.assertEqual(task_phases(db, cid, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid)["tier"], "L2")
            j_exec = claim(db, {"codex"})
            self.assertEqual(j_exec["phase"], "研发与实现")
            finish(db, j_exec, {"output": "实现完成"})
            j_rev = claim(db, {"codex", "antigravity"})
            self.assertEqual(j_rev["runner"], "antigravity")
            self.assertEqual(j_rev["phase"], "独立验收")
            finish(db, j_rev, {"pass": True, "output": "验收通过"})

            # Round 3: scoped small fix on a build task shouldn't inherit Round 1's "验收" title into L2
            continue_task(db, cid, {"prompt": "把按钮悬停颜色微调一下"})
            self.assertEqual(task_phases(db, cid, "build"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid)["tier"], "L1")

    def test_midflight_interject_and_queued_followup_escalate_research_to_build(self) -> None:
        from workbench import agent_core, task_queue
        from workbench.store import maybe_escalate_task_to_build

        # Case A: blocked L2 research task receives node interjection "那就设计并且实现一下？"
        with self.store.tx() as db:
            cid = create_candidate(db, {
                "line": "personal",
                "title": "调研智能调度策略并做独立验收",
                "body": "调研一下当前智能调度策略并帮我做独立验收",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid, "version": 1}])
            self.assertEqual(task_phases(db, cid, "research"), ["调研", "独立验收"])
            db.execute("UPDATE tasks SET status='blocked', reason='等待确认' WHERE id=?", (cid,))
            thread = agent_core.ensure_thread(db, line="personal", store_root=self.store.root)

        message = "那就设计并且实现一下？"
        runner = Mock(return_value=json.dumps({"intent": "node_interject", "request": message}))
        response = agent_core.chat_turn(
            self.store, thread["id"], message, page_context="bot", line_override="personal",
            cli_agent="codex", cli_qa_runner_fn=runner, include_state=False,
            focused_context={
                "focus_kind": "node",
                "node_slug": "01 调研",
                "linked_task_id": cid,
                "matter_id": "",
                "node_id": "",
            },
        )
        self.assertEqual(runner.call_count, 2)
        self.assertEqual(json.loads(runner.call_args.kwargs["user_text"])["阶段"], "独立复核")
        reply = response["assistant_message"]["content"]
        self.assertIn("研发与实现", reply)
        with self.store.tx() as db:
            crow = db.execute("SELECT flow FROM candidates WHERE id=?", (cid,)).fetchone()
            trow = db.execute("SELECT status, stage FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(crow["flow"], "build")
            self.assertEqual(trow["status"], "queued")
            self.assertEqual(trow["stage"], 0)
            self.assertEqual(task_phases(db, cid, "build"), ["研发与实现", "独立验收"])
            todo = task_todolist.get_todolist(db, cid)
            if todo:
                self.assertFalse(any("独立独立" in it["title"] for it in todo["items"]))

        # Case B: running L2 research task at stage 0 receives interjection -> appends 研发与实现 after active stage 0
        with self.store.tx() as db:
            cid_run = create_candidate(db, {
                "line": "personal",
                "title": "调研当前调度策略并做独立验收",
                "body": "调研一下当前智能调度策略并帮我做独立验收",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "auto",
            })
            confirm(db, [{"id": cid_run, "version": 1}])
            # Drain cid first or claim specifically
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))
            j0 = claim(db, {"codex"})
            self.assertEqual(j0["id"], cid_run)
            self.assertEqual(j0["phase"], "调研")

            # Non-build interjection must not escalate
            self.assertIsNone(maybe_escalate_task_to_build(db, cid_run, "顺便再多看两个案例", source="interject"))
            self.assertEqual(task_phases(db, cid_run, "research"), ["调研", "独立验收"])

            # Build interjection while running inserts 研发与实现 after active stage 0
            esc = maybe_escalate_task_to_build(db, cid_run, "那就设计并且实现一下？", source="interject")
            self.assertIsNotNone(esc)
            self.assertEqual(esc["phases"], ["调研", "研发与实现", "独立验收"])
            finish(db, j0, {"output": "调研结论已完成。"})
            j1 = claim(db, {"codex"})
            self.assertEqual(j1["id"], cid_run)
            self.assertEqual(j1["stage"], 1)
            self.assertEqual(j1["phase"], "研发与实现")
            finish(db, j1, {"output": "代码实现已完成。"})
            j2 = claim(db, {"codex", "antigravity"})
            self.assertEqual(j2["runner"], "antigravity")
            self.assertEqual(j2["stage"], 2)
            self.assertEqual(j2["phase"], "独立验收")
            finish(db, j2, {"pass": True, "output": "验收通过"})

        # Case C: queued manual follow-up at Execute -> Review boundary inserts 研发与实现 before 独立验收
        with self.store.tx() as db:
            cid_q = create_candidate(db, {
                "line": "personal",
                "title": "调研策略并做独立验收",
                "body": "调研一下当前智能调度策略并帮我做独立验收",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid_q, "version": 1}])
            jq0 = claim(db, {"codex"})
            self.assertEqual(jq0["id"], cid_q)
            self.assertEqual(jq0["phase"], "调研")
            task_queue.enqueue_message(db, cid_q, "按这个调研结果直接设计并且实现吧")
            finish(db, jq0, {"output": "调研分析完毕。"})
            self.assertEqual(task_phases(db, cid_q, "build"), ["调研", "研发与实现", "独立验收"])
            jq1 = claim(db, {"codex"})
            self.assertEqual(jq1["id"], cid_q)
            self.assertEqual(jq1["phase"], "研发与实现")

        # Case D: auto-merged mid_exec follow-up on L2 research escalates directly into 研发与实现 without rewinding stage 0
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid_q,))
            cid_mid = create_candidate(db, {
                "line": "personal",
                "title": "调研策略并做独立验收（中段并入）",
                "body": "调研一下当前智能调度策略并帮我做独立验收",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid_mid, "version": 1}])
            jm0 = claim(db, {"codex"})
            self.assertEqual(jm0["id"], cid_mid)
            self.assertEqual(jm0["phase"], "调研")
            task_queue.enqueue_message(db, cid_mid, "那就顺便设计并且实现一下", integration_mode="mid_exec")
            finish(db, jm0, {"output": "调研分析完毕。"})
            self.assertEqual(task_phases(db, cid_mid, "build"), ["调研", "研发与实现", "独立验收"])
            jm1 = claim(db, {"codex"})
            self.assertEqual(jm1["id"], cid_mid)
            self.assertEqual(jm1["stage"], 1)
            self.assertEqual(jm1["phase"], "研发与实现")

    def test_material_action_question_answer_and_provider_bot_interject_escalate_to_build(self) -> None:
        from workbench import agent_core, providers, task_queue
        from workbench.store import task_action

        # 1) task_action("material", interrupt=True) on running L1 research escalates cleanly to build from stage 0
        with self.store.tx() as db:
            cid_mat = create_candidate(db, {
                "line": "personal",
                "title": "看看调度步骤怎么拆分的",
                "body": "看看调度步骤是怎么拆分出来的？",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid_mat, "version": 1}])
            self.assertEqual(task_phases(db, cid_mat, "research"), ["直接回复"])
            j_mat = claim(db, {"codex"})
            self.assertEqual(j_mat["id"], cid_mat)
            rev = db.execute("SELECT revision FROM tasks WHERE id=?", (cid_mat,)).fetchone()["revision"]
            res_mat = task_action(db, cid_mat, "material", {
                "revision": rev,
                "body": "那就设计并且实现一下吧",
                "interrupt": True,
            })
            self.assertTrue(res_mat.get("interrupted"))
            crow = db.execute("SELECT flow FROM candidates WHERE id=?", (cid_mat,)).fetchone()
            self.assertEqual(crow["flow"], "build")
            self.assertEqual(task_phases(db, cid_mat, "build"), ["研发与实现", "独立验收"])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid_mat,))

        # 2) answer_pending_question uses user answer (not question wording) for build escalation
        with self.store.tx() as db:
            cid_q = create_candidate(db, {
                "line": "personal",
                "title": "分析调度链路",
                "body": "帮我分析一下调度链路是否合理",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid_q, "version": 1}])
            jq = claim(db, {"codex"})
            self.assertEqual(jq["id"], cid_q)
            task_queue.set_pending_question(db, cid_q, {
                "question": "是否需要继续修改代码并实现？",
                "options": [{"label": "先只补充分析"}, {"label": "直接设计并实现"}],
            })
            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (cid_q,))
            # Answering with read-only choice must NOT escalate even though question mentions 修改代码/实现
            task_queue.answer_pending_question(db, cid_q, "先只补充分析")
            self.assertEqual(db.execute("SELECT flow FROM candidates WHERE id=?", (cid_q,)).fetchone()["flow"], "research")

            # Answering with build intent escalates research -> build
            task_queue.set_pending_question(db, cid_q, {
                "question": "下一步如何推进？",
                "options": [{"label": "直接设计并实现"}],
            })
            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (cid_q,))
            task_queue.answer_pending_question(db, cid_q, "直接设计并且实现吧")
            self.assertEqual(db.execute("SELECT flow FROM candidates WHERE id=?", (cid_q,)).fetchone()["flow"], "build")
            self.assertEqual(task_phases(db, cid_q, "build"), ["研发与实现", "独立验收"])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid_q,))

        # 3) Bot node interjection through chat_turn works even when a direct provider is configured
        with self.store.tx() as db:
            providers.save_provider(db, self.store.root, {
                "id": "openai",
                "enabled": True,
                "api_key": "sk-test-node-interject-only",
                "default_model": "gpt-4o-mini",
            })
            cid_bot = create_candidate(db, {
                "line": "personal",
                "title": "调研智能调度策略并做独立验收",
                "body": "调研一下当前智能调度策略并帮我做独立验收",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": cid_bot, "version": 1}])
            db.execute("UPDATE tasks SET status='blocked', reason='等待拍板' WHERE id=?", (cid_bot,))
            th = agent_core.ensure_thread(db, line="personal", store_root=self.store.root)

        message = "那就设计并且实现一下？"
        runner = Mock(return_value=json.dumps({"intent": "node_interject", "request": message}))
        res_chat = agent_core.chat_turn(
            self.store, th["id"], message, line_override="personal",
            provider_id="openai", cli_qa_runner_fn=runner, include_state=False,
            page_context="bot",
            focused_context={
                "focus_kind": "node",
                "node_slug": "01 调研",
                "linked_task_id": cid_bot,
                "matter_id": "",
                "node_id": "",
            },
        )
        self.assertEqual(runner.call_count, 2)
        self.assertEqual(json.loads(runner.call_args.kwargs["user_text"])["阶段"], "独立复核")
        self.assertIn("已将指令直接注入节点", res_chat["assistant_message"]["content"])
        self.assertIn("研发与实现", res_chat["assistant_message"]["content"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT flow FROM candidates WHERE id=?", (cid_bot,)).fetchone()["flow"], "build")
            self.assertEqual(task_phases(db, cid_bot, "build"), ["研发与实现", "独立验收"])


if __name__ == "__main__":
    unittest.main()
