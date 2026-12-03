"""Tests for simple default engine priority, dual-role Orchestrator routing, and My Workflows (IR v2)."""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from workbench import agent_core, my_workflows, providers, smart_routing, workflow_hub
from workbench.server import handler
from workbench.store import Problem, Store


class DefaultRoutingAndMyWorkflowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.store = Store(self.folder.name)

    def tearDown(self) -> None:
        self.folder.cleanup()

    def test_default_engine_prefers_first_agent_and_never_hijacks_to_local_ollama(self) -> None:
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "APLIOT_AGENT_MODE": "auto"}, clear=False), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                # Connect local Ollama (the exact case from user report)
                providers.save_provider(db, self.store.root, {
                    "create_custom": True,
                    "slug": "ollama",
                    "label": "本机 Ollama",
                    "protocol": "openai",
                    "base_url": "http://127.0.0.1:11434/v1",
                    "model": "qwen3:4b-instruct-2507-q4_K_M",
                    "key_optional": True,
                    "enabled": True,
                    "worker_enabled": True,
                    "set_active": False,
                })
                summary = providers.list_providers(db, self.store.root)
                self.assertEqual(summary["default_engine"]["agent"], "codex")
                self.assertEqual(summary["default_engine"]["kind"], "agent")

                # Reorder agent_order -> antigravity becomes #1 default
                providers.save_routing_policy(db, self.store.root, {"agent_order": ["antigravity", "codex", "claude"]})
                summary2 = providers.list_providers(db, self.store.root)
                self.assertEqual(summary2["default_engine"]["agent"], "antigravity")

                # agent_core must NOT default chat workbench turns to slow local Ollama when agents exist
                ac = agent_core.agent_status(db, self.store.root)
                self.assertTrue(ac["active_provider_is_local"])
                self.assertTrue(ac["has_enabled_agent"])
                self.assertEqual(ac["preferred_runtime"], "local-deterministic")

                # smart_routing zero-config default chooses first agent, never local ollama
                routed = smart_routing.resolve_route(
                    db,
                    text="帮我接入这个飞书知识库文档",
                    flow="brief",
                    stage=0,
                    stage_kind="execute",
                    line="personal",
                    pool={"antigravity", "codex", "model:custom_ollama"},
                    routing_policy=providers.get_routing_policy(db),
                )
                self.assertEqual(routed["agent"], "antigravity")

                # Disable all CLI agents -> falls back to cloud model before local Ollama
                providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "enabled": False})
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": False})
                # Only local ollama ready -> falls back to local ollama
                summary_local = providers.list_providers(db, self.store.root)
                self.assertEqual(summary_local["default_engine"]["kind"], "local_model")
                self.assertEqual(summary_local["default_engine"]["agent"], "model:conn_ollama")

                # Add a cloud model -> cloud model takes priority over local Ollama
                providers.save_provider(db, self.store.root, {
                    "id": "gemini",
                    "api_key": "sk-test-gem-priority",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": True,
                    "set_active": False,
                })
                summary_cloud = providers.list_providers(db, self.store.root)
                self.assertEqual(summary_cloud["default_engine"]["kind"], "cloud_model")
                self.assertEqual(summary_cloud["default_engine"]["agent"], "model:gemini")

    def test_dual_role_orchestrator_profile_and_ecosystem_local_import_guard(self) -> None:
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            with self.store.tx() as db:
                applied = workflow_hub.apply_discovered_ecosystem(db, self.store.root, {
                    "builtin_ids": ["codex", "claude"],
                    "local_models": [{
                        "preset": "ollama",
                        "label": "本机 Ollama",
                        "base_url": "http://127.0.0.1:11434/v1",
                        "models": ["qwen3:4b"],
                        "key_optional": True,
                    }],
                })
                ollama_item = next(p for p in applied["providers"]["items"] if "ollama" in p["id"])
                self.assertFalse(ollama_item["worker_enabled"])
                self.assertEqual(applied["providers"]["default_engine"]["agent"], "codex")

                # Save dual-role Orchestrator + Executor profile
                res = providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "orch_dual",
                        "name": "强统筹 + 快执行",
                        "kind": "orchestrator",
                        "orchestrator": "claude",
                        "executor": "codex",
                    }
                })
                prof = next(p for p in res["routing"]["profiles"] if p["id"] == "orch_dual")
                self.assertEqual(prof["kind"], "orchestrator")
                self.assertEqual(prof["planner"], "claude")
                self.assertEqual(prof["reviewer"], "claude")
                self.assertEqual(prof["executor"], "codex")

    def test_my_workflows_registry_compiler_and_execution_with_human_gate(self) -> None:
        with self.store.tx() as db:
            reg = my_workflows.get_node_registry()
            self.assertGreaterEqual(len(reg["meta_kinds"]), 5)
            types = {n["type"] for n in reg["node_types"]}
            for expected in ("trigger.cron", "trigger.channel", "script.python", "tool.mcp", "agent.analysis", "agent.goal_split", "agent.task_split", "agent.execute", "agent.review", "gate.approval", "control.branch"):
                self.assertIn(expected, types)
            tpls = my_workflows.list_templates()
            self.assertEqual(len(tpls), 4)
            for tpl in tpls:
                self.assertTrue(tpl.get("icon"), f"Template {tpl.get('id')} missing icon")
                self.assertIn(tpl.get("tone"), {"info", "ok", "warn", "neutral"})

            # Prompt compiler creates mixed script + agent + human gate workflow
            plan = my_workflows.plan_my_workflow(db, self.store.root, {
                "message": "每天工作日9点订阅飞书消息，用Python脚本去重清洗，再做任务分解，人工审核后派 Codex 执行并做结果Review"
            })
            self.assertEqual(plan["mode"], "create")
            node_types = [n["type"] for n in plan["definition"]["nodes"]]
            self.assertIn("trigger.cron", node_types)
            self.assertIn("script.python", node_types)
            self.assertIn("agent.task_split", node_types)
            self.assertIn("gate.approval", node_types)
            self.assertIn("agent.execute", node_types)
            self.assertIn("agent.review", node_types)

            # Save workflow & verify optimistic revision lock
            wf = my_workflows.save_my_workflow(db, {
                "name": "每日群线索交付流",
                "description": plan["suggested_description"],
                "definition": {
                    "version": 2,
                    "nodes": [
                        {"id": "t1", "type": "trigger.manual", "title": "输入线索", "config": {}},
                        {
                            "id": "s1",
                            "type": "script.python",
                            "title": "去重脚本",
                            "config": {
                                "code": "import json, sys\nctx=json.loads(sys.stdin.read() or '{}')\nlines=[x.strip() for x in str(ctx.get('input') or '').splitlines() if x.strip()]\nprint('|'.join(dict.fromkeys(lines)))"
                            },
                        },
                        {"id": "a1", "type": "agent.task_split", "title": "任务拆解", "config": {"engine": "auto", "prompt": "拆解：{{s1.output}}"}},
                        {"id": "g1", "type": "gate.approval", "title": "人工审核", "config": {"prompt": "请核对拆解结果", "reject_target": "a1"}},
                        {"id": "e1", "type": "agent.execute", "title": "执行落地", "config": {"engine": "auto", "prompt": "落地：{{g1.output}}"}},
                    ],
                },
            })
            self.assertEqual(wf["revision"], 1)
            with self.assertRaises(Problem) as ctx_err:
                my_workflows.save_my_workflow(db, {"id": wf["id"], "name": "冲突更新", "revision": 99, "definition": wf["definition"]})
            self.assertEqual(ctx_err.exception.status, 409)

            # Edit via Prompt Compiler
            edit_plan = my_workflows.plan_my_workflow(db, self.store.root, {
                "message": "在末尾加一个结果Review节点",
                "draft": wf["definition"],
            })
            self.assertEqual(edit_plan["mode"], "edit")
            self.assertEqual(edit_plan["definition"]["nodes"][-1]["type"], "agent.review")

            # Run real Python script -> pauses at gate.approval
            run = my_workflows.start_workflow_run(db, self.store.root, wf["id"], {"input": "需求A\n需求B\n需求A"})
            self.assertEqual(run["status"], "waiting_gate")
            self.assertEqual(run["current_node_id"], "g1")
            py_run = next(nr for nr in run["node_runs"] if nr["node_id"] == "s1")
            self.assertEqual(py_run["status"], "done")
            self.assertEqual(py_run["output_text"], "需求A|需求B")

            # Stale revision rejected
            with self.assertRaises(Problem) as gate_err:
                my_workflows.decide_workflow_gate(db, self.store.root, run["id"], {"revision": 999, "decision": "approve"})
            self.assertEqual(gate_err.exception.status, 409)

            # Reject loops back to a1 and pauses at g1 again
            run_rej = my_workflows.decide_workflow_gate(db, self.store.root, run["id"], {
                "revision": run["revision"],
                "decision": "reject",
                "comment": "补充验收指标",
            })
            self.assertEqual(run_rej["status"], "waiting_gate")
            self.assertEqual(sum(1 for nr in run_rej["node_runs"] if nr["node_id"] == "a1"), 2)

            # Approve finishes downstream e1
            run_done = my_workflows.decide_workflow_gate(db, self.store.root, run_rej["id"], {
                "revision": run_rej["revision"],
                "decision": "approve",
                "comment": "可以执行",
            })
            self.assertEqual(run_done["status"], "done")
            self.assertTrue(any(nr["node_id"] == "e1" and nr["status"] == "done" for nr in run_done["node_runs"]))

    def test_http_my_workflows_endpoints(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

        def req_json(path: str, payload: dict | None = None) -> dict:
            data = json.dumps(payload).encode("utf-8") if payload is not None else None
            headers = {"Origin": base}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(base + path, data=data, headers=headers, method="POST" if data is not None else "GET")
            with opener.open(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_json("/api/desktop/session", {})
            reg = req_json("/api/my-workflows/registry")
            self.assertTrue(reg["registry"]["node_types"])
            created = req_json("/api/my-workflows/save", {"template_id": "tpl_data_analysis"})
            wid = created["workflow"]["id"]
            listed = req_json("/api/my-workflows")
            self.assertTrue(any(w["id"] == wid for w in listed["items"]))
            dup = req_json("/api/my-workflows/duplicate", {"id": wid})
            self.assertNotEqual(dup["workflow"]["id"], wid)
            deleted = req_json("/api/my-workflows/delete", {"id": dup["workflow"]["id"]})
            self.assertTrue(deleted["ok"])

    def test_apply_discovered_ecosystem_persists_detail_configs(self) -> None:
        from workbench import workflow_hub

        with self.store.connect() as db:
            res = workflow_hub.apply_discovered_ecosystem(
                db,
                self.store.root,
                {
                    "builtin_ids": ["codex"],
                    "builtin_configs": {
                        "codex": {
                            "model": "gpt-5.4",
                            "effort": "high",
                            "speed": "fast",
                            "context_window": "200k",
                        }
                    },
                    "local_models": [
                        {
                            "preset": "ollama",
                            "label": "本机 Ollama",
                            "base_url": "http://127.0.0.1:11434/v1",
                            "model": "qwen3:14b",
                            "key_optional": True,
                            "worker_enabled": True,
                        }
                    ],
                    "default_agent": "codex",
                },
            )
            self.assertTrue(res["ok"])
            clis = {c["id"]: c for c in (res["providers"].get("cli_agents") or [])}
            self.assertEqual(clis["codex"]["model"], "gpt-5.4")
            self.assertEqual(clis["codex"]["effort"], "high")
            self.assertEqual(clis["codex"]["speed"], "fast")
            self.assertEqual(clis["codex"]["context_window"], "200k")
            provs = {p["id"]: p for p in (res["providers"].get("items") or [])}
            self.assertIn("conn_ollama", provs)
            self.assertEqual(provs["conn_ollama"]["model"], "qwen3:14b")
            self.assertTrue(provs["conn_ollama"]["worker_enabled"])

    def test_unified_autopilot_cron_sync_gates_and_upgrade(self) -> None:
        from workbench import goals_plans, schedules
        from workbench.store import create_candidate, now as store_now

        with patch.dict(os.environ, {"APLIOT_DISABLE_LARK_PROBE": "1"}, clear=False), self.store.tx() as db:
            # 1) 2-tier autopilot mode persistence & digest
            hub0 = workflow_hub.get_workflow_hub(db, self.store.root)
            self.assertEqual(hub0["autopilot_mode"], "checkpoint")
            self.assertFalse(hub0["channels_connected"])
            hub1 = workflow_hub.save_workflow_hub(db, self.store.root, {"autopilot_mode": "full_auto"})
            self.assertEqual(hub1["autopilot_mode"], "full_auto")
            with self.assertRaises(Problem):
                workflow_hub.save_workflow_hub(db, self.store.root, {"autopilot_mode": "invalid_mode"})
            workflow_hub.save_workflow_hub(db, self.store.root, {"autopilot_mode": "checkpoint"})

            # 2) Saving custom workflow with trigger.cron auto-syncs into schedules table
            wf = my_workflows.save_my_workflow(db, {
                "line": "personal",
                "name": "每日竞品巡检流",
                "description": "每天早 9 点自动巡检并人工审核",
                "definition": {
                    "version": 2,
                    "nodes": [
                        {"id": "t1", "type": "trigger.cron", "title": "每天早 9 点", "config": {"cron": "0 9 * * *", "timezone": "Asia/Shanghai", "payload_note": "抓取昨日更新"}},
                        {"id": "g1", "type": "gate.approval", "title": "关键点拍板", "config": {"prompt": "请核对巡检摘要后放行"}},
                        {"id": "a1", "type": "agent.execute", "title": "整理归档", "config": {"engine": "auto", "prompt": "归档：{{prev}}"}},
                    ],
                    "edges": [
                        {"id": "e1", "from": "t1", "to": "g1", "label": ""},
                        {"id": "e2", "from": "g1", "to": "a1", "label": "通过"},
                    ],
                },
            })
            self.assertIn("linked_schedule", wf)
            sched_id = wf["linked_schedule"]["id"]
            all_scheds = schedules.listing(db)
            synced = next((s for s in all_scheds if s["id"] == sched_id), None)
            self.assertIsNotNone(synced)
            self.assertEqual(synced["source_kind"], "workflow")
            self.assertEqual(synced["session_id"], wf["id"])
            self.assertEqual(synced["status"], "active")

            # Pausing workflow disables synced schedule
            wf_paused = my_workflows.save_my_workflow(db, {
                "id": wf["id"],
                "revision": wf["revision"],
                "enabled": False,
                "definition": wf["definition"],
            })
            self.assertEqual(wf_paused["linked_schedule"]["status"], "paused")

            # Re-enable workflow and force due tick -> triggers real workflow run -> pauses at gate.approval
            wf_on = my_workflows.save_my_workflow(db, {
                "id": wf["id"],
                "revision": wf_paused["revision"],
                "enabled": True,
                "definition": wf["definition"],
            })
            cur_ts = store_now()
            db.execute("UPDATE schedules SET next_run_at=? WHERE id=?", (cur_ts - 5, sched_id))

        triggered = schedules.tick_due(self.store, now_ts=cur_ts)
        self.assertEqual(triggered, 1)

        with self.store.tx() as db:
            gates = my_workflows.list_pending_workflow_gates(db)
            self.assertEqual(len(gates), 1)
            self.assertEqual(gates[0]["workflow_id"], wf["id"])
            self.assertEqual(gates[0]["node_title"], "关键点拍板")
            dig = workflow_hub.get_autopilot_digest(db, self.store.root)
            self.assertEqual(dig["pending_gates"], 1)
            self.assertGreaterEqual(dig["workflow_runs_24h"], 1)
            self.assertGreaterEqual(dig["schedule_runs_24h"], 1)

            # Approve gate -> clears pending gate list
            done_run = my_workflows.decide_workflow_gate(
                db,
                self.store.root,
                gates[0]["run_id"],
                {"decision": "approve", "revision": gates[0]["revision"]},
            )
            self.assertEqual(done_run["status"], "done")
            self.assertEqual(my_workflows.list_pending_workflow_gates(db), [])

            # 3) Upgrade standalone light schedule -> custom workflow (in-place, no duplicate schedule)
            s_res = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "晚间日志巡检",
                "instructions": "检查今日错误日志并输出摘要",
                "repeat_kind": "daily",
                "time_of_day": "21:00",
                "confirm_mode": "pending",
            })
            before_cnt = len(schedules.listing(db))
            up_wf = my_workflows.upgrade_schedule_to_workflow(db, s_res["id"])
            after_scheds = schedules.listing(db)
            self.assertEqual(len(after_scheds), before_cnt)
            up_sched = next(s for s in after_scheds if s["id"] == s_res["id"])
            self.assertEqual(up_sched["source_kind"], "workflow")
            self.assertEqual(up_sched["session_id"], up_wf["id"])
            self.assertTrue(any(n["type"] == "gate.approval" for n in up_wf["definition"]["nodes"]))

            # 4) Distill task -> reusable custom workflow
            cid = create_candidate(db, {
                "line": "personal",
                "title": "周报汇总整理",
                "body": "梳理本周核心进度、阻塞项与下周计划",
                "flow": "brief",
                "criteria": "分模块列出事实进度与风险",
                "agent": "codex",
                "reviewer": "auto",
            }, source="manual", external="wf-from-task-1")
            from_task_wf = my_workflows.create_workflow_from_task(db, cid)
            self.assertEqual(from_task_wf["name"], "周报汇总整理")
            self.assertEqual(from_task_wf["trigger_type"], "manual")

            # 5) Goal due review schedule carries source_kind='goal'
            g_launch = goals_plans.launch_goal(db, {
                "line": "personal",
                "title": "Q4 性能优化目标",
                "metric": "核心接口 P95 < 120ms",
                "due": "2030-06-15",
                "auto_schedule_review": True,
                "milestones": [{"title": "压测基线", "criteria": "产出压测报告"}],
            })
            g_sched_id = g_launch["goal"]["schedule_id"]
            self.assertTrue(g_sched_id)
            g_sched = next(s for s in schedules.listing(db) if s["id"] == g_sched_id)
            self.assertEqual(g_sched["source_kind"], "goal")
            self.assertEqual(g_sched["session_id"], g_launch["goal"]["id"])

            # 6) Deleting custom workflow removes its synced schedule
            my_workflows.delete_my_workflow(db, wf["id"])
            self.assertFalse(any(s["id"] == sched_id for s in schedules.listing(db)))


if __name__ == "__main__":
    unittest.main()
