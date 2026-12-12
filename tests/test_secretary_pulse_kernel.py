"""Regression tests for Veeco Secretary Invisible Instant-Pulse Kernel & 12-Pattern Guards."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from workbench import (
    a2ui,
    agent_core,
    bot_group,
    bot_hub,
    goals_plans,
    line_routing,
    secretary_prep,
    secretary_pulse,
)
from workbench.mcp_server import ScopedToolbox
from workbench.store import Problem, Store, confirm, create_candidate


class SecretaryPulseKernelTests(unittest.TestCase):
    def _seed_workspace(self, st: Store) -> dict:
        with st.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-tkp', 'vmeg-tkp')")
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('growth', '增长实验')")

            # 1. Risk / blocked goal on vmeg-tkp
            g_risk = goals_plans.launch_goal(db, {
                "line": "vmeg-tkp",
                "title": "音视频翻译 V2 商业化上线",
                "summary": "打通支付与多语配音交付",
                "metric": "全链路验收通过",
                "due": "2026-12-01",  # overdue -> risk
                "launch_first": False,
                "milestones": [
                    {"id": "m_r1", "title": "支付网关回调联调", "owner_type": "agent", "status": "blocked"},
                    {"id": "m_r2", "title": "灰度切流核验", "owner_type": "agent", "status": "pending", "depends_on": ["m_r1"]},
                ],
            })
            # 2. In-progress goal on veeco
            g_prog = goals_plans.launch_goal(db, {
                "line": "veeco",
                "title": "Veeco v0.3.0 秘书与目标树打磨",
                "summary": "完成轻问答秒回与微视图",
                "metric": "端到端回归全绿",
                "due": "2026-12-28",
                "launch_first": False,
                "milestones": [
                    {"id": "m_p1", "title": "调度内核实现", "owner_type": "agent", "status": "done"},
                    {"id": "m_p2", "title": "微视图卡片联调", "owner_type": "agent", "status": "running"},
                ],
            })
            # 3. Unstarted (0%) goal on growth
            g_unstarted = goals_plans.launch_goal(db, {
                "line": "growth",
                "title": "海外达人渠道冷启动盘点",
                "summary": "摸底 20 个高转化渠道",
                "metric": "输出渠道清单",
                "due": "2026-12-30",
                "launch_first": False,
                "milestones": [
                    {"id": "m_u1", "title": "样本池初筛", "owner_type": "agent", "status": "pending"},
                    {"id": "m_u2", "title": "外联话术准备", "owner_type": "me", "status": "pending"},
                ],
            })
            # 4. Completed goal on veeco
            g_done = goals_plans.launch_goal(db, {
                "line": "veeco",
                "title": "历史已完成目标归档验证",
                "summary": "已完成",
                "metric": "100%",
                "launch_first": False,
                "milestones": [
                    {"id": "m_d1", "title": "全部完成", "owner_type": "agent", "status": "done"},
                ],
            })
            goals_plans.goal_action(db, {"id": g_done["id"], "action": "complete", "revision": g_done["goal"]["revision"]})

            # Active matters: 1 done pending verify, 1 running, 1 unconfirmed candidate
            c_ver = create_candidate(db, {
                "line": "personal",
                "title": "调研并体验10个音视频翻译相关的竞品",
                "body": "输出对比报告",
                "flow": "research",
                "criteria": "完整回应",
                "agent": "auto",
                "reviewer": "auto",
            }, "manual", "req_ver")
            confirm(db, [{"id": c_ver, "version": 1}])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (c_ver,))

            c_run = create_candidate(db, {
                "line": "veeco",
                "title": "美化目标卡片进度条与外部验收入口",
                "body": "UI 优化",
                "flow": "build",
                "criteria": "通过测试",
                "agent": "auto",
                "reviewer": "auto",
            }, "manual", "req_run")
            confirm(db, [{"id": c_run, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (c_run,))

            create_candidate(db, {
                "line": "growth",
                "title": "待确认的海外投放预算草案",
                "body": "草案",
            }, "manual", "req_cand")

            secretary_prep.sync_matters_from_sources(db, store_root=st.root)
            master_th = bot_hub.ensure_bot_thread(db, store_root=st.root)
            tiki = bot_group.create_member(db, {
                "name": "Tiki",
                "line": "vmeg-tkp",
                "ctx_mode": "rw",
                "role": "负责 vmeg-tkp 交付跟进",
            }, store_root=st.root)
            return {
                "g_risk": g_risk["id"],
                "g_prog": g_prog["id"],
                "g_unstarted": g_unstarted["id"],
                "g_done": g_done["id"],
                "master_thread_id": master_th["id"],
                "tiki_id": tiki["id"],
                "tiki_thread_id": tiki["thread_id"],
            }

    def test_intent_routing_and_veto_disambiguation_matrix(self):
        # Positive L-1 pulse queries
        positive_cases = [
            ("我现在的目标进行什么情况了，今天需要做什么？", {"goals", "today"}),
            ("我现在的专项进行什么情况了，今天需要做什么？", {"goals", "today"}),
            ("看看各个项目什么情况，尤其是未开始和进行中的项目和风险", {"projects"}),
            ("目前我的目标有什么延期风险吗？", {"goals"}),
            ("目前我的专项有什么延期风险吗？", {"goals"}),
            ("今天需要做什么？有哪些待验收的事项？", {"today"}),
            ("哪些项目还没开始、哪些在进行中？", {"projects"}),
            ("刚刚跑完的任务结论是什么？", {"deliverables"}),
            # Colloquial noun-omitted & task-worded workspace introspection
            ("有什么风险需要关注吗？", {"goals", "today"}),
            ("目前有什么风险或者卡点？", {"goals", "today"}),
            ("未开始的任务有哪些？", {"goals", "today", "projects"}),
            ("进行中的任务有哪些？", {"today"}),
            ("现在手头还有多少事没做完？", {"goals", "today"}),
            ("最近有什么进展？", {"goals", "today"}),
            ("哪些还没开始？", {"goals", "today", "projects"}),
            ("有哪些未开始和进行中的任务？", {"goals", "today", "projects"}),
            ("/goals", {"goals"}),
            ("/today", {"today"}),
            ("/projects", {"projects"}),
            ("/pulse", {"goals", "today"}),
        ]
        for text, expected_slots in positive_cases:
            res = secretary_pulse.classify_workspace_pulse_intent(text)
            self.assertTrue(res["is_pulse"], f"Expected pulse=True for: {text} (got {res})")
            self.assertTrue(expected_slots.issubset(set(res["slots"])), f"Slots mismatch for {text}: {res}")

        # Negative hard-veto queries (must NEVER be hijacked by L-1 pulse)
        veto_cases = [
            "这个目标卡片有点丑，把进度条颜色美化一下",
            "帮我制定一个 Q1 音视频翻译增长长期目标",
            "帮我发起一个 Q1 音视频翻译增长专项",
            "新建一个调研任务去查一下竞品价格",
            "把周报机器人的通知静默掉",
            "飞书消息卡片的按钮样式可以换成图标吗？",
            "目标详情页点击验收按钮报错 500 了，帮我修一下",
            "每天早上 9 点定时汇总一次目标进度发给我",
            "帮我接入这个飞书知识库文档",
        ]
        for text in veto_cases:
            res = secretary_pulse.classify_workspace_pulse_intent(text)
            self.assertFalse(res["is_pulse"], f"Expected pulse=False veto for: {text} (got {res})")

        # Attachment or focused card also vetoes L-1 pulse
        self.assertFalse(
            secretary_pulse.classify_workspace_pulse_intent("我现在的目标什么情况？", has_attachments=True)["is_pulse"]
        )
        self.assertFalse(
            secretary_pulse.classify_workspace_pulse_intent("今天需要做什么？", has_focused_card=True)["is_pulse"]
        )

    def test_composite_goal_and_today_pulse_ordering_speed_and_memory_gate(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            ids = self._seed_workspace(st)

            # Execute via full chat_turn on master Vixi
            turn = agent_core.chat_turn(
                st,
                ids["master_thread_id"],
                "我现在的目标进行什么情况了，今天需要做什么？",
                page_context="bot",
                remember_selection=False,
            )
            asst = turn["assistant_message"]
            self.assertEqual(asst["runtime"], "local-deterministic")
            self.assertNotIn("任务草案", asst["content"])
            self.assertIn("未完项专项", asst["content"])

            cards = a2ui.normalize_cards_to_a2ui(asst["cards"])
            comp_names = [c["component"] for c in cards]
            self.assertIn("veeco.goal_pulse", comp_names)
            self.assertIn("veeco.today_agenda", comp_names)

            gp_card = next(c for c in cards if c["component"] == "veeco.goal_pulse")
            gp_items = gp_card["props"]["items"]
            # Must contain 3 active/unstarted goals (completed goal excluded from active rows)
            self.assertEqual(len(gp_items), 3)
            self.assertEqual(gp_card["props"]["done_count"], 1)
            # Strict priority order: risk -> in_progress -> not_started
            self.assertEqual([it["state"] for it in gp_items], ["risk", "in_progress", "not_started"])
            self.assertEqual(gp_items[0]["goal_id"], ids["g_risk"])
            self.assertEqual(gp_items[2]["goal_id"], ids["g_unstarted"])
            self.assertEqual(gp_items[2]["launch_node_id"], "m_u1")

            ta_card = next(c for c in cards if c["component"] == "veeco.today_agenda")
            ta_lanes = [it["lane"] for it in ta_card["props"]["items"]]
            # Blocker precedes verify, which precedes launch/running
            self.assertEqual(ta_lanes[0], "blocker")
            self.assertIn("verify", ta_lanes)
            self.assertIn("launch", ta_lanes)

            # Pattern 11 (Memory Write-Worthiness Gate): ephemeral pulse must NOT pollute P0/P1 memories
            with st.read() as db:
                grp = bot_group.build_group_payload(db)
                shared = grp["shared_memories"]
                auto_turn_mems = [m for m in shared if m.get("kind") == "auto_turn"]
                self.assertEqual(len(auto_turn_mems), 0)

    def test_multi_bot_tiki_org_line_isolation_and_project_radar(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            ids = self._seed_workspace(st)

            # Sub-bot Tiki (bound to vmeg-tkp, ctx_mode='rw') asks global-phrased goal question
            tiki_turn = agent_core.chat_turn(
                st,
                ids["tiki_thread_id"],
                "我现在的目标进行什么情况了，今天需要做什么？",
                page_context="bot",
                remember_selection=False,
            )
            tiki_cards = a2ui.normalize_cards_to_a2ui(tiki_turn["assistant_message"]["cards"])
            gp = next(c for c in tiki_cards if c["component"] == "veeco.goal_pulse")
            self.assertEqual(gp["props"]["scope_line"], "vmeg-tkp")
            # Zero leak from veeco or growth lines!
            for item in gp["props"]["items"]:
                self.assertEqual(item["line"], "vmeg-tkp")
            ta = next(c for c in tiki_cards if c["component"] == "veeco.today_agenda")
            for item in ta["props"]["items"]:
                self.assertEqual(item["line"], "vmeg-tkp")

            # Master Vixi queries project radar
            radar_turn = agent_core.chat_turn(
                st,
                ids["master_thread_id"],
                "看看各个项目什么情况，尤其是未开始和进行中的项目和风险",
                page_context="bot",
                remember_selection=False,
            )
            r_cards = a2ui.normalize_cards_to_a2ui(radar_turn["assistant_message"]["cards"])
            pr = next(c for c in r_cards if c["component"] == "veeco.project_radar")
            states_by_line = {it["line"]: it["state"] for it in pr["props"]["items"]}
            self.assertEqual(states_by_line.get("vmeg-tkp"), "risk")
            self.assertEqual(states_by_line.get("veeco"), "running")
            self.assertEqual(states_by_line.get("growth"), "not_started")

    def test_line_routing_zero_ms_pulse_short_circuit_skips_cli_subprocess(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            self._seed_workspace(st)
            cli_called = False

            def _forbidden_cli(*_a, **_kw):
                nonlocal cli_called
                cli_called = True
                raise AssertionError("CLI router must NEVER be spawned for workspace pulse queries")

            decision = line_routing.analyze_line_routing_outside_tx(
                st,
                "我现在的目标进行什么情况了，今天需要做什么？",
                allow_llm=True,
                cli_runner_fn=_forbidden_cli,
            )
            self.assertFalse(cli_called)
            self.assertEqual(decision["dispatch_mode"], "workspace_pulse")
            self.assertEqual(decision["suggested_flow"], "quick")
            self.assertEqual(decision["suggested_tier"], "L0")
            self.assertFalse(decision["needs_confirmation"])

    def test_bounded_react_deduplicates_identical_readonly_tool_calls_and_scoped_toolbox_goals(self):
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            self._seed_workspace(st)

            # 1. ScopedToolbox list_goals enforces single-line scope
            tb_tkp = ScopedToolbox(st, line="vmeg-tkp")
            g_res = tb_tkp.call("list_goals", {})
            self.assertEqual(g_res["scope_line"], "vmeg-tkp")
            self.assertEqual(len(g_res["goals"]), 1)
            self.assertEqual(g_res["goals"][0]["line"], "vmeg-tkp")

            # 2. Pattern 02 Bounded ReAct Guard: repeated identical list_goals call returns cached hint
            call_seq = 0

            def _mock_llm(payload):
                nonlocal call_seq
                call_seq += 1
                if call_seq in (1, 2):
                    return {
                        "choices": [{
                            "message": {
                                "content": "",
                                "tool_calls": [{
                                    "id": f"tc_{call_seq}",
                                    "function": {"name": "list_goals", "arguments": '{"include_done": false}'},
                                }],
                            }
                        }]
                    }
                last_tool_msg = json.loads(payload["messages"][-1]["content"])
                self.assertTrue(last_tool_msg.get("_cached_duplicate_call"))
                self.assertIn("收敛", last_tool_msg.get("_convergence_hint", ""))
                return {"choices": [{"message": {"content": "已收敛输出目标结论。"}}]}

            reply, traces, _ = agent_core.run_deepseek_direct_turn(
                st, "", "查一下目标风险", [], "deepseek-chat", chat_fn=_mock_llm, page_context="bot"
            )
            self.assertEqual(reply, "已收敛输出目标结论。")
            self.assertEqual(len(traces), 2)

    def test_light_qa_intent_matrix_and_direct_vs_cli_fastpath(self):
        from unittest.mock import patch
        from workbench import providers

        line_rows = [
            {"id": "veeco", "name": "veeco"},
            {"id": "vmeg-tkp", "name": "vmeg-tkp"},
            {"id": "personal", "name": "个人助理"},
        ]
        positive_lqa = [
            "解释一下什么是 MCP 协议？",
            "Python 的 GIL 是什么？",
            "Python 的 GIL 是什么",
            "帮我润色一下这句话：下周二发版",
            "帮我翻译成英文：接口已经部署完成",
            "什么是幂等性？",
            "TCP 和 UDP 有什么区别",
        ]
        for q in positive_lqa:
            res = secretary_pulse.classify_light_qa_intent(q, line_rows=line_rows)
            self.assertTrue(res["is_light_qa"], f"Expected is_light_qa=True for {q!r}, got {res}")

        negative_lqa = [
            "veeco 的状态栏怎么实现的？",
            "帮我排查接口超时报错",
            "帮我润色一下 README.md 文件",
            "修改 static/app.js 里的路由判断",
            "目前有什么风险或者卡点？",  # handled by workspace pulse fast-path instead
            "新建一个调研任务查竞品",
        ]
        for q in negative_lqa:
            res = secretary_pulse.classify_light_qa_intent(q, line_rows=line_rows)
            self.assertFalse(res["is_light_qa"], f"Expected is_light_qa=False for {q!r}, got {res}")

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            ids = self._seed_workspace(st)
            with st.read() as db:
                before_cands = db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
                before_tasks = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

            # 1. Pure CLI environment (no direct API provider): answers via single-turn tool-less CLI channel
            cli_calls: list[dict] = []

            def _fake_cli_runner(**kw):
                cli_calls.append(kw)
                return {
                    "text": "下周二我们将按计划推进版本发布，届时同步更新说明。",
                    "cli_id": "antigravity",
                    "model": "gemini-4-flash-low",
                }

            turn_cli = agent_core.chat_turn(
                st,
                ids["master_thread_id"],
                "帮我润色一下这句话：下周二发版",
                page_context="bot",
                cli_agent="antigravity",
                cli_qa_runner_fn=_fake_cli_runner,
                remember_selection=False,
            )
            asst_cli = turn_cli["assistant_message"]
            self.assertEqual(len(cli_calls), 1)
            self.assertEqual(asst_cli["runtime"], "cli-light:antigravity")
            self.assertEqual(asst_cli["model"], "gemini-4-flash-low")
            self.assertIn("版本发布", asst_cli["content"])
            self.assertTrue(any(c.get("kind") == "light_qa_escalate" for c in asst_cli["cards"]))

            # 2. When composer is in `auto` mode and a direct API model provider IS configured, light_qa uses direct API;
            #    when user explicitly selects a CLI (`antigravity`), it strictly honors that selected CLI without cross-engine switching.
            with st.tx() as db:
                providers.save_provider(db, st.root, {
                    "id": "gemini",
                    "api_key": "sk-test-direct-key",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": True,
                    "set_active": True,
                })

            direct_payloads: list[dict] = []

            def _fake_direct_call(_cfg, payload):
                direct_payloads.append(payload)
                return {"choices": [{"message": {"content": "GIL（全局解释器锁）是 CPython 同一时刻仅允许单线程执行字节码的互斥锁。"}}]}

            with patch.object(providers, "call_provider_chat", side_effect=_fake_direct_call):
                turn_direct = agent_core.chat_turn(
                    st,
                    ids["master_thread_id"],
                    "Python 的 GIL 是什么？",
                    page_context="bot",
                    cli_agent="auto",
                    remember_selection=False,
                )
                self.assertEqual(turn_direct["assistant_message"]["runtime"], "provider-direct")
                self.assertEqual(len(direct_payloads), 1)
                self.assertNotIn("tools", direct_payloads[0])

                # Explicit `cli_agent="antigravity"` must NOT silently switch to Gemini API behind user's back
                turn_strict_cli = agent_core.chat_turn(
                    st,
                    ids["master_thread_id"],
                    "TCP 和 UDP 有什么区别？",
                    page_context="bot",
                    cli_agent="antigravity",
                    cli_qa_runner_fn=_fake_cli_runner,
                    remember_selection=False,
                )
                self.assertEqual(turn_strict_cli["assistant_message"]["runtime"], "cli-light:antigravity")
                self.assertEqual(len(direct_payloads), 1)  # direct API was NOT called!

            asst_direct = turn_direct["assistant_message"]
            self.assertEqual(asst_direct["runtime"], "provider-direct")
            self.assertEqual(len(direct_payloads), 1)
            self.assertNotIn("tools", direct_payloads[0])
            self.assertIn("全局解释器锁", asst_direct["content"])
            self.assertTrue(any(c.get("kind") == "light_qa_escalate" for c in asst_direct["cards"]))

            with st.read() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], before_cands)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], before_tasks)

    def test_cli_light_qa_reads_bin_key_from_routing_engine(self):
        """Regression: _resolve_routing_engine returns `bin` (not `bin_path`); light Q&A must invoke CLI instead of returning None."""
        from types import SimpleNamespace
        from unittest.mock import patch
        from workbench import acp_client

        fake_bin = "/Users/demo/.local/bin/agy"
        fake_spec = {
            "kind": "cli",
            "cli_id": "antigravity",
            "agent": "antigravity",
            "bin": fake_bin,
            "model": "gemini-4-neon-high",
            "lowest_effort": "low",
        }
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            acp_calls: list[dict] = []

            def _fake_acp_turn(**kw):
                acp_calls.append(kw)
                return {"text": "Tailscale 是基于 WireGuard 的私网组网工具。", "model": "gemini-4-neon-low"}

            with patch.object(line_routing, "_resolve_routing_engine", return_value=fake_spec), \
                 patch.object(acp_client, "is_agy_acp_enabled", return_value=True), \
                 patch.object(acp_client, "run_agy_acp_turn", side_effect=_fake_acp_turn):
                res = secretary_pulse.run_cli_light_qa_turn(
                    st,
                    user_text="一句话解释什么是 tailscale",
                    history=[],
                    cli_agent="antigravity",
                )
            self.assertIsNotNone(res)
            self.assertEqual(res[1], "cli-light:antigravity")
            self.assertEqual(res[2], "gemini-4-neon-low")
            self.assertIn("WireGuard", res[0])
            self.assertEqual(len(acp_calls), 1)
            self.assertEqual(acp_calls[0]["agy_bin"], fake_bin)

            # Subprocess fallback when ACP is disabled must also pass `fake_bin` as argv[0]
            subproc_cmds: list[list[str]] = []

            def _fake_subproc_run(cmd, **_kw):
                subproc_cmds.append(list(cmd))
                return SimpleNamespace(returncode=0, stdout="Tailscale 是零配置私网组网工具。", stderr="")

            with patch.object(line_routing, "_resolve_routing_engine", return_value=fake_spec), \
                 patch.object(acp_client, "is_agy_acp_enabled", return_value=False), \
                 patch.object(secretary_pulse.subprocess, "run", side_effect=_fake_subproc_run):
                res_fb = secretary_pulse.run_cli_light_qa_turn(
                    st,
                    user_text="一句话解释什么是 tailscale",
                    history=[],
                    cli_agent="antigravity",
                )
            self.assertIsNotNone(res_fb)
            self.assertEqual(res_fb[1], "cli-light:antigravity")
            self.assertEqual(len(subproc_cmds), 1)
            self.assertEqual(subproc_cmds[0][0], fake_bin)


if __name__ == "__main__":
    unittest.main()
