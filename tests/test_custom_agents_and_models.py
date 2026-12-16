from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from workbench import agents, custom_agents, providers
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, finish


class CustomAgentsAndModelsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.store = Store(self.root)
        self._prev_env = {k: os.environ.get(k) for k in (
            "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY",
            "XAI_API_KEY", "DEEPSEEK_API_KEY", "DEEPSEEK_BASE_URL",
            "APLIOT_ENABLED_AGENTS", "APLIOT_AGENT_DROPIN_DIR",
        )}
        for k in self._prev_env:
            os.environ.pop(k, None)
        os.environ["APLIOT_AGENT_DROPIN_DIR"] = str(self.root / "dropins")

        def _cleanup_env() -> None:
            for k, v in self._prev_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            providers._CLI_PROCESS_OVERRIDES.clear()

        self.addCleanup(_cleanup_env)

    def _start_http(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor())
        base = f"http://127.0.0.1:{srv.server_port}"

        def req_json(path: str, payload: dict | None = None, headers_extra: dict | None = None) -> dict:
            raw = json.dumps(payload).encode("utf-8") if payload is not None else None
            hdrs = {"Origin": base, **(headers_extra or {})}
            if raw is not None:
                hdrs["Content-Type"] = "application/json"
            req = urllib.request.Request(
                base + path,
                data=raw,
                headers=hdrs,
                method="POST" if raw is not None else "GET",
            )
            with opener.open(req, timeout=5) as resp:
                return json.loads(resp.read().decode("utf-8"))

        return base, req_json

    def test_external_agent_token_registration_pending_approval_and_execution(self) -> None:
        base, req_json = self._start_http()
        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_json("/api/desktop/session", {})
            kit = req_json("/api/providers/agents/onboarding-kit")
            self.assertIn("Authorization: Bearer", kit["prompt_text"])
            token = kit["token"]

            # Bad token is rejected
            bad_req = urllib.request.Request(
                base + "/api/providers/agents/register",
                data=json.dumps({"slug": "bad", "name": "Bad", "command": sys.executable}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": "Bearer wrong-token"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=4)
            self.assertEqual(ctx.exception.code, 403)

            echo_script = self.root / "echo_agent.py"
            echo_script.write_text(
                "import sys, json\np = sys.stdin.read()\nprint(json.dumps({'pass': True, 'output': 'ECHO_OK:' + str(len(p))}))\n",
                encoding="utf-8",
            )

            # External loopback client registers custom Python echo agent -> lands in pending
            reg_req = urllib.request.Request(
                base + "/api/providers/agents/register",
                data=json.dumps({
                    "slug": "ext_echo",
                    "name": "Ext Echo CLI",
                    "command": sys.executable,
                    "args": [str(echo_script)],
                    "prompt_mode": "stdin",
                    "capabilities": ["code", "analysis"],
                    "description": "Test external CLI runner",
                }).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
                method="POST",
            )
            with urllib.request.urlopen(reg_req, timeout=5) as resp:
                reg_res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(reg_res["ok"])
            self.assertEqual(reg_res["status"], "pending")
            self.assertNotIn("cli:ext_echo", agents.available())

            # Approve in UI -> becomes active, passes shell=False test run, and runs in custom stage
            app_res = req_json("/api/providers/agents/custom", {"action": "approve", "id": "cli:ext_echo"})
            self.assertEqual(app_res["item"]["status"], "active")
            self.assertIn("cli:ext_echo", agents.available())

            tst = req_json("/api/providers/agents/custom", {"action": "test", "id": "cli:ext_echo"})
            self.assertTrue(tst["ok"], tst)
            self.assertIn("ECHO_OK:", tst["preview"])

            # Custom role save + custom stage using cli:ext_echo
            role_res = req_json("/api/providers/routing", {
                "save_role": {"label": "安全审计", "role": "review", "duty": "独立做安全与合规审查"},
            })
            custom_roles = role_res["providers"]["routing"]["custom_roles"]
            self.assertEqual(custom_roles[0]["label"], "安全审计")

            rt_res = req_json("/api/providers/routing", {
                "mode": "role",
                "stages": [
                    {"id": "s1", "name": "安全审计环节", "role": "review", "role_label": "安全审计", "duty": "核查安全红线", "agent": "cli:ext_echo"},
                ],
            })
            self.assertIn("cli:ext_echo", rt_res["providers"]["enabled_custom_agents"])

            with self.store.tx() as db:
                cid = create_candidate(db, {"line": "personal", "title": "测试外部注册 CLI 实跑", "body": "请审阅此变更", "flow": "brief", "agent": "auto"})
                confirm(db, [{"id": cid, "version": 1}])
                j0 = claim(db, agents.available())
                self.assertEqual(j0["runner"], "cli:ext_echo")
                self.assertEqual(j0["stage_role_label"], "安全审计")
                p0 = agents._build_prompt(j0, False, True, [])
                self.assertIn("安全审计", p0)
                self.assertIn("核查安全红线", p0)
                cid2 = create_candidate(db, {"line": "personal", "title": "实际执行 ext_echo", "body": "请执行检查", "flow": "brief", "agent": "auto"})
                confirm(db, [{"id": cid2, "version": 1}])

            self.assertTrue(agents.work_once(self.store))
            with self.store.tx() as db:
                row = db.execute("SELECT status FROM tasks WHERE id=?", (cid2,)).fetchone()
                self.assertEqual(row["status"], "done")

            # Remove role and custom agent
            req_json("/api/providers/routing", {"delete_role": custom_roles[0]["id"], "reset_stages": True})
            del_res = req_json("/api/providers/agents/custom", {"action": "delete", "id": "cli:ext_echo"})
            self.assertEqual(del_res["state"]["providers"]["custom_agents"], [])

    def test_multi_connection_fetch_models_and_pinned_submodels(self) -> None:
        _, req_json = self._start_http()
        fake_models_resp = json.dumps({"data": [{"id": "anthropic/claude-sonnet-4"}, {"id": "google/gemini-2.5-pro"}, {"id": "deepseek/deepseek-r1"}]}).encode("utf-8")

        class _FakeResp:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return fake_models_resp

        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch("urllib.request.urlopen", return_value=_FakeResp()):
            req_json("/api/desktop/session", {})

            saved = req_json("/api/providers/save", {
                "create_custom": True,
                "slug": "openrouter",
                "label": "OpenRouter",
                "protocol": "openai",
                "base_url": "https://openrouter.ai/api/v1",
                "model": "anthropic/claude-sonnet-4",
                "api_key": "sk-or-test-1234",
                "pinned_models": ["google/gemini-2.5-pro"],
            })
            conn_item = next(it for it in saved["providers"]["items"] if it["id"].startswith("conn_"))
            pid = conn_item["id"]
            self.assertTrue(conn_item["ready"])
            self.assertEqual(conn_item["pinned_models"], ["google/gemini-2.5-pro"])
            model_aids = [m["agent_id"] for m in saved["providers"]["model_agents"]]
            self.assertIn(f"model:{pid}", model_aids)
            self.assertIn(f"model:{pid}:google/gemini-2.5-pro", model_aids)

            fetched = req_json("/api/providers/models/fetch", {"id": pid})
            self.assertTrue(fetched["ok"])
            self.assertIn("deepseek/deepseek-r1", fetched["models"])

            # Route stage specifically to pinned submodel and verify resolve_active_provider overrides model
            pinned_aid = f"model:{pid}:google/gemini-2.5-pro"
            rt = req_json("/api/providers/routing", {
                "mode": "role",
                "stages": [{"id": "s1", "name": "高阶分析", "role": "execute", "role_label": "分析", "duty": "用 Gemini Pro 输出", "agent": pinned_aid}],
            })
            sim = req_json("/api/providers/routing/simulate", {"text": "分析季度增长"})
            self.assertEqual(sim["steps"][0]["agent"], pinned_aid)

            with self.store.tx() as db:
                resolved = providers.resolve_active_provider(db, self.store.root, f"{pid}:google/gemini-2.5-pro")
                self.assertEqual(resolved["model"], "google/gemini-2.5-pro")

            # Delete custom connection removes it cleanly
            deleted = req_json("/api/providers/delete", {"id": pid})
            self.assertFalse(any(it["id"] == pid for it in deleted["providers"]["items"]))

    def test_scan_detects_omlx_without_leaking_keys_and_clears_env_hints(self) -> None:
        from workbench import custom_agents, workflow_hub
        fake_home = self.root / "omlx_home"
        omlx_dir = fake_home / ".omlx"
        mlx_models = fake_home / "mlx_models"
        (mlx_models / "Qwen3-8B-4bit").mkdir(parents=True)
        (mlx_models / "Qwen3-8B-4bit" / "config.json").write_text("{}", encoding="utf-8")
        omlx_dir.mkdir(parents=True)
        secret_tok = "omlx-super-secret-do-not-leak-9999"
        (omlx_dir / "settings.json").write_text(json.dumps({
            "server": {"host": "127.0.0.1", "port": 8011},
            "model": {"model_dirs": [str(mlx_models)]},
            "auth": {"api_key": secret_tok, "secret_key": "sec-xyz", "skip_api_key_verification": False},
        }), encoding="utf-8")

        with patch("workbench.custom_agents.Path.home", return_value=fake_home), \
             patch("workbench.custom_agents._resolve_command", side_effect=lambda c: "/fake/bin/hermes" if c == "hermes" else ""), \
             patch("workbench.custom_agents._probe_http_endpoint", return_value=("down", None)):
            with self.store.tx() as db:
                scan = custom_agents.scan_local_agent_candidates(db)
                eco = workflow_hub.discover_local_ecosystem(db, self.store.root)

        self.assertEqual(scan["env_hints"], [])
        hermes_row = next(a for a in scan["agents"] if a["slug"] == "hermes")
        self.assertTrue(hermes_row["installed"])
        self.assertEqual(hermes_row["resolved_bin"], "/fake/bin/hermes")

        omlx_row = next(m for m in scan["local_models"] if m["preset"] == "omlx")
        self.assertTrue(omlx_row["installed"])
        self.assertTrue(omlx_row["auth_required"])
        self.assertFalse(omlx_row["key_optional"])
        self.assertEqual(omlx_row["base_url"], "http://127.0.0.1:8011/v1")
        self.assertIn("Qwen3-8B-4bit", omlx_row["models"])
        # Critical security assertion: NEVER expose oMLX API key or secret key
        dumped = json.dumps(scan, ensure_ascii=False) + json.dumps(eco, ensure_ascii=False)
        self.assertNotIn(secret_tok, dumped)
        self.assertNotIn("sec-xyz", dumped)
        self.assertTrue(any(m["preset"] == "omlx" for m in eco["local_models"]))

    def test_probe_omlx_detects_live_dynamic_port_and_open_chat_endpoint(self) -> None:
        from workbench import custom_agents
        fake_home = self.root / "omlx_dyn_home"
        omlx_dir = fake_home / ".omlx"
        omlx_dir.mkdir(parents=True)
        (omlx_dir / "settings.json").write_text(json.dumps({
            "server": {"host": "127.0.0.1", "port": 8000},
            "auth": {"api_key": "should-never-leak", "skip_api_key_verification": False},
        }), encoding="utf-8")

        def fake_probe(url: str, timeout: float = 1.0):
            if url == "http://127.0.0.1:8001/v1/models":
                return ("ok", {"data": [{"id": "MiniCPM5-15B-A2.5B-MLX"}]})
            return ("down", None)

        with patch("workbench.custom_agents.Path.home", return_value=fake_home), \
             patch("workbench.custom_agents._resolve_command", return_value=""), \
             patch("workbench.custom_agents._find_listening_ports_for_process", return_value=[("127.0.0.1", 8001)]), \
             patch("workbench.custom_agents._probe_http_endpoint", side_effect=fake_probe), \
             patch("workbench.custom_agents._probe_chat_auth_required", return_value=False):
            info = custom_agents._probe_omlx_runtime()

        self.assertIsNotNone(info)
        self.assertTrue(info["running"])
        self.assertEqual(info["base_url"], "http://127.0.0.1:8001/v1")
        self.assertEqual(info["detected_port"], 8001)
        self.assertEqual(info["configured_port"], 8000)
        self.assertEqual(info["models"], ["MiniCPM5-15B-A2.5B-MLX"])
        self.assertFalse(info["auth_required"])
        self.assertTrue(info["key_optional"])
        self.assertNotIn("should-never-leak", json.dumps(info))

    def test_health_check_diagnosis_batch_repair_and_disable_unhealthy(self) -> None:
        # 1. Error diagnosis classification & ANSI/warning cleanup
        d_cursor = custom_agents.diagnose_custom_agent_error(
            "Error: Authentication required. Please run 'agent login' first, or set CURSOR_API_KEY environment variable.",
            {"slug": "cursor_agent", "command": "cursor-agent"},
        )
        self.assertEqual(d_cursor["health_status"], "auth_required")
        self.assertEqual(d_cursor["fix_kind"], "terminal_login")
        self.assertEqual(d_cursor["fix_command"], "cursor-agent login")
        self.assertEqual(d_cursor["env_key_hint"], "CURSOR_API_KEY")

        d_claw = custom_agents.diagnose_custom_agent_error(
            'Config invalid File: ~/.openclaw/openclaw.json Problem: - plugins.entries.clawd-on-desk.hooks: Unrecognized key: "allowConversationAccess" Run: openclaw doctor --fix',
            {"slug": "openclaw", "command": "openclaw"},
        )
        self.assertEqual(d_claw["health_status"], "config_error")
        self.assertEqual(d_claw["fix_kind"], "auto_fix")
        self.assertEqual(d_claw["fix_command"], "openclaw doctor --fix")
        self.assertIn("allowConversationAccess", d_claw["health_summary"])

        d_opencode = custom_agents.diagnose_custom_agent_error(
            "warn: CPU lacks AVX support, strange crashes may occur. Reinstall Bun or use *-baseline build: https://github.com/oven-sh/bun/releases/download/bun-v1.3.5/bun-darwin-x64-baseline.zip\n\x1b[91m\x1b[1mError:\x1b[0m Unauthorized: token authentication failed: credential expired",
            {"slug": "opencode", "command": "opencode"},
        )
        self.assertEqual(d_opencode["health_status"], "auth_required")
        self.assertNotIn("\x1b", d_opencode["last_error"])
        self.assertNotIn("AVX", d_opencode["last_error"])
        self.assertEqual(d_opencode["fix_command"], "opencode auth login")

        d_pi = custom_agents.diagnose_custom_agent_error(
            "AccessDeniedException: Bearer Token has expired",
            {"slug": "pi", "command": "pi"},
        )
        self.assertEqual(d_pi["health_status"], "auth_required")
        self.assertEqual(d_pi["fix_command"], "pi")

        # 2. End-to-end check_all, repair, disable_unhealthy via HTTP
        ok_script = self.root / "ok_agent.py"
        ok_script.write_text("print('OK')\n", encoding="utf-8")
        fail_script = self.root / "fail_auth.py"
        fail_script.write_text("import sys; sys.stderr.write('AccessDeniedException: Bearer Token has expired\\n'); sys.exit(1)\n", encoding="utf-8")
        fixable_flag = self.root / "fixed.flag"
        claw_script = self.root / "fake_claw.py"
        claw_script.write_text(
            f"#!/usr/bin/env python3\nimport sys, pathlib\nf = pathlib.Path({str(fixable_flag)!r})\n"
            "if len(sys.argv) >= 3 and sys.argv[1] == 'doctor' and sys.argv[2] == '--fix':\n"
            "    f.write_text('1'); print('fixed'); sys.exit(0)\n"
            "if f.exists():\n    print('OK'); sys.exit(0)\n"
            "sys.stderr.write('Config invalid Unrecognized key: \"allowConversationAccess\" Run: fake_claw.py doctor --fix\\n'); sys.exit(1)\n",
            encoding="utf-8",
        )
        claw_script.chmod(0o755)

        _, req_json = self._start_http()
        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_json("/api/desktop/session", {})
            req_json("/api/providers/agents/custom", {
                "action": "save", "slug": "hermes_ok", "name": "Hermes Ok",
                "command": sys.executable, "args": [str(ok_script)], "prompt_mode": "stdin",
            })
            req_json("/api/providers/agents/custom", {
                "action": "save", "slug": "pi_expired", "name": "Pi Expired",
                "command": sys.executable, "args": [str(fail_script)], "prompt_mode": "stdin",
            })
            req_json("/api/providers/agents/custom", {
                "action": "save", "slug": "claw_fix", "name": "Claw Fixable",
                "command": str(claw_script), "args": ["agent", "--message", "{prompt}"], "prompt_mode": "arg",
            })

            chk = req_json("/api/providers/agents/custom", {"action": "check_all"})
            self.assertTrue(chk["ok"])
            self.assertEqual(chk["total"], 3)
            self.assertEqual(chk["healthy"], 1)
            self.assertEqual(chk["unhealthy"], 2)
            by_id = {c["id"]: c for c in chk["state"]["providers"]["custom_agents"]}
            self.assertEqual(by_id["cli:hermes_ok"]["health_status"], "healthy")
            self.assertEqual(by_id["cli:pi_expired"]["health_status"], "auth_required")
            self.assertEqual(by_id["cli:claw_fix"]["health_status"], "config_error")
            self.assertEqual(by_id["cli:claw_fix"]["fix_kind"], "auto_fix")

            # One-click auto-fix repairs claw_fix and automatically re-verifies to healthy!
            rep = req_json("/api/providers/agents/custom", {"action": "repair", "id": "cli:claw_fix"})
            self.assertTrue(rep["ok"], rep)
            by_id2 = {c["id"]: c for c in rep["state"]["providers"]["custom_agents"]}
            self.assertEqual(by_id2["cli:claw_fix"]["health_status"], "healthy")
            self.assertEqual(by_id2["cli:claw_fix"]["last_error"], "")

            # Disable unhealthy turns off pi_expired while keeping healthy ones on
            dis = req_json("/api/providers/agents/custom", {"action": "disable_unhealthy"})
            self.assertEqual(dis["disabled_count"], 1)
            by_id3 = {c["id"]: c for c in dis["state"]["providers"]["custom_agents"]}
            self.assertFalse(by_id3["cli:pi_expired"]["enabled"])
            self.assertTrue(by_id3["cli:hermes_ok"]["enabled"])
            self.assertTrue(by_id3["cli:claw_fix"]["enabled"])

            # 3. Built-in CLI health check persists into cli_health and list_cli_agents()
            fake_ok = {
                "ok": True, "ms": 1230, "preview": "OK", "error": "",
                "health_status": "healthy", "health_summary": "",
                "fix_kind": "", "fix_label": "", "fix_command": "", "env_key_hint": "",
            }
            with patch("workbench.custom_agents._probe_builtin_cli", return_value=fake_ok), \
                 patch("workbench.providers._find_cli_binary", side_effect=lambda exe, custom_override="": "/usr/local/bin/codex" if exe == "codex" else None):
                b_res = req_json("/api/providers/agents/custom", {"action": "test", "id": "codex"})
            self.assertTrue(b_res["ok"])
            codex_item = next(c for c in b_res["state"]["providers"]["cli_agents"] if c["id"] == "codex")
            self.assertEqual(codex_item["health_status"], "healthy")
            self.assertEqual(codex_item["last_latency_ms"], 1230)

    def test_codex_binary_prefers_newer_semver_and_isolated_probe_home(self) -> None:
        # 1. Model catalog / stale CLI version diagnosis
        d_model = custom_agents.diagnose_custom_agent_error(
            'ERROR: {"type":"error","status":400,"error":{"type":"invalid_request_error","message":"The \'gpt-6.2-sol\' model is not supported when using Codex with a ChatGPT account.","code":"model_not_found","subreason":"model_not_in_accessible_catalog"}}',
            {"slug": "codex", "command": "codex"},
        )
        self.assertEqual(d_model["health_status"], "config_error")
        self.assertEqual(d_model["fix_kind"], "copy_cmd")
        self.assertIn("@openai/codex@latest", d_model["fix_command"])

        # 2. Isolated CODEX_HOME strips mcp_servers/hooks/plugins while preserving auth.json & model
        fake_src_home = self.root / "fake_codex_home"
        fake_src_home.mkdir()
        (fake_src_home / "auth.json").write_text('{"auth_mode":"chatgpt"}', encoding="utf-8")
        (fake_src_home / "config.toml").write_text(
            'model = "gpt-6.2-sol"\n'
            'model_provider = "openai"\n'
            'model_reasoning_effort = "high"\n'
            '[mcp_servers.slow_remote]\nurl = "https://example.invalid/mcp"\n'
            '[hooks]\nSessionStart = ["sleep 30"]\n',
            encoding="utf-8",
        )
        probe_base = self.root / "probe_base"
        probe_base.mkdir()
        with patch.dict(os.environ, {"CODEX_HOME": str(fake_src_home)}):
            ph = Path(custom_agents._prepare_codex_probe_home(str(probe_base)))
        self.assertTrue((ph / "auth.json").exists())
        cfg_txt = (ph / "config.toml").read_text(encoding="utf-8")
        self.assertIn('model = "gpt-6.2-sol"', cfg_txt)
        self.assertIn('model_reasoning_effort = "low"', cfg_txt)
        self.assertNotIn("mcp_servers", cfg_txt)
        self.assertNotIn("hooks", cfg_txt)

        # 3. _find_cli_binary("codex") picks newest semver candidate over older PATH binary
        old_bin = self.root / "old_codex"
        new_bin = self.root / "new_codex"
        old_bin.write_text("#!/bin/sh\necho codex-cli 0.141.0\n", encoding="utf-8")
        new_bin.write_text("#!/bin/sh\necho codex-cli 0.171.0-alpha.13.2\n", encoding="utf-8")
        old_bin.chmod(0o755)
        new_bin.chmod(0o755)
        providers._CLI_VERSION_CACHE.clear()
        with patch("shutil.which", return_value=str(old_bin)), \
             patch.object(providers, "_cli_fallback_dirs", return_value=[]), \
             patch.object(providers, "_CODEX_APP_BUNDLE_BINS", (new_bin,)):
            chosen = providers._find_cli_binary("codex")
            self.assertEqual(chosen, str(new_bin))
            # Explicit override still wins unconditionally
            self.assertEqual(providers._find_cli_binary("codex", str(old_bin)), str(old_bin))

    def test_delete_custom_agent_not_blocked_by_inflight_health_probe(self) -> None:
        echo_script = self.root / "echo_agent.py"
        echo_script.write_text("print('OK')\n", encoding="utf-8")
        _, req_json = self._start_http()

        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_json("/api/desktop/session", {})
            req_json("/api/providers/agents/custom", {
                "action": "save", "slug": "slow_probe", "name": "Slow Probe",
                "command": sys.executable, "args": [str(echo_script)], "prompt_mode": "stdin",
            })
            req_json("/api/providers/agents/custom", {
                "action": "save", "slug": "victim_agent", "name": "Victim Agent",
                "command": sys.executable, "args": [str(echo_script)], "prompt_mode": "stdin",
            })

            entered_lock = threading.Lock()
            entered_ids: set[str] = set()
            both_entered = threading.Event()
            release_probes = threading.Event()

            def _blocking_probe(manifest: dict, timeout: int = 15) -> dict:
                aid = str(manifest.get("id") or "")
                with entered_lock:
                    entered_ids.add(aid)
                    if len(entered_ids) >= 2:
                        both_entered.set()
                release_probes.wait(timeout=4.0)
                return {
                    "ok": True, "ms": 320, "preview": "OK", "error": "",
                    "health_status": "healthy", "health_summary": "",
                    "fix_kind": "", "fix_label": "", "fix_command": "", "env_key_hint": "",
                }

            probe_results: dict[str, dict] = {}
            probe_errors: list[Exception] = []

            def _run_test(aid: str) -> None:
                try:
                    probe_results[aid] = req_json("/api/providers/agents/custom", {"action": "test", "id": aid})
                except Exception as exc:
                    probe_errors.append(exc)

            with patch("workbench.custom_agents._probe_single_manifest", side_effect=_blocking_probe):
                t1 = threading.Thread(target=_run_test, args=("cli:slow_probe",))
                t2 = threading.Thread(target=_run_test, args=("cli:victim_agent",))
                t1.start()
                t2.start()
                self.assertTrue(both_entered.wait(timeout=3.0), "two concurrent probes should enter simultaneously without DB lock serialization")

                t_del0 = time.monotonic()
                del_res = req_json("/api/providers/agents/custom", {"action": "delete", "id": "cli:victim_agent"})
                del_elapsed = time.monotonic() - t_del0
                self.assertTrue(del_res["ok"])
                self.assertLess(del_elapsed, 1.5, f"delete blocked by in-flight probes: {del_elapsed:.2f}s")
                rem_ids = [c["id"] for c in del_res["state"]["providers"]["custom_agents"]]
                self.assertNotIn("cli:victim_agent", rem_ids)
                self.assertIn("cli:slow_probe", rem_ids)

                release_probes.set()
                t1.join(timeout=4.0)
                t2.join(timeout=4.0)

            self.assertEqual(probe_errors, [])
            final_state = req_json("/api/state")
            final_by_id = {c["id"]: c for c in final_state["providers"]["custom_agents"]}
            self.assertNotIn("cli:victim_agent", final_by_id, "in-flight probe must not resurrect deleted custom agent")
            self.assertIn("cli:slow_probe", final_by_id)
            self.assertEqual(final_by_id["cli:slow_probe"]["health_status"], "healthy")

    def test_infer_custom_cli_from_keyword_preset_and_help(self) -> None:
        fake_bin_dir = self.root / "fake_bin"
        fake_bin_dir.mkdir()

        # 1. Custom CLI exposing --prompt in --help
        mybot = fake_bin_dir / "mybot"
        mybot.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then echo 'mybot 2.4.1'; exit 0; fi\n"
            "if [ \"$1\" = \"--help\" ]; then echo 'Usage: mybot --prompt <text> --image <path>'; exit 0; fi\n"
            "echo OK\n",
            encoding="utf-8",
        )
        mybot.chmod(0o755)

        # 2. Custom CLI exposing --message-file in --help (file prompt mode)
        filebot = fake_bin_dir / "filebot"
        filebot.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"--version\" ]; then echo 'filebot 0.9.0'; exit 0; fi\n"
            "if [ \"$1\" = \"--help\" ]; then echo 'Usage: filebot --message-file <path>'; exit 0; fi\n"
            "echo OK\n",
            encoding="utf-8",
        )
        filebot.chmod(0o755)

        _, req_json = self._start_http()
        with patch("workbench.server.desktop.owner_browser", return_value=True), \
             patch.dict(os.environ, {"PATH": f"{fake_bin_dir}{os.pathsep}{os.environ.get('PATH', '')}"}):
            req_json("/api/desktop/session", {})

            # Preset exact match
            res_aider = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "aider"})
            self.assertTrue(res_aider["ok"])
            self.assertEqual(res_aider["matched_source"], "preset")
            self.assertEqual(res_aider["draft"]["slug"], "aider")
            self.assertEqual(res_aider["draft"]["command"], "aider")
            self.assertEqual(res_aider["draft"]["prompt_mode"], "file")
            self.assertIn("{prompt_file}", res_aider["draft"]["args"])

            # Preset fuzzy match ("cursor" -> cursor_agent)
            res_cursor = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "cursor"})
            self.assertTrue(res_cursor["ok"])
            self.assertEqual(res_cursor["matched_source"], "preset")
            self.assertEqual(res_cursor["draft"]["slug"], "cursor_agent")

            # Custom CLI --help parsing (--prompt + vision capability)
            res_mybot = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "mybot"})
            self.assertTrue(res_mybot["ok"])
            self.assertTrue(res_mybot["installed"])
            self.assertEqual(res_mybot["matched_source"], "help_parsed")
            self.assertEqual(res_mybot["draft"]["slug"], "mybot")
            self.assertEqual(res_mybot["draft"]["command"], "mybot")
            self.assertEqual(res_mybot["draft"]["prompt_mode"], "arg")
            self.assertEqual(res_mybot["draft"]["args"], ["--prompt", "{prompt}"])
            self.assertIn("vision", res_mybot["draft"]["capabilities"])
            self.assertIn("2.4.1", res_mybot["version"])
            self.assertEqual(Path(res_mybot["resolved_bin"]).resolve(), mybot.resolve())

            # Custom CLI --help parsing (--message-file -> file mode)
            res_filebot = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "filebot"})
            self.assertTrue(res_filebot["ok"])
            self.assertTrue(res_filebot["installed"])
            self.assertEqual(res_filebot["matched_source"], "help_parsed")
            self.assertEqual(res_filebot["draft"]["prompt_mode"], "file")
            self.assertEqual(res_filebot["draft"]["args"], ["--message-file", "{prompt_file}"])

            # Prefix search in PATH ("myb" finds "mybot")
            res_prefix = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "myb"})
            self.assertTrue(res_prefix["ok"])
            self.assertTrue(res_prefix["installed"])
            self.assertEqual(res_prefix["draft"]["command"], "mybot")

            # Save inferred draft directly -> marks already_added on next infer
            d = res_mybot["draft"]
            saved = req_json("/api/providers/agents/custom", {
                "action": "save",
                "slug": d["slug"],
                "name": d["name"],
                "command": d["command"],
                "args": d["args"],
                "prompt_mode": d["prompt_mode"],
                "capabilities": d["capabilities"],
                "description": d["description"],
                "source": "manual",
                "enabled": True,
            })
            self.assertTrue(saved["ok"])
            res_again = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "mybot"})
            self.assertTrue(res_again["already_added"])

            # Non-existent CLI -> not_found draft
            res_missing = req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "totally_nonexistent_cli_xyz99"})
            self.assertTrue(res_missing["ok"])
            self.assertFalse(res_missing["installed"])
            self.assertEqual(res_missing["matched_source"], "not_found")
            self.assertEqual(res_missing["draft"]["command"], "totally_nonexistent_cli_xyz99")

            # Shell metacharacters rejected with 400
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                req_json("/api/providers/agents/custom", {"action": "infer", "keyword": "aider; rm -rf /"})
            self.assertEqual(ctx.exception.code, 400)

    def test_custom_cli_model_capabilities_parsers_and_arg_injection(self):
        from workbench import custom_agents

        pi_out = (
            "provider        model                              context  max-out  thinking  images\n"
            "anthropic       claude-sonnet-4-6                  1M       64K      yes       yes\n"
            "amazon-bedrock  amazon.nova-micro-v1:0             128K     4K       no        no\n"
        )
        pi_models = custom_agents.parse_pi_models_output(pi_out)
        self.assertEqual(len(pi_models), 2)
        self.assertEqual(pi_models[0]["id"], "anthropic/claude-sonnet-4-6")
        self.assertIn("high", pi_models[0].get("efforts", []))
        self.assertNotIn("efforts", pi_models[1])

        oc_models = custom_agents.parse_opencode_models_output("opencode/big-pickle\nanthropic/claude-sonnet-4-6\n")
        self.assertEqual([m["id"] for m in oc_models], ["opencode/big-pickle", "anthropic/claude-sonnet-4-6"])

        cur_models = custom_agents.parse_cursor_models_output("sonnet-4-thinking - Claude 4 Sonnet Thinking\ngpt-5 (default)\n")
        self.assertEqual([m["id"] for m in cur_models], ["sonnet-4-thinking", "gpt-5"])

        # Capability detection for known ecosystem CLIs
        cur_caps = custom_agents.detect_custom_cli_model_capabilities({"slug": "cursor_agent", "command": "cursor-agent"})
        self.assertTrue(cur_caps["model"])
        self.assertIn("fast", cur_caps["speeds"])
        self.assertIn("high", cur_caps["efforts"])
        self.assertIn("1m", cur_caps["context_windows"])

        pi_caps = custom_agents.detect_custom_cli_model_capabilities({"slug": "pi", "command": "pi"})
        self.assertTrue(pi_caps["model"])
        self.assertIn("xhigh", pi_caps["efforts"])

        # Argument injection for model/effort/speed/context_window (plus automatic --trust for cursor_agent)
        self.assertEqual(
            custom_agents._inject_custom_cli_model_args(
                {"slug": "cursor_agent"}, ["-p", "{prompt}"],
                {"model": "claude-opus-4-8", "effort": "high", "speed": "fast", "context_window": "1m"},
            ),
            ["--model", "claude-opus-4-8[context=1m,effort=high,fast=true]", "-p", "--trust", "{prompt}"],
        )
        self.assertEqual(
            custom_agents._inject_custom_cli_model_args(
                {"slug": "cursor_agent"}, ["-p", "{prompt}"], None,
            ),
            ["-p", "--trust", "{prompt}"],
        )
        self.assertEqual(
            custom_agents._inject_custom_cli_model_args(
                {"slug": "pi"}, ["-p", "{prompt}"],
                {"model": "anthropic/claude-sonnet-4-6", "effort": "high"},
            ),
            ["--model", "anthropic/claude-sonnet-4-6", "--thinking", "high", "-p", "{prompt}"],
        )
        self.assertEqual(
            custom_agents._inject_custom_cli_model_args(
                {"slug": "opencode"}, ["run", "{prompt}"],
                {"model": "opencode/big-pickle"},
            ),
            ["run", "-m", "opencode/big-pickle", "{prompt}"],
        )
        self.assertEqual(
            custom_agents._inject_custom_cli_model_args(
                {"slug": "hermes"}, ["-z", "{prompt}"],
                {"model": "deepseek-chat"},
            ),
            ["-m", "deepseek-chat", "-z", "{prompt}"],
        )
        self.assertEqual(
            custom_agents._inject_custom_cli_model_args(
                {"slug": "openclaw"}, ["agent", "--message", "{prompt}"],
                {"effort": "medium"},
            ),
            ["agent", "--thinking", "medium", "--message", "{prompt}"],
        )

    def test_cli_discovery_needs_only_an_executable_and_identifies_cursor_alias(self):
        branded = self.root / "cursor-agent" / "agent"
        branded.parent.mkdir()
        branded.touch(mode=0o755)
        alias = self.root / "agent"
        alias.symlink_to(branded)
        commands = {"agent": str(alias), "kiro-cli": "/fixture/kiro-cli"}
        with patch.object(custom_agents, "_resolve_command", side_effect=lambda cmd: commands.get(cmd, "")), patch(
            "workbench.custom_agents.subprocess.run", side_effect=AssertionError("Discovery ran a command")
        ):
            found = {p["slug"]: p["command"] for p in custom_agents.discover_cli_presets() if p["installed"]}
            self.assertEqual(found, {"cursor_agent": "agent", "kiro": "kiro-cli"})
            commands["agent"] = "/fixture/unrelated/agent"
            self.assertFalse(next(p for p in custom_agents.discover_cli_presets() if p["slug"] == "cursor_agent")["installed"])

    def test_auto_discovery_preserves_disabled_and_pending_presets(self):
        from workbench.store import Problem

        with patch.object(providers, "_find_cli_binary", return_value=None), patch.object(
            custom_agents, "_resolve_command", side_effect=lambda c: f"/fixture/{c}" if c in {"pi", "hermes", "amp"} else ""
        ), self.store.tx() as db:
            custom_agents.save_custom_agent(db, {"slug": "hermes", "command": "hermes", "enabled": False})
            custom_agents.save_custom_agent(db, {"slug": "pi", "command": "pi"}, force_pending=True)
            state = providers.update_onboarding_state(db, self.store.root, {"auto_bootstrap": True})
            self.assertEqual(state["auto_enabled_clis"], ["cli:amp"])
            self.assertFalse(state["requires_agent_setup"])
            with self.assertRaises(Problem):
                providers.save_cli_settings(db, self.store.root, {"detected_presets": ["hermes", "pi"]})
            enabled = providers.list_providers(db, self.store.root)["enabled_custom_agents"]
            self.assertEqual(enabled, ["cli:amp"])

    def test_clean_agent_names_and_legacy_suffix_normalization(self):
        from workbench import custom_agents

        for spec in custom_agents.KNOWN_CLI_PROBES:
            self.assertFalse(
                spec["name"].endswith((" CLI", " Agent")),
                f"Preset {spec['slug']} should not carry redundant CLI/Agent suffix: {spec['name']}",
            )

        legacy_cases = [
            ("cursor_agent", "Cursor Agent CLI", "cursor-agent", "Cursor"),
            ("hermes", "Hermes Agent", "hermes", "Hermes"),
            ("openclaw", "OpenClaw CLI", "openclaw", "OpenClaw"),
            ("opencode", "OpenCode CLI", "opencode", "OpenCode"),
            ("pi", "Pi Coding Agent", "pi", "Pi Coding"),
        ]
        for slug, old_name, cmd, expected in legacy_cases:
            norm = custom_agents.normalize_custom_agent({"slug": slug, "name": old_name, "command": cmd})
            self.assertEqual(norm["name"], expected)

        # Custom user alias must remain untouched
        custom_alias = custom_agents.normalize_custom_agent(
            {"slug": "cursor_agent", "name": "主力前端 Cursor", "command": "cursor-agent"}
        )
        self.assertEqual(custom_alias["name"], "主力前端 Cursor")
        self.assertEqual(custom_agents._human_cli_name("cursor-agent"), "Cursor")
        self.assertEqual(custom_agents._human_cli_name("mybot-cli"), "Mybot")

    def test_cursor_agent_status_probe_syncs_health_and_models(self) -> None:
        fake_cursor = self.root / "cursor-agent"
        fake_cursor.write_text(
            "#!/bin/sh\n"
            "if [ \"$1\" = \"status\" ]; then echo '✓ Logged in as dev@example.com'; exit 0; fi\n"
            "if [ \"$1\" = \"--list-models\" ]; then printf 'Available models\\n\\ngpt-5.2 - GPT-5.2\\ncomposer-2.5 - Composer 2.5\\n'; exit 0; fi\n"
            "echo OK\n",
            encoding="utf-8",
        )
        fake_cursor.chmod(0o755)
        _, req_json = self._start_http()
        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req_json("/api/desktop/session", {})
            req_json("/api/providers/agents/custom", {
                "action": "save",
                "slug": "cursor_agent",
                "name": "Cursor",
                "command": str(fake_cursor),
                "args": ["-p", "{prompt}"],
                "prompt_mode": "arg",
            })
            res = req_json("/api/providers/agents/custom", {"action": "test", "id": "cli:cursor_agent"})
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["health_status"], "healthy")
            cur_item = next(c for c in res["state"]["providers"]["custom_agents"] if c["id"] == "cli:cursor_agent")
            self.assertEqual(cur_item["health_status"], "healthy")
            self.assertEqual([m["id"] for m in cur_item["models"]], ["gpt-5.2", "composer-2.5"])

            cli_saved = req_json("/api/providers/cli", {
                "agent": "cli:cursor_agent",
                "model": "composer-2.5",
                "effort": "high",
            })
            cur_after = next(c for c in cli_saved["state"]["providers"]["custom_agents"] if c["id"] == "cli:cursor_agent")
            self.assertEqual(cur_after["model"], "composer-2.5")
            self.assertEqual(cur_after["effort"], "high")
            from workbench import agents
            resolved_p = agents._resolve_runner_params("cli:cursor_agent", {})
            self.assertEqual(resolved_p["model"], "composer-2.5")
            self.assertEqual(resolved_p["effort"], "high")

    def test_cursor_agent_workspace_trust_and_readonly_flags(self) -> None:
        from workbench import custom_agents

        echo_cursor = self.root / "cursor-echo"
        echo_cursor.write_text("#!/bin/sh\necho \"$@\"\n", encoding="utf-8")
        echo_cursor.chmod(0o755)
        manifest = {
            "id": "cli:cursor_agent",
            "slug": "cursor_agent",
            "name": "Cursor",
            "command": str(echo_cursor),
            "args": ["-p", "{prompt}"],
            "prompt_mode": "arg",
        }
        out_full = custom_agents.run_custom_cli_agent(
            manifest, "hi", self.root, trust_workspace=True, readonly=False
        )
        self.assertEqual(out_full.strip(), "-p --trust hi")
        out_ro = custom_agents.run_custom_cli_agent(
            manifest, "hi", self.root, trust_workspace=True, readonly=True
        )
        self.assertEqual(out_ro.strip(), "--mode ask -p --trust hi")

        diag = custom_agents.diagnose_custom_agent_error(
            "Cursor 执行失败 (1): Workspace Trust Required\nDo you trust the contents of this directory?",
            manifest,
        )
        self.assertEqual(diag["health_status"], "config_error")
        self.assertIn("信任", diag["health_summary"])

    def test_unified_custom_cli_default_model_params_and_runner_inheritance(self) -> None:
        from workbench import agents as wb_agents, custom_agents, providers

        fake_home = self.root / "fake_home"
        hermes_dir = fake_home / ".hermes"
        hermes_dir.mkdir(parents=True)
        (hermes_dir / "config.yaml").write_text(
            "model:\n  provider: custom\n  model: Qwen3.6-35B-A3B-4bit\ncustom_providers:\n  - model: deepseek-chat\n",
            encoding="utf-8",
        )
        fake_hermes = self.root / "hermes"
        fake_hermes.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        fake_hermes.chmod(0o755)

        with patch("workbench.custom_agents.Path.home", return_value=fake_home), \
             patch("workbench.custom_agents._resolve_command", return_value=str(fake_hermes)):
            with self.store.tx() as db:
                custom_agents.save_custom_agent(
                    db,
                    {
                        "slug": "hermes",
                        "name": "Hermes",
                        "command": str(fake_hermes),
                        "args": ["chat", "-q", "{prompt}"],
                        "prompt_mode": "arg",
                        "enabled": True,
                    },
                )
                prov0 = providers.list_providers(db, self.store.root)
                h0 = next(x for x in prov0["custom_agents"] if x["id"] == "cli:hermes")
                self.assertEqual(h0["local_default_model"], "Qwen3.6-35B-A3B-4bit")
                self.assertEqual(h0["model"], "")
                self.assertEqual(h0["capabilities"], h0["model_capabilities"])
                self.assertTrue(h0["supports_model_select"])

                # Save default model + effort via unified /api/providers/cli storage
                prov1 = providers.save_cli_settings(
                    db,
                    self.store.root,
                    {"agent": "cli:hermes", "model": "deepseek-chat", "effort": "high"},
                )
                h1 = next(x for x in prov1["custom_agents"] if x["id"] == "cli:hermes")
                self.assertEqual(h1["model"], "deepseek-chat")
                self.assertEqual(h1["effort"], "high")

                # Batch params dict also accepts cli:* agents
                prov2 = providers.save_cli_settings(
                    db,
                    self.store.root,
                    {"params": {"cli:hermes": {"effort": "low"}}},
                )
                h2 = next(x for x in prov2["custom_agents"] if x["id"] == "cli:hermes")
                self.assertEqual(h2["model"], "deepseek-chat")
                self.assertEqual(h2["effort"], "low")

            # Runtime _resolve_runner_params inherits saved cli:hermes defaults and respects per-task override
            resolved_default = wb_agents._resolve_runner_params("cli:hermes", {})
            self.assertEqual(resolved_default["model"], "deepseek-chat")
            self.assertEqual(resolved_default["effort"], "low")

            resolved_override = wb_agents._resolve_runner_params(
                "cli:hermes",
                {"model_params": {"model": "Qwen3.6-35B-A3B-4bit", "effort": "high"}},
            )
            self.assertEqual(resolved_override["model"], "Qwen3.6-35B-A3B-4bit")
            self.assertEqual(resolved_override["effort"], "high")

    def test_infer_custom_cli_recognizes_builtin_engines_without_help_scraping(self):
        with patch("workbench.providers._find_cli_binary", side_effect=lambda c: f"/opt/homebrew/bin/{c}" if c in ("codex", "claude") else None):
            res_codex = custom_agents.infer_custom_cli_unlocked("codex")
            self.assertTrue(res_codex["is_builtin"])
            self.assertEqual(res_codex["builtin_id"], "codex")
            self.assertEqual(res_codex["matched_source"], "builtin_native")
            self.assertTrue(res_codex["installed"])
            self.assertEqual(res_codex["draft"]["args"], [])

            res_claude = custom_agents.infer_custom_cli_unlocked("/opt/homebrew/bin/claude")
            self.assertTrue(res_claude["is_builtin"])
            self.assertEqual(res_claude["builtin_id"], "claude")
            self.assertEqual(res_claude["matched_source"], "builtin_native")

    def test_opencode_desktop_cli_resolution(self) -> None:
        custom_agents.clear_runtime_caches()
        fake_home = self.root / "oc_home"
        legacy_bin = fake_home / ".opencode" / "bin" / "opencode"
        legacy_bin.parent.mkdir(parents=True)
        legacy_bin.write_text("#!/bin/sh\necho 1.1.26\n", encoding="utf-8")
        legacy_bin.chmod(0o755)

        desk_root = fake_home / "Library" / "Application Support" / "ai.opencode.desktop" / "cli"
        cli_24 = desk_root / "2.4.0-arm64" / "opencode-cli"
        cli_25 = desk_root / "2.5.1-arm64" / "opencode-cli"
        for p in (cli_24, cli_25):
            p.parent.mkdir(parents=True)
            p.write_text("#!/bin/sh\necho 2.5.1\n", encoding="utf-8")
            p.chmod(0o755)

        custom_bin = self.root / "custom_path" / "opencode"
        custom_bin.parent.mkdir(parents=True)
        custom_bin.write_text("#!/bin/sh\necho custom\n", encoding="utf-8")
        custom_bin.chmod(0o755)

        with patch("workbench.custom_agents.Path.home", return_value=fake_home):
            # 1. Desktop-only (not on PATH)
            with patch("workbench.custom_agents.shutil.which", return_value=None):
                self.assertEqual(custom_agents._resolve_command_uncached("opencode"), str(cli_25))

            # 2. Legacy ~/.opencode/bin/opencode on PATH upgrades to Desktop v2
            with patch("workbench.custom_agents.shutil.which", return_value=str(legacy_bin)):
                self.assertEqual(custom_agents._resolve_command_uncached("opencode"), str(cli_25))

            # 3. Custom PATH binary outside ~/.opencode/bin is preserved
            with patch("workbench.custom_agents.shutil.which", return_value=str(custom_bin)):
                self.assertEqual(custom_agents._resolve_command_uncached("opencode"), str(custom_bin))

    def test_opencode_models_parser_balances_large_catalog(self) -> None:
        lines: list[str] = []
        # 170 amazon-bedrock models: regional first alphabetically, then unprefixed/global
        for i in range(120):
            lines.append(f"amazon-bedrock/eu.model-{i:03d}")
        for i in range(50):
            prefix = "global." if i % 2 == 0 else ""
            lines.append(f"amazon-bedrock/{prefix}base-model-{i:03d}")
        expected_ds = ["deepseek/deepseek-flash", "deepseek/deepseek-v4-pro"]
        expected_gg = ["google/gemini-3-flash-preview", "google/gemini-4-neon"]
        expected_oc = ["opencode/big-pickle", "opencode/deepseek-v4.1-flash-free"]
        lines.extend(expected_ds)
        lines.extend(expected_gg)
        lines.extend(expected_oc)
        for i in range(100):
            lines.append(f"huggingface/org/model-{i:03d}")

        parsed = custom_agents.parse_opencode_models_output("\n".join(lines))
        ids = [m["id"] for m in parsed]
        self.assertLessEqual(len(ids), 80)
        for mid in (*expected_ds, *expected_gg, *expected_oc):
            self.assertIn(mid, ids)
        bedrock_ids = [mid for mid in ids if mid.startswith("amazon-bedrock/")]
        self.assertTrue(bedrock_ids)
        self.assertFalse(any(mid.startswith("amazon-bedrock/eu.") for mid in bedrock_ids[:50]))

    def test_opencode_and_pi_error_diagnosis_signals(self) -> None:
        d_google = custom_agents.diagnose_custom_agent_error(
            "Error: Google Generative AI API key is missing. Pass it using the 'apiKey' parameter or the GOOGLE_GENERATIVE_AI_API_KEY environment variable.",
            {"slug": "opencode", "command": "opencode"},
        )
        self.assertEqual(d_google["health_status"], "auth_required")
        self.assertEqual(d_google["fix_kind"], "terminal_login")
        self.assertEqual(d_google["fix_command"], "opencode auth login")
        self.assertEqual(d_google["env_key_hint"], "GOOGLE_GENERATIVE_AI_API_KEY")

        d_pi = custom_agents.diagnose_custom_agent_error(
            "Pi Coding 执行失败 (1): No API key found for the selected model. Use /login to log into a provider",
            {"slug": "pi", "command": "pi"},
        )
        self.assertEqual(d_pi["health_status"], "auth_required")
        self.assertEqual(d_pi["fix_kind"], "terminal_login")
        self.assertEqual(d_pi["fix_command"], "pi")

        d_model = custom_agents.diagnose_custom_agent_error(
            '{"type":"error","error":{"type":"provider.no-route","message":"Model unavailable: deepseek/deepseek-chat"}}',
            {"slug": "opencode", "command": "opencode"},
        )
        self.assertEqual(d_model["health_status"], "config_error")

        d_free = custom_agents.diagnose_custom_agent_error(
            'FreeUsageLimitError: Free usage limit reached.',
            {"slug": "opencode", "command": "opencode"},
        )
        self.assertEqual(d_free["health_status"], "config_error")
        self.assertEqual(d_free["fix_kind"], "terminal_login")
        self.assertEqual(d_free["fix_command"], "opencode auth login")

    def test_opencode_v2_runner_probe_json_and_cache_invalidation(self) -> None:
        from workbench.store import Problem

        custom_agents.clear_runtime_caches()
        custom_agents._CUSTOM_CLI_MODELS_CACHE.clear()
        oc_v2 = self.root / "opencode-v2"
        args_log = self.root / "oc_v2_args.log"
        oc_v2.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, pathlib, sys\n"
            f"args = sys.argv[1:]\n"
            f"if args == ['run', '--help']:\n"
            f"    print('USAGE\\n  opencode run [flags] [<message...>]\\nFLAGS\\n  --archived\\n  --auto\\n  --agent string\\n  --format choice (choices: default, json)\\n  --model, -m string format provider/model#variant')\n"
            f"    sys.exit(0)\n"
            f"if args == ['models']:\n"
            f"    print('deepseek/deepseek-flash\\ngoogle/gemini-4-neon\\nopencode/big-pickle')\n"
            f"    sys.exit(0)\n"
            f"pathlib.Path({str(args_log)!r}).write_text(json.dumps(args), encoding='utf-8')\n"
            f"if 'fail-json' in args:\n"
            f"    print(json.dumps({{'type': 'error', 'error': {{'type': 'provider.no-route', 'message': 'Model unavailable: bad/model'}}}}))\n"
            f"    sys.exit(1)\n"
            f"print(json.dumps({{'type': 'step_start', 'sessionID': 'ses_1'}}))\n"
            f"print(json.dumps({{'type': 'text', 'part': {{'type': 'text', 'text': 'OK_V2'}}}}))\n"
            f"print(json.dumps({{'type': 'step_finish', 'part': {{'reason': 'stop'}}}}))\n",
            encoding="utf-8",
        )
        oc_v2.chmod(0o755)

        manifest = {
            "id": "cli:opencode",
            "slug": "opencode",
            "name": "OpenCode",
            "command": str(oc_v2),
            "args": ["run", "{prompt}"],
            "prompt_mode": "arg",
            "model": "deepseek/deepseek-flash",
            "effort": "high",
        }

        out_full = custom_agents.run_custom_cli_agent(
            manifest,
            "hello",
            self.root,
            model_params={"model": "deepseek/deepseek-v4-pro", "effort": "high"},
            trust_workspace=True,
            readonly=False,
        )
        self.assertEqual(out_full, "OK_V2")
        recorded_full = json.loads(args_log.read_text(encoding="utf-8"))
        self.assertIn("--auto", recorded_full)
        self.assertIn("--format", recorded_full)
        self.assertIn("json", recorded_full)
        self.assertNotIn("--archived", recorded_full)
        self.assertIn("-m", recorded_full)
        self.assertIn("deepseek/deepseek-v4-pro#high", recorded_full)

        # Non-zero exit with stdout JSON error event must raise Problem
        with self.assertRaises(Problem) as err_ctx:
            custom_agents.run_custom_cli_agent(
                manifest, "fail-json", self.root, trust_workspace=True, readonly=False
            )
        self.assertIn("Model unavailable", str(err_ctx.exception))

        # Probe propagates manifest model/effort, uses --archived --agent plan --format json, and returns discovered models
        probe = custom_agents._probe_single_manifest(manifest, timeout=10)
        self.assertTrue(probe["ok"], probe)
        self.assertEqual(probe["preview"], "OK_V2")
        self.assertEqual(probe["resolved_bin"], str(oc_v2))
        self.assertEqual(
            [m["id"] for m in probe.get("discovered_models", [])],
            ["deepseek/deepseek-flash", "google/gemini-4-neon", "opencode/big-pickle"],
        )
        recorded_probe = json.loads(args_log.read_text(encoding="utf-8"))
        self.assertIn("--archived", recorded_probe)
        self.assertIn("--agent", recorded_probe)
        self.assertIn("plan", recorded_probe)
        self.assertIn("deepseek/deepseek-flash#high", recorded_probe)

        # Stale persisted cli_models_cache from old binary path is invalidated when exe changes
        with self.store.tx() as db:
            providers._save_persisted_cli_models(
                db, "cli:opencode", [{"id": "old/stale-model", "label": "stale-model (old)"}], exe="/tmp/old-opencode"
            )
            custom_agents._CUSTOM_CLI_MODELS_CACHE.clear()
            refreshed = custom_agents.discover_custom_cli_models(
                {"id": "cli:opencode", "slug": "opencode", "command": str(oc_v2), "resolved_bin": str(oc_v2)},
                force_refresh=False,
                db=db,
            )
            self.assertEqual(
                [m["id"] for m in refreshed],
                ["deepseek/deepseek-flash", "google/gemini-4-neon", "opencode/big-pickle"],
            )

    def test_opencode_v1_flags_and_variant_fallback(self) -> None:
        custom_agents.clear_runtime_caches()
        oc_v1 = self.root / "opencode-v1"
        args_log = self.root / "oc_v1_args.log"
        oc_v1.write_text(
            f"#!/usr/bin/env python3\n"
            f"import json, pathlib, sys\n"
            f"args = sys.argv[1:]\n"
            f"if args == ['run', '--help']:\n"
            f"    print('opencode run [message..]\\nOptions:\\n  -m, --model model to use in the format of provider/model\\n  --variant model variant (e.g., high, max)')\n"
            f"    sys.exit(0)\n"
            f"pathlib.Path({str(args_log)!r}).write_text(json.dumps(args), encoding='utf-8')\n"
            f"print('OK_V1')\n",
            encoding="utf-8",
        )
        oc_v1.chmod(0o755)
        manifest = {
            "id": "cli:opencode",
            "slug": "opencode",
            "name": "OpenCode",
            "command": str(oc_v1),
            "args": ["run", "{prompt}"],
            "prompt_mode": "arg",
        }
        out = custom_agents.run_custom_cli_agent(
            manifest,
            "hello",
            self.root,
            model_params={"model": "deepseek/deepseek-flash", "effort": "high"},
            trust_workspace=True,
            readonly=False,
            ephemeral=True,
        )
        self.assertEqual(out, "OK_V1")
        recorded = json.loads(args_log.read_text(encoding="utf-8"))
        self.assertNotIn("--auto", recorded)
        self.assertNotIn("--archived", recorded)
        self.assertEqual(recorded, ["run", "-m", "deepseek/deepseek-flash", "--variant", "high", "hello"])


if __name__ == "__main__":
    unittest.main()
