import os
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from workbench import acp_client
from workbench.store import Problem


FAKE_ACP_SCRIPT = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys, time

    if len(sys.argv) < 2 or sys.argv[1] != "acp":
        sys.stderr.write("unsupported mode\\n")
        sys.exit(2)

    pid = os.getpid()
    sess_counter = 0
    selected_model = "gemini-4-neon-high"

    def send(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        sys.stdout.flush()

    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        msg = json.loads(line)
        mid = msg.get("id")
        method = msg.get("method", "")
        params = msg.get("params") or {{}}
        if method == "initialize":
            send({{
                "jsonrpc": "2.0", "id": mid,
                "result": {{
                    "protocolVersion": 1,
                    "agentInfo": {{"name": "Fake ACP", "version": "1.0.0"}},
                }},
            }})
        elif method == "session/new":
            sess_counter += 1
            send({{
                "jsonrpc": "2.0", "id": mid,
                "result": {{
                    "sessionId": f"s-{{pid}}-{{sess_counter}}",
                    "models": {{
                        "currentModelId": selected_model,
                        "availableModels": [
                            {{"modelId": "gemini-4-neon-high", "name": "Neon High"}},
                            {{"modelId": "gemini-4-neon-low", "name": "Neon Low"}},
                            {{"modelId": "gemini-4-hydrogen-low", "name": "Hydrogen Low"}},
                        ],
                    }},
                }},
            }})
        elif method == "session/set_model":
            selected_model = params.get("modelId") or selected_model
            send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/set_config_option":
            send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/close":
            send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/prompt":
            sid = params.get("sessionId", "")
            prompt_txt = ((params.get("prompt") or [{{}}])[0]).get("text", "")
            if "SLOW_CANCEL" in prompt_txt:
                time.sleep(2.5)
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "cancelled"}}}})
                continue
            if "PARALLEL_HOLD" in prompt_txt:
                t_start = time.time()
                time.sleep(0.55)
                t_end = time.time()
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": f"PID={{pid}} HOLD={{t_start:.6f}}:{{t_end:.6f}} ECHO={{prompt_txt}}"}}}}}},
                }})
                send({{
                    "jsonrpc": "2.0", "id": mid,
                    "result": {{"stopReason": "end_turn"}},
                }})
                continue
            if "MULTI_STEP_NARRATION" in prompt_txt:
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": "I am now running unit tests before finalizing."}}}}}},
                }})
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "tool_call", "toolCallId": "c1", "title": "run_tests", "status": "in_progress"}}}},
                }})
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "tool_call_update", "toolCallId": "c1", "title": "run_tests", "status": "completed"}}}},
                }})
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": "**核心结论**：已修复全部问题。"}}}}}},
                }})
                send({{
                    "jsonrpc": "2.0", "id": mid,
                    "result": {{"stopReason": "end_turn"}},
                }})
                continue
            send({{
                "jsonrpc": "2.0", "method": "session/update",
                "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_thought_chunk", "content": {{"type": "text", "text": "分析本地环境\\n"}}}}}},
            }})
            send({{
                "jsonrpc": "2.0", "method": "session/update",
                "params": {{"sessionId": sid, "update": {{"sessionUpdate": "tool_call", "title": "读取配置", "status": "in_progress"}}}},
            }})
            send({{
                "jsonrpc": "2.0", "method": "session/update",
                "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": f"PID={{pid}} MODEL={{selected_model}} ECHO={{prompt_txt}}"}}}}}},
            }})
            send({{
                "jsonrpc": "2.0", "id": mid,
                "result": {{
                    "stopReason": "end_turn",
                    "usage": {{"inputTokens": 120, "outputTokens": 24, "cachedReadTokens": 10, "totalTokens": 144}},
                }},
            }})
""")


class AcpClientTests(unittest.TestCase):
    def setUp(self):
        acp_client.shutdown_all()
        self.tmp = tempfile.TemporaryDirectory()
        self.bin_path = Path(self.tmp.name) / "fake_agy"
        self.bin_path.write_text(FAKE_ACP_SCRIPT, encoding="utf-8")
        self.bin_path.chmod(self.bin_path.stat().st_mode | stat.S_IXUSR)

    def tearDown(self):
        acp_client.shutdown_all()
        self.tmp.cleanup()

    def test_persistent_warm_reuse_streaming_model_and_usage(self):
        live_seen = []

        def on_live(cur, buf):
            live_seen.append(cur)

        r1 = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="t1",
            prompt="hello 1",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            model="gemini-4-neon",
            effort="low",
            on_live_update=on_live,
        )
        self.assertFalse(r1["acp_warm"])
        self.assertEqual(r1["model"], "gemini-4-neon-low")
        self.assertIn("ECHO=hello 1", r1["text"])
        self.assertEqual(r1["usage"]["input_tokens"], 120)
        self.assertEqual(r1["usage"]["output_tokens"], 24)
        self.assertEqual(r1["usage"]["cache_read_tokens"], 10)
        self.assertEqual(r1["usage"]["total_tokens"], 144)
        self.assertTrue(any("分析本地环境" in x for x in live_seen))
        self.assertTrue(any("读取配置" in x for x in live_seen))

        # Second turn reuses the EXACT SAME warm ACP process (same PID!)
        r2 = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="t2",
            prompt="hello 2",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
        )
        self.assertTrue(r2["acp_warm"])
        pid1 = r1["text"].split()[0]
        pid2 = r2["text"].split()[0]
        self.assertEqual(pid1, pid2)
        self.assertIn("ECHO=hello 2", r2["text"])

        # Quick lane uses an isolated ACP worker (different PID from main lane) and auto-picks fast model!
        r_quick = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="t_quick",
            prompt="hello quick",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            lane="quick",
            prefer_fast_model=True,
        )
        self.assertFalse(r_quick["acp_warm"])
        self.assertEqual(r_quick["model"], "gemini-4-hydrogen-low")
        self.assertNotEqual(pid1, r_quick["text"].split()[0])

        # Sandbox mode uses a separate isolated ACP process (different PID!)
        r_sb = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="t3",
            prompt="hello sandbox",
            work_dir=self.tmp.name,
            full_local=False,
            env=dict(os.environ),
        )
        self.assertFalse(r_sb["acp_warm"])
        self.assertNotEqual(pid1, r_sb["text"].split()[0])

    def test_cancel_when_lease_lost_and_unavailable_fallback(self):
        checks = iter([True, True, False])
        with self.assertRaises(Problem) as ctx:
            acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path),
                tid="t_cancel",
                prompt="SLOW_CANCEL",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
                still_owned=lambda: next(checks, False),
            )
        self.assertEqual(ctx.exception.status, 409)

        # Bad binary raises AcpUnavailableError cleanly for fallback
        bad_bin = Path(self.tmp.name) / "bad_agy"
        bad_bin.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        bad_bin.chmod(0o755)
        with self.assertRaises(acp_client.AcpUnavailableError):
            acp_client.run_agy_acp_turn(
                agy_bin=str(bad_bin),
                tid="t_bad",
                prompt="hi",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )

    def test_pre_tool_narration_dropped_from_final_reply_and_resets_stream(self):
        events = []

        def on_stream(etype, payload):
            events.append((etype, payload))

        res = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="t_narr",
            prompt="MULTI_STEP_NARRATION",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            on_stream_event=on_stream,
        )
        self.assertEqual(res["text"], "**核心结论**：已修复全部问题。")
        self.assertNotIn("I am now running unit tests", res["text"])
        self.assertTrue(any(et in ("segment_break", "text_reset") for et, _ in events))

    def test_concurrent_main_turns_run_in_parallel_without_blocking(self):
        import concurrent.futures, time

        t0 = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(
                acp_client.run_agy_acp_turn,
                agy_bin=str(self.bin_path),
                tid="par_1",
                prompt="PARALLEL_HOLD A",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )
            f2 = pool.submit(
                acp_client.run_agy_acp_turn,
                agy_bin=str(self.bin_path),
                tid="par_2",
                prompt="PARALLEL_HOLD B",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )
            r1 = f1.result(timeout=5)
            r2 = f2.result(timeout=5)
        elapsed = time.monotonic() - t0
        pid1 = r1["text"].split()[0]
        pid2 = r2["text"].split()[0]
        self.assertNotEqual(pid1, pid2)
        def _span(txt: str) -> tuple[float, float]:
            tok = next(part for part in txt.split() if part.startswith("HOLD="))
            s, e = tok.split("=", 1)[1].split(":", 1)
            return float(s), float(e)
        s1, e1 = _span(r1["text"])
        s2, e2 = _span(r2["text"])
        self.assertLess(max(s1, s2), min(e1, e2), f"Expected overlapping parallel execution: {(s1, e1)} vs {(s2, e2)}")
        self.assertLess(elapsed, 4.5)


if __name__ == "__main__":
    unittest.main()
