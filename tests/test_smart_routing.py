"""Unit and integration tests for zero-enumeration 3-layer smart routing, NL parser, simulator, and standalone model slots."""
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from workbench import providers, smart_routing
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, finish


class SmartRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.store = Store(self.folder.name)

    def tearDown(self) -> None:
        self.folder.cleanup()

    def test_feature_classifier_and_nl_preference_parser(self) -> None:
        self.assertEqual(smart_routing.classify_task_features("帮我改下登录接口并跑单元测试")["domain"], "code")
        self.assertEqual(smart_routing.classify_task_features("打开飞书网页抓取未读待办")["domain"], "browser")
        self.assertEqual(smart_routing.classify_task_features("总结 Q4 客户续费复盘报告")["domain"], "analysis")
        self.assertEqual(smart_routing.classify_task_features("test1", flow="quick")["domain"], "quick")
        self.assertEqual(smart_routing.classify_task_features("看截图排查", has_attachments=True)["domain"], "vision")

        parsed = smart_routing.parse_nl_preference(
            "改代码优先 Codex，方案分析用 Claude，简单问答用 DeepSeek，浏览器操作给 Antigravity，不要用 GrokBot"
        )
        self.assertGreater(parsed["domain_boosts"]["code"].get("codex", 0), 1.0)
        self.assertGreater(parsed["domain_boosts"]["analysis"].get("claude", 0), 1.0)
        self.assertGreater(parsed["domain_boosts"]["quick"].get("model:deepseek", 0), 1.0)
        self.assertGreater(parsed["domain_boosts"]["browser"].get("antigravity", 0), 1.0)
        self.assertGreater(parsed["penalties"].get("grokbot", 0), 1.0)
        self.assertGreaterEqual(len(parsed["matched_rules"]), 4)

    def test_standalone_model_assignment_auto_enables_worker_and_routes_claims(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())

        def post_json(path: str, payload: dict) -> dict:
            req = urllib.request.Request(
                base + path,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with opener.open(req, timeout=4) as resp:
                return json.loads(resp.read().decode("utf-8"))

        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            post_json("/api/desktop/session", {})
            post_json("/api/providers/cli", {"enabled_agents": {"antigravity": True, "codex": True, "claude": True}})
            # Connect DeepSeek standalone model WITHOUT toggling worker_enabled manually
            prov_res = post_json("/api/providers/save", {
                "id": "deepseek",
                "api_key": "sk-test-ds-123",
                "model": "deepseek-chat",
                "worker_enabled": False,
            })
            ds_item = next(it for it in prov_res["providers"]["items"] if it["id"] == "deepseek")
            self.assertTrue(ds_item["ready"])
            self.assertFalse(ds_item["worker_enabled"])

            # Assign model:deepseek into role canvas + lane_overrides -> auto-enables worker_enabled
            rt_res = post_json("/api/providers/routing", {
                "mode": "role",
                "strategy": "fast",
                "nl_preference": "简单问答用 DeepSeek，代码研发优先 Codex",
                "planner": "claude",
                "executor": "model:deepseek",
                "executor_fallback": "codex",
                "reviewer": "antigravity",
                "brief_plan": False,
                "lane_overrides": {"code": "codex", "quick": "model:deepseek"},
            })
            rt = rt_res["providers"]["routing"]
            self.assertEqual(rt["executor"], "model:deepseek")
            self.assertEqual(rt["strategy"], "fast")
            self.assertEqual(rt["lane_overrides"]["code"], "codex")
            self.assertIn("model:deepseek", rt_res["providers"]["enabled_model_agents"])

            # Simulate code task -> hits code lane (Codex)
            sim_code = post_json("/api/providers/routing/simulate", {"text": "修复登录接口并运行单元测试"})
            self.assertEqual(sim_code["domain"], "code")
            self.assertTrue(any(st["agent"] == "codex" for st in sim_code["steps"]))

            # Simulate quick task -> hits quick lane (model:deepseek)
            sim_quick = post_json("/api/providers/routing/simulate", {"text": "简单问答：说明 HTTP 状态码"})
            self.assertEqual(sim_quick["domain"], "quick")
            self.assertEqual(sim_quick["steps"][0]["agent"], "model:deepseek")

            # Real store claim honors standalone model in executor slot & lane override
            avail = {"antigravity", "codex", "claude", "model:deepseek", "local"}
            with self.store.tx() as db:
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "总结本周会议纪要",
                    "body": "把会议要点整理成行动清单",
                    "flow": "brief",
                    "agent": "auto",
                })
                confirm(db, [{"id": cid, "version": 1}])
                j0 = claim(db, avail)
                self.assertEqual(j0["id"], cid)
                self.assertEqual(j0["runner"], "model:deepseek")
                finish(db, j0, {"output": "整理完成"})
                j1 = claim(db, avail)
                self.assertEqual(j1["runner"], "antigravity")
                finish(db, j1, {"pass": True, "output": "Pass"})

    def test_manual_override_learning_respects_line_learn_flag(self) -> None:
        with self.store.tx() as db:
            db.execute("UPDATE lines SET learn=1 WHERE id='personal'")
            for _ in range(3):
                smart_routing.record_manual_override(db, "personal", "优化订单 SQL 查询慢问题", "brief", "codex")
            scores = smart_routing.load_domain_override_scores(db, "personal", "code")
            self.assertGreater(scores.get("codex", 0), 0.3)

            db.execute("UPDATE lines SET learn=0 WHERE id='personal'")
            self.assertEqual(smart_routing.load_domain_override_scores(db, "personal", "code"), {})
            smart_routing.record_manual_override(db, "personal", "优化订单 SQL 查询慢问题", "brief", "claude")
            self.assertEqual(smart_routing.load_domain_override_scores(db, "personal", "code"), {})

    def test_custom_stages_lifecycle_simulation_and_real_execution(self) -> None:
        from workbench import agents
        from workbench.store import claim, confirm, create_candidate, finish, task_phases, task_stage_specs

        http_srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=http_srv.serve_forever, daemon=True).start()
        self.addCleanup(http_srv.shutdown)
        self.addCleanup(http_srv.server_close)

        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        base = f"http://127.0.0.1:{http_srv.server_port}"

        def post_json(path: str, payload: dict) -> dict:
            req = urllib.request.Request(
                base + path,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with opener.open(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda b: f"/usr/bin/{b}"):
            post_json("/api/desktop/session", {})
            post_json("/api/providers/cli", {"enabled_agents": {"antigravity": True, "codex": True, "claude": True}})
            post_json("/api/providers/save", {"id": "deepseek", "api_key": "sk-test-ds-999", "model": "deepseek-chat", "worker_enabled": False})

            custom_stages = [
                {"id": "s_research", "name": "需求调研", "role": "plan", "duty": "梳理上下文与边界条件", "agent": "antigravity"},
                {"id": "s_code", "name": "代码实现", "role": "execute", "duty": "编写后端逻辑与单测", "agent": "codex"},
                {"id": "s_audit", "name": "安全审查", "role": "review", "duty": "用独立模型排查漏洞与权限", "agent": "model:deepseek"},
                {"id": "s_final", "name": "终审验收", "role": "review", "duty": "核对完整交付证据并放行", "agent": "claude"},
            ]
            res = post_json("/api/providers/routing", {"mode": "role", "stages": custom_stages})
            routing = res["providers"]["routing"]
            self.assertTrue(routing["custom_stages"])
            self.assertEqual(len(routing["stages"]), 4)
            self.assertEqual([s["name"] for s in routing["stages"]], ["需求调研", "代码实现", "安全审查", "终审验收"])
            self.assertIn("model:deepseek", res["providers"]["enabled_model_agents"])

            sim = post_json("/api/providers/routing/simulate", {"text": "新增自定义工作流校验"})
            self.assertEqual(sim["flow"], "custom")
            self.assertEqual([st["agent"] for st in sim["steps"]], ["antigravity", "codex", "model:deepseek", "claude"])
            self.assertEqual([st["duty"] for st in sim["steps"]], ["梳理上下文与边界条件", "编写后端逻辑与单测", "用独立模型排查漏洞与权限", "核对完整交付证据并放行"])

            avail = {"antigravity", "codex", "claude", "model:deepseek", "local"}
            with self.store.tx() as db:
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "验证自定义四环节流水线",
                    "body": "按配置好的四个环节顺序推进",
                    "flow": "brief",
                    "agent": "auto",
                })
                confirm(db, [{"id": cid, "version": 1}])
                self.assertEqual(task_phases(db, cid, "brief"), ["需求调研", "代码实现", "安全审查", "终审验收"])
                self.assertEqual(len(task_stage_specs(db, cid)), 4)

                j0 = claim(db, avail)
                self.assertEqual((j0["phase"], j0["runner"], j0["stage_role"]), ("需求调研", "antigravity", "plan"))
                prompt0 = agents._build_prompt(j0, True, False, [])
                self.assertIn("梳理上下文与边界条件", prompt0)
                finish(db, j0, {"output": "调研完成"})

                j1 = claim(db, avail)
                self.assertEqual((j1["phase"], j1["runner"], j1["stage_role"]), ("代码实现", "codex", "execute"))
                finish(db, j1, {"output": "代码已提交"})

                j2 = claim(db, avail)
                self.assertEqual((j2["phase"], j2["runner"], j2["stage_role"]), ("安全审查", "model:deepseek", "review"))
                finish(db, j2, {"pass": True, "output": "安全审查通过"})

                j3 = claim(db, avail)
                self.assertEqual((j3["phase"], j3["runner"], j3["stage_role"]), ("终审验收", "claude", "review"))
                finish(db, j3, {"pass": True, "output": "终审通过"})

            rst = post_json("/api/providers/routing", {"mode": "role", "reset_stages": True})
            self.assertFalse(rst["providers"]["routing"]["custom_stages"])
            self.assertEqual(len(rst["providers"]["routing"]["stages"]), 3)

    def test_quick_followup_preserves_auto_and_config_action_updates_anytime(self) -> None:
        from workbench.store import continue_task, one, task_action, task_params_map, task_phases

        with patch("workbench.providers._find_cli_binary", side_effect=lambda b: f"/usr/bin/{b}"):
            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                providers.save_provider(db, self.store.root, {
                    "id": "gemini",
                    "api_key": "sk-test-gem-1",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": True,
                })
                providers.save_routing_policy(db, self.store.root, {
                    "mode": "role",
                    "brief_plan": True,
                    "planner": "antigravity",
                    "executor": "model:gemini",
                    "executor_fallback": "codex",
                    "reviewer": "antigravity",
                    "lane_overrides": {"quick": "model:gemini"},
                })
                avail = {"antigravity", "codex", "model:gemini", "local"}

                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "hello",
                    "body": "hello",
                    "flow": "auto",
                    "agent": "auto",
                })
                c0 = one(db, "SELECT * FROM candidates WHERE id=?", (cid,))
                self.assertEqual(c0["flow"], "quick")
                confirm(db, [{"id": cid, "version": 1}])
                j0 = claim(db, avail)
                self.assertEqual(j0["runner"], "model:gemini")
                finish(db, j0, {"output": "你好！"})

                continue_task(db, cid, {
                    "prompt": "帮我看一下google中的video translation 前两页产品情况",
                    "agent": "auto",
                })
                c_up = one(db, "SELECT * FROM candidates WHERE id=?", (cid,))
                self.assertEqual(c_up["agent"], "auto")
                self.assertEqual(c_up["reviewer"], "auto")
                self.assertEqual(c_up["flow"], "research")

                j1 = claim(db, avail)
                self.assertEqual(j1["phase"], "调研")
                self.assertEqual(j1["runner"], "antigravity")

                # Reset back to queued stage 0 and verify anytime task_action("config")
                db.execute("UPDATE tasks SET status='paused', stage=0, lease='' WHERE id=?", (cid,))
                t_row = one(db, "SELECT * FROM tasks WHERE id=?", (cid,))
                with self.assertRaises(Exception):
                    task_action(db, cid, "config", {"revision": t_row["revision"] - 1, "agent": "codex"})

                task_action(db, cid, "config", {
                    "revision": t_row["revision"],
                    "agent": "codex",
                    "model_params": {"model": "gpt-5.4", "effort": "high"},
                })
                c_codex = one(db, "SELECT * FROM candidates WHERE id=?", (cid,))
                self.assertEqual((c_codex["agent"], c_codex["reviewer"]), ("codex", "codex"))
                self.assertEqual(task_params_map(db).get(cid), {"model": "gpt-5.4", "effort": "high"})

                # Switch back to auto clears model_params and restores role routing
                t_row2 = one(db, "SELECT * FROM tasks WHERE id=?", (cid,))
                task_action(db, cid, "config", {
                    "revision": t_row2["revision"],
                    "agent": "auto",
                    "model_params": {},
                })
                c_auto = one(db, "SELECT * FROM candidates WHERE id=?", (cid,))
                self.assertEqual((c_auto["agent"], c_auto["reviewer"]), ("auto", "auto"))
                self.assertNotIn(cid, task_params_map(db))

                # Also works on done tasks, rejects publishing
                db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))
                t_done = one(db, "SELECT * FROM tasks WHERE id=?", (cid,))
                task_action(db, cid, "config", {
                    "revision": t_done["revision"],
                    "agent": "antigravity",
                    "model_params": {"model": "gemini-4-neon-xhigh"},
                })
                self.assertEqual(one(db, "SELECT agent FROM candidates WHERE id=?", (cid,))["agent"], "antigravity")

                db.execute("UPDATE tasks SET status='publishing' WHERE id=?", (cid,))
                t_pub = one(db, "SELECT * FROM tasks WHERE id=?", (cid,))
                with self.assertRaises(Exception):
                    task_action(db, cid, "config", {"revision": t_pub["revision"], "agent": "auto"})

    def test_custom_routing_profiles_and_composite_orchestration(self) -> None:
        from workbench.store import continue_task, one, task_action, task_phases

        with patch("workbench.providers._find_cli_binary", side_effect=lambda b: f"/usr/bin/{b}"):
            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": True})
                providers.save_provider(db, self.store.root, {
                    "id": "gemini",
                    "api_key": "sk-test-gem-prof",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": False,
                    "set_active": False,
                })

                # Default profiles list must be empty
                self.assertEqual(providers.get_routing_policy(db)["profiles"], [])

                # Save 2 named custom routing strategies
                p1_res = providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "code_deep",
                        "name": "代码深度交付",
                        "kind": "pipeline",
                        "mode": "role",
                        "brief_plan": True,
                        "stages": [
                            {"id": "s1", "name": "架构拆解", "role": "plan", "duty": "拆解模块", "agent": "claude"},
                            {"id": "s2", "name": "代码落地", "role": "execute", "duty": "编码单测", "agent": "codex"},
                            {"id": "s3", "name": "独立验收", "role": "review", "duty": "核对回归", "agent": "antigravity"},
                        ],
                    }
                })
                p2_res = providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "quick_research",
                        "name": "快速调研出稿",
                        "kind": "pipeline",
                        "mode": "role",
                        "brief_plan": True,
                        "stages": [
                            {"id": "q1", "name": "信息收集", "role": "plan", "duty": "抓取重点", "agent": "antigravity"},
                            {"id": "q2", "name": "直出初稿", "role": "execute", "duty": "整理结论", "agent": "model:gemini"},
                        ],
                    }
                })
                profiles = p2_res["routing"]["profiles"]
                self.assertEqual([p["id"] for p in profiles], ["code_deep", "quick_research"])
                # Auto-enabled model:gemini because referenced in quick_research
                self.assertIn("model:gemini", p2_res["enabled_model_agents"])

                # Save a composite "route" strategy that routes code/keywords to code_deep, fallback to quick_research
                providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "comp_router",
                        "name": "智能分流组合",
                        "kind": "composite",
                        "compose_mode": "route",
                        "compose_items": [
                            {"profile_id": "code_deep", "domain": "code", "condition": "api,修复,单测"},
                            {"profile_id": "quick_research", "domain": "any", "condition": ""},
                        ],
                    }
                })
                # Save a composite "chain" strategy that concatenates quick_research + code_deep
                providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "comp_chain",
                        "name": "调研接研发串联",
                        "kind": "composite",
                        "compose_mode": "chain",
                        "compose_items": [
                            {"profile_id": "quick_research", "domain": "any", "condition": ""},
                            {"profile_id": "code_deep", "domain": "any", "condition": ""},
                        ],
                    }
                })

                # Simulate composite route
                sim_code = smart_routing.simulate_routing(db, self.store.root, "帮我修复登录 api 并跑单测", profile_id="comp_router")
                self.assertEqual(sim_code["matched_profile_name"], "代码深度交付")
                self.assertEqual([s["agent"] for s in sim_code["steps"]], ["claude", "codex", "antigravity"])

                sim_res = smart_routing.simulate_routing(db, self.store.root, "整理本周产品趋势简报", profile_id="comp_router")
                self.assertEqual(sim_res["matched_profile_name"], "快速调研出稿")
                self.assertEqual([s["agent"] for s in sim_res["steps"]], ["antigravity", "model:gemini"])

                # Cycle protection check (self-cycle & 2-node cycle)
                with self.assertRaises(Exception):
                    providers.save_routing_policy(db, self.store.root, {
                        "save_profile": {
                            "id": "comp_cycle",
                            "name": "自循环",
                            "kind": "composite",
                            "compose_mode": "chain",
                            "compose_items": [{"profile_id": "comp_cycle", "domain": "any"}],
                        }
                    })
                providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "comp_router2",
                        "name": "外层组合",
                        "kind": "composite",
                        "compose_mode": "route",
                        "compose_items": [{"profile_id": "comp_chain", "domain": "any"}],
                    }
                })
                with self.assertRaises(Exception):
                    providers.save_routing_policy(db, self.store.root, {
                        "save_profile": {
                            "id": "comp_chain",
                            "name": "循环2",
                            "kind": "composite",
                            "compose_mode": "chain",
                            "compose_items": [{"profile_id": "comp_router2", "domain": "any"}],
                        }
                    })
                providers.save_routing_policy(db, self.store.root, {"delete_profile": "comp_router2"})

                # Real execution of composite chain strategy (5 concatenated stages!)
                avail = {"antigravity", "codex", "claude", "model:gemini", "local"}
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "验证串联组合调度",
                    "body": "先调研再写代码并验收",
                    "flow": "brief",
                    "agent": "route:comp_chain",
                })
                confirm(db, [{"id": cid, "version": 1}])
                self.assertEqual(task_phases(db, cid, "brief"), ["信息收集", "直出初稿", "架构拆解", "代码落地", "独立验收"])
                expected_runners = ["antigravity", "model:gemini", "claude", "codex", "antigravity"]
                for idx, exp_runner in enumerate(expected_runners):
                    job = claim(db, avail)
                    self.assertIsNotNone(job)
                    self.assertEqual(job["runner"], exp_runner)
                    finish(db, job, {"pass": True, "output": f"stage {idx} ok"})

                # Followup on done task keeps route:comp_chain
                continue_task(db, cid, {"prompt": "再核对一轮边界", "agent": "route:comp_chain"})
                self.assertEqual(one(db, "SELECT agent,reviewer FROM candidates WHERE id=?", (cid,)), {"agent": "route:comp_chain", "reviewer": "route:comp_chain"})

                # Delete profile cleans composite references
                del_res = providers.save_routing_policy(db, self.store.root, {"delete_profile": "quick_research"})
                remaining_ids = [p["id"] for p in del_res["routing"]["profiles"]]
                self.assertNotIn("quick_research", remaining_ids)

    def test_routing_stage_and_fallback_model_params_persistence_and_claim(self) -> None:
        import os
        from workbench import providers, smart_routing
        from workbench.store import claim, confirm, create_candidate, finish

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}), patch(
            "workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"
        ):
            with self.store.tx() as db:
                for aid in ("antigravity", "codex", "claude"):
                    providers.save_cli_settings(db, self.store.root, {"agent": aid, "enabled": True})
                base_stages = [dict(st) for st in providers.get_routing_policy(db)["stages"]]
                base_stages[0].update({"agent": "antigravity", "model_params": {"model": "gemini-4-neon-high"}})
                base_stages[1].update({"agent": "codex", "model_params": {"model": "gpt-6.2-sol", "effort": "high", "speed": "fast"}})
                base_stages[2].update({"agent": "antigravity", "model_params": {"model": "gemini-4-carbon-medium"}})
                saved = providers.save_routing_policy(db, self.store.root, {
                    "mode": "role",
                    "executor_fallback": "claude",
                    "executor_fallback_params": {"model": "claude-sonnet-4-5", "effort": "medium"},
                    "stages": base_stages,
                })
                r = saved["routing"]
                self.assertFalse(r["custom_stages"])
                self.assertEqual(r["stages"][1]["model_params"], {"model": "gpt-6.2-sol", "effort": "high", "speed": "fast"})
                self.assertEqual(r["executor_fallback_params"], {"model": "claude-sonnet-4-5", "effort": "medium"})

                sim = smart_routing.simulate_routing(db, self.store.root, "实现支付接口并单测")
                self.assertEqual(sim["steps"][0]["model_params"], {"model": "gemini-4-neon-high"})
                exec_step = next(s for s in sim["steps"] if s["role"] == "execute")
                self.assertEqual(exec_step["model_params"], {"model": "gpt-6.2-sol", "effort": "high", "speed": "fast"})

                # Save & reload custom profile with stage + fallback model_params
                providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "with_stage_models",
                        "name": "指定环节模型策略",
                        "kind": "pipeline",
                        "mode": "role",
                        "executor_fallback": "claude",
                        "executor_fallback_params": {"model": "claude-sonnet-4-5", "effort": "medium"},
                        "stages": r["stages"],
                    }
                })

                avail = {"antigravity", "codex", "claude", "local"}
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "按环节模型参数交付",
                    "body": "思考阶段与执行阶段使用各自指定的模型和思考深度",
                    "flow": "brief",
                    "agent": "route:with_stage_models",
                })
                confirm(db, [{"id": cid, "version": 1}])
                j0 = claim(db, avail)
                self.assertEqual(j0["runner"], "antigravity")
                self.assertEqual(j0["model_params"], {"model": "gemini-4-neon-high"})
                finish(db, j0, {"pass": True, "output": "plan ok"})
                j1 = claim(db, avail)
                self.assertEqual(j1["runner"], "codex")
                self.assertEqual(j1["model_params"], {"model": "gpt-6.2-sol", "effort": "high", "speed": "fast"})
                finish(db, j1, {"pass": True, "output": "exec ok"})
                j2 = claim(db, avail)
                self.assertEqual(j2["runner"], "antigravity")
                self.assertEqual(j2["model_params"], {"model": "gemini-4-carbon-medium"})
                finish(db, j2, {"pass": True, "output": "review ok"})

                # Clear model_params if executor changes via flat slot update without stages
                cleared = providers.save_routing_policy(db, self.store.root, {"executor": "claude"})
                self.assertEqual(cleared["routing"]["stages"][1]["model_params"], {})


if __name__ == "__main__":
    unittest.main()
