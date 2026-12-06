"""Tests for custom Skill Dispatch routing mode (name + model pool + default Thinking model + editable Skill)."""
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from workbench import agents, providers, smart_routing, store as store_mod, task_todolist
from workbench.server import handler
from workbench.store import Problem, Store


class SkillDispatchRoutingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = tempfile.TemporaryDirectory()
        self.store = Store(self.folder.name)

    def tearDown(self) -> None:
        self.folder.cleanup()

    def test_defaults_normalization_validation_and_worker_auto_enable(self) -> None:
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "APLIOT_AGENT_MODE": "auto"}, clear=False), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": True})
                providers.save_provider(db, self.store.root, {
                    "id": "gemini",
                    "api_key": "sk-test-gemini-sd",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": False,
                    "set_active": False,
                })
                summary = providers.list_providers(db, self.store.root)
                routing = summary["routing"]
                # Smart defaults should pick claude as default thinking model & include ready engines in starter pool
                self.assertEqual(routing["default_thinking_model"], "claude")
                pool_agents = [m["agent"] for m in routing["default_model_pool"]]
                self.assertIn("claude", pool_agents)
                self.assertIn("codex", pool_agents)
                self.assertIn("model:gemini", pool_agents)
                self.assertIn("VEECO_DISPATCH", routing["default_dispatch_skill_template"])

                # Validation: empty model_pool & empty thinking_model rejected
                with self.assertRaises(Problem) as err:
                    providers.save_routing_policy(db, self.store.root, {
                        "save_profile": {
                            "name": "空集合策略",
                            "kind": "skill_dispatch",
                            "thinking_model": "",
                            "model_pool": [],
                            "dispatch_skill": "任意规则",
                        }
                    })
                self.assertEqual(err.exception.status, 400)

                # Save valid skill_dispatch profile; thinking_model auto-included in pool & model:gemini auto worker_enabled
                custom_skill = "# 我的定制调度\n- 写代码与修单测用 Codex\n- 简单问答用 Gemini\n- 复杂方案和验收交给 Claude"
                saved = providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "my_skill_mode",
                        "name": "我的全能调度",
                        "kind": "skill_dispatch",
                        "thinking_model": "claude",
                        "thinking_model_params": {"model": "claude-opus-4-6", "effort": "high"},
                        "model_pool": [
                            {"agent": "codex", "model_params": {"model": "gpt-5.4", "effort": "medium"}, "note": "代码实现与调试"},
                            {"agent": "model:gemini", "model_params": {"model": "gemini-2.5-flash"}, "note": "简单问答与快速总结"},
                        ],
                        "dispatch_skill": custom_skill,
                        "dispatch_skill_slug": "my-dispatch-skill",
                    }
                })
                prof = next(p for p in saved["routing"]["profiles"] if p["id"] == "my_skill_mode")
                self.assertEqual(prof["kind"], "skill_dispatch")
                self.assertEqual(prof["name"], "我的全能调度")
                self.assertEqual(prof["thinking_model"], "claude")
                self.assertEqual(prof["thinking_model_params"], {"model": "claude-opus-4-6", "effort": "high"})
                self.assertEqual(prof["dispatch_skill"], custom_skill)
                self.assertEqual(prof["dispatch_skill_slug"], "my-dispatch-skill")
                # thinking_model was automatically prepended into model_pool
                self.assertEqual(len(prof["model_pool"]), 3)
                self.assertTrue(any(m["agent"] == "claude" and m["is_thinking"] for m in prof["model_pool"]))
                # Ready standalone model in pool was auto-enabled as worker
                gem_item = next(p for p in saved["items"] if p["id"] == "gemini")
                self.assertTrue(gem_item["worker_enabled"])

    def test_route_enforcement_dynamic_thinking_dispatch_and_prompt_injection(self) -> None:
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "APLIOT_AGENT_MODE": "auto"}, clear=False), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "enabled": True})
                providers.save_provider(db, self.store.root, {
                    "id": "gemini",
                    "api_key": "sk-test-gemini-sd2",
                    "model": "gemini-2.5-flash",
                    "worker_enabled": True,
                    "set_active": False,
                })
                custom_skill = (
                    "# 研发与问答自定义调度\n"
                    "- 涉及代码修改、接口或单测时优先派给 Codex\n"
                    "- 简单问答优先派给 Gemini\n"
                    "- 规划与验收由默认 Thinking 模型负责\n"
                )
                providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "dev_skill_pool",
                        "name": "研发模型池",
                        "kind": "skill_dispatch",
                        "brief_plan": True,
                        "thinking_model": "claude",
                        "thinking_model_params": {"model": "claude-opus-4-6", "effort": "high"},
                        "model_pool": [
                            {"agent": "claude", "model_params": {"model": "claude-opus-4-6", "effort": "high"}, "note": "深度思考与验收"},
                            {"agent": "codex", "model_params": {"model": "gpt-5.4"}, "note": "代码实现与单测"},
                            {"agent": "model:gemini", "model_params": {"model": "gemini-2.5-flash"}, "note": "简单问答直出"},
                        ],
                        "dispatch_skill": custom_skill,
                    }
                })

                # 1) resolve_route restricts strictly to model_pool (never picks antigravity even though it's online)
                eff = providers.resolve_effective_routing_policy(db, agent_spec="route:dev_skill_pool", text="打开网页检查页面")
                self.assertEqual(eff["kind"], "skill_dispatch")
                r_plan = smart_routing.resolve_route(
                    db, text="重构订单模块", flow="brief", stage=0, stage_kind="plan",
                    line="personal", pool={"antigravity", "claude", "codex", "model:gemini"},
                    routing_policy=eff,
                )
                self.assertEqual(r_plan["agent"], "claude")
                self.assertEqual(r_plan["model_params"], {"model": "claude-opus-4-6", "effort": "high"})

                r_exec_code = smart_routing.resolve_route(
                    db, text="修复登录接口 bug 并补充单元测试", flow="brief", stage=1, stage_kind="execute",
                    line="personal", pool={"antigravity", "claude", "codex", "model:gemini"},
                    routing_policy=eff,
                )
                self.assertEqual(r_exec_code["agent"], "codex")
                self.assertEqual(r_exec_code["model_params"], {"model": "gpt-5.4"})

                r_exec_quick = smart_routing.resolve_route(
                    db, text="简单问答：什么是幂等性？", flow="quick", stage=0, stage_kind="execute",
                    line="personal", pool={"antigravity", "claude", "codex", "model:gemini"},
                    routing_policy=eff,
                )
                self.assertEqual(r_exec_quick["agent"], "model:gemini")

                # 2) Full task lifecycle: confirm -> claim Thinking stage -> VEECO_DISPATCH -> claim Execute stage -> Review stage
                cid = store_mod.create_candidate(db, {
                    "line": "personal",
                    "title": "重构支付回调并补单测",
                    "body": "请检查回调幂等逻辑并补充单测验证",
                    "flow": "brief",
                    "agent": "route:dev_skill_pool",
                })
                store_mod.confirm(db, [{"id": cid, "version": 1}])
                phases = store_mod.task_phases(db, cid, "brief")
                self.assertEqual(phases, ["Thinking 调度", "模型执行", "Thinking 复核"])

                avail = ["antigravity", "claude", "codex", "model:gemini"]
                job0 = store_mod.claim(db, avail)
                self.assertIsNotNone(job0)
                self.assertEqual(job0["runner"], "claude")
                self.assertEqual(job0["model_params"], {"model": "claude-opus-4-6", "effort": "high"})
                self.assertEqual(job0["dispatch_profile"]["name"], "研发模型池")
                self.assertIn("研发与问答自定义调度", job0["dispatch_profile"]["dispatch_skill"])

                prompt0 = agents._build_prompt(job0, True, False, [])
                self.assertIn("【自定义调度模式「研发模型池」】", prompt0)
                self.assertIn("研发与问答自定义调度", prompt0)
                self.assertIn("VEECO_DISPATCH", prompt0)

                # Thinking stage finishes with explicit VEECO_DISPATCH choosing codex as executor and claude as reviewer
                think_out = (
                    "已完成任务拆解，先整理接口方案。\n"
                    '<!-- VEECO_DISPATCH: {"executor":"codex","reviewer":"claude","reason":"代码修改最适合 Codex"} -->'
                )
                store_mod.finish(db, job0, {"output": think_out})

                ev_rows = db.execute(
                    "SELECT body FROM events WHERE task=? AND kind='dispatch_decision'",
                    (cid,),
                ).fetchall()
                self.assertEqual(len(ev_rows), 1)
                ev_data = json.loads(ev_rows[0]["body"])
                self.assertEqual(ev_data["executor"], "codex")
                self.assertEqual(ev_data["reviewer"], "claude")

                # Next claimed job must be codex with its configured gpt-5.4 params
                job1 = store_mod.claim(db, avail)
                self.assertIsNotNone(job1)
                self.assertEqual(job1["runner"], "codex")
                self.assertEqual(job1["model_params"], {"model": "gpt-5.4"})
                store_mod.finish(db, job1, {"output": "已完成回调重构并补充单测。"})

                # Final stage must be Thinking reviewer (claude with high effort)
                job2 = store_mod.claim(db, avail)
                self.assertIsNotNone(job2)
                self.assertEqual(job2["runner"], "claude")
                self.assertEqual(job2["model_params"], {"model": "claude-opus-4-6", "effort": "high"})
                store_mod.finish(db, job2, {"pass": True, "output": "验收通过"})

                # 3) Simulator returns stages & model_params cleanly
                sim = smart_routing.simulate_routing(
                    db, self.store.root, "帮我修复支付接口并跑单元测试", profile_id="dev_skill_pool"
                )
                self.assertEqual(sim["matched_profile_name"], "研发模型池")
                self.assertEqual(len(sim["steps"]), 3)
                self.assertEqual(sim["steps"][0]["agent"], "claude")
                self.assertEqual(sim["steps"][1]["agent"], "codex")
                self.assertEqual(sim["steps"][1]["model_params"], {"model": "gpt-5.4"})

    def test_brain_caller_prefers_skill_dispatch_api_thinking_model_and_http_roundtrip(self) -> None:
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "", "APLIOT_AGENT_MODE": "auto"}, clear=False), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            with self.store.tx() as db:
                providers.save_provider(db, self.store.root, {
                    "id": "openai",
                    "api_key": "sk-test-openai-brain",
                    "model": "gpt-4.1-mini",
                    "worker_enabled": True,
                    "set_active": True,
                })
                providers.save_provider(db, self.store.root, {
                    "id": "anthropic",
                    "api_key": "sk-test-anth-think",
                    "model": "claude-sonnet-4-5",
                    "worker_enabled": True,
                    "set_active": False,
                })
                providers.save_routing_policy(db, self.store.root, {
                    "save_profile": {
                        "id": "api_think_pool",
                        "name": "API Thinking 调度",
                        "kind": "skill_dispatch",
                        "brief_plan": False,
                        "thinking_model": "model:anthropic",
                        "thinking_model_params": {"model": "claude-opus-4-6"},
                        "model_pool": [
                            {"agent": "model:anthropic", "model_params": {"model": "claude-opus-4-6"}, "note": "深度推理"},
                            {"agent": "model:openai", "model_params": {"model": "gpt-4.1-mini"}, "note": "快速直出"},
                        ],
                        "dispatch_skill": "# API 调度规则\n- 默认快速问题用 OpenAI，深度分析用 Anthropic",
                    }
                })
                brain = task_todolist._resolve_brain_caller(
                    db, self.store.root, agent_spec="route:api_think_pool"
                )
                self.assertIsNotNone(brain)
                self.assertEqual(brain["provider"]["id"], "anthropic")
                self.assertEqual(brain["provider"]["model"], "claude-opus-4-6")

        # HTTP round-trip test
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

        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
            req_json("/api/desktop/session", {})
            res = req_json("/api/providers/routing", {
                "save_profile": {
                    "id": "http_sd",
                    "name": "HTTP Skill 调度",
                    "kind": "skill_dispatch",
                    "thinking_model": "claude",
                    "model_pool": [
                        {"agent": "claude", "note": "架构与方案"},
                        {"agent": "codex", "note": "代码"},
                    ],
                    "dispatch_skill": "# HTTP 自定义 Skill\n- 全部代码交给 Codex",
                }
            })
            profs = res["state"]["providers"]["routing"]["profiles"]
            hit = next(p for p in profs if p["id"] == "http_sd")
            self.assertEqual(hit["kind"], "skill_dispatch")
            self.assertEqual(hit["thinking_model"], "claude")
            self.assertIn("全部代码交给 Codex", hit["dispatch_skill"])


if __name__ == "__main__":
    unittest.main()
