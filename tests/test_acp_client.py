import os
import stat
import sys
import tempfile
import textwrap
import unittest
import time
from unittest.mock import patch
from pathlib import Path

from workbench import acp_client
from workbench.store import Problem


FAKE_ACP_SCRIPT = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys, time

    if len(sys.argv) < 2 or sys.argv[1] != "acp":
        sys.stderr.write("unsupported mode\\n")
        sys.exit(2)
    if os.getenv("FAKE_ACP_REJECT_CUSTOMIZATIONS_FLAG") == "1" and "--include-default-customizations=false" in sys.argv[1:]:
        for i in range(40):
            sys.stderr.write(f"usage line {{i}}\\n")
        sys.stderr.write("Error: flags provided but not defined: -include-default-customizations\\n")
        sys.stderr.flush()
        sys.exit(2)

    pid = os.getpid()
    sess_counter = 0
    selected_model = "gemini-4-neon-high"
    bad_thought_calls = 0
    late_perm_outcome = ""

    def send(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        sys.stdout.flush()

    while True:
        raw = sys.stdin.readline()
        if not raw:
            break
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
            if str(params.get("cwd") or "").endswith("perm_during_new"):
                send({{
                    "jsonrpc": "2.0",
                    "id": 999,
                    "method": "session/request_permission",
                    "params": {{
                        "sessionId": "stale-s1",
                        "options": [{{"optionId": "allow_once", "kind": "allow_once"}}],
                    }},
                }})
                perm_raw = sys.stdin.readline()
                if perm_raw:
                    perm_reply = json.loads(perm_raw.strip())
                    late_perm_outcome = str((((perm_reply.get("result") or {{}}).get("outcome") or {{}}).get("outcome")) or "")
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
                            {{"modelId": "gemini-pro-orchestrator", "name": "Orchestrator (Carbon)"}},
                        ],
                    }},
                }},
            }})
        elif method == "session/set_model":
            selected_model = params.get("modelId") or selected_model
            send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/set_config_option":
            if params.get("configId") == "thought_level" and "orchestrator" in selected_model:
                bad_thought_calls += 1
                send({{
                    "jsonrpc": "2.0", "id": mid,
                    "error": {{"code": -32602, "message": "Thinking level not offered for Orchestrator"}},
                }})
            else:
                send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/close":
            send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/prompt":
            sid = params.get("sessionId", "")
            prompt_txt = ((params.get("prompt") or [{{}}])[0]).get("text", "")
            if "EMPTY_TOOL_END" in prompt_txt:
                sys.stderr.write("HTTP 426 fixture-secret request-local url-private\\n")
                sys.stderr.flush()
                send({{"jsonrpc":"2.0","method":"session/update","params":{{"sessionId":sid,"update":{{"sessionUpdate":"tool_call","toolCallId":"t1","title":"fixture private path","status":"in_progress"}}}}}})
                send({{"jsonrpc":"2.0","method":"session/update","params":{{"sessionId":sid,"update":{{"sessionUpdate":"tool_call_update","toolCallId":"t1","title":"fixture private path","status":"completed"}}}}}})
                send({{"jsonrpc":"2.0","id":mid,"result":{{"stopReason":"end_turn"}}}})
                continue
            if "CHECK_ARGS" in prompt_txt:
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": f"PID={{pid}} LATE_PERM={{late_perm_outcome}} ARGS={{' '.join(sys.argv[1:])}}"}}}}}},
                }})
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "end_turn"}}}})
                continue
            if "TIMEOUT_SETTLE" in prompt_txt:
                if "WITH_TOOL" in prompt_txt:
                    send({{
                        "jsonrpc": "2.0", "method": "session/update",
                        "params": {{"sessionId": sid, "update": {{"sessionUpdate": "tool_call", "toolCallId": "tc1", "title": "run_cmd", "status": "in_progress"}}}},
                    }})
                while True:
                    cancel_raw = sys.stdin.readline()
                    if not cancel_raw:
                        break
                    cancel_msg = json.loads(cancel_raw.strip())
                    if cancel_msg.get("method") == "session/cancel":
                        send({{
                            "jsonrpc": "2.0", "method": "session/update",
                            "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": "STRAY_CANCELLED_LEAK"}}}}}},
                        }})
                        send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "cancelled"}}}})
                        break
                continue
            if "CHECK_ORCH" in prompt_txt:
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": f"PID={{pid}} MODEL={{selected_model}} BAD_THOUGHT={{bad_thought_calls}}"}}}}}},
                }})
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "end_turn"}}}})
                continue
            if "STALE_EXECUTOR_ONCE " in prompt_txt:
                flag_path = prompt_txt.split("STALE_EXECUTOR_ONCE ", 1)[1].strip()
                if not os.path.exists(flag_path):
                    with open(flag_path, "w", encoding="utf-8") as fh:
                        fh.write(str(pid))
                    send({{
                        "jsonrpc": "2.0", "method": "session/update",
                        "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": "⚠ failed to construct executor: plan model not specified; you must specify a valid model"}}}}}},
                    }})
                    send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "end_turn"}}}})
                else:
                    send({{
                        "jsonrpc": "2.0", "method": "session/update",
                        "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": f"RECOVERED PID={{pid}}"}}}}}},
                    }})
                    send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "end_turn"}}}})
                continue
            if "MID_TURN_NET_DROP" in prompt_txt:
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "tool_call", "toolCallId": "c_net", "title": "edit_file", "status": "in_progress"}}}},
                }})
                send({{
                    "jsonrpc": "2.0", "method": "session/update",
                    "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": "⚠ There was a network issue connecting to the server, please try again."}}}}}},
                }})
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "end_turn"}}}})
                continue
            if "SLOW_CANCEL" in prompt_txt:
                time.sleep(2.5)
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "cancelled"}}}})
                continue
            if "PARALLEL_HOLD" in prompt_txt:
                hold_sec = 0.55
                for tok in prompt_txt.split():
                    if tok.startswith("SEC="):
                        try:
                            hold_sec = float(tok.split("=", 1)[1])
                        except ValueError:
                            pass
                t_start = time.time()
                time.sleep(hold_sec)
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

    def test_fast_text_uses_advertised_light_model_only_for_tool_free_transport(self):
        for fast, local, no_tools, expected in [
            (True, False, True, "gemini-4-hydrogen-low"),
            (False, False, True, "gemini-4-neon-low"),
            (True, True, False, "gemini-4-neon-low"),
        ]:
            turn = acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path), tid="", prompt="hello", work_dir=self.tmp.name,
                full_local=local, env=dict(os.environ), model="gemini-4-neon-low",
                effort="low", lane="quick", prefer_fast_model=fast, no_tools=no_tools)
            self.assertEqual(turn["model"],expected)

    def _image_turn(self, *, fast=True, images=True):
        return acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path), tid="", prompt="which arrow?", work_dir=self.tmp.name,
            full_local=False, env=dict(os.environ), model="gemini-4-neon-low", effort="low",
            lane="quick", prefer_fast_model=fast, no_tools=True, request_deadline=time.monotonic()+20,
            image_blocks=[{"type":"image", "mimeType":"image/png", "data":d} for d in ("QQ==","Qg==")] if images else None)

    def test_image_model_preference_and_capabilities(self):
        for fast, metadata, expected in [
            (True, {}, "gemini-4-hydrogen-low"),
            (False, {}, "gemini-4-neon-low"),
            (True, {"supportsVision":False}, "gemini-4-neon-low"),
            (True, {"inputModalities":["text"]}, "gemini-4-neon-low"),
        ]:
            with self.subTest(metadata=metadata, fast=fast):
                src = acp_client._AcpWorker._wait_response
                def response(worker, *args, **kw):
                    r = src(worker, *args, **kw)
                    for m in r.get("result", {}).get("models", {}).get("availableModels", []):
                        if m["modelId"] == "gemini-4-hydrogen-low":
                            m.update(metadata)
                    return r
                with patch.object(acp_client._AcpWorker, "_wait_response", response):
                    result = self._image_turn(fast=fast)
                self.assertEqual(result["model"], expected)
                self.assertIn("MODEL="+expected, result["text"])

    def test_image_only_retries_explicit_unsupported_before_output(self):
        worker = acp_client._AcpWorker
        send, wait = worker._send, worker._wait_response
        for fault in ("unsupported", "auth", "bad_image", "partial", "set_model", "text_switch", "both"):
            with self.subTest(fault=fault):
                acp_client.shutdown_all()
                prompts, pending = [], {}
                def record(w, obj):
                    if obj.get("method") == "session/prompt":
                        prompts.append(obj["params"]["prompt"])
                        if len(prompts) == 1 or fault == "both":
                            pending[obj["id"]] = fault
                            return
                    if fault in ("set_model","text_switch") and obj.get("method") == "session/set_model":
                        pending[obj["id"]] = fault
                        return
                    return send(w, obj)
                def reply(w, rid, **kw):
                    if rid not in pending:
                        return wait(w, rid, **kw)
                    kind = pending.pop(rid)
                    if kind == "partial":
                        kw["on_notification"]({"method":"session/update", "params":{
                            "sessionId":kw["session_id"], "update":{"sessionUpdate":"agent_thought_chunk",
                            "content":{"type":"text","text":"started"}}}})
                    msg = {"auth":"Forbidden", "bad_image":"unsupported image format",
                           "set_model":"unknown model"}.get(kind, "Model does not support image input")
                    return {"error":{"code":-32602,"message":msg}}
                with patch.object(worker, "_send", record), patch.object(worker, "_wait_response", reply):
                    if fault == "unsupported":
                        self.assertEqual(self._image_turn()["model"], "gemini-4-neon-low")
                    else:
                        with self.assertRaises(Problem):
                            self._image_turn(images=fault != "text_switch")
                self.assertEqual(len(prompts), {"unsupported":2, "both":2, "set_model":0, "text_switch":0}.get(fault,1))
                if len(prompts) == 2:
                    self.assertEqual(prompts[0], prompts[1])
                    self.assertEqual([block["data"] for block in prompts[1][1:]], ["QQ==", "Qg=="])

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

    def test_pool_cap_is_unlimited_by_default_and_respects_explicit_override(self):
        old_workers = os.environ.get("APLIOT_WORKERS")
        old_override = os.environ.get("APLIOT_AGY_ACP_MAX_WORKERS")
        try:
            os.environ.pop("APLIOT_WORKERS", None)
            os.environ.pop("APLIOT_AGY_ACP_MAX_WORKERS", None)
            self.assertIsNone(acp_client._max_pool_workers())

            os.environ["APLIOT_WORKERS"] = "8"
            self.assertIsNone(acp_client._max_pool_workers())

            os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = "0"
            self.assertIsNone(acp_client._max_pool_workers())

            os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = "unlimited"
            self.assertIsNone(acp_client._max_pool_workers())

            os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = "5"
            self.assertEqual(acp_client._max_pool_workers(), 5)

            os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = "40"
            self.assertEqual(acp_client._max_pool_workers(), 40)
        finally:
            if old_workers is None:
                os.environ.pop("APLIOT_WORKERS", None)
            else:
                os.environ["APLIOT_WORKERS"] = old_workers
            if old_override is None:
                os.environ.pop("APLIOT_AGY_ACP_MAX_WORKERS", None)
            else:
                os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = old_override

    def test_twelve_concurrent_main_turns_all_run_in_parallel_without_cap(self):
        import concurrent.futures, time

        old_workers = os.environ.get("APLIOT_WORKERS")
        old_override = os.environ.get("APLIOT_AGY_ACP_MAX_WORKERS")
        try:
            os.environ.pop("APLIOT_WORKERS", None)
            os.environ.pop("APLIOT_AGY_ACP_MAX_WORKERS", None)
            t0 = time.monotonic()
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                futs = [
                    pool.submit(
                        acp_client.run_agy_acp_turn,
                        agy_bin=str(self.bin_path),
                        tid=f"par12_{i}",
                        prompt=f"PARALLEL_HOLD SEC=0.60 N={i}",
                        work_dir=self.tmp.name,
                        full_local=True,
                        env=dict(os.environ),
                    )
                    for i in range(12)
                ]
                results = [f.result(timeout=10) for f in futs]
            elapsed = time.monotonic() - t0
            pids = {r["text"].split()[0] for r in results}
            self.assertEqual(len(pids), 12, f"Expected 12 distinct parallel ACP processes, got {len(pids)}")
            self.assertLess(elapsed, 6.0)
        finally:
            if old_workers is None:
                os.environ.pop("APLIOT_WORKERS", None)
            else:
                os.environ["APLIOT_WORKERS"] = old_workers
            if old_override is None:
                os.environ.pop("APLIOT_AGY_ACP_MAX_WORKERS", None)
            else:
                os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = old_override

    def _router(self):
        return dict(agy_bin=str(self.bin_path), full_local=False, lane="quick",
                    work_dir=self.tmp.name, env=dict(os.environ))

    def test_warmup_defers_to_an_uninitialized_user_worker(self):
        claimed = acp_client._acquire_worker(str(self.bin_path), full_local=False, lane="quick", env={})
        try:
            with patch.object(acp_client._AcpWorker, "ensure_started") as initialize:
                acp_client._warmup_single_lane(**self._router())
                initialize.assert_not_called()
                self.assertEqual(len(acp_client.pool_status()), 1)
        finally:
            acp_client._release_worker(claimed)

    def test_first_turn_joins_router_warmup_without_sharing_a_session(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        entered, release, joined = threading.Event(), threading.Event(), threading.Event()
        calls = []
        send = acp_client._AcpWorker._send
        def observe(worker, payload):
            calls.append(payload["method"])
            if payload["method"] == "session/new" and not entered.is_set():
                entered.set()
                release.wait(5)
            send(worker, payload)
        with patch.object(acp_client._AcpWorker, "_send", observe), ThreadPoolExecutor(2) as pool:
            warming = pool.submit(acp_client._warmup_single_lane, **self._router())
            try:
                self.assertTrue(entered.wait(3))
                with self.assertRaises(Problem) as exc:
                    acp_client._acquire_worker(str(self.bin_path), full_local=False, lane="quick",
                        env={}, deadline=time.monotonic()+0.05)
                self.assertEqual(exc.exception.status, 504)
                turn = pool.submit(acp_client.run_agy_acp_turn, **self._router(), tid="",
                    prompt="first", no_tools=True, effort="low", prefer_fast_model=True,
                    request_deadline=time.monotonic()+6, on_live_update=lambda *_: joined.set())
                self.assertTrue(joined.wait(2))
                self.assertEqual(len(acp_client.pool_status()), 1)
                self.assertNotIn("session/prompt", calls)
            finally:
                release.set()
            warming.result(timeout=4)
            self.assertTrue(turn.result(timeout=4)["acp_warm"])
        self.assertEqual(calls.count("initialize"), 1)
        self.assertEqual(calls.count("session/new"), 2)
        self.assertEqual(calls.count("session/prompt"), 1)
        self.assertEqual(calls.count("session/close"), 2)

    def test_router_retains_one_idle_sandbox_and_respects_user_ttl(self):
        with patch.dict(os.environ, {"APLIOT_AGY_ACP_IDLE_SEC":"", "APLIOT_AGY_ACP_MAX_WORKERS":"0"}):
            acp_client._warmup_single_lane(**self._router())
            key = (str(self.bin_path), "sandbox", "quick")
            first = acp_client._POOL[key][0]
            self.assertTrue(first._router_standby)
            # Real concurrency may still need a second worker.
            with first.lock:
                res = acp_client.run_agy_acp_turn(**self._router(), tid="", prompt="second",
                    no_tools=True, effort="low", prefer_fast_model=True, request_deadline=time.monotonic()+5)
            self.assertFalse(res["acp_warm"])
            second = acp_client._POOL[key][1]
            self.assertFalse(second._open_session_id)
            for w in (first, second):
                w._last_used -= 1200
            self.assertEqual(acp_client.reap_expired_workers(), 1)
            self.assertEqual(acp_client._POOL[key], [second])
            self.assertFalse(second.is_expired())
            with patch.dict(os.environ, {"APLIOT_AGY_ACP_IDLE_SEC":"900"}):
                self.assertTrue(second.is_expired())
            second._last_used -= acp_client._ROUTER_IDLE_SEC
            self.assertEqual(acp_client.reap_expired_workers(), 1)

    def test_bad_warmup_does_not_poison_following_turn(self):
        with patch.object(acp_client._AcpWorker, "close_session_best_effort", return_value=False):
            acp_client._warmup_single_lane(**self._router())
        self.assertFalse(acp_client.pool_status()[0]["alive"])
        result = acp_client.run_agy_acp_turn(**self._router(), tid="", prompt="retry",
            no_tools=True, effort="low", prefer_fast_model=True, request_deadline=time.monotonic()+5)
        self.assertFalse(result["acp_warm"])
        self.assertEqual(result["model"], "gemini-4-hydrogen-low")

    def test_reap_expired_workers_closes_idle_and_preserves_fresh(self):
        import concurrent.futures, time

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(
                acp_client.run_agy_acp_turn,
                agy_bin=str(self.bin_path),
                tid="reap_1",
                prompt="PARALLEL_HOLD SEC=0.30 A",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )
            f2 = pool.submit(
                acp_client.run_agy_acp_turn,
                agy_bin=str(self.bin_path),
                tid="reap_2",
                prompt="PARALLEL_HOLD SEC=0.30 B",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )
            f1.result(timeout=5)
            f2.result(timeout=5)

        with acp_client._POOL_LOCK:
            all_workers = [w for bucket in acp_client._POOL.values() for w in bucket]
            self.assertEqual(len(all_workers), 2)
            all_workers[0]._last_used = time.monotonic() - (acp_client._idle_ttl_sec() + 60.0)
            victim = all_workers[0]
            survivor = all_workers[1]

        reaped = acp_client.reap_expired_workers()
        self.assertEqual(reaped, 1)
        self.assertFalse(victim.is_alive())
        self.assertTrue(survivor.is_alive())
        self.assertEqual(len(acp_client.pool_status()), 1)

    def test_pool_wait_heartbeats_lease_and_aborts_when_unowned(self):
        import concurrent.futures, threading, time

        old_override = os.environ.get("APLIOT_AGY_ACP_MAX_WORKERS")
        try:
            os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = "1"
            # Pre-warm 1 worker so timing is deterministic
            acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path),
                tid="warm_1",
                prompt="hello warm",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )
            started_a = threading.Event()
            finished_a = threading.Event()

            def _run_a():
                started_a.set()
                try:
                    return acp_client.run_agy_acp_turn(
                        agy_bin=str(self.bin_path),
                        tid="hold_a",
                        prompt="PARALLEL_HOLD SEC=1.80 A",
                        work_dir=self.tmp.name,
                        full_local=True,
                        env=dict(os.environ),
                    )
                finally:
                    finished_a.set()

            hb_b = []
            hb_c = []
            live_c = []

            def _owned_b():
                hb_b.append(time.monotonic())
                return len(hb_b) < 2

            def _owned_c():
                hb_c.append(time.monotonic())
                return True

            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                fa = pool.submit(_run_a)
                started_a.wait(timeout=2)
                time.sleep(0.15)

                fb = pool.submit(
                    acp_client.run_agy_acp_turn,
                    agy_bin=str(self.bin_path),
                    tid="wait_abort_b",
                    prompt="hello B",
                    work_dir=self.tmp.name,
                    full_local=True,
                    env=dict(os.environ),
                    still_owned=_owned_b,
                )
                fc = pool.submit(
                    acp_client.run_agy_acp_turn,
                    agy_bin=str(self.bin_path),
                    tid="wait_ok_c",
                    prompt="hello C",
                    work_dir=self.tmp.name,
                    full_local=True,
                    env=dict(os.environ),
                    still_owned=_owned_c,
                    on_live_update=lambda cur, _buf: live_c.append(cur),
                )

                with self.assertRaises(Problem) as ctx_b:
                    fb.result(timeout=4)
                self.assertEqual(ctx_b.exception.status, 409)
                # B must exit cleanly while A is still holding the sole worker (after ~1s poll, before 1.8s end)
                self.assertGreaterEqual(len(hb_b), 2)

                res_a = fa.result(timeout=5)
                res_c = fc.result(timeout=5)
            self.assertIn("ECHO=PARALLEL_HOLD SEC=1.80 A", res_a["text"])
            self.assertIn("ECHO=hello C", res_c["text"])
            self.assertTrue(res_c["acp_warm"])
            self.assertGreaterEqual(len(hb_c), 2)
            self.assertTrue(any("等待空闲 ACP 常驻通道" in ln for ln in live_c))
        finally:
            if old_override is None:
                os.environ.pop("APLIOT_AGY_ACP_MAX_WORKERS", None)
            else:
                os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = old_override

    def test_pool_waiter_takes_first_freed_worker_not_slow_one(self):
        import concurrent.futures, time

        old_override = os.environ.get("APLIOT_AGY_ACP_MAX_WORKERS")
        try:
            os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = "2"
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
                f_slow = pool.submit(
                    acp_client.run_agy_acp_turn,
                    agy_bin=str(self.bin_path),
                    tid="slow_1",
                    prompt="PARALLEL_HOLD SEC=1.80 SLOW",
                    work_dir=self.tmp.name,
                    full_local=True,
                    env=dict(os.environ),
                )
                f_fast = pool.submit(
                    acp_client.run_agy_acp_turn,
                    agy_bin=str(self.bin_path),
                    tid="fast_2",
                    prompt="PARALLEL_HOLD SEC=0.25 FAST",
                    work_dir=self.tmp.name,
                    full_local=True,
                    env=dict(os.environ),
                )
                time.sleep(0.10)
                t_third0 = time.monotonic()
                f_third = pool.submit(
                    acp_client.run_agy_acp_turn,
                    agy_bin=str(self.bin_path),
                    tid="third_3",
                    prompt="hello THIRD",
                    work_dir=self.tmp.name,
                    full_local=True,
                    env=dict(os.environ),
                )
                r_third = f_third.result(timeout=3)
                third_elapsed = time.monotonic() - t_third0
                self.assertFalse(f_slow.done(), "Third task should complete on freed fast worker before slow worker finishes")
                r_fast = f_fast.result(timeout=3)
                r_slow = f_slow.result(timeout=5)
            self.assertEqual(r_third["text"].split()[0], r_fast["text"].split()[0])
            self.assertNotEqual(r_third["text"].split()[0], r_slow["text"].split()[0])
            self.assertLess(third_elapsed, 1.75)
        finally:
            if old_override is None:
                os.environ.pop("APLIOT_AGY_ACP_MAX_WORKERS", None)
            else:
                os.environ["APLIOT_AGY_ACP_MAX_WORKERS"] = old_override

    def test_codex_checkout_aborts_on_lease_loss_instead_of_deadlocking(self):
        from workbench import codex_client

        codex_client.shutdown_all()
        try:
            primary, _ = codex_client._checkout_client(
                codex_bin="codex",
                codex_home="",
                full_local=True,
                env={},
                tid="same_tid",
                prefer_quick=False,
            )
            alt, _ = codex_client._checkout_client(
                codex_bin="codex",
                codex_home="",
                full_local=True,
                env={},
                tid="same_tid",
                prefer_quick=False,
            )
            ticks = []
            try:
                def _owned():
                    ticks.append(1)
                    return len(ticks) < 2

                with self.assertRaises(Problem) as ctx:
                    codex_client._checkout_client(
                        codex_bin="codex",
                        codex_home="",
                        full_local=True,
                        env={},
                        tid="same_tid",
                        prefer_quick=False,
                        still_owned=_owned,
                    )
                self.assertEqual(ctx.exception.status, 409)
                self.assertGreaterEqual(len(ticks), 2)
            finally:
                alt._turn_lock.release()
                primary._turn_lock.release()
        finally:
            codex_client.shutdown_all()

    def test_orchestrator_repeat_turns_and_inline_fatal_self_heal(self):
        r1 = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="orch_1",
            prompt="CHECK_ORCH",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            model="gemini-pro-orchestrator",
            effort="high",
        )
        r2 = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="orch_2",
            prompt="CHECK_ORCH",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            model="gemini-pro-orchestrator",
            effort="high",
        )
        self.assertIn("MODEL=gemini-pro-orchestrator", r1["text"])
        self.assertIn("BAD_THOUGHT=0", r1["text"])
        self.assertIn("MODEL=gemini-pro-orchestrator", r2["text"])
        self.assertIn("BAD_THOUGHT=0", r2["text"])
        self.assertEqual(r1["text"].split()[0], r2["text"].split()[0])

        flag_path = Path(self.tmp.name) / "stale_once.flag"
        stream_evs = []
        rec = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="heal_1",
            prompt=f"STALE_EXECUTOR_ONCE {flag_path}",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            model="gemini-pro-orchestrator",
            effort="high",
            on_stream_event=lambda et, pl: stream_evs.append((et, pl)),
        )
        old_pid = flag_path.read_text(encoding="utf-8").strip()
        self.assertTrue(rec["text"].startswith("RECOVERED PID="))
        new_pid = rec["text"].split("=", 1)[1].strip()
        self.assertNotEqual(new_pid, old_pid)
        self.assertTrue(any(et == "text_reset" for et, _ in stream_evs))

        with self.assertRaises(Problem) as ctx:
            acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path),
                tid="net_drop_1",
                prompt="MID_TURN_NET_DROP",
                work_dir=self.tmp.name,
                full_local=True,
                env=dict(os.environ),
            )
        self.assertIn("连接中断", str(ctx.exception))

    def test_quick_sandbox_lane_disables_default_customizations_while_full_quick_keeps_them(self):
        r_sb_quick = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="sb_q",
            prompt="CHECK_ARGS",
            work_dir=self.tmp.name,
            full_local=False,
            env=dict(os.environ),
            lane="quick",
        )
        self.assertIn("--sandbox", r_sb_quick["text"])
        self.assertIn("--include-default-customizations=false", r_sb_quick["text"])

        r_full_quick = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="full_q",
            prompt="CHECK_ARGS",
            work_dir=self.tmp.name,
            full_local=True,
            env=dict(os.environ),
            lane="quick",
        )
        self.assertIn("--dangerously-skip-permissions", r_full_quick["text"])
        self.assertNotIn("--include-default-customizations=false", r_full_quick["text"])

        r_sb_main = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="sb_m",
            prompt="CHECK_ARGS",
            work_dir=self.tmp.name,
            full_local=False,
            env=dict(os.environ),
            lane="main",
        )
        self.assertIn("--sandbox", r_sb_main["text"])
        self.assertNotIn("--include-default-customizations=false", r_sb_main["text"])

        # Older agy CLI that rejects --include-default-customizations=false transparently falls back cleanly.
        acp_client.shutdown_all()
        fallback_env = {**os.environ, "FAKE_ACP_REJECT_CUSTOMIZATIONS_FLAG": "1"}
        r_fb = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="sb_fb",
            prompt="CHECK_ARGS",
            work_dir=self.tmp.name,
            full_local=False,
            env=fallback_env,
            lane="quick",
        )
        self.assertNotIn("--include-default-customizations=false", r_fb["text"])

    def test_empty_tool_turn_blocks_with_fixed_metadata_and_closes_session(self):
        from workbench.store import is_failover_eligible_error, is_transient_retryable_error
        with self.assertRaises(Problem) as err:
            acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path), tid="fixture-empty", prompt="EMPTY_TOOL_END",
                work_dir=self.tmp.name, full_local=False, env=dict(os.environ),
                keep_session_open=True,
            )
        msg = str(err.exception)
        self.assertIn("ACP 需人工恢复", msg)
        self.assertIn("stopReason=end_turn", msg)
        self.assertIn("工具事件=2", msg)
        self.assertIn("结束状态事件=1", msg)
        self.assertIn("实际副作用尚未核实", msg)
        for never in ("fixture-secret", "request-local", "url-private", "fixture private path"):
            self.assertNotIn(never, msg)
        self.assertFalse(is_transient_retryable_error(msg))
        self.assertFalse(is_failover_eligible_error(msg))
        self.assertFalse(any(w._open_session_id for bucket in acp_client._POOL.values() for w in bucket))

    def test_timeout_settles_and_preserves_warm_worker_without_cross_session_leak(self):
        r_warm = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="",
            prompt="hello warm quick",
            work_dir=self.tmp.name,
            full_local=False,
            env=dict(os.environ),
            lane="quick",
            no_tools=True,
        )
        pid_warm = r_warm["text"].split()[0]

        with self.assertRaises(Problem) as ctx:
            acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path),
                tid="",
                prompt="TIMEOUT_SETTLE",
                work_dir=self.tmp.name,
                full_local=False,
                env=dict(os.environ),
                lane="quick",
                no_tools=True,
                max_wall=1.1,
            )
        self.assertEqual(ctx.exception.status, 504)

        # Next quick turn reuses the exact same warm worker without leaking the cancelled session chunk.
        r_next = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="",
            prompt="after timeout",
            work_dir=self.tmp.name,
            full_local=False,
            env=dict(os.environ),
            lane="quick",
            no_tools=True,
        )
        self.assertTrue(r_next["acp_warm"])
        self.assertEqual(r_next["text"].split()[0], pid_warm)
        self.assertNotIn("STRAY_CANCELLED_LEAK", r_next["text"])

        # Pre-existing safety guarantee: once saw_tool_call=True, timeout MUST recycle the worker process.
        with self.assertRaises(Problem) as ctx2:
            acp_client.run_agy_acp_turn(
                agy_bin=str(self.bin_path),
                tid="",
                prompt="TIMEOUT_SETTLE WITH_TOOL",
                work_dir=self.tmp.name,
                full_local=False,
                env=dict(os.environ),
                lane="quick",
                no_tools=False,
                max_wall=1.1,
            )
        self.assertEqual(ctx2.exception.status, 504)
        r_after_tool = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="",
            prompt="fresh process expected",
            work_dir=self.tmp.name,
            full_local=False,
            env=dict(os.environ),
            lane="quick",
            no_tools=True,
        )
        self.assertFalse(r_after_tool["acp_warm"])
        self.assertNotEqual(r_after_tool["text"].split()[0], pid_warm)

    def test_p1_1_stale_permission_request_during_session_new_is_cancelled(self):
        perm_wd = Path(self.tmp.name) / "perm_during_new"
        perm_wd.mkdir(parents=True, exist_ok=True)
        res = acp_client.run_agy_acp_turn(
            agy_bin=str(self.bin_path),
            tid="p1_1",
            prompt="CHECK_ARGS",
            work_dir=str(perm_wd),
            full_local=True,
            env=dict(os.environ),
            lane="main",
        )
        self.assertIn("LATE_PERM=cancelled", res["text"])


if __name__ == "__main__":
    unittest.main()
