import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from routing_replay.model import IMAGE
from workbench import (
    agent_core,
    bot_group,
    bot_hub,
    goal_evaluator,
    goals_plans,
    harness,
    line_context,
    line_routing,
    providers,
    secretary_scope,
    smart_routing,
    uploads,
)
from workbench.store import Store, claim, confirm, create_candidate, finish, now, one, rows


class PragmaticDispatchHarnessAndGoalTests(unittest.TestCase):
    """High-signal end-to-end regression tests for real production failure modes (zero tautologies)."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.veeco_repo = tempfile.TemporaryDirectory()
        self.addCleanup(self.veeco_repo.cleanup)
        self.other_repo = tempfile.TemporaryDirectory()
        self.addCleanup(self.other_repo.cleanup)
        self.store = Store(self.temp.name)
        self.old_mode = os.environ.get("APLIOT_AGENT_MODE")
        os.environ["APLIOT_AGENT_MODE"] = "auto"

        with self.store.tx() as db:
            for lid, lname, rpath in (
                ("veeco", "veeco", self.veeco_repo.name),
                ("other", "other-proj", self.other_repo.name),
            ):
                db.execute(
                    "INSERT OR IGNORE INTO lines (id, name, share, learn) VALUES (?, ?, 0, 1)",
                    (lid, lname),
                )
                line_context.save_line_context(db, {"line": lid, "root_path": rpath})
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.master_tid = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            self.other_bot = bot_group.create_member(
                db, {"name": "OtherBot", "line": "other"}, store_root=self.store.root
            )

    def tearDown(self):
        if self.old_mode is None:
            os.environ.pop("APLIOT_AGENT_MODE", None)
        else:
            os.environ["APLIOT_AGENT_MODE"] = self.old_mode

    def test_vixi_build_task_uses_fast_l1_or_l2_not_4_stage_l3_bloat(self):
        # 1. Normal Vixi build task (even with summary expansion + attached reference material) -> L1 single-stage!
        user_msg = (
            "手机端看板默认筛选视图可以优化一下不？现在进来都是待拍板，每次都要切一下\n\n"
            "[附带上下文]\n"
            + ("- 历史任务参考摘要：移动端筛选状态枚举与路由参数说明\n" * 8)
        )
        decision = json.dumps(
            {
                "intent": "execute",
                "project": "veeco",
                "request": "手机端看板默认筛选视图可以优化一下不",
                "summary": "优化 Veeco 手机端看板页面的默认筛选视图，避免每次进入页面固定停留在待拍板导致看不到其他状态任务",
                "flow": "build",
            },
            ensure_ascii=False,
        )
        with patch(
            "workbench.secretary_pulse.run_cli_light_qa_turn",
            return_value=(decision, "codex-cli", "gpt-5.4"),
        ):
            res = agent_core.chat_turn(
                self.store,
                self.master_tid,
                user_msg,
                line_override="veeco",
                cli_agent="codex",
            )
        cards = (res.get("assistant_message") or {}).get("cards") or []
        self.assertEqual(len(cards), 1)
        tid = cards[0]["id"]
        with self.store.tx() as db:
            if cards[0]["kind"] == "candidate":
                confirm(db, [{"id": tid, "version": 1}])
            phases_raw = one(db, "SELECT value FROM meta WHERE key=?", ("task_phases:" + tid,))
            disp_info = smart_routing.get_task_dispatch(db, tid)
        self.assertEqual(json.loads(phases_raw["value"]), ["直接回复"])
        self.assertIn(disp_info["tier"], ("L0", "L1"))

        # 2. Role-routing policy with distinct executor vs reviewer -> 2-stage L2, NOT 4-stage L3!
        with self.store.tx() as db:
            providers.save_routing_policy(
                db,
                self.store.root,
                {
                    "mode": "role",
                    "planner": "codex",
                    "executor": "codex",
                    "reviewer": "antigravity",
                    "custom_stages": [],
                },
            )
            cid_l2 = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "修复按钮上下边距不匀称",
                    "body": "调整任务详情操作按钮组上下间距",
                    "flow": "build",
                    "_auto_flow_inferred": True,
                    "agent": "auto",
                    "reviewer": "auto",
                },
            )
            confirm(db, [{"id": cid_l2, "version": 1}])
            phases_l2 = json.loads(one(db, "SELECT value FROM meta WHERE key=?", ("task_phases:" + cid_l2,))["value"])
            disp_l2 = smart_routing.get_task_dispatch(db, cid_l2)
        self.assertEqual(phases_l2, ["研发与实现", "独立验收"])
        self.assertEqual(disp_l2["tier"], "L2")

        # 3. True multi-stage architectural refactor -> still escalates to 4-stage L3!
        with self.store.tx() as db:
            cid_l3 = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "重构多端鉴权架构并分阶段数据库迁移与灰度回滚",
                    "body": "系统重构跨桌面端、移动端与云中继鉴权协议，完成 schema 迁移方案与端到端回归",
                    "flow": "build",
                    "_auto_flow_inferred": True,
                    "agent": "codex",
                    "reviewer": "codex",
                },
            )
            confirm(db, [{"id": cid_l3, "version": 1}])
            disp_l3 = smart_routing.get_task_dispatch(db, cid_l3)
            phases_l3_meta = db.execute("SELECT value FROM meta WHERE key=?", ("task_phases:" + cid_l3,)).fetchone()
        self.assertEqual(disp_l3["tier"], "L3")
        self.assertIsNone(phases_l3_meta)

    def test_screenshot_build_task_keeps_codex_without_antigravity_hijack(self):
        pool = {"codex", "antigravity"}
        # Build task with UI screenshot attached -> domain='code', routes to Codex (both auto & lane override)!
        feat_build = smart_routing.classify_task_features(
            "可以把截图里助手回复下方的模型名显示去掉吗",
            flow="build",
            has_attachments=True,
        )
        self.assertEqual(feat_build["domain"], "code")

        with self.store.read() as db:
            route_auto = smart_routing.resolve_route(
                db,
                text="可以把截图里助手回复下方的模型名显示去掉吗",
                flow="build",
                stage=0,
                stage_kind="execute",
                line="veeco",
                pool=pool,
                has_attachments=True,
            )
            route_lane = smart_routing.resolve_route(
                db,
                text="可以把截图里助手回复下方的模型名显示去掉吗",
                flow="build",
                stage=0,
                stage_kind="execute",
                line="veeco",
                pool=pool,
                has_attachments=True,
                routing_policy={"mode": "auto", "lane_overrides": {"code": "codex"}},
            )
            # Pure brief visual Q&A still prefers vision-strong Antigravity naturally via affinity,
            # and explicit computer_use hard-gates to Antigravity.
            feat_brief = smart_routing.classify_task_features("看截图排查", flow="brief", has_attachments=True)
            route_cua = smart_routing.resolve_route(
                db,
                text="打开浏览器点击登录按钮验证",
                flow="build",
                stage=0,
                stage_kind="execute",
                line="veeco",
                pool=pool,
                task_mode="computer_use",
            )
        self.assertEqual(route_auto["agent"], "codex")
        self.assertEqual(route_lane["agent"], "codex")
        self.assertEqual(feat_brief["domain"], "vision")
        self.assertEqual(route_cua["agent"], "antigravity")

    def test_format_retry_preserves_vision_learning_and_blocks_raw_json_leak(self):
        with self.store.tx() as db:
            img_id = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "screen.png")["id"]

        clean_payload = {
            "intent": "execute",
            "request": "可以把这个模型显示去掉吗",
            "title": "移除 Vixi 消息下方的模型名称显示",
            "summary": "移除 Veeco 聊天界面每条助手回复下方的模型名称行",
            "flow": "build",
            "vision": {"line": "veeco", "confidence": 0.95, "role": "subject"},
            "learning": {
                "kind": "intent",
                "rule": "当用户用可以把某控件去掉吗提问时，直接起草执行任务而非只读核查",
            },
        }
        calls = []

        def chatty_then_clean(**req):
            calls.append(req)
            if len(calls) == 1:
                return "好的，我先分析你的截图诉求：\n" + json.dumps(clean_payload, ensure_ascii=False)
            return json.dumps(clean_payload, ensure_ascii=False)

        with patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }), patch.object(agent_core.providers, "resolve_active_provider", return_value=None):
            res = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "可以把这个模型显示去掉吗？",
                line_override="",
                cli_agent="antigravity",
                attachment_ids=[img_id],
                cli_qa_runner_fn=chatty_then_clean,
                include_state=False,
            )

        self.assertEqual(len(calls), 2)
        cards = (res.get("assistant_message") or {}).get("cards") or []
        self.assertEqual(len(cards), 1)
        with self.store.read() as db:
            cand = one(db, "SELECT line, title FROM candidates WHERE id=?", (cards[0]["id"],))
            lessons = rows(db, "SELECT lesson_text FROM bot_habit_revisions WHERE target_kind='intent'")
        self.assertEqual(cand["line"], "veeco")
        self.assertTrue(any("直接起草执行任务" in r["lesson_text"] for r in lessons))

        # Double-malformed multiline preamble+JSON must NEVER leak raw `{"intent":...}` block into user chat!
        def always_malformed(**_req):
            return '好的，这是结果：\n{"intent": "execute", "broken": '

        with patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }), patch.object(agent_core.providers, "resolve_active_provider", return_value=None):
            bad_res = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "帮我修一下样式",
                line_override="veeco",
                cli_agent="antigravity",
                cli_qa_runner_fn=always_malformed,
                include_state=False,
            )
        bad_msg = (bad_res.get("assistant_message") or {}).get("content") or ""
        self.assertNotIn('"intent"', bad_msg)
        self.assertIn("未创建任务", bad_msg)

    def test_unlocked_vixi_self_learning_with_matter_focus_and_manual_confirmation_credit(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            db.execute(
                """INSERT INTO bot_matters
                   (id, line, bucket, sub_bucket, title, digest_md, source_fingerprint, revision, created_at, updated_at)
                   VALUES ('mat_1', 'veeco', 'todo', 'verify', '已有待验收事项', '摘要', 'task:old', 1, ?, ?)""",
                (now(), now()),
            )

        # Turn 1: Unlocked Master Vixi with right-panel `veeco` matter highlighted -> learns habit & stays in Master history!
        t1_payload = {
            "intent": "chat",
            "answer": "明白，后续遇到委婉功能诉求我会直接启动或起草任务。",
            "learning": {
                "kind": "intent",
                "rule": "遇到可以加某交互吗的委婉需求直接启动起草，不要当成只读查源码",
            },
        }
        with patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }), patch.object(agent_core.providers, "resolve_active_provider", return_value=None):
            r1 = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "以后我问能不能加个交互，你直接起草或者直接启动任务，别去查源码回一堆官话",
                line_override="",
                cli_agent="codex",
                focused_context={"focus_kind": "matter", "matter_id": "mat_1", "line": "veeco"},
                cli_qa_runner_fn=lambda **_k: json.dumps(t1_payload, ensure_ascii=False),
                include_state=False,
            )

        asst1_id = r1["assistant_message"]["id"]
        with self.store.read() as db:
            turn_rec = one(db, "SELECT line, result FROM secretary_turns WHERE reply=?", (asst1_id,))
            adapt = one(db, "SELECT lesson, phase, applied, accepted FROM secretary_adaptations LIMIT 1")
            # Master unlocked scope keeps history; locked `other` Bot strictly excludes `veeco`-attributed turn!
            hist = agent_core.get_thread(db, self.master_tid)["messages"]
            master_scope = secretary_scope.TurnScope.capture(db, self.master_tid, hist[-2]["id"], "")
            other_scope = secretary_scope.TurnScope.capture(db, self.other_bot["thread_id"], "", "other")
            master_kept = master_scope.filter_history(db, hist)
            other_kept = other_scope.filter_history(db, hist)
            shared_leaks = bot_group.list_shared_memories(db, line="other")

        self.assertEqual(turn_rec["result"], "ok")
        self.assertEqual(turn_rec["line"], "veeco")
        self.assertIsNotNone(adapt)
        self.assertEqual(adapt["phase"], "trial")
        self.assertTrue(any(m["id"] == asst1_id for m in master_kept))
        self.assertFalse(any(m["id"] == asst1_id for m in other_kept))
        self.assertFalse(any("委婉" in m["summary"] or "官话" in m["summary"] for m in shared_leaks))

        # Turn 2: Unlocked Vixi applies lesson (`used_lesson=1`) on a draft. Only manual confirmation credits acceptance.
        t2_prompts = []

        def run_t2(**req):
            t2_prompts.append(req["user_text"])
            return json.dumps(
                {
                    "intent": "execute",
                    "project": "veeco",
                    "request": "veeco 卡片可以左滑删除吗",
                    "summary": "为 veeco 任务卡片增加左滑删除快捷操作",
                    "flow": "build",
                    "used_lesson": 1,
                },
                ensure_ascii=False,
            )

        with patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }), patch.object(agent_core.providers, "resolve_active_provider", return_value=None):
            r2 = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "veeco 卡片可以左滑删除吗",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_t2,
                include_state=False,
            )

        self.assertTrue(any("委婉需求" in p for p in t2_prompts), "Lesson was not injected on unlocked turn 2")
        cards2 = r2["assistant_message"]["cards"]
        self.assertEqual(cards2[0]["kind"], "candidate")
        with self.store.tx() as db:
            cid = cards2[0]["id"]
            self.assertEqual(one(db, "SELECT status FROM candidates WHERE id=?", (cid,))["status"], "pending")
            self.assertIsNone(db.execute("SELECT id FROM tasks WHERE id=?", (cid,)).fetchone())
            self.assertEqual(one(db, "SELECT accepted FROM secretary_adaptations WHERE lesson=?", (adapt["lesson"],))["accepted"], 0)
            confirm(db, [{"id": cid, "version": 1}])
            confirm(db, [{"id": cid, "version": 1}])
        with self.store.read() as db:
            adapt_after = one(
                db, "SELECT applied, accepted FROM secretary_adaptations WHERE lesson=?", (adapt["lesson"],)
            )
        self.assertEqual(adapt_after["applied"], 1)
        self.assertEqual(adapt_after["accepted"], 1)

        # Turn 3: Unlocked Vixi explicit correction across `"" -> "veeco"` succeeds in `reflect()`!
        t3_quote = "我上一句只是问左滑交互手势怎么设计，不是让你直接改代码。"

        def run_t3(**req):
            payload = json.loads(req["user_text"])
            stage = payload.get("阶段")
            if stage == "反馈复核":
                return json.dumps(
                    {
                        "retention": "eligible",
                        "verdict": "explicit_correction",
                        "quote": t3_quote,
                        "cause": "discussion",
                        "cue": "external",
                    },
                    ensure_ascii=False,
                )
            if stage == "原意回看":
                self.assertIn("当时草案标题", payload)
                return json.dumps({"verdict": "mismatch", "evidence": "可以左滑删除吗"}, ensure_ascii=False)
            return json.dumps(
                {"intent": "chat", "answer": "抱歉，已切回方案讨论。", "feedback": "correction"},
                ensure_ascii=False,
            )

        with patch.object(agent_core, "agent_status", return_value={
            "configured_mode": "auto", "preferred_runtime": "local-deterministic",
            "has_enabled_agent": True, "default_model": "fixture",
        }), patch.object(agent_core.providers, "resolve_active_provider", return_value=None):
            agent_core.chat_turn(
                self.store,
                self.master_tid,
                t3_quote,
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_t3,
                include_state=False,
            )

        with self.store.read() as db:
            all_revs = rows(db, "SELECT prevent_pattern, lesson_text FROM bot_habit_revisions WHERE target_kind='intent'")
        self.assertTrue(any(r["prevent_pattern"] == "intent:discussion" for r in all_revs), f"Expected reflection lesson, got {all_revs}")

    def test_goal_outcome_contract_transparency_no_final_review_race_and_manual_complete_consistency(self):
        future_due = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")
        with self.store.tx() as db:
            launched = goals_plans.launch_goal(
                db,
                {
                    "line": "veeco",
                    "title": "重构手势交互并补齐测试",
                    "summary": "落地卡片左滑与单测",
                    "criteria": [
                        {
                            "id": "c_diff",
                            "text": "修改 swipe.js 手势模块",
                            "kind": "diff",
                            "verifier": "swipe.js",
                            "anti_proxy": "禁止 0 文件改动直接宣称完成",
                            "required": True,
                        },
                        {
                            "id": "c_cmd",
                            "text": "单测脚本返回 0",
                            "kind": "command",
                            "verifier": "python3 -c \"raise SystemExit(1)\"",
                            "required": True,
                        },
                    ],
                    "milestones": [
                        {"id": "m1", "title": "实现左滑手势", "flow": "build", "owner_type": "agent", "due": future_due, "enabled": True},
                        {"id": "m2", "title": "补齐左滑测试", "flow": "build", "deps": ["m1"], "owner_type": "agent", "due": future_due, "enabled": True},
                    ],
                    "autonomy": "auto",
                    "budget": {"max_replan_rounds": 1, "max_same_failure_streak": 1},
                    "due": future_due,
                    "auto_schedule_review": False,
                },
            )
        gid = launched["id"]
        t1_id = launched["first_task_id"]

        # Milestone 1 prompt & criteria transparently expose Outcome Contract AND run as fast L1/L2 (not 4-stage L3)!
        with self.store.read() as db:
            c1 = one(db, "SELECT body, criteria FROM candidates WHERE id=?", (t1_id,))
            p1 = json.loads(one(db, "SELECT value FROM meta WHERE key=?", ("task_phases:" + t1_id,))["value"])
        self.assertIn("【总目标终态验收契约", c1["body"])
        self.assertIn("swipe.js", c1["body"])
        self.assertIn("防假完成", c1["criteria"])
        self.assertLessEqual(len(p1), 2, f"Expected fast L1/L2 phases instead of 4-stage L3, got {p1}")

        # Complete m1 and m2 through all stages with 0 diff -> must NOT spawn redundant legacy `final_review` task!
        steps_ran = 0
        while steps_ran < 10:
            with self.store.tx() as db:
                job = claim(db, {"codex", "antigravity", "local"})
                if not job:
                    break
                finish(db, job, {"pass": True, "output": "已完成节点"})
                goals_plans.on_goal_task_finished(db, job["id"])
                steps_ran += 1
        self.assertGreaterEqual(steps_ran, 2)

        with self.store.read() as db:
            final_cand = db.execute(
                "SELECT id FROM candidates WHERE goal=? AND external=?",
                (gid, f"goal:{gid}:final_review"),
            ).fetchone()
        self.assertIsNone(final_cand, "Structured Goal must use goal_evaluator instead of spawning legacy final_review task")

        # Run evaluator -> streak=1 >= max_same_failure_streak=1 -> escalates to `blocked`!
        ev = goal_evaluator.evaluate_goal(self.store, gid)
        self.assertEqual(ev["action"], "escalated")

        # Verify task verification / reconciliation CANNOT auto-complete Goal while required criteria are failed!
        with self.store.tx() as db:
            for tr in rows(db, "SELECT id FROM candidates WHERE goal=?", (gid,)):
                db.execute("INSERT OR REPLACE INTO meta VALUES (?, '1')", (f"ack:done:{tr['id']}",))
                goals_plans.on_goal_task_verified(db, tr["id"])
            reconciled = goals_plans.reconcile_verified_review_goals(db)
            g_blocked = goals_plans.get_goal_detail(db, gid)
        self.assertNotIn(gid, reconciled)
        self.assertEqual(g_blocked["status"], "blocked")

        # Explicit manual `complete` cleanly resolves criteria to human-passed with 0 failed contradictions!
        with self.store.tx() as db:
            done_res = goals_plans.goal_action(
                db, {"id": gid, "action": "complete", "note": "人工验收通过", "revision": g_blocked["revision"]}
            )
        g_done = done_res["goal"]
        self.assertEqual(g_done["status"], "done")
        self.assertEqual(g_done["outcome_summary"]["failed"], 0)
        self.assertTrue(all(c["status"] == "passed" and c["verified_by"] == "human" for c in g_done["criteria"]))

    @unittest.skipUnless(os.getenv("VEECO_LIVE_EVAL") == "1", "Set VEECO_LIVE_EVAL=1 to run live-LLM intent check")
    def test_opt_in_live_cli_second_order_intent_eval(self):
        import shutil
        from workbench import harness

        live_engine = next(
            (eng for eng, binary in (("codex", "codex"), ("antigravity", "agy"), ("claude", "claude")) if shutil.which(binary)),
            "",
        )
        if not live_engine:
            self.skipTest("No live CLI binary installed in PATH")
        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": live_engine, "enabled": True})
        res = harness.turn(
            self.store,
            text="veeco 手机端看板默认筛选视图可以优化一下不？现在进来都是待拍板，每次都要切一下",
            history=[],
            line="veeco",
            engine=live_engine,
            params={},
            attachments=[],
            executor="codex",
        )
        self.assertIsNotNone(res, f"Live CLI engine {live_engine} returned None")
        out, _, rt, _ = res
        self.assertIsInstance(out, harness.Draft, f"Live LLM failed to emit Draft (runtime={rt}): {out}")
        self.assertEqual(out.data["flow"], "build")
        self.assertTrue(out.data.get("_auto_flow_inferred"))

    def test_same_thread_completed_card_hydrates_live_status_and_prevents_0844_duplicate_plus_redo_escape(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})

        mock_env = (
            patch.object(agent_core, "agent_status", return_value={
                "configured_mode": "auto", "preferred_runtime": "local-deterministic",
                "has_enabled_agent": True, "default_model": "fixture",
            }),
            patch.object(agent_core.providers, "resolve_active_provider", return_value=None),
        )
        with mock_env[0], mock_env[1]:
            # 1. Turn 1 (07:20): unlocked Vixi starts mobile gesture task in `veeco`
            t1_res = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "为 veeco 手机端实现卡片左滑删除/完成和 Bot 右滑到任务页",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_k: json.dumps(
                    {
                        "intent": "execute",
                        "project": "veeco",
                        "request": "为 veeco 手机端实现卡片左滑删除/完成和 Bot 右滑到任务页",
                        "summary": "为 Veeco 手机端实现手势交互：1）任务卡片支持左滑呼出删除、完成等快捷操作（替代长按）；2）Bot 页支持右滑切换到任务页。",
                        "flow": "build",
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            self.assertEqual(t1_res["assistant_message"]["cards"][0]["kind"], "candidate")
            t1_id = t1_res["assistant_message"]["cards"][0]["id"]
            with self.store.tx() as db:
                confirm(db, [{"id": t1_id, "version": 1}])

            # Mark task 1 as finished with delivery + inject a standalone assistant notification row
            # (regression check: standalone assistant notification must NOT shift parity & wipe history!)
            with self.store.tx() as db:
                job = claim(db, {"codex", "antigravity", "local"})
                while job:
                    finish(db, job, {"pass": True, "output": "研发已完成，iOS、Android 和手机网页均已实现。"})
                    job = claim(db, {"codex", "antigravity", "local"})
                db.execute(
                    """INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created)
                       VALUES('standalone_notify', ?, 'assistant', '任务已完成通知', 'veeco-secretary', '', '[]', '[]', ?)""",
                    (self.master_tid, now()),
                )

            # 2. Turn 2 (08:43): casual greeting `"hello"`
            agent_core.chat_turn(
                self.store,
                self.master_tid,
                "hello",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_k: json.dumps(
                    {"intent": "chat", "answer": "Hi! What would you like to work on today?", "private": False},
                    ensure_ascii=False,
                ),
                include_state=False,
            )

            # 3. Turn 3 (08:44): user repeats the same gesture request -> hydrated card visible in step 0!
            seen_t3_contexts = []

            def run_t3(**req):
                ctx = json.loads(req["user_text"])
                seen_t3_contexts.append(ctx)
                cards_ctx = ctx.get("本对话近期任务卡片") or []
                matched = next((c for c in cards_ctx if c.get("task_id") == t1_id), None)
                self.assertIsNotNone(matched, f"Expected hydrated completed card in step 0 context, got {ctx}")
                self.assertEqual(matched["当前状态"], "已交付")
                self.assertIn("研发已完成", matched.get("交付摘要", ""))
                return json.dumps(
                    {
                        "intent": "followup",
                        "task_id": t1_id,
                        "answer": "「veeco」刚已完成同项手势需求（iOS、Android 和手机网页均已实现），未重复开跑。如需修复或另开重跑请直接告诉我。",
                        "private": False,
                    },
                    ensure_ascii=False,
                )

            r3 = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "卡片可以左滑出现删除或者完成之类的操作吗，就不用长按，然后bot也是，右滑到任务页",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_t3,
                include_state=False,
            )

            self.assertEqual(len(seen_t3_contexts), 1, "Same-thread duplicate must resolve in 1 call")
            r3_cards = r3["assistant_message"]["cards"]
            self.assertEqual(len(r3_cards), 1)
            self.assertEqual(r3_cards[0]["kind"], "task")
            self.assertEqual(r3_cards[0]["id"], t1_id)
            with self.store.read() as db:
                cand_cnt = one(db, "SELECT COUNT(*) AS c FROM candidates")["c"]
                t3_turn = one(
                    db, "SELECT line, intent, result FROM secretary_turns WHERE reply=?", (r3["assistant_message"]["id"],)
                )
                shared_other = bot_group.list_shared_memories(db, line="other")
            self.assertEqual(cand_cnt, 1, "Must NOT create a duplicate candidate/task")
            self.assertEqual(t3_turn["line"], "veeco", "Followup on unlocked Master must attribute turn line to veeco")
            self.assertEqual(t3_turn["intent"], "followup")
            self.assertFalse(any("手势" in m["summary"] or "已实现" in m["summary"] for m in shared_other))

            # 4. Turn 4 (Escape Hatch): 5-char `"重新跑一个"` without naming `veeco` -> inherits `veeco` & starts cleanly!
            t4_calls = []

            def run_t4(**req):
                t4_calls.append(json.loads(req["user_text"]))
                return json.dumps(
                    {
                        "intent": "execute",
                        "project": "veeco",
                        "request": "重新跑一个",
                        "summary": "重新执行 Veeco 手机端卡片左滑删除/完成与 Bot 右滑到任务页手势实现",
                        "flow": "build",
                    },
                    ensure_ascii=False,
                )

            r4 = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "重新跑一个",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_t4,
                include_state=False,
            )
            self.assertEqual(len(t4_calls), 1, "Escape hatch must NOT re-trigger Layer 2 dedup call on shown_step0_ids")
            r4_cards = r4["assistant_message"]["cards"]
            self.assertEqual(len(r4_cards), 1)
            self.assertEqual(r4_cards[0]["kind"], "candidate")
            self.assertNotEqual(r4_cards[0]["id"], t1_id)
            with self.store.read() as db:
                self.assertEqual(one(db, "SELECT COUNT(*) AS c FROM candidates")["c"], 2)

    def test_cross_thread_layer2_semantic_dedup_and_directory_rebind_isolation(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            # Seed a completed task in `veeco` OUTSIDE any Vixi chat thread (e.g. created from mobile/workbench)
            ext_tid = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "为 Veeco 手机端实现手势交互：1）任务卡片支持左滑呼出删除、完成等快捷操作（替代长按）；2）Bot 页支持右滑切换到任务页。",
                    "body": "实现移动端卡片左滑删除完成与 Bot 右滑切任务页",
                    "flow": "build",
                    "_auto_flow_inferred": True,
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": ext_tid, "version": 1}])
            job = claim(db, {"codex", "antigravity", "local"})
            while job:
                finish(db, job, {"pass": True, "output": "研发已完成，iOS、Android 和手机网页均已实现。"})
                job = claim(db, {"codex", "antigravity", "local"})

        mock_env = (
            patch.object(agent_core, "agent_status", return_value={
                "configured_mode": "auto", "preferred_runtime": "local-deterministic",
                "has_enabled_agent": True, "default_model": "fixture",
            }),
            patch.object(agent_core.providers, "resolve_active_provider", return_value=None),
        )
        with mock_env[0], mock_env[1]:
            # A) True cross-thread duplicate -> Layer 2 recalls `ext_tid`, runs `重单复核`, intercepts creation!
            dedup_stages = []

            def run_dup(**req):
                payload = json.loads(req["user_text"])
                if payload.get("阶段") == "重单复核":
                    dedup_stages.append(payload)
                    return json.dumps(
                        {
                            "verdict": "duplicate",
                            "id": ext_tid,
                            "answer": "「veeco」近期已完成同项滑动手势任务，未重复启动；可点卡片查看或告知新调整。",
                        },
                        ensure_ascii=False,
                    )
                return json.dumps(
                    {
                        "intent": "execute",
                        "project": "veeco",
                        "request": "veeco 卡片可以左滑出现删除或者完成之类的操作吗，然后bot右滑到任务页",
                        "summary": "在 Veeco 中为卡片与 Bot 新增左滑删除/完成与右滑切任务页手势",
                        "flow": "build",
                    },
                    ensure_ascii=False,
                )

            dup_res = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "veeco 卡片可以左滑出现删除或者完成之类的操作吗，然后bot右滑到任务页",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_dup,
                include_state=False,
            )
            self.assertEqual(len(dedup_stages), 1)
            self.assertEqual(dup_res["assistant_message"]["cards"][0]["id"], ext_tid)
            with self.store.read() as db:
                self.assertEqual(one(db, "SELECT COUNT(*) AS c FROM candidates")["c"], 1)
                trace_row = one(
                    db, "SELECT detail_json FROM secretary_turn_traces WHERE reply=?", (dup_res["assistant_message"]["id"],)
                )
            self.assertEqual(json.loads(trace_row["detail_json"]).get("dedup_matched"), ext_tid)

            # B) Distinct feature on same Bot UI (`bot页左滑打开设置页`) -> `proceed` -> creates new task!
            def run_distinct(**req):
                payload = json.loads(req["user_text"])
                if payload.get("阶段") == "重单复核":
                    return json.dumps({"verdict": "proceed"}, ensure_ascii=False)
                return json.dumps(
                    {
                        "intent": "execute",
                        "project": "veeco",
                        "request": "veeco 的 bot 页可以支持左滑打开设置页吗",
                        "summary": "在 Veeco Bot 页支持左滑手势打开设置页",
                        "flow": "build",
                    },
                    ensure_ascii=False,
                )

            dist_res = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "veeco 的 bot 页可以支持左滑打开设置页吗",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_distinct,
                include_state=False,
            )
            new_tid = dist_res["assistant_message"]["cards"][0]["id"]
            self.assertNotEqual(new_tid, ext_tid)
            with self.store.read() as db:
                self.assertEqual(one(db, "SELECT COUNT(*) AS c FROM candidates")["c"], 2)

            # C) Unbound non-master sub-bot must NOT see or dedup against Master's `veeco` tasks (`owned_filter` isolation)
            with self.store.tx() as db:
                solo_bot = bot_group.create_member(db, {"name": "SoloBot", "line": ""}, store_root=self.store.root)
            solo_dedup_calls = []

            def run_solo(**req):
                payload = json.loads(req["user_text"])
                if payload.get("阶段") == "重单复核":
                    solo_dedup_calls.append(payload)
                return json.dumps(
                    {
                        "intent": "execute",
                        "project": "veeco",
                        "request": "veeco 卡片可以左滑出现删除或者完成之类的操作吗，然后bot右滑到任务页",
                        "summary": "在 Veeco 中为卡片与 Bot 新增左滑删除/完成与右滑切任务页手势",
                        "flow": "build",
                        "draft_only": True,
                    },
                    ensure_ascii=False,
                )

            solo_res = agent_core.chat_turn(
                self.store,
                solo_bot["thread_id"],
                "veeco 卡片可以左滑出现删除或者完成之类的操作吗，然后bot右滑到任务页",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_solo,
                include_state=False,
            )
            self.assertEqual(solo_dedup_calls, [], "Unbound non-master sub-bot must not leak Master's unowned tasks into Layer 2")
            solo_cand_id = solo_res["assistant_message"]["cards"][0]["id"]

            # D) Ignored/cancelled candidate (`status='ignored'`) must NOT hydrate into `本对话近期任务卡片` as `"处理中"`
            with self.store.tx() as db:
                db.execute("UPDATE candidates SET status='ignored' WHERE id=?", (solo_cand_id,))
            solo_after_ignore_ctxs = []

            def run_solo_after_ignore(**req):
                solo_after_ignore_ctxs.append(json.loads(req["user_text"]))
                return json.dumps({"intent": "chat", "answer": "好的"}, ensure_ascii=False)

            agent_core.chat_turn(
                self.store,
                solo_bot["thread_id"],
                "继续聊聊",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_solo_after_ignore,
                include_state=False,
            )
            self.assertNotIn("本对话近期任务卡片", solo_after_ignore_ctxs[0])

            # E) Rebind `veeco` directory -> prior `veeco` cards in history must NOT hydrate across rebound root!
            rebound_dir = tempfile.TemporaryDirectory()
            self.addCleanup(rebound_dir.cleanup)
            with self.store.tx() as db:
                line_context.save_line_context(db, {"line": "veeco", "root_path": rebound_dir.name})
            rebound_ctxs = []

            def run_after_rebind(**req):
                rebound_ctxs.append(json.loads(req["user_text"]))
                return json.dumps({"intent": "chat", "answer": "已收到"}, ensure_ascii=False)

            agent_core.chat_turn(
                self.store,
                self.master_tid,
                "只聊一下通用设计原则",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_after_rebind,
                include_state=False,
            )
            self.assertNotIn("本对话近期任务卡片", rebound_ctxs[0])

    @unittest.skipUnless(os.getenv("VEECO_LIVE_EVAL") == "1", "Set VEECO_LIVE_EVAL=1 to run live-LLM dedup eval")
    def test_opt_in_live_cli_0844_duplicate_vs_distinct_feature_eval(self):
        import shutil

        live_engine = next(
            (eng for eng, binary in (("codex", "codex"), ("antigravity", "agy"), ("claude", "claude")) if shutil.which(binary)),
            "",
        )
        if not live_engine:
            self.skipTest("No live CLI binary installed in PATH")
        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": live_engine, "enabled": True})
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            done_tid = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "为 Veeco 手机端实现手势交互：1）任务卡片支持左滑呼出删除、完成等快捷操作（替代长按）；2）Bot 页支持右滑切换到任务页。",
                    "body": "我的意思实现一下\n\n结合上文：为 Veeco 手机端实现手势交互：1）任务卡片支持左滑呼出删除、完成等快捷操作（替代长按）；2）Bot 页支持右滑切换到任务页。",
                    "flow": "build",
                    "_auto_flow_inferred": True,
                    "agent": live_engine,
                },
            )
            confirm(db, [{"id": done_tid, "version": 1}])
            job = claim(db, {"codex", "antigravity", "claude", "local"})
            while job:
                finish(db, job, {"pass": True, "output": "研发已完成，iOS、Android 和手机网页均已实现。"})
                job = claim(db, {"codex", "antigravity", "claude", "local"})

        # 1. Exact 08:44 repeat request against completed unarchived task -> live LLM MUST NOT spawn duplicate task!
        dup_out = agent_core.chat_turn(
            self.store,
            self.master_tid,
            "veeco 卡片可以左滑出现删除或者完成之类的操作吗，就不用长按，然后bot也是，右滑到任务页",
            line_override="",
            cli_agent=live_engine,
            include_state=False,
        )
        with self.store.read() as db:
            cnt_after_dup = one(db, "SELECT COUNT(*) AS c FROM candidates")["c"]
        self.assertEqual(
            cnt_after_dup,
            1,
            f"Live LLM spawned duplicate task instead of intercepting: {dup_out['assistant_message']}",
        )
        self.assertEqual(dup_out["assistant_message"]["cards"][0]["id"], done_tid)

        # 2. Distinct feature on same UI (`bot页左滑打开设置页`) -> live LLM MUST proceed and create task #2!
        dist_out = agent_core.chat_turn(
            self.store,
            self.master_tid,
            "veeco 的 bot 页可以支持左滑打开设置弹窗吗",
            line_override="",
            cli_agent=live_engine,
            include_state=False,
        )
        with self.store.read() as db:
            cnt_after_dist = one(db, "SELECT COUNT(*) AS c FROM candidates")["c"]
        self.assertEqual(
            cnt_after_dist,
            2,
            f"Live LLM falsely blocked distinct feature: {dist_out['assistant_message']}",
        )

    def test_multilingual_and_symbolic_cross_turn_endorsement_and_locked_attachment_inheritance(self):
        # Covers M1 + M2.2: Chinese, English, Japanese, Devanagari (Mn/Mc), and Emoji (So) endorsements
        # resolve in 1 call with verbatim current-turn `request` and inherit Turn 2 screenshot in both
        # unlocked (`line=""`) and locked (`line="veeco"`) / named-project modes.
        cases = (
            ("嗯", ""),
            ("Sounds good, go ahead", ""),
            ("それでお願い", ""),
            ("हाँ, कर दो", ""),
            ("👍!", ""),
            ("嗯", "veeco"),
            ("嗯，在 veeco 里改吧", ""),
        )
        for idx, (endorsement, locked_line) in enumerate(cases):
            with self.subTest(endorsement=endorsement, locked_line=locked_line):
                with self.store.tx() as db:
                    sub_bot = bot_group.create_member(
                        db,
                        {"name": f"EndorseBot{idx}", "line": locked_line},
                        store_root=self.store.root,
                    )
                    tid = sub_bot["thread_id"]
                    up = uploads.save_upload_bytes(
                        db,
                        self.store.root,
                        locked_line or "personal",
                        IMAGE,
                        f"topbar_{idx}.png",
                    )

                with patch.object(
                    line_routing,
                    "extract_image_ocr_text",
                    return_value={"text": "veeco Vixi Bot 习惯", "image_count": 1, "engine": "fixture"},
                ):
                    # Turn 1: User asks evaluative question -> Vixi clarifies which entry.
                    agent_core.chat_turn(
                        self.store,
                        tid,
                        "这个入口你觉得有必要吗？",
                        line_override=locked_line,
                        cli_agent="codex",
                        cli_qa_runner_fn=lambda **_kw: json.dumps(
                            {"intent": "clarify", "answer": "你指的是哪个入口？可以发张截图我看看。"},
                            ensure_ascii=False,
                        ),
                        include_state=False,
                    )
                    # Turn 2: User sends screenshot alone -> Vixi proposes ONE concrete non-destructive option.
                    agent_core.chat_turn(
                        self.store,
                        tid,
                        "",
                        line_override=locked_line,
                        attachment_ids=[up["id"]],
                        cli_agent="codex",
                        cli_qa_runner_fn=lambda **_kw: json.dumps(
                            {
                                "intent": "chat",
                                "answer": "右上角顶栏的「Bot 习惯」属于低频治理设置，需要我在 veeco 里起草任务把它收纳进设置面板吗？",
                            },
                            ensure_ascii=False,
                        ),
                        include_state=False,
                    )
                    # Turn 3: User endorses in any language/symbol -> Step 0 succeeds in 1 call & inherits screenshot.
                    calls = []

                    def run_endorse(**req):
                        calls.append(json.loads(req["user_text"]))
                        return json.dumps(
                            {
                                "intent": "execute",
                                "request": endorsement.rstrip("!"),
                                "summary": "将 Veeco 顶栏的「Bot 习惯」入口收纳进设置面板，精简顶栏操作区",
                                "flow": "build",
                                "project": "veeco",
                            },
                            ensure_ascii=False,
                        )

                    out = agent_core.chat_turn(
                        self.store,
                        tid,
                        endorsement,
                        line_override=locked_line,
                        cli_agent="codex",
                        cli_qa_runner_fn=run_endorse,
                        include_state=False,
                    )

                self.assertEqual(len(calls), 1, f"Expected single Step-0 call without REVIEW fallback: {calls}")
                cards = out["assistant_message"]["cards"]
                self.assertEqual(len(cards), 1, f"Expected draft/task card for {endorsement!r}: {out['assistant_message']}")
                cid = cards[0]["id"]
                with self.store.read() as db:
                    cand = one(db, "SELECT line, title FROM candidates WHERE id=?", (cid,))
                    bound_atts = uploads.resolved_attachments(db, cid)
                self.assertEqual(cand["line"], "veeco")
                self.assertEqual(len(bound_atts), 1, f"Turn 2 screenshot must be inherited on {endorsement!r} (locked={locked_line!r})")

    def test_multi_option_offer_disambiguates_and_preserves_screenshot_across_four_turns(self):
        # Covers 09:28 bundled two-option bug + REVIEW clarify synonym normalization + M4.3 `not reviewing` hold + 4-turn screenshot inheritance.
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            up = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "bot_habit.png")

        with patch.object(
            line_routing,
            "extract_image_ocr_text",
            return_value={"text": "veeco Vixi Bot 习惯", "image_count": 1, "engine": "fixture"},
        ):
            # Turn 1
            agent_core.chat_turn(
                self.store,
                self.master_tid,
                "这个入口你觉得有必要吗？",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {"intent": "clarify", "answer": "你指的是哪个入口？"},
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            # Turn 2: Bundled two-option offer in history
            agent_core.chat_turn(
                self.store,
                self.master_tid,
                "",
                line_override="",
                attachment_ids=[up["id"]],
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {
                        "intent": "chat",
                        "answer": "如果你也觉得顶栏多余，需要我在 veeco 里起草任务把这个入口收进设置（或直接去掉）吗？",
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            # Turn 3: Simulate faulty Step 0 copying Turn 2 nouns into `request` -> falls into REVIEW,
            # and REVIEW returns `clarify` using synonym key `"question"` (testing parse_decision normalization).
            turn3_calls = []

            def run_turn3(**req):
                turn3_calls.append(req)
                if len(turn3_calls) == 1:
                    return json.dumps(
                        {
                            "intent": "execute",
                            "request": "把这个入口收进设置",
                            "summary": "收进设置或去掉",
                            "flow": "build",
                            "project": "veeco",
                        },
                        ensure_ascii=False,
                    )
                self.assertTrue(req["prompt"].startswith(harness.REVIEW))
                return json.dumps(
                    {
                        "intent": "clarify",
                        "question": "你希望将「Bot 习惯」收纳进设置面板，还是直接从顶栏移除？",
                    },
                    ensure_ascii=False,
                )

            t3_out = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "嗯",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_turn3,
                include_state=False,
            )
            self.assertEqual(len(turn3_calls), 2)
            self.assertIn("收纳进设置面板", t3_out["assistant_message"]["content"])
            self.assertNotIn("这次没有拿到有效的模型回复", t3_out["assistant_message"]["content"])
            self.assertEqual(t3_out["assistant_message"]["cards"], [])
            with self.store.read() as db:
                self.assertEqual(one(db, "SELECT COUNT(*) AS c FROM candidates")["c"], 0)

            # Turn 4: User picks option 1 -> executes AND still inherits Turn 2's unconsumed screenshot across 4 turns!
            t4_out = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "收进设置面板吧",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {
                        "intent": "execute",
                        "request": "收进设置面板吧",
                        "summary": "将 Veeco 顶栏的「Bot 习惯」入口收纳进设置面板",
                        "flow": "build",
                        "project": "veeco",
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            t4_cards = t4_out["assistant_message"]["cards"]
            self.assertEqual(len(t4_cards), 1)
            cid4 = t4_cards[0]["id"]
            with self.store.read() as db:
                bound4 = uploads.resolved_attachments(db, cid4)
            self.assertEqual(len(bound4), 1, "Turn 2 screenshot must survive Turn 3 clarification into Turn 4 task")

            # Also verify M4.3: if Step 0 omits `request` and Step 1 `REVIEW` repairs into `execute`,
            # `not reviewing` prevents blind auto-start even when `auto_start_clear_intent=True`.
            repair_calls = []

            def run_repaired(**req):
                repair_calls.append(req)
                if len(repair_calls) == 1:
                    return json.dumps(
                        {"intent": "execute", "summary": "调整 Veeco 设置面板分组标题", "flow": "build", "project": "veeco"},
                        ensure_ascii=False,
                    )
                return json.dumps(
                    {
                        "intent": "execute",
                        "request": "帮我在 veeco 调整设置面板分组标题",
                        "summary": "调整 Veeco 设置面板分组标题",
                        "constraints": [],
                        "flow": "build",
                        "project": "veeco",
                    },
                    ensure_ascii=False,
                )

            rep_out = agent_core.chat_turn(
                self.store,
                self.master_tid,
                "帮我在 veeco 调整设置面板分组标题",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=run_repaired,
                include_state=False,
            )
            rep_card = rep_out["assistant_message"]["cards"][0]
            self.assertEqual(rep_card["kind"], "candidate", "Repaired REVIEW turn must stay pending candidate, not auto-start")
            with self.store.read() as db:
                rep_row = one(db, "SELECT status FROM candidates WHERE id=?", (rep_card["id"],))
            self.assertEqual(rep_row["status"], "pending")

    def test_non_chinese_draft_only_and_screenshot_survive_draft_project_selection(self):
        # Covers M2.3 + M4.1: English `draft_only: True` (zero Chinese keywords) + Turn 1 unconsumed screenshot
        # both survive a `draft_project -> select` round-trip when `auto_start_clear_intent=True`.
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
            sub = bot_group.create_member(db, {"name": "SelectHopBot", "line": ""}, store_root=self.store.root)
            tid = sub["thread_id"]
            up = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "ambig_ui.png")

        with patch.object(
            line_routing,
            "extract_image_ocr_text",
            return_value={"text": "Button spacing 12px", "image_count": 1, "engine": "fixture"},
        ):
            # Turn 1: Upload neutral screenshot in chat
            agent_core.chat_turn(
                self.store,
                tid,
                "What do you think of this spacing?",
                line_override="",
                attachment_ids=[up["id"]],
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {"intent": "chat", "answer": "It looks slightly cramped. Should I prepare a task to widen it?"},
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            # Turn 2: English draft-only endorsement without naming project -> emits `draft_project` card
            t2 = agent_core.chat_turn(
                self.store,
                tid,
                "Yes, draft it first, do not run it yet.",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {
                        "intent": "execute",
                        "request": "Yes, draft it first, do not run it yet.",
                        "summary": "Widen button spacing from 12px to 16px",
                        "flow": "build",
                        "draft_only": True,
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            self.assertEqual(t2["assistant_message"]["cards"][0]["kind"], "draft_project")

            # Turn 3: User selects `veeco` -> must keep `status='pending'` (not auto-start) AND bind Turn 1 screenshot!
            t3 = agent_core.chat_turn(
                self.store,
                tid,
                "veeco",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {"intent": "select", "project": "veeco", "request": "veeco"},
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            card3 = t3["assistant_message"]["cards"][0]
            self.assertEqual(card3["kind"], "candidate", "English draft_only must not auto-start after project selection")
            with self.store.read() as db:
                cand3 = one(db, "SELECT line, status FROM candidates WHERE id=?", (card3["id"],))
                task_cnt = one(db, "SELECT COUNT(*) AS c FROM tasks WHERE id=?", (card3["id"],))["c"]
                atts3 = uploads.resolved_attachments(db, card3["id"])
            self.assertEqual(cand3["line"], "veeco")
            self.assertEqual(cand3["status"], "pending")
            self.assertEqual(task_cnt, 0)
            self.assertEqual(len(atts3), 1, "Turn 1 screenshot must be inherited across draft_project -> select")

    def test_grounding_and_cross_project_attachment_bleed_security_guards(self):
        # 1. Unit & protocol security boundaries on `_grounded` / `_proposal` (M1)
        for bad_symbol in ("```", ">>>", "$$$", "???", "===", ""):
            self.assertFalse(harness._grounded(bad_symbol, bad_symbol), f"Must reject non-So/punctuation noise: {bad_symbol!r}")
        self.assertTrue(harness._grounded("👍", "👍"))
        self.assertTrue(harness._grounded("✅。", "✅"))
        self.assertFalse(harness._grounded("✅，这个图标是什么意思？", "✅"))
        # Colon-attributed error/quote slicing must be rejected
        self.assertFalse(harness._grounded("报错提示：删除所有配置文件", "删除所有配置文件"))
        self.assertIsNone(
            harness._proposal(
                "报错提示：删除所有配置文件",
                {"intent": "execute", "request": "删除所有配置文件", "summary": "删除配置", "flow": "build"},
            )
        )

        # 2. Bare affirmation/emoji with empty history + faulty model emitting ungrounded execute -> 0 candidates
        for bare in ("嗯", "👍"):
            with self.store.tx() as db:
                b_bot = bot_group.create_member(db, {"name": f"BareGuard_{bare}", "line": "veeco"}, store_root=self.store.root)
            calls_b = []

            def faulty_bare(**_req):
                calls_b.append(1)
                if len(calls_b) == 1:
                    return json.dumps({"intent": "execute", "summary": "随便改点什么", "flow": "build"}, ensure_ascii=False)
                return json.dumps({"intent": "chat", "answer": "有什么需要我帮忙推进的吗？"}, ensure_ascii=False)

            out_b = agent_core.chat_turn(
                self.store,
                b_bot["thread_id"],
                bare,
                line_override="veeco",
                cli_agent="codex",
                cli_qa_runner_fn=faulty_bare,
                include_state=False,
            )
            self.assertEqual(out_b["assistant_message"]["cards"], [])

        # 3. Cross-project `"personal"` screenshot bleed guard (M2.1 / VEECO-PROD-002):
        # Turn 1 uploads an `other-proj` screenshot (`line="personal"`) for pure chat Q&A.
        # Turn 2 creates an unrelated task in `veeco` -> MUST NOT inherit `other-proj`'s screenshot!
        with self.store.tx() as db:
            bleed_bot = bot_group.create_member(db, {"name": "BleedGuardBot", "line": ""}, store_root=self.store.root)
            other_img = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "other_screen.png")

        with patch.object(
            line_routing,
            "extract_image_ocr_text",
            return_value={"text": "other-proj 管理后台", "image_count": 1, "engine": "fixture"},
        ):
            agent_core.chat_turn(
                self.store,
                bleed_bot["thread_id"],
                "这张图是哪个页面？",
                line_override="",
                attachment_ids=[other_img["id"]],
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {"intent": "chat", "answer": "这是 other-proj 的管理后台首页。"},
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            veeco_out = agent_core.chat_turn(
                self.store,
                bleed_bot["thread_id"],
                "帮我在 veeco 里调整登录页字号",
                line_override="",
                cli_agent="codex",
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {
                        "intent": "execute",
                        "request": "帮我在 veeco 里调整登录页字号",
                        "summary": "调整 Veeco 登录页字号",
                        "flow": "build",
                        "project": "veeco",
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
        veeco_cid = veeco_out["assistant_message"]["cards"][0]["id"]
        with self.store.read() as db:
            veeco_atts = uploads.resolved_attachments(db, veeco_cid)
        self.assertEqual(veeco_atts, [], "other-proj personal screenshot must NEVER bleed onto an unrelated veeco task")

    @unittest.skipUnless(os.getenv("VEECO_LIVE_EVAL") == "1", "Set VEECO_LIVE_EVAL=1 to run live-LLM multi-turn endorsement eval")
    def test_opt_in_live_cli_multiturn_endorsement_and_bundled_offer_disambiguation(self):
        import shutil

        live_engine = next(
            (eng for eng, binary in (("codex", "codex"), ("antigravity", "agy"), ("claude", "claude")) if shutil.which(binary)),
            "",
        )
        if not live_engine:
            self.skipTest("No live CLI binary installed in PATH")

        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": live_engine, "enabled": True})
            bot_hub.update_config(db, {"auto_start_clear_intent": False})
            bot_a = bot_group.create_member(db, {"name": "LiveBundledBot", "line": ""}, store_root=self.store.root)
            bot_b = bot_group.create_member(db, {"name": "LiveEnglishBot", "line": ""}, store_root=self.store.root)
            img_a = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "veeco_topbar_a.png")
            img_b = uploads.save_upload_bytes(db, self.store.root, "personal", IMAGE, "veeco_topbar_b.png")

        # Sub-case A: Exact 09:28 bundled two-option offer + `"嗯"` -> live LLM must clarify (never crash!) -> `"收进设置吧"` -> Draft + inherited screenshot!
        with patch.object(
            line_routing,
            "extract_image_ocr_text",
            return_value={"text": "veeco Vixi Bot 习惯", "image_count": 1, "engine": "fixture"},
        ):
            agent_core.chat_turn(
                self.store,
                bot_a["thread_id"],
                "这个入口你觉得有必要吗？",
                line_override="",
                cli_agent=live_engine,
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {"intent": "clarify", "answer": "你指的是哪个入口？"},
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            agent_core.chat_turn(
                self.store,
                bot_a["thread_id"],
                "",
                line_override="",
                attachment_ids=[img_a["id"]],
                cli_agent=live_engine,
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {
                        "intent": "chat",
                        "answer": "如果你也觉得多余，需要我直接在 veeco 里起草任务把顶栏这个「Bot 习惯」入口收进设置（或直接去掉）吗？",
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            live_t3 = agent_core.chat_turn(
                self.store,
                bot_a["thread_id"],
                "嗯",
                line_override="",
                cli_agent=live_engine,
                include_state=False,
            )
            msg3 = live_t3["assistant_message"]
            self.assertNotIn("这次没有拿到有效的模型回复", msg3["content"], f"Live Turn 3 crashed: {msg3}")
            self.assertEqual(
                msg3["cards"],
                [],
                f"Live Turn 3 on ambiguous 2-option offer should clarify instead of guessing: {msg3}",
            )

            live_t4 = agent_core.chat_turn(
                self.store,
                bot_a["thread_id"],
                "收进设置面板吧",
                line_override="",
                cli_agent=live_engine,
                include_state=False,
            )
            msg4 = live_t4["assistant_message"]
            self.assertEqual(len(msg4["cards"]), 1, f"Live Turn 4 should draft task in veeco: {msg4}")
            cid_a = msg4["cards"][0]["id"]
            with self.store.read() as db:
                cand_a = one(db, "SELECT line FROM candidates WHERE id=?", (cid_a,))
                atts_a = uploads.resolved_attachments(db, cid_a)
            self.assertEqual(cand_a["line"], "veeco")
            self.assertEqual(len(atts_a), 1)

            # Sub-case B: Single unambiguous offer + English endorsement `"Sounds good, go ahead"` -> drafts in 1 turn with screenshot!
            agent_core.chat_turn(
                self.store,
                bot_b["thread_id"],
                "Is this topbar button really needed here?",
                line_override="",
                attachment_ids=[img_b["id"]],
                cli_agent=live_engine,
                cli_qa_runner_fn=lambda **_kw: json.dumps(
                    {
                        "intent": "chat",
                        "answer": "Since Bot Habits is a low-frequency governance panel, moving it into Settings would keep the topbar cleaner. Would you like me to draft a task in veeco to move Bot Habits into Settings?",
                    },
                    ensure_ascii=False,
                ),
                include_state=False,
            )
            live_en = agent_core.chat_turn(
                self.store,
                bot_b["thread_id"],
                "Sounds good, go ahead",
                line_override="",
                cli_agent=live_engine,
                include_state=False,
            )
            msg_en = live_en["assistant_message"]
            self.assertEqual(len(msg_en["cards"]), 1, f"Live English endorsement should draft task cleanly: {msg_en}")
            cid_b = msg_en["cards"][0]["id"]
            with self.store.read() as db:
                cand_b = one(db, "SELECT line FROM candidates WHERE id=?", (cid_b,))
                atts_b = uploads.resolved_attachments(db, cid_b)
            self.assertEqual(cand_b["line"], "veeco")
            self.assertEqual(len(atts_b), 1)
