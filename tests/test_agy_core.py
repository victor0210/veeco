"""Regression & contract tests for the default Google Antigravity SDK Agent Core."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

from workbench import agent_core, agents, agy_core, providers
from workbench.store import Problem, Store, confirm, create_candidate


class AgyCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_core_status_and_env_toggle(self) -> None:
        with patch("workbench.agy_core.sdk_available", return_value=True), \
             patch("workbench.agy_core.sdk_version", return_value="0.1.24"):
            with patch.dict(os.environ, {"APLIOT_AGY_CORE": ""}, clear=False):
                st = agy_core.core_status()
                self.assertEqual(st["engine"], "google-antigravity")
                self.assertEqual(st["label"], "Antigravity Agent Core")
                self.assertTrue(st["available"])
                self.assertTrue(st["enabled"])
                self.assertEqual(st["version"], "0.1.24")
                self.assertTrue(agy_core.is_enabled())

            for off_val in ("0", "false", "off", "disabled", "direct"):
                with patch.dict(os.environ, {"APLIOT_AGY_CORE": off_val}, clear=False):
                    st = agy_core.core_status()
                    self.assertFalse(st["enabled"])
                    self.assertFalse(agy_core.is_enabled())

        with patch("workbench.agy_core.sdk_available", return_value=False):
            st_off = agy_core.core_status()
            self.assertFalse(st_off["available"])
            self.assertFalse(st_off["enabled"])
            self.assertEqual(st_off["version"], "")

    def test_provider_openai_bridge_sync_stream_and_redaction(self) -> None:
        seen: list[tuple[dict, dict]] = []

        def fake_chat(prov_cfg: dict, payload: dict) -> dict:
            seen.append((dict(prov_cfg), dict(payload)))
            return {
                "id": "chatcmpl-test-1",
                "model": payload.get("model") or "claude-sonnet-4-6",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "bridge ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4, "total_tokens": 16},
            }

        prov_cfg = {
            "id": "anthropic",
            "label": "Anthropic",
            "protocol": "anthropic",
            "model": "claude-sonnet-4-6",
            "_secret": "sk-ant-secret-999",
        }
        with agy_core.ProviderOpenAIBridge(prov_cfg, chat_fn=fake_chat) as bridge:
            self.assertTrue(bridge.base_url.startswith("http://127.0.0.1:"))

            req = urllib.request.Request(
                f"{bridge.base_url}/chat/completions",
                data=json.dumps({"model": "claude-sonnet-4-6", "messages": [{"role": "user", "content": "hi"}], "stream": False}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": "Bearer veeco-bridge-local"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=10) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(body["choices"][0]["message"]["content"], "bridge ok")

            req_stream = urllib.request.Request(
                f"{bridge.base_url}/chat/completions",
                data=json.dumps({"model": "claude-sonnet-4-6", "messages": [{"role": "user", "content": "stream"}], "stream": True}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req_stream, timeout=10) as resp:
                sse_text = resp.read().decode("utf-8")
            self.assertIn("data: ", sse_text)
            self.assertIn("bridge ok", sse_text)
            self.assertIn("data: [DONE]", sse_text)

        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[0][0]["_secret"], "sk-ant-secret-999")

        def failing_chat(_prov_cfg: dict, _payload: dict) -> dict:
            raise Problem("upstream rejected key sk-ant-secret-999 badly", 502)

        with agy_core.ProviderOpenAIBridge(prov_cfg, chat_fn=failing_chat) as bridge:
            bad_req = urllib.request.Request(
                f"{bridge.base_url}/chat/completions",
                data=json.dumps({"model": "claude-sonnet-4-6", "messages": [{"role": "user", "content": "fail"}]}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=10)
            err_body = ctx.exception.read().decode("utf-8")
            self.assertNotIn("sk-ant-secret-999", err_body)
            self.assertIn("[REDACTED]", err_body)

    @unittest.skipUnless(agy_core.sdk_available(), "optional google-antigravity SDK not installed")
    def test_build_agy_agent_config_selection_policies_and_cua(self) -> None:
        from google.antigravity import LocalAgentConfig, LocalOpenAIAgentConfig

        ws = self.root / "ws"
        sdk_dir = self.root / "sdk"
        skill_dir = self.root / "skills"
        skill_dir.mkdir(parents=True, exist_ok=True)

        gem_cfg = agy_core.build_agy_agent_config(
            {"id": "gemini", "model": "gemini-2.5-flash", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "_secret": "AIza-fake-1"},
            effective_mode="sandbox",
            work_dir=ws,
            app_data_dir=sdk_dir,
            skills_paths=[str(skill_dir)],
        )
        self.assertIsInstance(gem_cfg, LocalAgentConfig)
        self.assertEqual(gem_cfg.model, "gemini-2.5-flash")
        self.assertTrue(bool(gem_cfg.policies))

        oai_cfg = agy_core.build_agy_agent_config(
            {"id": "openai", "model": "gpt-4.1", "base_url": "https://api.openai.com/v1", "_secret": "sk-test-1", "use_cua": True},
            effective_mode="full",
            work_dir=ws,
            app_data_dir=sdk_dir,
            skills_paths=[str(skill_dir)],
            bridge_base_url="http://127.0.0.1:43210/v1",
            cua_bin="/usr/local/bin/cua-driver",
        )
        self.assertIsInstance(oai_cfg, LocalOpenAIAgentConfig)
        self.assertEqual(oai_cfg.base_url, "http://127.0.0.1:43210/v1")
        self.assertTrue(any(getattr(srv, "name", "") == "cua_driver" for srv in (oai_cfg.mcp_servers or [])))
        self.assertIn(str(skill_dir.resolve()), list(oai_cfg.skills_paths or []))

    @unittest.skipUnless(agy_core.sdk_available(), "optional google-antigravity SDK not installed")
    def test_run_model_task_stage_executes_real_agy_agent_via_bridge(self) -> None:
        ws = self.root / "stage_ws"
        ws.mkdir(parents=True, exist_ok=True)

        def fake_chat(_prov_cfg: dict, _payload: dict) -> dict:
            return {
                "id": "chatcmpl-agy-1",
                "model": "gpt-4.1",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "AGY Core 交付结果已生成"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 8, "total_tokens": 28},
            }

        res = agy_core.run_model_task_stage(
            {"id": "task-agy-1", "title": "Bridge E2E", "phase": "任务执行"},
            "Reply with summary",
            False,
            lambda: True,
            provider_cfg={
                "id": "openai",
                "label": "OpenAI",
                "protocol": "openai",
                "model": "gpt-4.1",
                "base_url": "https://api.openai.com/v1",
                "_secret": "sk-mock-123",
                "use_cua": False,
            },
            effective_mode="sandbox",
            work_dir=ws,
            app_data_dir=self.root / "stage_sdk",
            chat_fn=fake_chat,
            timeout=30,
        )
        self.assertEqual(res["agent_core"], "google-antigravity")
        self.assertEqual(res["model"], "gpt-4.1")
        self.assertIn("AGY Core 交付结果已生成", res["output"])

    def test_agents_work_once_routes_model_stages_through_agy_core_by_default(self) -> None:
        with patch("workbench.agy_core.sdk_available", return_value=True), \
             patch("workbench.agy_core.sdk_version", return_value="0.1.24"):
            with self.store.tx() as db:
                providers.save_provider(
                    db,
                    self.store.root,
                    {
                        "id": "openai",
                        "api_key": "sk-live-test-456",
                        "model": "gpt-4.1",
                        "base_url": "https://api.openai.com/v1",
                        "enabled": True,
                        "worker_enabled": True,
                    },
                )
                prov_summary = providers.list_providers(db, self.store.root)
                self.assertEqual(prov_summary["agent_core"]["engine"], "google-antigravity")
                self.assertTrue(prov_summary["agent_core"]["enabled"])
                st = agent_core.agent_status(db, self.store.root)
                self.assertEqual(st["agent_core"]["engine"], "google-antigravity")

                # Default: standalone model runs direct I/O without Agent Core unless opted in
                cid_direct = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "默认直连测试",
                        "flow": "brief",
                        "agent": "model:openai",
                        "reviewer": "model:openai",
                    },
                )
                confirm(db, [{"id": cid_direct, "version": 1}])

            with patch("workbench.agy_core.run_model_task_stage") as mock_agy_off, \
                 patch("workbench.native_agent.run_direct_model_stage", return_value={"pass": True, "output": "直连完成"}) as mock_direct:
                self.assertTrue(agents.work_once(self.store))
                self.assertTrue(agents.work_once(self.store))
            mock_agy_off.assert_not_called()
            self.assertEqual(mock_direct.call_count, 2)

            with self.store.tx() as db:
                providers.save_provider(db, self.store.root, {"id": "openai", "agent_core": True})
                cid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "AGY Core 启用派工",
                        "flow": "brief",
                        "agent": "model:openai",
                        "reviewer": "model:openai",
                    },
                )
                confirm(db, [{"id": cid, "version": 1}])

            recorded: list[tuple[bool, dict]] = []

            def fake_agy_stage(job, prompt, last, still_owned, *, provider_cfg, **kwargs):
                recorded.append((bool(last), {"provider_cfg": provider_cfg, "kwargs": kwargs, "prompt": prompt}))
                return {"pass": True, "output": "验收通过"} if last else {"output": "执行完成"}

            with patch("workbench.agy_core.run_model_task_stage", side_effect=fake_agy_stage) as mock_agy:
                self.assertTrue(agents.work_once(self.store))
                self.assertTrue(agents.work_once(self.store))

            self.assertEqual(mock_agy.call_count, 2)
            self.assertEqual([r[0] for r in recorded], [False, True])
            self.assertEqual(recorded[0][1]["provider_cfg"]["id"], "openai")
            with self.store.tx() as db:
                row = db.execute("SELECT status FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(row["status"], "done")

    def test_agy_cli_uses_generous_print_timeout_and_friendly_timeout_error(self) -> None:
        from workbench.store import Problem

        captured_args: list[list[str]] = []

        class _FakeProc:
            def __init__(self, args, stderr_file, rc=0):
                captured_args.append(list(args))
                self.pid = 99999
                self.returncode = rc
                if rc == 3:
                    stderr_file.write(
                        b'AGY_ERROR:{"short_error":"print timeout after 14m30s with the turn still in progress","status":"DEADLINE_EXCEEDED","retryable":false,"reason":"print_timeout"}\n'
                    )
                    stderr_file.flush()

            def poll(self):
                return self.returncode

        job = {
            "id": "t-agy-timeout",
            "line": "personal",
            "title": "大型 Wiki 盘点",
            "body": "盘点需求",
            "flow": "brief",
            "stage": 0,
            "phase": "交付草稿",
            "phases": ["交付草稿", "验收"],
            "runner": "antigravity",
            "exec_mode": "full",
            "criteria": "完整回应",
            "workspace_dir": str(self.root / "ws-agy"),
            "previous": [],
            "materials": [],
            "notes": [],
            "shared": [],
        }
        (self.root / "ws-agy").mkdir(parents=True, exist_ok=True)
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "real", "APLIOT_AGY_BIN": "agy", "APLIOT_AGY_LOCK_FILE": str(self.root / "agy.lock")}, clear=False), \
             patch("workbench.agents._resolve_binary", return_value="/usr/local/bin/agy"), \
             patch("workbench.agents.subprocess.Popen", side_effect=lambda args, **kw: _FakeProc(args, kw["stderr"], rc=3)):
            with self.assertRaises(Problem) as ctx:
                agents.run_agent(job, lambda: True)
        self.assertTrue(captured_args)
        idx = captured_args[0].index("--print-timeout")
        self.assertEqual(captured_args[0][idx + 1], "0s")
        self.assertIn("尚未结束", str(ctx.exception))
        self.assertNotIn("请检查该节点的账号", str(ctx.exception))

    def test_activity_watchdog_aborts_hung_process_and_keeps_active_process_alive(self) -> None:
        from workbench.store import Problem

        self.assertAlmostEqual(agents._parse_ps_cpu_seconds("0:01.25"), 1.25, places=2)
        self.assertAlmostEqual(agents._parse_ps_cpu_seconds("01:02:03"), 3723.0, places=2)
        self.assertAlmostEqual(agents._parse_ps_cpu_seconds("1-00:00:05"), 86405.0, places=2)

        ws = self.root / "ws-watchdog"
        ws.mkdir(parents=True, exist_ok=True)
        base_job = {
            "id": "t-watchdog",
            "line": "personal",
            "title": "长任务活性检测",
            "body": "执行长任务",
            "flow": "brief",
            "stage": 0,
            "phase": "交付草稿",
            "phases": ["交付草稿", "验收"],
            "runner": "antigravity",
            "exec_mode": "full",
            "criteria": "完整回应",
            "workspace_dir": str(ws),
            "previous": [],
            "materials": [],
            "notes": [],
            "shared": [],
        }

        class _HungProc:
            def __init__(self):
                self.pid = -1
                self.returncode = None

            def poll(self):
                return self.returncode

            def wait(self, timeout=None):
                self.returncode = -15
                return self.returncode

        class _ActiveProc:
            def __init__(self, stdout_f):
                self.pid = -1
                self.returncode = None
                self._stdout_f = stdout_f
                self._ticks = 0

            def poll(self):
                self._ticks += 1
                # Emit incremental progress every tick so idle watchdog resets continuously
                if self._ticks <= 3:
                    self._stdout_f.write(f"step {self._ticks}\n".encode())
                    self._stdout_f.flush()
                    return None
                self.returncode = 0
                return 0

        env_cfg = {
            "APLIOT_AGENT_MODE": "real",
            "APLIOT_AGY_BIN": "agy",
            "APLIOT_AGY_LOCK_FILE": str(self.root / "agy-wd.lock"),
            "APLIOT_STAGE_IDLE_TIMEOUT_SEC": "1",
            "APLIOT_STAGE_MAX_WALL_SEC": "60",
        }
        with patch.dict(os.environ, env_cfg, clear=False), \
             patch("workbench.agents._resolve_binary", return_value="/usr/local/bin/agy"), \
             patch("workbench.agents.os.killpg"):
            # 1) Completely silent hung process -> aborted by idle watchdog
            with patch("workbench.agents.subprocess.Popen", side_effect=lambda *a, **kw: _HungProc()):
                with self.assertRaises(Problem) as ctx:
                    agents.run_agent(base_job, lambda: True)
            self.assertIn("无输出或进展", str(ctx.exception))

            # 2) Active process emitting progress beyond idle threshold -> completes cleanly
            with patch("workbench.agents.subprocess.Popen", side_effect=lambda *a, **kw: _ActiveProc(kw["stdout"])):
                res = agents.run_agent(base_job, lambda: True)
            self.assertIn("step 3", res["output"])


if __name__ == "__main__":
    unittest.main()
