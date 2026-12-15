"""Unit tests for pluggable AI providers, Claude Code CLI, non-blocking startup, and Launch Wizard."""
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
import urllib.request

from workbench import agent_core, agents, grok, providers
from workbench.server import _humanize_notch_activity, handler, set_subsystem_health
from workbench.store import Problem, Store, claim, confirm, create_candidate, digest, finish, now, one, task_phases


class ProvidersAndOnboardingTests(unittest.TestCase):
    def setUp(self) -> None:
        providers._CLI_PROCESS_OVERRIDES.clear()
        providers._CLI_MODEL_CACHE.clear()
        providers._FILE_MODEL_CACHE.clear()
        self.addCleanup(providers._CLI_PROCESS_OVERRIDES.clear)
        self.addCleanup(providers._CLI_MODEL_CACHE.clear)
        self.addCleanup(providers._FILE_MODEL_CACHE.clear)
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)

    def test_provider_secrets_isolated_0600_masked_and_deletable(self) -> None:
        secret = "sk-openai-super-secret-9876"
        with patch.dict(os.environ, {"OPENAI_API_KEY": "", "DEEPSEEK_API_KEY": ""}, clear=False):
            with self.store.tx() as db:
                res = providers.save_provider(
                    db,
                    self.store.root,
                    {
                        "id": "openai",
                        "base_url": "https://api.openai.com/v1",
                        "model": "gpt-4.1",
                        "api_key": secret,
                        "set_active": True,
                    },
                )
            sec_path = Path(self.store.root) / providers.SECRETS_FILENAME
            self.assertTrue(sec_path.is_file())
            self.assertEqual(stat.S_IMODE(sec_path.stat().st_mode), 0o600)
            self.assertIn(secret, sec_path.read_text("utf-8"))

            # Never leak plaintext secret into SQLite or list_providers output.
            with self.store.tx() as db:
                raw_meta = db.execute("SELECT value FROM meta WHERE key=?", (providers.PROVIDER_CONFIG_KEY,)).fetchone()[0]
                self.assertNotIn(secret, raw_meta)
                listing = providers.list_providers(db, self.store.root)
            oa = next(x for x in listing["items"] if x["id"] == "openai")
            self.assertTrue(oa["key_configured"])
            self.assertEqual(oa["key_source"], "saved")
            self.assertTrue(oa["is_active"])
            self.assertNotIn(secret, json.dumps(res, ensure_ascii=False))
            self.assertEqual(oa["key_masked"], "sk-o***9876")

            # Custom Ollama endpoint works keyless when enabled.
            with self.store.tx() as db:
                cust = providers.save_provider(
                    db,
                    self.store.root,
                    {
                        "id": "custom",
                        "base_url": "http://127.0.0.1:11434/v1",
                        "model": "qwen2.5:14b",
                        "api_key": "",
                        "set_active": False,
                    },
                )
            cu_item = next(x for x in cust["items"] if x["id"] == "custom")
            self.assertTrue(cu_item["key_configured"])
            self.assertEqual(cu_item["key_source"], "none")

            # Remote custom endpoint must require HTTPS.
            with self.store.tx() as db:
                with self.assertRaises(Problem):
                    providers.save_provider(
                        db,
                        self.store.root,
                        {"id": "custom", "base_url": "http://example.com/v1", "model": "gpt-4o"},
                    )

            with self.store.tx() as db:
                after_del = providers.delete_provider_secret(db, self.store.root, "openai")
            oa2 = next(x for x in after_del["items"] if x["id"] == "openai")
            self.assertFalse(oa2["key_configured"])
            self.assertNotIn("openai", json.loads(sec_path.read_text("utf-8")))

    def test_anthropic_protocol_translation_and_chat_turn_with_fallback(self) -> None:
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": ""}, clear=False):
            with self.store.tx() as db:
                providers.save_provider(
                    db,
                    self.store.root,
                    {
                        "id": "anthropic",
                        "base_url": "https://api.anthropic.com/v1",
                        "model": "claude-sonnet-4-5",
                        "api_key": "sk-ant-test-key-4321",
                        "agent_core": True,
                        "set_active": True,
                    },
                )
                status = agent_core.agent_status(db, self.store.root)
                self.assertEqual(status["preferred_runtime"], "provider-direct")
                self.assertEqual(status["active_provider"], "anthropic")
                self.assertEqual(status["default_model"], "claude-sonnet-4-5")
                tid = agent_core.ensure_thread(db, "personal", store_root=self.store.root)["id"]

            # Test wire conversion request + response between OpenAI & Anthropic.
            ant_req = providers._anthropic_request_from_openai({
                "model": "claude-sonnet-4-5",
                "messages": [
                    {"role": "system", "content": "SYS"},
                    {"role": "user", "content": "Hi"},
                ],
                "tools": [{"type": "function", "function": {"name": "list_candidates", "description": "d", "parameters": {"type": "object", "properties": {}}}}],
            })
            self.assertEqual(ant_req["system"], "SYS")
            self.assertEqual(ant_req["tools"][0]["input_schema"]["type"], "object")
            oai_resp = providers._anthropic_response_to_openai({
                "content": [
                    {"type": "text", "text": "查一下候选"},
                    {"type": "tool_use", "id": "toolu_1", "name": "list_candidates", "input": {}},
                ]
            })
            self.assertEqual(oai_resp["choices"][0]["message"]["tool_calls"][0]["function"]["name"], "list_candidates")

            # Run a real chat_turn using mocked call_provider_chat (tool call -> final text).
            turns = iter([
                {
                    "choices": [{
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "get_workspace_briefing", "arguments": "{}"}}],
                        }
                    }]
                },
                {"choices": [{"message": {"role": "assistant", "content": "Claude 助手已核对工作台状态。"}}]},
            ])
            with patch("workbench.providers.call_provider_chat", side_effect=lambda cfg, payload, **kw: next(turns)):
                res = agent_core.chat_turn(self.store, tid, "看看今天状态")
            self.assertEqual(res["assistant_message"]["runtime"], "provider-direct")
            self.assertIn("Claude 助手已核对工作台状态", res["assistant_message"]["content"])
            self.assertEqual(res["assistant_message"]["tools"][0]["name"], "get_workspace_briefing")

            # If upstream provider fails, chat_turn degrades non-blockingly to local-deterministic.
            with patch("workbench.providers.call_provider_chat", side_effect=Problem("Anthropic 网络请求失败", 502)):
                fb = agent_core.chat_turn(self.store, tid, "看看待办")
            self.assertEqual(fb["assistant_message"]["runtime"], "local-deterministic")
            self.assertIn("已自动降级本地确定性编排", fb["assistant_message"]["content"])

    def test_claude_cli_worker_full_and_sandbox_modes(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(db, dict(line="personal", title="Claude 研发任务", body="检查代码", flow="brief", agent="claude", reviewer="claude"))
            confirm(db, [dict(id=cid, version=1)])

        seen = []

        class FakePopen:
            def __init__(self, args, stdout=None, **kwargs):
                seen.append((list(args), dict(kwargs.get("env") or {})))
                stdout.write("**核心结论**：Claude CLI 完成检查。\n".encode("utf-8"))
                stdout.flush()
                self.pid = 88882
                self.returncode = 0

            def poll(self):
                return 0

        with patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full"}, clear=False), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: "/Users/test/.local/bin/claude" if "claude" in str(exe) else None), \
             patch("workbench.agents._resolve_binary", side_effect=lambda exe: "/Users/test/.local/bin/claude" if "claude" in str(exe) else None), \
             patch("workbench.agents.subprocess.Popen", side_effect=FakePopen):
            self.assertNotIn("claude", agents.available())
            with self.store.tx() as db:
                st = providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": True})
            self.assertIn("claude", st["enabled_cli_agents"])
            self.assertIn("claude", agents.available())
            worked = agents.work_once(self.store)
        self.assertTrue(worked)
        self.assertEqual(seen[0][0][0], "/Users/test/.local/bin/claude")
        self.assertIn("--permission-mode", seen[0][0])
        self.assertIn("bypassPermissions", seen[0][0])

        with self.store.tx() as db:
            cid2 = create_candidate(db, dict(line="personal", title="Claude 沙盒", body="只读检查", flow="brief", agent="claude", reviewer="claude"))
            confirm(db, [dict(id=cid2, version=1)])
        seen.clear()
        with patch.dict(os.environ, {"APLIOT_EXEC_MODE": "sandbox"}, clear=False), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: "/Users/test/.local/bin/claude" if "claude" in str(exe) else None), \
             patch("workbench.agents._resolve_binary", side_effect=lambda exe: "/Users/test/.local/bin/claude" if "claude" in str(exe) else None), \
             patch("workbench.agents.subprocess.Popen", side_effect=FakePopen):
            worked2 = agents.work_once(self.store)
        self.assertTrue(worked2)
        self.assertIn("--tools", seen[0][0])
        self.assertEqual(seen[0][0][seen[0][0].index("--tools") + 1], "")

    def test_non_blocking_resilience_and_onboarding_http_routes(self) -> None:
        # Broken APLIOT_GROK_ROUTINES path never crashes routines() or snapshot().
        with patch.dict(os.environ, {"APLIOT_GROK_ROUTINES": "/nonexistent/grok.json"}, clear=False):
            self.assertEqual(grok.routines(), {})
        set_subsystem_health("grok", "degraded", "simulated optional error")

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        with urllib.request.urlopen(base + "/health", timeout=3) as resp:
            health = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(health["ok"])
        self.assertIn("python", health)
        self.assertEqual(health["subsystems"]["grok"]["status"], "degraded")

        # Vendor SVG routes return image/svg+xml and reject path traversal.
        for slug in ("openai", "claude", "grok", "deepseek", "qwen", "gemini", "antigravity"):
            with urllib.request.urlopen(f"{base}/icons/vendors/{slug}.svg", timeout=3) as r_svg:
                self.assertEqual(r_svg.status, 200)
                self.assertIn("image/svg+xml", r_svg.headers.get("Content-Type", ""))
                self.assertIn(b"<svg", r_svg.read())
        with self.assertRaises(urllib.error.HTTPError) as ctx404:
            urllib.request.urlopen(f"{base}/icons/vendors/missing.svg", timeout=3)
        self.assertEqual(ctx404.exception.code, 404)

        code = "pair-onboard-1"
        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
        req_pair = urllib.request.Request(
            base + "/api/pair",
            data=json.dumps({"code": code}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_pair, timeout=3) as resp:
            cookie = resp.headers.get("Set-Cookie").split(";", 1)[0]

        def call(path, payload=None):
            req = urllib.request.Request(
                base + path,
                data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
                headers={"Cookie": cookie, **({"Content-Type": "application/json"} if payload is not None else {})},
                method=("POST" if payload is not None else "GET"),
            )
            with urllib.request.urlopen(req, timeout=3) as r:
                return json.loads(r.read().decode("utf-8"))

        st1 = call("/api/state")
        self.assertTrue(st1["onboarding"]["is_fresh"])
        self.assertTrue(st1["onboarding"]["requires_agent_setup"])
        self.assertTrue(st1["onboarding"]["auto_open"])
        self.assertTrue(st1["notch_pet"]["enabled"])

        # Completing without enabling any CLI agent keeps requires_agent_setup=True.
        ob_pending = call("/api/onboarding", {"completed": True, "line": "personal"})
        self.assertTrue(ob_pending["onboarding"]["requires_agent_setup"])
        self.assertTrue(ob_pending["onboarding"]["auto_open"])

        with patch("workbench.providers._find_cli_binary", return_value="/usr/local/bin/codex"):
            cli_en = call("/api/providers/cli", {"agent": "codex", "enabled": True})
            self.assertIn("codex", cli_en["providers"]["enabled_cli_agents"])

            ob2 = call("/api/onboarding", {"completed": True, "create_sample_candidate": True, "line": "personal"})
        self.assertTrue(ob2["onboarding"]["completed"])
        self.assertFalse(ob2["onboarding"]["requires_agent_setup"])
        self.assertFalse(ob2["onboarding"]["auto_open"])
        self.assertTrue(ob2["onboarding"]["sample_candidate_id"])
        # Sample candidate MUST remain pending for manual confirmation.
        with self.store.tx() as db:
            cand = db.execute("SELECT status FROM candidates WHERE id=?", (ob2["onboarding"]["sample_candidate_id"],)).fetchone()
            self.assertEqual(cand["status"], "pending")
            self.assertEqual(db.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)

    def test_notch_status_and_config_api(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        with patch("workbench.server.desktop.owner_browser", return_value=False):
            with self.assertRaises(urllib.error.HTTPError) as unauth:
                urllib.request.urlopen(base + "/api/notch/status", timeout=3)
        self.assertEqual(unauth.exception.code, 401)

        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude") else None):
            from workbench import office
            from workbench.store import ack_tasks

            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": True})
                layout_cfg = office.load_layout(db, "all")
                layout_cfg["profiles"]["codex"] = {"alias": "Codex极速", "shirt": "#059669", "accessory": "cap", "style_idx": 1}
                layout_cfg["profiles"]["claude"] = {"alias": "Claude审查", "shirt": "#D97757", "accessory": "glasses", "style_idx": 2}
                layout_cfg["ceo"] = {"alias": "CEO总管", "shirt": "#1E293B", "accessory": "crown", "style_idx": 1}
                office.save_layout(db, {"scope": "all", "previous_version": layout_cfg["version"], "layout": layout_cfg})
                t_run = create_candidate(db, dict(line="personal", title="修复列表并发问题", flow="build", agent="codex", reviewer="codex"))
                confirm(db, [dict(id=t_run, version=1)])
                db.execute("UPDATE tasks SET status='running', stage=1 WHERE id=?", (t_run,))
                t_blk = create_candidate(db, dict(line="personal", title="核对对外发布回执", flow="brief", agent="claude", reviewer="claude"))
                confirm(db, [dict(id=t_blk, version=1)])
                db.execute("UPDATE tasks SET status='blocked', reason='请确认对外发送正文' WHERE id=?", (t_blk,))
                t_rev = create_candidate(db, dict(line="personal", title="待验收交付报告", flow="brief", agent="codex", reviewer="codex"))
                confirm(db, [dict(id=t_rev, version=1)])
                db.execute("UPDATE tasks SET status='done' WHERE id=?", (t_rev,))
                t_ack = create_candidate(db, dict(line="personal", title="已签收历史任务", flow="brief", agent="claude", reviewer="claude"))
                confirm(db, [dict(id=t_ack, version=1)])
                db.execute("UPDATE tasks SET status='done' WHERE id=?", (t_ack,))
                ack_tasks(db, [t_ack], True)
                c_pend = create_candidate(db, dict(line="personal", title="待拍板新需求", flow="brief", agent="claude", reviewer="claude"))

            with urllib.request.urlopen(base + "/api/notch/status", timeout=3) as resp:
                st = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(st["ok"])
            self.assertTrue(st["enabled"])
            self.assertFalse(st["requires_agent_setup"])
            self.assertEqual(st["running_count"], 1)
            self.assertEqual(st["blocked_count"], 1)
            self.assertEqual(st["pending_count"], 1)
            self.assertEqual(st["attention_count"], 2)
            self.assertEqual(st["review_count"], 1)
            self.assertEqual(st["ceo_avatar"]["agent"], "ceo")
            self.assertEqual(st["ceo_avatar"]["style_idx"], 1)
            self.assertEqual(st["ceo_avatar"]["accessory"], "crown")

            task_by_id = {x["id"]: x for x in st["tasks"]}
            self.assertIn(t_run, task_by_id)
            self.assertIn(t_blk, task_by_id)
            self.assertIn(t_rev, task_by_id)
            self.assertIn(c_pend, task_by_id)
            self.assertNotIn(t_ack, task_by_id)
            self.assertEqual(task_by_id[t_run]["bucket"], "running")
            self.assertEqual(task_by_id[t_run]["shirt"], "#059669")
            self.assertEqual(task_by_id[t_run]["accessory"], "cap")
            self.assertEqual(task_by_id[t_run]["style_idx"], 1)
            self.assertEqual(task_by_id[t_blk]["bucket"], "attention")
            self.assertEqual(task_by_id[c_pend]["kind"], "candidate")
            self.assertEqual(task_by_id[c_pend]["bucket"], "attention")
            self.assertEqual(task_by_id[t_rev]["bucket"], "review")

            by_id = {a["id"]: a for a in st["agents"]}
            self.assertEqual(by_id["codex"]["status"], "running")
            self.assertEqual(by_id["codex"]["task_id"], t_run)
            self.assertEqual(by_id["claude"]["status"], "blocked")
            self.assertIn("请确认", by_id["claude"]["activity"])
            self.assertEqual(
                _humanize_notch_activity("/bin/zsh -lc 'which apliot-browser'", status="running"),
                "正在打开专属浏览器查看网页…",
            )
            self.assertNotIn("/bin/zsh", _humanize_notch_activity("/bin/zsh -lc 'python3 foo.py --flag'", stage_label="执行"))

            req_off = urllib.request.Request(
                base + "/api/notch/config",
                data=json.dumps({"enabled": False}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_off, timeout=3) as resp2:
                res2 = json.loads(resp2.read().decode("utf-8"))
            self.assertTrue(res2["ok"])
            self.assertFalse(res2["enabled"])
            self.assertFalse(res2["notch"]["enabled"])

    def test_desktop_session_deduplication_and_cleanup(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        with patch("workbench.server.desktop.owner_browser", return_value=True):
            for _ in range(3):
                req = urllib.request.Request(
                    base + "/api/desktop/session",
                    data=b"{}",
                    headers={"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{server.server_port}"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                    cookie = resp.headers.get("Set-Cookie").split(";", 1)[0]

        with self.store.tx() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions WHERE name='本机桌面'").fetchone()[0], 1)
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("old-desk"), now() + 3600, "d-old", "本机桌面"))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("old-brow"), now() + 3600, "b-old", "桌面浏览器"))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("phone-1"), now() + 3600, "m-1", "iPhone"))

        req_clean = urllib.request.Request(
            base + "/api/device/cleanup",
            data=b"{}",
            headers={"Cookie": cookie, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_clean, timeout=3) as r:
            res = json.loads(r.read().decode("utf-8"))
        self.assertEqual(res["removed"], 2)
        names = [d["name"] for d in res["devices"]]
        self.assertEqual(names.count("本机桌面"), 1)
        self.assertIn("iPhone", names)
        self.assertNotIn("桌面浏览器", names)

    def test_multi_agent_routing_policy_and_brief_plan_lifecycle(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("agy", "codex", "claude") else None):
            req_sess = urllib.request.Request(
                base + "/api/desktop/session",
                data=b"{}",
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with urllib.request.urlopen(req_sess, timeout=3) as r:
                cookie = r.headers.get("Set-Cookie").split(";", 1)[0]

            def call(path: str, payload: dict | None = None) -> dict:
                req = urllib.request.Request(
                    base + path,
                    data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
                    headers={"Cookie": cookie, **({"Content-Type": "application/json"} if payload is not None else {})},
                    method="POST" if payload is not None else "GET",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            for ag in ("antigravity", "codex", "claude"):
                call("/api/providers/cli", {"agent": ag, "enabled": True})

            # Default unconfigured state: auto mode, brief_plan=True but brief_plan_effective=False.
            prov0 = call("/api/providers")
            self.assertEqual(prov0["routing"]["mode"], "auto")
            self.assertTrue(prov0["routing"]["brief_plan"])
            self.assertFalse(prov0["routing"]["effective"])
            self.assertFalse(prov0["routing"]["brief_plan_effective"])

            # Existing in-flight brief task stays 2 phases even after role mode turns on later.
            with self.store.tx() as db:
                legacy_cid = create_candidate(db, {"line": "personal", "title": "旧短任务保持两阶段", "flow": "brief", "agent": "auto"})
                confirm(db, [{"id": legacy_cid, "version": 1}])
                self.assertEqual(task_phases(db, legacy_cid, "brief"), ["交付草稿", "验收"])

            # Switching to role mode smart-seeds Antigravity planner -> Codex executor (fallback Claude) -> Antigravity reviewer.
            r1 = call("/api/providers/routing", {"mode": "role"})
            rt = r1["providers"]["routing"]
            self.assertEqual(rt["mode"], "role")
            self.assertEqual(rt["planner"], "antigravity")
            self.assertEqual(rt["executor"], "codex")
            self.assertEqual(rt["executor_fallback"], "claude")
            self.assertEqual(rt["reviewer"], "antigravity")
            self.assertTrue(rt["brief_plan"])
            self.assertTrue(rt["effective"])
            self.assertTrue(rt["brief_plan_effective"])

            # Legacy task still keeps its original 2 phases.
            with self.store.tx() as db:
                self.assertEqual(task_phases(db, legacy_cid, "brief"), ["交付草稿", "验收"])

            # Confirm a new auto brief task -> 3 phases: 思考规划 -> 交付草稿 -> 验收.
            with self.store.tx() as db:
                brief_cid = create_candidate(db, {"line": "personal", "title": "先思考再执行短任务", "flow": "brief", "agent": "auto"})
                confirm(db, [{"id": brief_cid, "version": 1}])
                self.assertEqual(task_phases(db, brief_cid, "brief"), ["思考规划", "交付草稿", "验收"])

            detail_api = call("/api/task/" + brief_cid)
            self.assertEqual(detail_api["phases"], ["思考规划", "交付草稿", "验收"])

            avail_all = {"antigravity", "codex", "claude", "local"}
            with self.store.tx() as db:
                # Clear legacy task so claim focuses on brief_cid
                db.execute("UPDATE tasks SET status='done' WHERE id=?", (legacy_cid,))
                job0 = claim(db, avail_all)
                self.assertEqual(job0["id"], brief_cid)
                self.assertEqual(job0["phase"], "思考规划")
                self.assertEqual(job0["runner"], "antigravity")
                finish(db, job0, {"output": "## 执行方案\n1. 用脚本拉取\n2. 生成汇报"})

                job1 = claim(db, avail_all)
                self.assertEqual(job1["phase"], "交付草稿")
                self.assertEqual(job1["runner"], "codex")
                finish(db, job1, {"output": "**核心结论**：Codex 已完成最终交付产物。"})

                job2 = claim(db, avail_all)
                self.assertEqual(job2["phase"], "验收")
                self.assertEqual(job2["runner"], "antigravity")
                finish(db, job2, {"pass": True, "output": "验收通过"})

                done_deliv = one(db, "SELECT body FROM deliveries WHERE task=?", (brief_cid,))
                self.assertIn("Codex 已完成最终交付产物", done_deliv["body"])

            # Fallback & busy peer balancing: when codex is unavailable or busy on peer task, executor falls back to claude.
            with self.store.tx() as db:
                fb_cid = create_candidate(db, {"line": "personal", "title": "备选顺延测试", "flow": "brief", "agent": "auto"})
                confirm(db, [{"id": fb_cid, "version": 1}])
                j0 = claim(db, avail_all)
                finish(db, j0, {"output": "Plan ok"})
                # Codex missing from available pool -> picks fallback claude
                j1 = claim(db, {"antigravity", "claude", "local"})
                self.assertEqual(j1["phase"], "交付草稿")
                self.assertEqual(j1["runner"], "claude")
                finish(db, j1, {"output": "Claude fallback ok"})
                j2 = claim(db, avail_all)
                finish(db, j2, {"pass": True, "output": "Pass"})

            # Build flow routes 调研 & 设计 -> antigravity, 研发 -> codex, 测试与验收 -> antigravity.
            with self.store.tx() as db:
                bld_cid = create_candidate(db, {"line": "personal", "title": "多阶段研发分工测试", "flow": "build", "agent": "auto"})
                confirm(db, [{"id": bld_cid, "version": 1}])
                for expected_phase, expected_runner, out in [
                    ("调研", "antigravity", "Research done"),
                    ("设计", "antigravity", "Design done"),
                    ("研发", "codex", "Code done"),
                ]:
                    jb = claim(db, avail_all)
                    self.assertEqual(jb["phase"], expected_phase)
                    self.assertEqual(jb["runner"], expected_runner)
                    finish(db, jb, {"output": out})
                jb_rev = claim(db, avail_all)
                self.assertEqual(jb_rev["phase"], "测试与验收")
                self.assertEqual(jb_rev["runner"], "antigravity")
                finish(db, jb_rev, {"pass": True, "output": "Build passed"})

            # Explicit task override bypasses role routing and keeps brief at 2 phases.
            with self.store.tx() as db:
                exp_cid = create_candidate(db, {"line": "personal", "title": "单任务手动覆盖", "flow": "brief", "agent": "claude", "reviewer": "claude"})
                confirm(db, [{"id": exp_cid, "version": 1}])
                self.assertEqual(task_phases(db, exp_cid, "brief"), ["交付草稿", "验收"])
                je0 = claim(db, avail_all)
                self.assertEqual(je0["runner"], "claude")
                finish(db, je0, {"output": "Explicit claude draft"})
                je1 = claim(db, avail_all)
                self.assertEqual(je1["runner"], "claude")
                finish(db, je1, {"pass": True, "output": "Ok"})

            # Turning brief_plan off keeps brief at 2 phases while still honoring executor/reviewer.
            r2 = call("/api/providers/routing", {"brief_plan": False})
            self.assertFalse(r2["providers"]["routing"]["brief_plan"])
            self.assertFalse(r2["providers"]["routing"]["brief_plan_effective"])
            with self.store.tx() as db:
                bp_off_cid = create_candidate(db, {"line": "personal", "title": "关闭短任务思考开关", "flow": "brief", "agent": "auto"})
                confirm(db, [{"id": bp_off_cid, "version": 1}])
                self.assertEqual(task_phases(db, bp_off_cid, "brief"), ["交付草稿", "验收"])
                jp0 = claim(db, avail_all)
                self.assertEqual(jp0["runner"], "codex")
                finish(db, jp0, {"output": "Direct codex draft"})
                jp1 = claim(db, avail_all)
                self.assertEqual(jp1["runner"], "antigravity")
                finish(db, jp1, {"pass": True, "output": "Verified"})

    def test_ui_prefs_locale_and_i18n_bundle(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        with urllib.request.urlopen(base + "/i18n.js", timeout=3) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")
            self.assertIn("ApliotI18n", body)
            self.assertIn("'sidebar.newSession': '新会话'", body)
            self.assertIn("'sidebar.newSession': 'New Session'", body)

        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_sess = urllib.request.Request(
                base + "/api/desktop/session",
                data=b"{}",
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with urllib.request.urlopen(req_sess, timeout=3) as r:
                cookie = r.headers.get("Set-Cookie").split(";", 1)[0]

            def call(path: str, payload: dict | None = None) -> dict:
                req = urllib.request.Request(
                    base + path,
                    data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
                    headers={"Cookie": cookie, **({"Content-Type": "application/json"} if payload is not None else {})},
                    method="POST" if payload is not None else "GET",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            st0 = call("/api/state")
            self.assertEqual(st0["ui_prefs"]["locale"], "zh-CN")
            self.assertEqual(call("/api/ui/prefs")["locale"], "zh-CN")

            res_en = call("/api/ui/prefs", {"locale": "en"})
            self.assertEqual(res_en["ui_prefs"]["locale"], "en")
            self.assertEqual(res_en["state"]["ui_prefs"]["locale"], "en")
            self.assertEqual(call("/api/notch/status")["locale"], "en")

            with self.assertRaises(urllib.error.HTTPError) as err:
                call("/api/ui/prefs", {"locale": "xx-BAD"})
            self.assertEqual(err.exception.code, 400)

            call("/api/ui/prefs", {"locale": "zh-CN"})
            self.assertEqual(call("/api/notch/status")["locale"], "zh-CN")
            th = call("/api/agent/thread", {"line": "personal"})
            self.assertEqual(th["thread"]["title"], "新会话")

    def test_per_cli_agent_model_selection_and_discovery(self) -> None:
        providers._CLI_MODEL_CACHE.clear()
        self.addCleanup(providers._CLI_MODEL_CACHE.clear)

        # Invalid model names are rejected cleanly.
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "model": "bad model!;"})

        # Saving/clearing per-agent models works without touching enabled flags.
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
             patch("workbench.providers.subprocess.run") as mock_run:
            with self.store.tx() as db:
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": True})
                providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "enabled": True})
                st_cdx = providers.save_cli_settings(db, self.store.root, {"agent": "codex", "model": "o3"})
                st_cl = providers.save_cli_settings(db, self.store.root, {"agent": "claude", "model": "opus"})
                st_agy = providers.save_cli_settings(db, self.store.root, {"agent": "antigravity", "model": "gemini-4-neon-high"})
                by_id = {c["id"]: c for c in st_agy["cli_agents"]}
                self.assertEqual(by_id["codex"]["model"], "o3")
                self.assertEqual(by_id["claude"]["model"], "opus")
                self.assertEqual(by_id["antigravity"]["model"], "gemini-4-neon-high")
            # Normal list_providers never spawns `agy models`.
            mock_run.assert_not_called()

        # Refreshing antigravity models parses tab-separated output and caches it.
        fake_proc = type("Proc", (), {
            "returncode": 0,
            "stdout": "Fetching available models...\ngemini-4-neon-xhigh\tGemini 4 Neon (XHigh)\nclaude-opus-5-5-high\tClaude Opus 5.5 (High)\n",
        })()
        with patch("workbench.providers._find_cli_binary", return_value="/usr/local/bin/agy"), \
             patch("workbench.providers.subprocess.run", return_value=fake_proc) as mock_run:
            with self.store.tx() as db:
                ref = providers.refresh_cli_models(db, self.store.root, "antigravity")
                self.assertEqual([m["id"] for m in ref["models"]], ["gemini-4-neon-xhigh", "claude-opus-5-5-high"])
                mock_run.assert_called_once()
                # Subsequent list_providers reads cache instead of running subprocess again.
                listed = providers.list_providers(db, self.store.root)
                agy_entry = next(c for c in listed["cli_agents"] if c["id"] == "antigravity")
                self.assertEqual([m["id"] for m in agy_entry["models"] if m["id"] != "gemini-4-neon-high"], ["gemini-4-neon-xhigh", "claude-opus-5-5-high"])
                self.assertEqual(mock_run.call_count, 1)

        # Verify agents.work_once passes -m / --model for codex, claude, antigravity.
        seen_cmds: list[list[str]] = []

        class FakePopen:
            def __init__(self, args, stdout=None, **kwargs):
                seen_cmds.append(list(args))
                if "-o" in args:
                    out_path = Path(args[args.index("-o") + 1])
                    out_path.write_text("交付完成", encoding="utf-8")
                else:
                    stdout.write("交付完成\n".encode("utf-8"))
                    stdout.flush()
                self.pid = 77777
                self.returncode = 0

            def poll(self):
                return 0

        with self.store.tx() as db:
            for ag in ("codex", "claude", "antigravity"):
                cid = create_candidate(db, {"line": "personal", "title": f"测试模型透传-{ag}", "flow": "brief", "agent": ag, "reviewer": ag})
                confirm(db, [{"id": cid, "version": 1}])

        with patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full", "DEEPSEEK_API_KEY": "", "APLIOT_CODEX_MODEL": "", "APLIOT_CLAUDE_MODEL": "", "APLIOT_AGY_MODEL": ""}, clear=False), \
             patch("workbench.agents._resolve_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
             patch("workbench.agents.subprocess.Popen", side_effect=FakePopen):
            for _ in range(6):
                if not agents.work_once(self.store):
                    break
            # Finish remaining review stages returning valid JSON pass=True
        self.assertGreaterEqual(len(seen_cmds), 3)
        cdx_cmd = next(c for c in seen_cmds if c[0].endswith("codex"))
        cl_cmd = next(c for c in seen_cmds if c[0].endswith("claude"))
        agy_cmd = next(c for c in seen_cmds if c[0].endswith("agy"))
        self.assertEqual(cdx_cmd[cdx_cmd.index("-m") + 1], "o3")
        self.assertEqual(cl_cmd[cl_cmd.index("--model") + 1], "opus")
        self.assertEqual(agy_cmd[agy_cmd.index("--model") + 1], "gemini-4-neon-high")
        self.assertLess(agy_cmd.index("--model"), agy_cmd.index("-p"))

        # Clearing a model removes override.
        with self.store.tx() as db:
            st_clr = providers.save_cli_settings(db, self.store.root, {"agent": "claude", "model": ""})
            cl_ent = next(c for c in st_clr["cli_agents"] if c["id"] == "claude")
            self.assertEqual(cl_ent["model"], "")

    def test_standalone_model_worker_execution_and_onboarding_gate(self) -> None:
        # Unsaved host env vars must NEVER satisfy onboarding gate on their own.
        with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-stray-env-key"}, clear=False), \
             patch("workbench.providers._find_cli_binary", return_value=None):
            with self.store.tx() as db:
                ob0 = providers.get_onboarding_state(db, self.store.root, local_desktop=True)
                self.assertTrue(ob0["requires_agent_setup"])
                self.assertEqual(providers.list_providers(db, self.store.root)["enabled_model_agents"], [])

        # Saving an explicit standalone provider unlocks onboarding & agents.available().
        with patch("workbench.providers._find_cli_binary", return_value=None):
            with self.store.tx() as db:
                prov = providers.save_provider(
                    db,
                    self.store.root,
                    {
                        "id": "openai",
                        "api_key": "sk-standalone-test-key",
                        "model": "gpt-4.1",
                        "base_url": "https://api.openai.com/v1",
                        "enabled": True,
                        "worker_enabled": True,
                    },
                )
                self.assertEqual(prov["enabled_model_agents"], ["model:openai"])
                self.assertTrue(prov["any_ai_ready"])
                ob1 = providers.get_onboarding_state(db, self.store.root, local_desktop=True)
                self.assertFalse(ob1["requires_agent_setup"])
                self.assertIn("model:openai", agents.available())

        # Direct chat execution when sandbox or no cua-driver.
        with self.store.tx() as db:
            cid = create_candidate(db, {"line": "personal", "title": "独立模型直连交付", "flow": "brief", "agent": "model:openai", "reviewer": "model:openai"})
            confirm(db, [{"id": cid, "version": 1}])

        calls: list[tuple[dict, dict]] = []

        def fake_chat(prov_cfg, payload):
            calls.append((prov_cfg, payload))
            prompt_txt = str((payload.get("messages") or [{}])[0].get("content") or "")
            if "仅返回 JSON 对象" in prompt_txt:
                return {"choices": [{"message": {"content": '{"pass": true, "need_input": false}'}}]}
            return {"choices": [{"message": {"content": "由独立 OpenAI 模型完成交付草稿"}}]}

        with patch.dict(os.environ, {"APLIOT_AGY_CORE": "0"}, clear=False), \
             patch("workbench.cua.driver_bin", return_value=""), \
             patch("workbench.providers.call_provider_chat", side_effect=fake_chat):
            self.assertTrue(agents.work_once(self.store))
            self.assertTrue(agents.work_once(self.store))

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][1]["model"], "gpt-4.1")
        with self.store.tx() as db:
            row = db.execute("SELECT status FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(row["status"], "done")

        # When Agent Core is opted in and APLIOT_AGY_CORE=0 with cua-driver in full mode, standalone model runs via legacy CUA loop.
        with self.store.tx() as db:
            providers.save_provider(db, self.store.root, {"id": "openai", "agent_core": True})
            cid2 = create_candidate(db, {"line": "personal", "title": "独立模型走Cua", "flow": "brief", "agent": "model:openai", "reviewer": "model:openai"})
            confirm(db, [{"id": cid2, "version": 1}])

        with patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full", "APLIOT_AGY_CORE": "0"}, clear=False), \
             patch("workbench.cua.driver_bin", return_value="/usr/local/bin/cua-driver"), \
             patch("workbench.cua.run_provider_computer_use", return_value={"output": "Cua 工具链执行完成"}) as mock_cua:
            self.assertTrue(agents.work_once(self.store))
            mock_cua.assert_called_once()
            self.assertEqual(mock_cua.call_args.kwargs["provider_cfg"]["id"], "openai")

    def test_model_params_capabilities_defaults_task_persistence_and_execution_flags(self) -> None:
        # 1. Validation & capabilities exposure
        norm = providers.normalize_model_params(
            {"model": "gpt-5.4", "effort": "HIGH", "speed": "Fast", "context_window": "400K"},
            strict=True,
        )
        self.assertEqual(
            norm,
            {"model": "gpt-5.4", "effort": "high", "speed": "fast", "context_window": "400k"},
        )
        with self.assertRaises(Problem):
            providers.normalize_model_params({"effort": "turbo"}, strict=True)
        with self.assertRaises(Problem):
            providers.normalize_model_params({"speed": "ludicrous"}, strict=True)
        with self.assertRaises(Problem):
            providers.normalize_model_params({"context_window": "invalid-ctx"}, strict=True)
        with self.assertRaises(Problem):
            providers.normalize_model_params({"context_window": "0k"}, strict=True)
        self.assertEqual(providers.context_window_to_tokens("256k"), 262144)
        self.assertEqual(providers.context_window_to_tokens("2m"), 2000000)
        self.assertEqual(providers.context_window_to_tokens("131072"), 131072)
        self.assertEqual(providers.normalize_context_window(" 256K ", strict=True), "256k")
        self.assertEqual(providers.normalize_context_window("131072", strict=True), "131072")

        # 2. Save CLI & provider defaults and inspect list_providers()
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
             patch("workbench.providers.subprocess.run") as mock_run:
            mock_run.return_value.returncode = 0
            mock_run.return_value.stdout = ""
            mock_run.return_value.stderr = ""
            with self.store.tx() as db:
                st_cli = providers.save_cli_settings(
                    db,
                    self.store.root,
                    {
                        "agent": "codex",
                        "enabled": True,
                        "model": "gpt-5.4",
                        "effort": "high",
                        "speed": "fast",
                        "context_window": "400k",
                    },
                )
                cdx_entry = next(x for x in st_cli["cli_agents"] if x["id"] == "codex")
                self.assertEqual(cdx_entry["effort"], "high")
                self.assertEqual(cdx_entry["speed"], "fast")
                self.assertEqual(cdx_entry["context_window"], "400k")
                self.assertIn("fast", cdx_entry["capabilities"]["speeds"])
                self.assertIn("xhigh", cdx_entry["capabilities"]["efforts"])
                self.assertEqual(cdx_entry["capabilities"]["context_windows"], [])

                providers.save_cli_settings(
                    db,
                    self.store.root,
                    {"agent": "claude", "enabled": True, "model": "opus", "effort": "xhigh", "context_window": "1m"},
                )
                providers.save_cli_settings(
                    db,
                    self.store.root,
                    {"agent": "antigravity", "enabled": True, "model": "gemini-4-neon-high", "effort": "max"},
                )
                st_prov = providers.save_provider(
                    db,
                    self.store.root,
                    {
                        "id": "openai",
                        "api_key": "sk-test-mparams",
                        "model": "gpt-5.4",
                        "effort": "medium",
                        "speed": "fast",
                        "context_window": "400k",
                        "enabled": True,
                        "worker_enabled": True,
                    },
                )
                oa_item = next(x for x in st_prov["items"] if x["id"] == "openai")
                self.assertEqual(oa_item["effort"], "medium")
                self.assertEqual(oa_item["speed"], "fast")
                self.assertEqual(oa_item["context_window"], "400k")
                self.assertIn("fast", oa_item["capabilities"]["speeds"])
                self.assertIn("400k", oa_item["capabilities"]["context_windows"])

        # 3. HTTP /api/candidate/run & /api/task/followup persist task_params + deletion cleans it
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        base = f"http://127.0.0.1:{server.server_port}"

        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_sess = urllib.request.Request(
                base + "/api/desktop/session",
                data=b"{}",
                headers={"Content-Type": "application/json", "Origin": base},
                method="POST",
            )
            with urllib.request.urlopen(req_sess, timeout=3) as r:
                cookie = r.headers.get("Set-Cookie").split(";", 1)[0]

            def call(path: str, payload: dict | None = None) -> dict:
                req = urllib.request.Request(
                    base + path,
                    data=(json.dumps(payload).encode("utf-8") if payload is not None else None),
                    headers={"Cookie": cookie, **({"Content-Type": "application/json"} if payload is not None else {})},
                    method="POST" if payload is not None else "GET",
                )
                with urllib.request.urlopen(req, timeout=3) as resp:
                    return json.loads(resp.read().decode("utf-8"))

            run_res = call(
                "/api/candidate/run",
                {
                    "request_id": "req-mparams-1",
                    "line": "personal",
                    "title": "会话级参数透传验证",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                    "model_params": {"model": "o3", "effort": "xhigh", "speed": "fast", "context_window": "1m"},
                },
            )
            tid = run_res["id"]
            st_snap = call("/api/state")
            task_item = next(t for t in st_snap["tasks"] if t["id"] == tid)
            self.assertEqual(
                task_item["model_params"],
                {"model": "o3", "effort": "xhigh", "speed": "fast", "context_window": "1m"},
            )
            detail = call(f"/api/task/{tid}")
            self.assertEqual(detail["model_params"]["effort"], "xhigh")

        # 4. Run CLI workers & verify exact task-level flag overrides
        seen_cmds: list[list[str]] = []

        class FakePopen:
            def __init__(self, args, stdout=None, stderr=None, **kwargs):
                seen_cmds.append(list(args))
                if stdout is not None:
                    exe = args[0]
                    is_review = False
                    if "-p" in args:
                        is_review = "仅返回 JSON 对象" in str(args[args.index("-p") + 1])
                    elif exe.endswith("codex"):
                        is_review = "仅返回 JSON 对象" in str(args[-1])
                    if is_review:
                        payload = {"pass": True, "need_input": False, "summary": "验收通过"}
                    else:
                        payload = {"result": "带参数执行完成"}
                    if exe.endswith("codex"):
                        stdout.write(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(payload, ensure_ascii=False)}}, ensure_ascii=False) + "\n")
                    else:
                        stdout.write(json.dumps({"type": "result", "result": json.dumps(payload, ensure_ascii=False)}, ensure_ascii=False) + "\n")
                    stdout.flush()
                self.pid = 77888
                self.returncode = 0

            def poll(self):
                return 0

        with self.store.tx() as db:
            cid_cl = create_candidate(db, {"line": "personal", "title": "Claude参数透传", "flow": "brief", "agent": "claude", "reviewer": "claude"})
            confirm(db, [{"id": cid_cl, "version": 1}])
            cid_ag = create_candidate(db, {"line": "personal", "title": "Agy参数透传", "flow": "brief", "agent": "antigravity", "reviewer": "antigravity"})
            confirm(db, [{"id": cid_ag, "version": 1}])

        import contextlib
        with patch.dict(os.environ, {"APLIOT_EXEC_MODE": "full", "DEEPSEEK_API_KEY": ""}, clear=False), \
             patch("workbench.agents.antigravity_slot", side_effect=lambda *_a, **_kw: contextlib.nullcontext()), \
             patch("workbench.agents._resolve_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
             patch("workbench.agents.subprocess.Popen", side_effect=FakePopen):
            for _ in range(10):
                if not agents.work_once(self.store):
                    break

        cdx_cmd = next(c for c in seen_cmds if c[0].endswith("codex"))
        cl_cmd = next(c for c in seen_cmds if c[0].endswith("claude"))
        agy_cmd = next(c for c in seen_cmds if c[0].endswith("agy"))
        self.assertEqual(cdx_cmd[cdx_cmd.index("-m") + 1], "o3")
        cdx_joined = " ".join(cdx_cmd)
        self.assertIn('model_reasoning_effort="xhigh"', cdx_joined)
        self.assertIn('service_tier="priority"', cdx_joined)
        self.assertIn("features.fast_mode=true", cdx_joined)
        self.assertIn("model_context_window=1000000", cdx_joined)

        self.assertEqual(cl_cmd[cl_cmd.index("--model") + 1], "opus")
        self.assertEqual(cl_cmd[cl_cmd.index("--effort") + 1], "xhigh")
        self.assertEqual(cl_cmd[cl_cmd.index("--autocompact") + 1], "1m")

        self.assertEqual(agy_cmd[agy_cmd.index("--model") + 1], "gemini-4-neon-high")
        self.assertEqual(agy_cmd[agy_cmd.index("--effort") + 1], "max")

        # 5. Follow-up updates model_params & delete cleans meta key
        with patch("workbench.server.desktop.owner_browser", return_value=True):
            call(
                "/api/task/followup",
                {
                    "id": tid,
                    "prompt": "再按标准速度和中等思考深度检查一次",
                    "agent": "codex",
                    "model_params": {"model": "gpt-5.4", "effort": "medium", "speed": "standard", "context_window": "200k"},
                },
            )
            with self.store.tx() as db:
                mp = providers.normalize_model_params(json.loads(db.execute("SELECT value FROM meta WHERE key=?", (f"task_params:{tid}",)).fetchone()[0]))
                self.assertEqual(mp, {"model": "gpt-5.4", "effort": "medium", "speed": "standard", "context_window": "200k"})
            call("/api/item/delete", {"kind": "task", "id": tid})
            with self.store.tx() as db:
                gone = db.execute("SELECT value FROM meta WHERE key=?", (f"task_params:{tid}",)).fetchone()
                self.assertIsNone(gone)

        # 6. call_provider_chat HTTP 400 optional-param fallback retry
        sent_bodies: list[dict] = []

        class FakeResp:
            def __init__(self, body_bytes: bytes):
                self._bytes = body_bytes

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return self._bytes

        def fake_urlopen(req, timeout=60):
            body = json.loads(req.data.decode("utf-8"))
            sent_bodies.append(body)
            if len(sent_bodies) == 1:
                raise urllib.error.HTTPError(
                    req.full_url,
                    400,
                    "Bad Request",
                    {},
                    io.BytesIO(b'{"error":{"message":"Unsupported parameter: service_tier"}}'),
                )
            return FakeResp(json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode("utf-8"))

        import io
        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = providers.call_provider_chat(
                {
                    "id": "openai",
                    "base_url": "https://api.openai.com/v1",
                    "model": "gpt-5.4",
                    "api_key": "sk-test",
                    "effort": "high",
                    "speed": "fast",
                },
                {"messages": [{"role": "user", "content": "hi"}]},
            )
        self.assertEqual(len(sent_bodies), 2)
        self.assertEqual(sent_bodies[0].get("reasoning_effort"), "high")
        self.assertEqual(sent_bodies[0].get("service_tier"), "priority")
        self.assertNotIn("reasoning_effort", sent_bodies[1])
        self.assertNotIn("service_tier", sent_bodies[1])
        self.assertEqual(res["choices"][0]["message"]["content"], "ok")

    def test_cli_models_auto_discovery_without_hardcoded_presets(self) -> None:
        self.assertFalse(hasattr(providers, "CLI_MODEL_PRESETS"))

        with tempfile.TemporaryDirectory() as fake_home_str:
            fake_home = Path(fake_home_str)
            codex_dir = fake_home / ".codex"
            claude_dir = fake_home / ".claude"
            codex_dir.mkdir()
            claude_dir.mkdir()

            # 1. Empty home/cache yields empty lists (never fabricated presets).
            with patch.dict(os.environ, {"HOME": fake_home_str, "CODEX_HOME": str(codex_dir)}, clear=False), \
                 patch("workbench.providers.Path.home", return_value=fake_home):
                self.assertEqual(providers.discover_cli_models("codex"), [])
                self.assertEqual(providers.discover_cli_models("claude"), [])
                self.assertEqual(providers.discover_cli_models("antigravity"), [])

            # 2. Codex reads visibility=list sorted by priority + per-model efforts + config.toml local default.
            (codex_dir / "models_cache.json").write_text(
                json.dumps({
                    "models": [
                        {"slug": "gpt-6.1-terra", "display_name": "GPT-6.1 Terra", "visibility": "list", "priority": 3},
                        {"slug": "gpt-reserve", "display_name": "GPT-Reserve", "visibility": "hide", "priority": 1},
                        {"slug": "gpt-6.2-astra", "display_name": "GPT-6.2-Astra", "visibility": "list", "priority": 2, "default_reasoning_level": "medium", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "medium"}, {"effort": "high"}]},
                        {"slug": "gpt-6.2-sol", "display_name": "GPT-6.2-Sol", "visibility": "list", "priority": 0, "default_reasoning_level": "low", "supported_reasoning_levels": [{"effort": "low"}, {"effort": "high"}, {"effort": "xhigh"}]},
                    ]
                }),
                encoding="utf-8",
            )
            (codex_dir / "config.toml").write_text('model = "gpt-6.2-astra"\n', encoding="utf-8")

            with patch.dict(os.environ, {"HOME": fake_home_str, "CODEX_HOME": str(codex_dir)}, clear=False), \
                 patch("workbench.providers.Path.home", return_value=fake_home), \
                 patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
                 patch("workbench.providers.subprocess.run") as mock_run:
                cdx_models = providers.discover_cli_models("codex")
                self.assertEqual(
                    cdx_models,
                    [
                        {"id": "gpt-6.2-sol", "label": "GPT-6.2-Sol", "efforts": ["low", "high", "xhigh"], "default_effort": "low"},
                        {"id": "gpt-6.2-astra", "label": "GPT-6.2-Astra", "efforts": ["low", "medium", "high"], "default_effort": "medium"},
                        {"id": "gpt-6.1-terra", "label": "GPT-6.1 Terra"},
                    ],
                )
                with self.store.tx() as db:
                    clis = providers.list_cli_agents(db)
                    cdx_ent = next(c for c in clis if c["id"] == "codex")
                    self.assertEqual(cdx_ent["local_default_model"], "gpt-6.2-astra")
                    self.assertTrue(cdx_ent["supports_model_refresh"])
                    self.assertEqual([m["id"] for m in cdx_ent["models"]], ["gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.1-terra"])
                mock_run.assert_not_called()

                # Local config model + reasoning effort + priority tier are surfaced cleanly.
                (codex_dir / "config.toml").write_text(
                    'model = "custom-local-codex"\nmodel_reasoning_effort = "high"\nservice_tier = "priority"\n',
                    encoding="utf-8",
                )
                cdx_custom = providers.discover_cli_models("codex")
                self.assertEqual(cdx_custom[0], {"id": "custom-local-codex", "label": "custom-local-codex (本地配置)"})
                with self.store.tx() as db:
                    cdx_ent2 = next(c for c in providers.list_cli_agents(db) if c["id"] == "codex")
                    self.assertEqual(cdx_ent2["local_default_model"], "custom-local-codex")
                    self.assertEqual(cdx_ent2["local_default_effort"], "high")
                    self.assertEqual(cdx_ent2["local_default_speed"], "fast")
                    th = agent_core.create_thread(db, line="personal", title="测试会话保参", store_root=self.store.root)
                    saved_th = agent_core.save_thread_exec(
                        db,
                        th["id"],
                        "codex",
                        {"model": "gpt-6.2-astra", "effort": "xhigh", "speed": "fast"},
                    )
                    self.assertEqual(saved_th["exec_agent"], "codex")
                    self.assertEqual(saved_th["exec_params"], {"model": "gpt-6.2-astra", "effort": "xhigh", "speed": "fast"})
                    reloaded_th = agent_core.get_thread(db, th["id"])
                    self.assertEqual(reloaded_th["exec_agent"], "codex")
                    self.assertEqual(reloaded_th["exec_params"], {"model": "gpt-6.2-astra", "effort": "xhigh", "speed": "fast"})

            # 3. Claude reads settings.json & claude --help aliases, persisting across memory cache clear.
            (claude_dir / "settings.json").write_text(json.dumps({"model": "sonnet"}), encoding="utf-8")
            fake_claude_help = type("Proc", (), {
                "returncode": 0,
                "stdout": (
                    "Options:\n"
                    "  --model <model>                       Model for the current session. Provide\n"
                    "                                        an alias for the latest model (e.g.\n"
                    "                                        'fable', 'opus', or 'sonnet') or a\n"
                    "                                        model's full name (e.g.\n"
                    "                                        'claude-fable-5').\n"
                    "  -n, --name <name>                     Set a display name\n"
                ),
            })()
            with patch.dict(os.environ, {"HOME": fake_home_str}, clear=False), \
                 patch("workbench.providers.Path.home", return_value=fake_home), \
                 patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
                 patch("workbench.providers.subprocess.run", return_value=fake_claude_help) as mock_run:
                with self.store.tx() as db:
                    ref_cl = providers.refresh_cli_models(db, self.store.root, "claude")
                self.assertEqual([m["id"] for m in ref_cl["models"]], ["sonnet", "fable", "opus", "claude-fable-5"])
                mock_run.assert_called_once()

                # Clear memory cache; list_providers must hydrate from SQLite meta without spawning subprocess.
                providers._CLI_MODEL_CACHE.clear()
                mock_run.reset_mock()
                with self.store.tx() as db:
                    listed = providers.list_providers(db, self.store.root)
                cl_ent = next(c for c in listed["cli_agents"] if c["id"] == "claude")
                self.assertEqual(cl_ent["local_default_model"], "sonnet")
                self.assertEqual([m["id"] for m in cl_ent["models"]], ["sonnet", "fable", "opus", "claude-fable-5"])
                mock_run.assert_not_called()

            # 4. Antigravity parses tab + multi-space output, persists to DB, and warmup_cli_models populates without holding DB lock.
            fake_agy_out = type("Proc", (), {
                "returncode": 0,
                "stdout": (
                    "\r⠋ Fetching available models...\r"
                    "gemini-4-neon-high\tGemini 4 Neon (High)\n"
                    "claude-opus-5-5-high   Claude Opus 5.5 (High)\n"
                ),
            })()
            providers._CLI_MODEL_CACHE.clear()
            with self.store.tx() as db:
                db.execute("DELETE FROM meta WHERE key=?", (providers.CLI_MODELS_CACHE_KEY,))

            def _fake_warmup_run(cmd, **kwargs):
                if cmd[0].endswith("claude"):
                    return fake_claude_help
                return fake_agy_out

            with patch.dict(os.environ, {"HOME": fake_home_str, "CODEX_HOME": str(codex_dir)}, clear=False), \
                 patch("workbench.providers.Path.home", return_value=fake_home), \
                 patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
                 patch("workbench.providers.subprocess.run", side_effect=_fake_warmup_run) as mock_run:
                providers.warmup_cli_models(self.store, force=True)
                self.assertEqual(mock_run.call_count, 2)

            providers._CLI_MODEL_CACHE.clear()
            with patch.dict(os.environ, {"HOME": fake_home_str, "CODEX_HOME": str(codex_dir)}, clear=False), \
                 patch("workbench.providers.Path.home", return_value=fake_home), \
                 patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
                 patch("workbench.providers.subprocess.run") as mock_run:
                with self.store.tx() as db:
                    listed = providers.list_providers(db, self.store.root)
                agy_ent = next(c for c in listed["cli_agents"] if c["id"] == "antigravity")
                self.assertEqual([m["id"] for m in agy_ent["models"]], ["gemini-4-neon-high", "claude-opus-5-5-high"])
                mock_run.assert_not_called()

    def test_standalone_models_never_auto_scan_env_or_orphan_secrets(self) -> None:
        # Write orphaned provider_secrets.json + set env keys, while SQLite providers config is empty.
        sec_path = Path(self.store.root) / providers.SECRETS_FILENAME
        sec_path.write_text(json.dumps({"gemini": "AIza-orphan-key-1234", "deepseek": "sk-orphan-ds-5678"}), encoding="utf-8")
        with patch.dict(os.environ, {"GEMINI_API_KEY": "AIza-env-9999", "DEEPSEEK_API_KEY": "sk-env-8888", "OPENAI_API_KEY": "sk-env-7777"}, clear=False):
            with self.store.tx() as db:
                listed = providers.list_providers(db, self.store.root)
            for item in listed["items"]:
                self.assertFalse(item["manually_configured"], f"{item['id']} should not auto-appear")
                self.assertFalse(item["key_configured"], f"{item['id']} key should stay unconfigured without manual add")
                self.assertEqual(item["key_source"], "none")
                self.assertFalse(item["ready"])
            # Gemini CLI advertises worker_supported=True now for users with @google/gemini-cli installed.
            gem_cli = next(c for c in listed["cli_agents"] if c["id"] == "gemini")
            self.assertTrue(gem_cli["worker_supported"])

            # Manually saving a standalone provider explicitly marks it manually_configured=True.
            with self.store.tx() as db:
                saved = providers.save_provider(db, self.store.root, {
                    "id": "gemini",
                    "model": "gemini-2.5-flash",
                    "api_key": "AIza-manual-valid-1234",
                    "enabled": True,
                    "worker_enabled": True,
                })
            gem_item = next(x for x in saved["items"] if x["id"] == "gemini")
            self.assertTrue(gem_item["manually_configured"])
            self.assertTrue(gem_item["key_configured"])
            self.assertEqual(gem_item["key_source"], "saved")

    def test_advanced_model_config_protocols_headers_body_and_pricing(self) -> None:
        from workbench import usage as usage_mod, handoff

        with self.store.tx() as db:
            st = providers.save_provider(db, self.store.root, {
                "create_custom": True,
                "slug": "enterprise_gw",
                "label": "企业代理网关",
                "protocol": "openai_responses",
                "base_url": "https://gateway.example.com/v1",
                "model": "my-org/custom-reasoning-v2",
                "pinned_models": ["my-org/fast-v1", "custom/coder-32b"],
                "api_key": "sk-ent-secret-1234",
                "api_key_header": "X-Gateway-Key",
                "effort": "minimal",
                "context_window": "256k",
                "max_tokens": 12000,
                "temperature": 0.45,
                "top_p": 0.9,
                "thinking_budget": 6000,
                "timeout_sec": 180,
                "extra_headers": '{"X-Tenant": "rd-core"}',
                "extra_body": '{"seed": 42, "stop": ["DONE"], "model": "should-ignore"}',
                "pricing": {"input": 1.25, "output": 5.0, "cache_read": 0.125},
                "key_optional": False,
                "use_cua": False,
                "enabled": True,
                "worker_enabled": True,
            })
            ent = next(x for x in st["items"] if x.get("label") == "企业代理网关")
            self.assertEqual(ent["protocol"], "openai_responses")
            self.assertEqual(ent["context_window"], "256k")
            self.assertEqual(ent["effort"], "minimal")
            self.assertEqual(ent["max_tokens"], 12000)
            self.assertEqual(ent["temperature"], 0.45)
            self.assertEqual(ent["top_p"], 0.9)
            self.assertEqual(ent["thinking_budget"], 6000)
            self.assertEqual(ent["timeout_sec"], 180)
            self.assertEqual(ent["api_key_header"], "X-Gateway-Key")
            self.assertEqual(ent["extra_headers"], {"X-Tenant": "rd-core"})
            self.assertEqual(ent["extra_body"], {"seed": 42, "stop": ["DONE"]})
            self.assertEqual(ent["pinned_models"], ["my-org/fast-v1", "custom/coder-32b"])
            self.assertFalse(ent["use_cua"])
            # Pricing synced to usage module immediately
            pricing = usage_mod.get_pricing(db)
            self.assertIn("my-org/custom-reasoning-v2", pricing)
            self.assertEqual(pricing["my-org/custom-reasoning-v2"]["output"], 5.0)
            # Handoff meter honors arbitrary 256k context window
            self.assertEqual(handoff._engine_context_limit(db, f"model:{ent['id']}"), 262144)

        # Verify all 4 protocols execute with custom auth header, extra headers/body, and normalized output/usage
        captured: list[dict] = []

        class _FakeResp:
            def __init__(self, body_obj):
                self._raw = json.dumps(body_obj).encode("utf-8")

            def read(self):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        def _fake_urlopen(req, timeout=0):
            body = json.loads(req.data.decode("utf-8")) if req.data else {}
            hdrs = {k.lower(): v for k, v in req.header_items()}
            captured.append({"url": req.full_url, "hdrs": hdrs, "body": body, "timeout": timeout})
            if "/responses" in req.full_url:
                return _FakeResp({"output_text": "resp-api-ok", "usage": {"input_tokens": 100, "output_tokens": 20}})
            if ":generateContent" in req.full_url:
                return _FakeResp({
                    "candidates": [{"content": {"parts": [{"text": "gemini-native-ok"}]}}],
                    "usageMetadata": {"promptTokenCount": 80, "candidatesTokenCount": 15, "cachedContentTokenCount": 10},
                })
            if "/messages" in req.full_url:
                return _FakeResp({"content": [{"type": "text", "text": "anthropic-ok"}], "usage": {"input_tokens": 50, "output_tokens": 10}})
            return _FakeResp({"choices": [{"message": {"role": "assistant", "content": "openai-chat-ok"}}], "usage": {"prompt_tokens": 30, "completion_tokens": 5}})

        with patch("workbench.providers.urllib.request.urlopen", side_effect=_fake_urlopen):
            # 1) openai_responses
            with self.store.tx() as db:
                resolved = providers.resolve_active_provider(db, self.store.root, ent["id"])
            out_r = providers.call_provider_chat(resolved, {"model": resolved["model"], "messages": [{"role": "user", "content": "hi"}]})
            self.assertEqual(out_r["choices"][0]["message"]["content"], "resp-api-ok")
            self.assertEqual(captured[-1]["timeout"], 180)
            self.assertEqual(captured[-1]["hdrs"]["x-gateway-key"], "sk-ent-secret-1234")
            self.assertEqual(captured[-1]["hdrs"]["x-tenant"], "rd-core")
            self.assertEqual(captured[-1]["body"]["max_output_tokens"], 12000)
            self.assertEqual(captured[-1]["body"]["seed"], 42)

            # 2) gemini native
            gem_cfg = {**resolved, "protocol": "gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta", "api_key_header": ""}
            out_g = providers.call_provider_chat(gem_cfg, {"model": "gemini-2.5-pro", "messages": [{"role": "user", "content": "hi"}]})
            self.assertEqual(out_g["choices"][0]["message"]["content"], "gemini-native-ok")
            self.assertIn(":generateContent", captured[-1]["url"])
            self.assertEqual(captured[-1]["hdrs"]["x-goog-api-key"], "sk-ent-secret-1234")
            self.assertEqual(captured[-1]["body"]["generationConfig"]["thinkingConfig"]["thinkingBudget"], 6000)
            self.assertEqual(out_g["usage"]["prompt_tokens_details"]["cached_tokens"], 10)

            # 3) anthropic with explicit thinking_budget
            ant_cfg = {**resolved, "protocol": "anthropic", "base_url": "https://api.anthropic.com/v1", "api_key_header": ""}
            out_a = providers.call_provider_chat(ant_cfg, {"model": "claude-sonnet-4-5", "messages": [{"role": "user", "content": "hi"}]})
            self.assertEqual(out_a["choices"][0]["message"]["content"], "anthropic-ok")
            self.assertEqual(captured[-1]["body"]["thinking"]["budget_tokens"], 6000)

            # 4) openai chat completions
            oa_cfg = {**resolved, "protocol": "openai", "base_url": "https://api.openai.com/v1", "api_key_header": ""}
            out_o = providers.call_provider_chat(oa_cfg, {"model": "gpt-5", "messages": [{"role": "user", "content": "hi"}]})
            self.assertEqual(out_o["choices"][0]["message"]["content"], "openai-chat-ok")
            self.assertEqual(captured[-1]["body"]["temperature"], 0.45)
            self.assertEqual(captured[-1]["body"]["top_p"], 0.9)

    def test_progressive_onboarding_auto_bootstrap_cli_and_local_runtime(self) -> None:
        # 1) Installed built-in CLIs auto-enable idempotently on first progressive bootstrap.
        def _fake_find(exe):
            s = str(exe)
            if s in ("codex", "claude"):
                return f"/opt/homebrew/bin/{s}"
            return None

        with patch("workbench.providers._find_cli_binary", side_effect=_fake_find), patch(
            "workbench.custom_agents._resolve_command", side_effect=lambda cmd: "/fixture/hermes" if cmd == "hermes" else ""
        ):
            with self.store.tx() as db:
                ob0 = providers.get_onboarding_state(db, self.store.root, local_desktop=True)
                self.assertFalse(ob0["cli_bootstrapped"])
                self.assertTrue(ob0["requires_agent_setup"])

                ob1 = providers.update_onboarding_state(
                    db,
                    self.store.root,
                    {"auto_bootstrap": True},
                    local_desktop=True,
                )
                self.assertTrue(ob1["cli_bootstrapped"])
                self.assertFalse(ob1["requires_agent_setup"])
                self.assertEqual(ob1["auto_enabled_clis"], ["codex", "claude", "cli:hermes"])
                self.assertFalse(ob1["inline_ready_dismissed"])
                prov1 = providers.list_providers(db, self.store.root)
                self.assertEqual(prov1["enabled_cli_agents"], ["codex", "claude"])

                # If user later manually disables all CLIs, subsequent auto_bootstrap calls MUST respect manual choice.
                providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": False})
                providers.save_cli_settings(db, self.store.root, {"agent": "claude", "enabled": False})
                self.assertFalse(providers.get_onboarding_state(db, self.store.root)["requires_agent_setup"])
                self.assertEqual(providers.list_providers(db, self.store.root)["custom_agents"][0]["health_status"], "untested")
                ob2 = providers.update_onboarding_state(
                    db,
                    self.store.root,
                    {"auto_bootstrap": True, "inline_ready_dismissed": True},
                    local_desktop=True,
                )
                self.assertTrue(ob2["inline_ready_dismissed"])
                self.assertEqual(providers.list_providers(db, self.store.root)["enabled_cli_agents"], [])

        # 2) Fresh store with 0 CLIs but a running keyless local runtime auto-connects the runtime.
        tmp2 = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp2.cleanup)
        store2 = Store(tmp2.name)
        probed = [{
            "preset": "ollama",
            "label": "本机 Ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "protocol": "openai",
            "models": ["qwen2.5:14b", "llama3.3"],
            "installed": True,
            "running": True,
            "auth_required": False,
            "key_optional": True,
        }]
        with patch("workbench.providers._find_cli_binary", return_value=None), patch("workbench.custom_agents._resolve_command", return_value=""):
            with store2.tx() as db:
                ob_loc = providers.update_onboarding_state(
                    db,
                    store2.root,
                    {"auto_bootstrap": True, "probed_local_models": probed},
                    local_desktop=True,
                )
                self.assertTrue(ob_loc["cli_bootstrapped"])
                self.assertFalse(ob_loc["requires_agent_setup"])
                self.assertTrue(any(x.startswith("model:") for x in ob_loc["auto_enabled_clis"]))
                prov_loc = providers.list_providers(db, store2.root)
                self.assertTrue(prov_loc["any_ai_ready"])
