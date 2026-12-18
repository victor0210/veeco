"""Synthetic transport faults. No real client process, account, network or wall-clock sleeps."""
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import urllib.error

from workbench import acp_client, codex_client, line_routing, providers, secretary_pulse
from workbench.store import Store


class SecretaryTransportBudgetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.enterContext(patch.dict(os.environ, {"HOME": tmp.name, "CODEX_HOME": tmp.name,
                                                 "APLIOT_AGENT_MODE": "auto", "PATH": ""}, clear=True))
        self.engine = {"kind": "cli", "cli_id": "codex", "bin": "synthetic", "model": "fixture"}
        self.resolve = self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=self.engine))
        self.enterContext(patch.object(codex_client, "prepare_persistent_codex_home", return_value=tmp.name))
        self.enterContext(patch.object(codex_client, "supports_app_server", return_value=True))
        self.launch = self.enterContext(patch("subprocess.run", return_value=Mock(stdout="fallback", returncode=0)))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("unexpected process")))
        self.open = self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        self.clock = 1000.
        for module in (secretary_pulse, providers, codex_client, acp_client, line_routing):
            self.enterContext(patch.object(module, "time", monotonic=lambda: self.clock))

    def ask(self, budget=6.0, **kwargs):
        return secretary_pulse.run_cli_light_qa_turn(
            self.store, user_text="查询", cli_agent=self.engine["cli_id"], timeout_sec=budget, **kwargs,
        )

    def use_provider(self):
        cfg = {"key_optional": True, "base_url": "https://example.invalid", "timeout_sec": 120}
        self.engine.update(kind="api", lowest_effort="low", provider_cfg=cfg)
        return cfg

    def test_rejected_optional_parameter_reuses_only_remaining_budget(self):
        cfg = self.use_provider()
        timeouts = []
        def send(request, timeout):
            timeouts.append(timeout)
            if len(timeouts) == 1:
                self.clock += 4
                raise urllib.error.HTTPError(request.full_url, 400, "unsupported", {}, io.BytesIO())
            return io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')
        self.open.side_effect = send
        self.assertEqual(self.ask()[0], "ok")
        self.assertEqual(timeouts, [6, 2])
        self.assertEqual(cfg["timeout_sec"], 120)
        self.assertNotIn("_request_deadline", cfg)

    def test_no_api_retry_after_timeout_or_spent_budget(self):
        self.use_provider()
        def reject(request, timeout):
            self.clock += 6
            raise urllib.error.HTTPError(request.full_url, 400, "unsupported", {}, io.BytesIO())
        for failure in (TimeoutError, reject):
            with self.subTest(failure=failure):
                self.open.reset_mock()
                self.open.side_effect = failure
                self.assertIsNone(self.ask())
                self.open.assert_called_once()

    def test_late_result_cannot_authorize_an_action(self):
        self.use_provider()
        def late(request, timeout):
            self.clock += 7
            return io.BytesIO(b'{"choices":[{"message":{"content":"late"}}]}')
        self.open.side_effect = late
        self.assertIsNone(self.ask())
        self.open.assert_called_once()
        def late_runner(**_):
            self.clock += 7
            return "late"
        self.assertIsNone(self.ask(cli_runner_fn=late_runner))

    def test_expired_before_submission(self):
        self.use_provider()
        def resolve(*args, **kwargs):
            self.clock += 6
            return self.engine
        self.resolve.side_effect = resolve
        self.assertIsNone(self.ask())
        self.open.assert_not_called()

    def test_api_non_secretary_caller_preserves_provider_timeout(self):
        cfg = self.use_provider()
        self.open.side_effect = lambda *a, **kw: io.BytesIO(b'{"choices":[{"message":{"content":"ok"}}]}')
        providers.call_provider_chat(cfg, {"messages": []})
        self.assertEqual(self.open.call_args.kwargs["timeout"], 120)

    def test_codex_unknown_outcome_must_not_launch_exec(self):
        for error in (TimeoutError, RuntimeError, codex_client.CodexAppServerUnavailableError):
            with self.subTest(error=error), patch.object(codex_client, "run_codex_app_server_turn", side_effect=error) as rpc:
                self.assertIsNone(self.ask())
                rpc.assert_called_once()
                self.launch.assert_not_called()

    def test_codex_initialization_failure_can_use_remaining_budget(self):
        client = Mock()
        def init(**kwargs):
            self.clock += 2
            raise codex_client.CodexAppServerUnavailableError("handshake")
        client.ensure_started.side_effect = init
        with patch.object(codex_client, "_checkout_client", return_value=(client, "quick")):
            self.assertEqual(self.ask()[0], "fallback")
        client.ensure_started.assert_called_once_with(init_timeout=6)
        client._send.assert_not_called()
        self.assertEqual(self.launch.call_args.kwargs["timeout"], 4)
        client._turn_lock.release.assert_called_once()

    def test_codex_thread_delay_or_lost_start_reply(self):
        for stop_at in ("thread", "turn"):
            with self.subTest(stop_at=stop_at):
                client = Mock()
                client.ensure_started.return_value = (True, 0)
                def wait(*args, **kwargs):
                    if client._wait_response.call_count == 1:
                        self.clock += 6 if stop_at == "thread" else 3
                        return {"result": {"thread": {"id": "example"}}}
                    raise codex_client.CodexAppServerUnavailableError("lost response")
                client._wait_response.side_effect = wait
                with patch.object(codex_client, "_checkout_client", return_value=(client, "quick")):
                    self.assertIsNone(self.ask())
                methods = [item.args[0]["method"] for item in client._send.call_args_list]
                self.assertEqual(methods.count("turn/start"), int(stop_at == "turn"))
                if stop_at == "turn":
                    self.assertEqual(client._wait_response.call_args.kwargs["timeout"], 3)
                    client.close.assert_called()
                self.launch.assert_not_called()

    def test_acp_lost_result_never_replays_session_prompt(self):
        self.engine["cli_id"] = "antigravity"
        worker = Mock()
        worker.run_turn.side_effect = acp_client._AcpRetryablePreToolError("inline upstream failure")
        with (patch.object(acp_client, "is_agy_acp_enabled", return_value=True),
              patch.object(acp_client, "_acquire_worker", return_value=worker),
              patch.object(acp_client, "_release_worker") as release):
            self.assertIsNone(self.ask())
        worker.run_turn.assert_called_once()
        release.assert_called_once_with(worker)
        self.launch.assert_not_called()

    def test_acp_pool_wait_cannot_spend_more_than_remaining_budget(self):
        self.engine["cli_id"] = "antigravity"
        worker = Mock()
        worker.run_turn.return_value = {"text": "late"}
        def delayed(*a, **kw):
            self.clock += 7
            return worker
        with (patch.object(acp_client, "is_agy_acp_enabled", return_value=True),
              patch.object(acp_client, "_acquire_worker", side_effect=delayed),
              patch.object(acp_client, "_release_worker") as release):
            self.assertIsNone(self.ask())
        worker.run_turn.assert_not_called()
        release.assert_called_once_with(worker)
        self.launch.assert_not_called()

    def test_stalled_transport_times_out_without_waiting_for_late_reply(self):
        self.use_provider()
        started, release, ended = threading.Event(), threading.Event(), threading.Event()
        def delayed(request, timeout):
            started.set()
            release.wait(3)
            ended.set()
            return io.BytesIO(b'{"choices":[{"message":{"content":"late"}}]}')
        self.open.side_effect = delayed
        try:
            self.assertIsNone(self.ask(budget=0.2))
            self.assertTrue(started.is_set())
            self.assertFalse(ended.is_set())
        finally:
            release.set()
            self.assertTrue(ended.wait(1))
        self.open.assert_called_once()

    def test_expired_or_invalid_budget_never_resolves_engine(self):
        for budget in (0, -10, float("inf"), float("nan")):
            self.assertIsNone(self.ask(budget))
        self.resolve.assert_not_called()

    def test_did_not_complete_even_if_partial_text_looks_valid(self):
        for state in ("failed", "interrupted", "eof"):
            with self.subTest(state=state):
                client = Mock()
                client.ensure_started.return_value = (True, 0)
                client._stderr_tail = []
                item = {"type": "agentMessage", "text": '{"intent":"execute"}'}
                start = {"result": {"thread": {"id": "th"}}}
                if state == "eof":
                    turn = {"id": "turn", "status": "inProgress"}
                    client._msg_q.get.side_effect = [
                        ("msg", {"method": "item/agentMessage/delta",
                                 "params": {"threadId": "th", "itemId": "item", "delta": item["text"]}}),
                        ("eof", None),
                    ]
                else:
                    turn = {"id": "turn", "status": state, "items": [item]}
                client._wait_response.side_effect = [start, {"result": {"turn": turn}}]
                with patch.object(codex_client, "_checkout_client", return_value=(client, "quick")):
                    self.assertIsNone(self.ask())
                self.launch.assert_not_called()

    def test_disabled_app_server_and_compatibility_fallback_spend_only_remainder(self):
        def prepare(*args, **kwargs):
            self.clock += 2
            return str(self.root)
        with patch.object(codex_client, "is_enabled", return_value=False), \
             patch.object(codex_client, "prepare_persistent_codex_home", side_effect=prepare):
            self.assertEqual(self.ask()[0], "fallback")
        self.assertEqual(self.launch.call_args.kwargs["timeout"], 4)

    def test_vision_fallback_uses_remainder_and_keeps_images(self):
        self.engine.update(cli_id="antigravity",model="gemini-pro-orchestrator-neon")
        image = self.root / "fixture.png"
        image.write_bytes(b"png")
        worker = Mock()
        def run(**kw):
            if kw["prefer_fast_model"]:
                self.clock += 2
                raise acp_client._ImageModelRejected("gemini-4-neon-low")
            return {"text":"ok", "model":kw["model"]}
        worker.run_turn.side_effect = run
        with (patch.object(acp_client,"is_agy_acp_enabled",return_value=True),
              patch.object(line_routing,"_prepare_image_path_for_cli",return_value=str(image)),
              patch.object(acp_client,"_acquire_worker",return_value=worker),
              patch.object(acp_client,"_release_worker")):
            self.assertEqual(self.ask(image_paths=[str(image)],fast_text=True)[0], "ok")
            first, second = [x.kwargs for x in worker.run_turn.call_args_list]
            self.assertEqual(first["image_blocks"],second["image_blocks"])
            self.assertTrue(first["image_blocks"])
            self.assertEqual(first["request_deadline"],second["request_deadline"])
            self.assertEqual(second["max_wall"],4)
            self.assertTrue(second["no_tools"])
            self.assertFalse(second["prefer_fast_model"])
            worker.run_turn.side_effect = acp_client.AcpUnavailableError("no ACP")
            self.assertIsNone(self.ask(image_paths=[str(image)],fast_text=True))
        self.launch.assert_not_called()

    def test_acp_unknown_result_is_not_reissued_as_shell_command(self):
        self.engine["cli_id"] = "antigravity"
        with (patch.object(acp_client, "is_agy_acp_enabled", return_value=True),
              patch.object(acp_client, "run_agy_acp_turn", return_value={"text": "partial", "stop_reason": "cancelled"})):
            self.assertIsNone(self.ask())
        self.launch.assert_not_called()

    def test_acp_setup_failure_can_use_same_binary_and_remaining_time(self):
        self.engine["cli_id"] = "antigravity"
        def fail(**kw):
            self.clock += 3
            raise acp_client.AcpUnavailableError("not started")
        with (patch.object(acp_client, "is_agy_acp_enabled", return_value=True),
              patch.object(acp_client, "run_agy_acp_turn", side_effect=fail)):
            self.assertEqual(self.ask()[0], "fallback")
        self.assertEqual(self.launch.call_args.args[0][0], self.engine["bin"])
        self.assertEqual(self.launch.call_args.kwargs["timeout"], 3)
