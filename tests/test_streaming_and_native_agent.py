"""Tests for M1 (SSE stream bus + auto-brief single-stage collapse),
M2 (Veeco Native Streaming Agent + local tools), and M3 (Claude stream-json + external model injection).
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import time
import unittest
import urllib.request

from workbench import claude_client, codex_client, native_agent, stream_bus
from workbench.server import handler
from workbench.store import Store, claim, confirm, continue_task, create_candidate, digest, finish, now, recover_orphaned_leases, task_phases


class StreamingAndNativeAgentTests(unittest.TestCase):
    def test_stream_bus_snapshot_and_live_fanout(self) -> None:
        tid = "t-bus-001"
        stream_bus.clear(tid)
        stream_bus.start_stage(tid, phase="直接回复", runner="model:deepseek", model="deepseek-chat", transport="native_stream")
        stream_bus.publish(tid, "thinking_delta", {"delta": "先看问题"})
        stream_bus.publish(tid, "tool_start", {"name": "read_file", "label": "读取文件 demo.txt"})
        stream_bus.publish(tid, "tool_end", {"name": "read_file", "label": "读取文件 demo.txt", "ok": True})
        stream_bus.publish(tid, "text_delta", {"delta": "你好"})

        with stream_bus.subscribe(tid) as (snap, q):
            self.assertIsNotNone(snap)
            self.assertEqual(snap["text"], "你好")
            self.assertEqual(snap["thinking"], "先看问题")
            self.assertEqual(len(snap["tools"]), 1)
            self.assertEqual(snap["tools"][0]["status"], "ok")

            stream_bus.publish(tid, "text_delta", {"delta": "世界"})
            stream_bus.publish(tid, "done", {"tid": tid, "status": "done"})
            ev1 = q.get(timeout=2)
            ev2 = q.get(timeout=2)
            self.assertEqual(ev1["event"], "text_delta")
            self.assertEqual(ev1["data"]["delta"], "世界")
            self.assertEqual(ev2["event"], "done")
        stream_bus.clear(tid)

    def test_auto_inferred_brief_skips_redundant_self_review_while_explicit_brief_keeps_two_stages(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                cid_auto = create_candidate(db, {
                    "line": "personal",
                    "title": "整理同步结论",
                    "body": "帮我整理一下今天同步会的三个重点结论",
                    "flow": "auto",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                })
                confirm(db, [{"id": cid_auto, "version": 1}])
                phases_auto = task_phases(db, cid_auto, "brief")

                cid_explicit = create_candidate(db, {
                    "line": "personal",
                    "title": "显式双阶段",
                    "body": "显式要求 brief 双阶段交付",
                    "flow": "brief",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                })
                confirm(db, [{"id": cid_explicit, "version": 1}])
                phases_explicit = task_phases(db, cid_explicit, "brief")

                db.execute("INSERT INTO targets(id,line,name,path,kind) VALUES('tgt1','personal','外部群','/tmp/out.md','markdown')")
                cid_target = create_candidate(db, {
                    "line": "personal",
                    "title": "带外部目标",
                    "body": "整理今天同步结论并发群",
                    "flow": "auto",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                    "target": "tgt1",
                })
                confirm(db, [{"id": cid_target, "version": 1}])
                phases_target = task_phases(db, cid_target, "brief")

            self.assertEqual(phases_auto, ["直接回复"])
            self.assertEqual(phases_explicit, ["交付草稿", "验收"])
            self.assertEqual(phases_target, ["交付草稿", "验收"])

            # Verify startup orphan lease recovery immediately requeues interrupted running tasks without wasting tries
            with store.tx() as db:
                db.execute("UPDATE tasks SET status='running', lease='dead-lease', expires=?, tries=1 WHERE id=?", (now() + 150, cid_auto))
                cnt = recover_orphaned_leases(db)
                row = db.execute("SELECT status, lease, expires, tries FROM tasks WHERE id=?", (cid_auto,)).fetchone()
            self.assertEqual(cnt, 1)
            self.assertEqual(row["status"], "queued")
            self.assertEqual(row["lease"], "")
            self.assertEqual(row["expires"], 0)
            self.assertEqual(row["tries"], 0)

    def test_sse_http_endpoint_streams_live_events(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok-sse"), now() + 3600, "s1", "test"))
                tid = create_candidate(db, {"line": "personal", "title": "SSE 测试", "flow": "quick", "agent": "codex"})
                confirm(db, [{"id": tid, "version": 1}])
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = httpd.server_address[1]
            t_srv = threading.Thread(target=httpd.serve_forever, daemon=True)
            t_srv.start()
            try:
                stream_bus.clear(tid)
                stream_bus.start_stage(tid, phase="直接回复", runner="model:deepseek", transport="native_stream")
                stream_bus.publish(tid, "text_delta", {"delta": "Hello "})

                def _emit_later():
                    time.sleep(0.15)
                    stream_bus.publish(tid, "text_delta", {"delta": "Veeco!"})
                    stream_bus.publish(tid, "done", {"tid": tid, "status": "done"})

                threading.Thread(target=_emit_later, daemon=True).start()
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/task/{tid}/stream",
                    headers={"Cookie": "apliot=tok-sse", "Authorization": "Bearer tok-sse"},
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
                    body = resp.read().decode("utf-8")
                self.assertIn("event: snapshot", body)
                self.assertIn("Hello ", body)
                self.assertIn("event: text_delta", body)
                self.assertIn("Veeco!", body)
                self.assertIn("event: done", body)
            finally:
                httpd.shutdown()
                httpd.server_close()
                stream_bus.clear(tid)

    def test_local_workspace_tools_scoping_and_sandbox(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            ws = Path(folder)
            tools = native_agent.LocalWorkspaceTools(ws, allow_write=True, allow_shell=True)
            ok, _ = tools.execute("write_file", {"path": "sub/demo.txt", "content": "alpha\nbeta\ngamma\n"})
            self.assertTrue(ok)
            ok, read_out = tools.execute("read_file", {"path": "sub/demo.txt", "start_line": 1, "end_line": 3})
            self.assertTrue(ok)
            self.assertIn("2: beta", read_out)

            ok, edit_out = tools.execute("edit_file", {"path": "sub/demo.txt", "target": "beta", "replacement": "BETA_OK"})
            self.assertTrue(ok)
            self.assertIn("已更新", edit_out)

            ok, grep_out = tools.execute("grep_files", {"pattern": "BETA_OK"})
            self.assertTrue(ok)
            self.assertIn("sub/demo.txt:2", grep_out)

            ok, glob_out = tools.execute("glob_files", {"pattern": "*.txt"})
            self.assertTrue(ok)
            self.assertIn("sub/demo.txt", glob_out)

            ok, sh_out = tools.execute("run_shell", {"command": "echo hi-veeco"})
            self.assertTrue(ok)
            self.assertIn("hi-veeco", sh_out)

            # Path traversal & dangerous shell blocked
            ok, esc_out = tools.execute("read_file", {"path": "../../etc/passwd"})
            self.assertFalse(ok)
            self.assertIn("越界", esc_out)

            ok, bad_sh = tools.execute("run_shell", {"command": "sudo rm -rf /"})
            self.assertFalse(ok)
            self.assertIn("安全护栏", bad_sh)

            # Sandbox blocks write & shell
            ro = native_agent.LocalWorkspaceTools(ws, allow_write=False, allow_shell=False)
            self.assertNotIn("write_file", ro.tool_names())
            self.assertNotIn("run_shell", ro.tool_names())
            ok, ro_msg = ro.execute("write_file", {"path": "x.txt", "content": "1"})
            self.assertFalse(ok)
            self.assertIn("禁止", ro_msg)

    def test_native_agent_openai_and_anthropic_streaming_tool_loop(self) -> None:
        turn_counter = {"openai": 0}
        seen_anthropic_req: list[dict] = []

        class _MockLLMHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                if self.path.endswith("/chat/completions"):
                    turn_counter["openai"] += 1
                    if turn_counter["openai"] == 1:
                        chunks = [
                            {"choices": [{"delta": {"reasoning_content": "先读文件核实"}}]},
                            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "read_file", "arguments": '{"path":'}}]}}]},
                            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": '"hello.txt"}'}}]}}]},
                            {"choices": [], "usage": {"prompt_tokens": 120, "completion_tokens": 25, "prompt_tokens_details": {"cached_tokens": 80}}},
                        ]
                    else:
                        chunks = [
                            {"choices": [{"delta": {"content": "文件内容是："}}]},
                            {"choices": [{"delta": {"content": "Veeco Fast!"}}]},
                            {"choices": [], "usage": {"prompt_tokens": 180, "completion_tokens": 15, "prompt_tokens_details": {"cached_tokens": 120}}},
                        ]
                    for ch in chunks:
                        self.wfile.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.write(b"data: [DONE]\n\n")
                    self.wfile.flush()
                elif self.path.endswith("/messages"):
                    seen_anthropic_req.append(body)
                    evs = [
                        ("message_start", {"type": "message_start", "message": {"usage": {"input_tokens": 200, "cache_read_input_tokens": 150}}}),
                        ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}}),
                        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "快速思考"}}),
                        ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
                        ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "Anthropic 流式命中缓存"}}),
                        ("message_delta", {"type": "message_delta", "usage": {"output_tokens": 18}}),
                    ]
                    for name, obj in evs:
                        self.wfile.write(f"event: {name}\ndata: {json.dumps(obj, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockLLMHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                ws = Path(folder)
                (ws / "hello.txt").write_text("Veeco Fast!", encoding="utf-8")
                tid = "t-native-openai"
                stream_bus.clear(tid)
                res = native_agent.run_native_agent_stage(
                    {"id": tid, "phase": "交付草稿", "flow": "brief", "line": "personal"},
                    "读取 hello.txt 并告诉我内容",
                    False,
                    lambda: True,
                    provider_cfg={
                        "id": "deepseek",
                        "label": "DeepSeek",
                        "protocol": "openai",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "model": "deepseek-flash",
                        "_secret": "sk-test",
                    },
                    effective_mode="full",
                    work_dir=ws,
                    runner="model:deepseek",
                )
                self.assertEqual(res["output"], "文件内容是：Veeco Fast!")
                self.assertEqual(res["_perf"]["transport"], "native_stream")
                self.assertEqual(res["usage"]["cache_read_tokens"], 200)
                snap = stream_bus.get_snapshot(tid)
                self.assertIsNotNone(snap)
                self.assertIn("Veeco Fast!", snap["text"])
                self.assertEqual(len(snap["tools"]), 1)
                self.assertEqual(snap["tools"][0]["name"], "read_file")
                stream_bus.clear(tid)

                # Anthropic streaming + Prompt Caching check
                tid_ant = "t-native-ant"
                stream_bus.clear(tid_ant)
                res_a = native_agent.run_native_agent_stage(
                    {"id": tid_ant, "phase": "直接回复", "flow": "quick", "line": "personal"},
                    "你好",
                    False,
                    lambda: True,
                    provider_cfg={
                        "id": "anthropic",
                        "label": "Anthropic",
                        "protocol": "anthropic",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "model": "claude-sonnet-4-5",
                        "_secret": "sk-ant-test",
                    },
                    effective_mode="full",
                    work_dir=ws,
                    runner="model:anthropic",
                )
                self.assertEqual(res_a["output"], "Anthropic 流式命中缓存")
                self.assertEqual(res_a["usage"]["cache_read_tokens"], 150)
                self.assertTrue(seen_anthropic_req)
                sys_blocks = seen_anthropic_req[0].get("system")
                self.assertIsInstance(sys_blocks, list)
                self.assertEqual(sys_blocks[0].get("cache_control"), {"type": "ephemeral"})
                stream_bus.clear(tid_ant)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_claude_stream_json_session_resume_and_external_model_env(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            ws = Path(folder)
            args_log = ws / "args.log"
            fake_bin = ws / "fake-claude"
            fake_bin.write_text(
                f"""#!/usr/bin/env python3
import json, os, sys
with open({str(args_log)!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"argv": sys.argv[1:], "base": os.environ.get("ANTHROPIC_BASE_URL", ""), "model": os.environ.get("ANTHROPIC_MODEL", "")}}) + "\\n")
_ = sys.stdin.read()
events = [
    {{"type": "system", "subtype": "init", "session_id": "sess-xyz-1", "model": os.environ.get("ANTHROPIC_MODEL") or "deepseek-flash"}},
    {{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "thinking_delta", "thinking": "思考中\\n"}}}}}},
    {{"type": "stream_event", "event": {{"type": "content_block_start", "content_block": {{"type": "tool_use", "name": "Read"}}}}}},
    {{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "飞快"}}}}}},
    {{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "回复"}}}}}},
    {{"type": "result", "session_id": "sess-xyz-1", "is_error": False, "result": "飞快回复", "usage": {{"input_tokens": 500, "output_tokens": 40, "cache_read_input_tokens": 420}}}},
]
for e in events:
    print(json.dumps(e, ensure_ascii=False), flush=True)
""",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IEXEC)

            tid = "t-claude-stream-1"
            claude_client.clear_task_session(tid)
            streamed: list[tuple[str, dict]] = []
            ext_cfg = {
                "protocol": "anthropic",
                "base_url": "https://api.example.com/anthropic/v1/messages",
                "model": "deepseek-flash",
                "_secret": "sk-ext-123",
            }
            r1 = claude_client.run_claude_stream_turn(
                claude_bin=str(fake_bin),
                tid=tid,
                prompt="hello",
                work_dir=str(ws),
                full_local=True,
                env=dict(os.environ),
                external_provider_cfg=ext_cfg,
                on_stream_event=lambda ev, d: streamed.append((ev, d)),
            )
            self.assertEqual(r1["text"], "飞快回复")
            self.assertFalse(r1["resumed"])
            self.assertEqual(r1["session_id"], "sess-xyz-1")
            self.assertEqual(r1["usage"]["cache_read_tokens"], 420)
            self.assertTrue(any(ev == "text_delta" and d.get("delta") == "飞快" for ev, d in streamed))
            self.assertTrue(any(ev == "tool_start" and d.get("name") == "Read" for ev, d in streamed))

            # Second turn automatically resumes session_id!
            r2 = claude_client.run_claude_stream_turn(
                claude_bin=str(fake_bin),
                tid=tid,
                prompt="继续",
                work_dir=str(ws),
                full_local=True,
                env=dict(os.environ),
                external_provider_cfg=ext_cfg,
            )
            self.assertTrue(r2["resumed"])
            calls = [json.loads(ln) for ln in args_log.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0]["base"], "https://api.example.com/anthropic")
            self.assertEqual(calls[0]["model"], "deepseek-flash")
            self.assertNotIn("--resume", calls[0]["argv"])
            self.assertIn("--resume", calls[1]["argv"])
            self.assertIn("sess-xyz-1", calls[1]["argv"])
            claude_client.clear_task_session(tid)

    def test_followup_clears_stale_stream_bus_and_isolates_current_turn_attachments(self) -> None:
        import base64
        from workbench import uploads
        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                up = uploads.save_upload_bytes(db, store.root, "personal", png_1px, "r1.png")
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "你好",
                    "body": "看看这张图",
                    "flow": "quick",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                })
                uploads.bind_attachments(db, tid, "personal", [up["id"]])
                confirm(db, [{"id": tid, "version": 1}])
                job1 = claim(db, {"antigravity", "codex"})
                self.assertEqual(len(job1["current_turn_attachments"]), 1)
                stream_bus.start_stage(tid, phase="直接回复", runner="antigravity", transport="acp")
                stream_bus.publish(tid, "text_delta", {"delta": "第一轮旧回复不应泄漏到第二轮"})
                finish(db, job1, {"output": "第一轮旧回复不应泄漏到第二轮"})

            snap_after_r1 = stream_bus.get_snapshot(tid)
            self.assertIsNotNone(snap_after_r1)
            self.assertTrue(snap_after_r1["done"])

            with store.tx() as db:
                continue_task(db, tid, {"prompt": "你好", "agent": "codex"})
            # Immediately after followup (even before worker claim), stale Round-1 text must be gone
            self.assertIsNone(stream_bus.get_snapshot(tid))

            with store.tx() as db:
                job2 = claim(db, {"antigravity", "codex"})
            self.assertEqual(job2["runner"], "codex")
            self.assertEqual(job2["current_turn_attachments"], [])
            self.assertEqual(len(job2["attachments"]), 1)
            snap_claimed = stream_bus.get_snapshot(tid)
            self.assertIsNotNone(snap_claimed)
            self.assertEqual(snap_claimed["text"], "")
            self.assertFalse(snap_claimed["done"])
            stream_bus.clear(tid)

    def test_sse_ignores_stale_done_snapshot_when_db_task_still_running(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok-stale"), now() + 3600, "s1", "test"))
                tid = create_candidate(db, {"line": "personal", "title": "防闪测试", "flow": "quick", "agent": "codex"})
                confirm(db, [{"id": tid, "version": 1}])
                _ = claim(db, {"codex"})
            # Inject an artificially stale done=True snapshot while task is 'running' in SQLite
            stream_bus.start_stage(tid, phase="直接回复", runner="antigravity", transport="acp")
            stream_bus.publish(tid, "text_delta", {"delta": "旧轮次残留句子"})
            stream_bus.publish(tid, "done", {"tid": tid, "status": "done"})

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = httpd.server_address[1]
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                def _finish_fresh_round():
                    time.sleep(0.18)
                    stream_bus.start_stage(tid, phase="直接回复", runner="codex", transport="codex_app")
                    stream_bus.publish(tid, "text_delta", {"delta": "新轮次真实回复"})
                    stream_bus.publish(tid, "done", {"tid": tid, "status": "done"})

                threading.Thread(target=_finish_fresh_round, daemon=True).start()
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/task/{tid}/stream",
                    headers={"Cookie": "apliot=tok-stale", "Authorization": "Bearer tok-stale"},
                )
                with urllib.request.urlopen(req, timeout=5) as resp:
                    body = resp.read().decode("utf-8")
                self.assertNotIn("旧轮次残留句子", body)
                self.assertIn("新轮次真实回复", body)
            finally:
                httpd.shutdown()
                httpd.server_close()
                stream_bus.clear(tid)

    def test_codex_app_server_warm_pool_and_streaming(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            ws = Path(folder)
            spawn_log = ws / "spawns.log"
            fake_codex = ws / "fake-codex"
            fake_codex.write_text(
                f"""#!/usr/bin/env python3
import json, sys
argv = sys.argv[1:]
if "app-server" in argv and "--help" in argv:
    print("Run the app server --stdio")
    sys.exit(0)
if "--ignore-user-config" in argv or "--ignore-rules" in argv:
    sys.stderr.write("error: unexpected argument '--ignore-user-config' found\\n")
    sys.exit(2)
with open({str(spawn_log)!r}, "a", encoding="utf-8") as lf:
    lf.write("spawn:" + " ".join(argv) + "\\n")
turn_seq = 0
for raw in sys.stdin:
    ln = raw.strip()
    if not ln:
        continue
    msg = json.loads(ln)
    rid = msg.get("id")
    method = msg.get("method")
    params = msg.get("params") or {{}}
    if method == "initialize":
        print(json.dumps({{"id": rid, "result": {{"userAgent": "codex-test"}}}}), flush=True)
    elif method == "thread/start":
        turn_seq += 1
        print(json.dumps({{"id": rid, "result": {{"thread": {{"id": f"th-{{turn_seq}}"}}, "model": params.get("model") or "gpt-6.2-sol", "modelProvider": "openai", "cwd": params.get("cwd") or "", "approvalPolicy": "never", "approvalsReviewer": "user", "sandbox": "danger-full-access"}}}}), flush=True)
    elif method == "turn/start":
        th_id = params["threadId"]
        t_id = f"turn-{{turn_seq}}"
        print(json.dumps({{"id": rid, "result": {{"turn": {{"id": t_id, "status": "inProgress", "items": []}}}}}}), flush=True)
        print(json.dumps({{"method": "item/reasoning/summaryTextDelta", "params": {{"threadId": th_id, "turnId": t_id, "itemId": "r1", "summaryIndex": 0, "delta": "分析请求\\n"}}}}), flush=True)
        print(json.dumps({{"method": "item/started", "params": {{"threadId": th_id, "turnId": t_id, "startedAtMs": 1, "item": {{"id": "c1", "type": "commandExecution", "command": "pwd", "cwd": str({str(ws)!r}), "status": "inProgress"}}}}}}), flush=True)
        print(json.dumps({{"method": "item/completed", "params": {{"threadId": th_id, "turnId": t_id, "completedAtMs": 2, "item": {{"id": "c1", "type": "commandExecution", "command": "pwd", "cwd": str({str(ws)!r}), "aggregatedOutput": "/tmp", "exitCode": 0, "status": "completed"}}}}}}), flush=True)
        print(json.dumps({{"method": "item/agentMessage/delta", "params": {{"threadId": th_id, "turnId": t_id, "itemId": "m0", "delta": "这轮用 caveman 技能简短回复。"}}}}), flush=True)
        print(json.dumps({{"method": "item/agentMessage/delta", "params": {{"threadId": th_id, "turnId": t_id, "itemId": "m1", "delta": "你好，"}}}}), flush=True)
        print(json.dumps({{"method": "item/agentMessage/delta", "params": {{"threadId": th_id, "turnId": t_id, "itemId": "m1", "delta": "极速流式！"}}}}), flush=True)
        print(json.dumps({{"method": "thread/tokenUsage/updated", "params": {{"threadId": th_id, "turnId": t_id, "tokenUsage": {{"last": {{"inputTokens": 300, "cachedInputTokens": 200, "outputTokens": 12, "reasoningOutputTokens": 4, "totalTokens": 312}}, "total": {{"inputTokens": 300, "cachedInputTokens": 200, "outputTokens": 12, "reasoningOutputTokens": 4, "totalTokens": 312}}}}}}}}), flush=True)
        print(json.dumps({{"method": "turn/completed", "params": {{"threadId": th_id, "turn": {{"id": t_id, "status": "completed", "items": [{{"id": "m1", "type": "agentMessage", "text": "你好，极速流式！"}}]}} }}}}), flush=True)
""",
                encoding="utf-8",
            )
            fake_codex.chmod(fake_codex.stat().st_mode | stat.S_IEXEC)
            codex_client.shutdown_all()
            try:
                evs: list[tuple[str, dict]] = []
                r1 = codex_client.run_codex_app_server_turn(
                    codex_bin=str(fake_codex),
                    tid="t-cdx-1",
                    prompt="你好",
                    work_dir=str(ws),
                    full_local=True,
                    env=dict(os.environ),
                    model="gpt-6.2-sol",
                    effort="low",
                    service_tier="priority",
                    prefer_quick=True,
                    on_stream_event=lambda e, d: evs.append((e, d)),
                )
                self.assertFalse(r1["app_server_warm"])
                self.assertEqual(r1["text"], "你好，极速流式！")
                self.assertEqual(r1["usage"]["input_tokens"], 100)
                self.assertEqual(r1["usage"]["cache_read_tokens"], 200)
                self.assertTrue(any(e == "text_delta" and d.get("delta") == "极速流式！" for e, d in evs))
                self.assertTrue(any(e == "tool_start" and d.get("name") == "run_shell" for e, d in evs))

                r2 = codex_client.run_codex_app_server_turn(
                    codex_bin=str(fake_codex),
                    tid="t-cdx-2",
                    prompt="再来一次",
                    work_dir=str(ws),
                    full_local=True,
                    env=dict(os.environ),
                    model="gpt-6.2-sol",
                    effort="low",
                    service_tier="priority",
                    prefer_quick=True,
                )
                self.assertTrue(r2["app_server_warm"])
                self.assertEqual(r2["text"], "你好，极速流式！")
                spawns = [x for x in spawn_log.read_text(encoding="utf-8").splitlines() if x.strip()]
                self.assertEqual(len(spawns), 1)

                # Read-only / pure-ping lane (`full_local=False`) must NOT pass `--ignore-user-config`
                r3 = codex_client.run_codex_app_server_turn(
                    codex_bin=str(fake_codex),
                    tid="t-cdx-readonly",
                    prompt="hello",
                    work_dir=str(ws),
                    full_local=False,
                    env=dict(os.environ),
                    model="gpt-6.2-sol",
                    effort="low",
                    prefer_quick=True,
                )
                self.assertEqual(r3["text"], "你好，极速流式！")
                spawns2 = [x for x in spawn_log.read_text(encoding="utf-8").splitlines() if x.strip()]
                self.assertEqual(len(spawns2), 2)
                self.assertIn("--disable shell_tool", spawns2[-1])
                self.assertNotIn("--ignore-user-config", spawns2[-1])
            finally:
                codex_client.shutdown_all()

    def test_pread_utf8_mid_char_slice_and_prompt_echo_filter(self) -> None:
        from workbench import agents
        prompt_head = (
            "你正在用户授权的本机 macOS 环境中处理工作台任务，请主动从本机环境或工具实际查询并简要注明地点、时间与依据；"
            "区分实际查得的证据与推断，不得声称未执行的测试或上线。"
            "【项目上下文与工作目录】当前工作目录（cwd）已指向项目目录 `/Users/demo/apliot`。"
        )
        # Construct >16KB buffer so `size - 16384` lands right inside the 3-byte UTF-8 sequence of '注'
        json_tail = "\n" + ("{" + "\"k\":\"" + ("x" * 16300) + "\"}\n")
        prefix = "OpenAI Codex\nuser\n" + prompt_head
        target_idx = prefix.encode("utf-8").index("注明地点".encode("utf-8")) + 1  # mid-codepoint inside '注'
        total_wanted = target_idx + 16384
        pad_needed = max(0, total_wanted - len((prefix + json_tail).encode("utf-8")))
        payload = (prefix + "\n" + ("{" + "\"p\":\"" + ("y" * pad_needed) + "\"}\n") + "Running pytest -q\n").encode("utf-8")
        with tempfile.TemporaryFile() as tf:
            tf.write(payload)
            tf.flush()
            lines = agents._peek_fd_lines(tf, prompt_text=prompt_head)
        for ln in lines:
            self.assertNotIn("\ufffd", ln)
            self.assertNotIn("明地点", ln)
            self.assertNotIn("项目上下文与工作目录", ln)
        self.assertIn("Running pytest -q", lines)

    def test_codex_shell_unwrap_and_pinyin_ping_followup_scoping(self) -> None:
        import base64
        from workbench import agents, uploads
        from workbench.store import task_action

        tinfo = codex_client._format_thread_item_tool({
            "id": "cmd_wrap_1",
            "type": "commandExecution",
            "command": "/bin/zsh -lc 'pytest -q tests/test_office.py'",
            "status": "inProgress",
        })
        self.assertIsNotNone(tinfo)
        self.assertEqual(tinfo["cmd"], "pytest -q tests/test_office.py")
        self.assertEqual(tinfo["label"], "运行命令: pytest -q tests/test_office.py")

        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                up = uploads.save_upload_bytes(db, store.root, "personal", png_1px, "shot.png")
                tid = create_candidate(db, {
                    "line": "personal",
                    "title": "排查截图",
                    "body": "帮我看下这张截图",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                })
                uploads.bind_attachments(db, tid, "personal", [up["id"]])
                confirm(db, [{"id": tid, "version": 1}])
                rev1 = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()[0]
                task_action(db, tid, "material", {"body": "第一轮补充说明", "interrupt": False, "revision": rev1})
                j1 = claim(db, {"codex"})
                self.assertEqual(len(j1["current_turn_attachments"]), 1)
                self.assertEqual(len(j1["materials"]), 1)
                finish(db, j1, {"output": "已完成截图分析"})
                j1_rev = claim(db, {"codex"})
                if j1_rev:
                    finish(db, j1_rev, {"pass": True, "output": "ok"})
                continue_task(db, tid, {
                    "prompt": "nihao",
                    "agent": "codex",
                    "model_params": {"model": "gpt-6.2-astra", "effort": "high"},
                })
                j2 = claim(db, {"codex"})
            self.assertEqual(j2["flow"], "quick")
            self.assertEqual(j2["current_turn_attachments"], [])
            self.assertEqual(j2["materials"], [])
            built = agents._build_prompt(j2, True, False, j2["current_turn_attachments"])
            self.assertNotIn("【项目上下文与工作目录】", built)
            self.assertNotIn("用户随任务附带了本地图片", built)
            self.assertIn("用 1–2 句简短确认就绪", built)

            # Casual '哈哈，没有' matches pure ping & minor followup, and codex stderr reply section is stripped
            from workbench.store import _QUICK_PING_RE, is_minor_followup_prompt
            self.assertIsNotNone(_QUICK_PING_RE.match("哈哈，没有"))
            self.assertTrue(is_minor_followup_prompt("哈哈，没有"))

            with tempfile.TemporaryFile() as tf_cdx:
                tf_cdx.write(
                    (
                        "thinking\n"
                        "**Replying briefly in Chinese**\n"
                        "codex\n"
                        "你好，我在。有什么想让我帮忙的？\n"
                        "tokens used\n"
                        "273\n"
                    ).encode("utf-8")
                )
                tf_cdx.flush()
                cdx_lines = agents._peek_fd_lines(tf_cdx, drop_codex_reply=True)
            self.assertIn("**Replying briefly in Chinese**", cdx_lines)
            self.assertNotIn("你好，我在。有什么想让我帮忙的？", cdx_lines)

    def test_native_agent_cua_session_init_and_call_tool_str_return(self) -> None:
        seen_tool_msgs: list[dict] = []
        turn_counter = {"n": 0}

        class _MockCuaLLMHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                turn_counter["n"] += 1
                if turn_counter["n"] == 1:
                    tool_names = [t["function"]["name"] for t in (body.get("tools") or [])]
                    assert "list_apps" in tool_names and "fail_tool" in tool_names, tool_names
                    chunks = [
                        {"choices": [{"delta": {"tool_calls": [
                            {"index": 0, "id": "cua_1", "function": {"name": "list_apps", "arguments": "{}"}},
                            {"index": 1, "id": "cua_2", "function": {"name": "fail_tool", "arguments": '{"target":"demo"}'}},
                        ]}}]},
                    ]
                else:
                    seen_tool_msgs.extend(m for m in (body.get("messages") or []) if m.get("role") == "tool")
                    chunks = [
                        {"choices": [{"delta": {"content": "Cua 工具调用已完成"}}]},
                    ]
                for ch in chunks:
                    self.wfile.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockCuaLLMHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        prev_cua_env = os.environ.get("APLIOT_CUA_DRIVER")
        try:
            with tempfile.TemporaryDirectory() as folder:
                ws = Path(folder) / "ws"
                ws.mkdir()
                fake_cua = Path(folder) / "fake-cua-driver"
                fake_cua.write_text(
                    """#!/usr/bin/env python3
import json, os, sys
for raw in sys.stdin:
    line = raw.strip()
    if not line:
        continue
    msg = json.loads(line)
    req_id = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {"instructions": "fake cua"}}
    elif method == "tools/list":
        resp = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [
            {"name": "list_apps", "description": "List apps", "inputSchema": {"type": "object", "properties": {}}},
            {"name": "fail_tool", "description": "Failing tool", "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}}}},
        ]}}
    elif method == "tools/call":
        params = msg.get("params") or {}
        tname = params.get("name")
        if tname == "list_apps":
            payload = {"cwd": os.getcwd(), "ws_env": os.environ.get("APLIOT_TASK_WORKSPACE", ""), "apps": ["Finder"]}
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"content": [{"type": "text", "text": json.dumps(payload)}]}}
        else:
            resp = {"jsonrpc": "2.0", "id": req_id, "result": {"isError": True, "content": [{"type": "text", "text": "permissions_pending"}]}}
    else:
        continue
    print(json.dumps(resp, ensure_ascii=False), flush=True)
""",
                    encoding="utf-8",
                )
                fake_cua.chmod(fake_cua.stat().st_mode | stat.S_IEXEC)
                os.environ["APLIOT_CUA_DRIVER"] = str(fake_cua)

                tid = "t-native-cua-fix"
                stream_bus.clear(tid)
                res = native_agent.run_native_agent_stage(
                    {"id": tid, "phase": "调研", "flow": "brief", "line": "personal", "workspace_dir": str(ws)},
                    "列出本机应用",
                    False,
                    lambda: True,
                    provider_cfg={
                        "id": "local-mlx",
                        "label": "Local MLX",
                        "protocol": "openai",
                        "base_url": f"http://127.0.0.1:{port}/v1",
                        "model": "MiniCPM5-15B-A2.5B-MLX",
                        "key_optional": True,
                    },
                    effective_mode="full",
                    work_dir=ws,
                    use_cua=True,
                    runner="model:local-mlx",
                )
                self.assertEqual(res["output"], "Cua 工具调用已完成")
                self.assertEqual(len(seen_tool_msgs), 2)
                cua_ok_payload = json.loads(seen_tool_msgs[0]["content"])
                self.assertEqual(Path(cua_ok_payload["cwd"]).resolve(), ws.resolve())
                self.assertEqual(Path(cua_ok_payload["ws_env"]).resolve(), ws.resolve())
                self.assertIn("[MCP_TOOL_ERROR]", seen_tool_msgs[1]["content"])
                self.assertIn("permissions_pending", seen_tool_msgs[1]["content"])

                snap = stream_bus.get_snapshot(tid)
                self.assertIsNotNone(snap)
                tools_by_name = {t["name"]: t for t in snap["tools"]}
                self.assertEqual(tools_by_name["list_apps"]["status"], "ok")
                self.assertEqual(tools_by_name["fail_tool"]["status"], "error")
                stream_bus.clear(tid)
        finally:
            if prev_cua_env is None:
                os.environ.pop("APLIOT_CUA_DRIVER", None)
            else:
                os.environ["APLIOT_CUA_DRIVER"] = prev_cua_env
            srv.shutdown()
            srv.server_close()

    def test_native_agent_mcp_hub_list_and_call_tools(self) -> None:
        from unittest import mock
        from workbench import mcp_hub

        seen_tools_sent: list[str] = []
        seen_tool_msgs: list[dict] = []
        list_calls: list[dict] = []
        invoke_calls: list[dict] = []
        turn_counter = {"n": 0}

        class _MockHubLLMHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                turn_counter["n"] += 1
                if turn_counter["n"] == 1:
                    seen_tools_sent.extend(t["function"]["name"] for t in (body.get("tools") or []))
                    chunks = [
                        {"choices": [{"delta": {"tool_calls": [
                            {"index": 0, "id": "hub_1", "function": {"name": "mcp__demo__get_weather", "arguments": '{"city":"Hangzhou"}'}},
                            {"index": 1, "id": "hub_2", "function": {"name": "mcp__demo__write_doc", "arguments": '{"title":"Note"}'}},
                            {"index": 2, "id": "hub_3", "function": {"name": "mcp__demo__broken", "arguments": "{}"}},
                        ]}}]},
                    ]
                else:
                    seen_tool_msgs.extend(m for m in (body.get("messages") or []) if m.get("role") == "tool")
                    chunks = [
                        {"choices": [{"delta": {"content": "MCP Hub 工具结果已汇总"}}]},
                    ]
                for ch in chunks:
                    self.wfile.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()

        def _fake_list_hub_tools(store, *, line="", exec_mode="full", runner="", prompt_text="", refresh_missing=True):
            list_calls.append({
                "line": line,
                "exec_mode": exec_mode,
                "runner": runner,
                "prompt_text": prompt_text,
            })
            return [
                {
                    "name": "mcp__demo__get_weather",
                    "description": "[Demo] Query weather",
                    "inputSchema": {"type": "object", "properties": {"city": {"type": "string"}}},
                },
                {
                    "name": "mcp__demo__write_doc",
                    "description": "[Demo·写入需确认] Write doc",
                    "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}}},
                },
            ]

        def _fake_call_hub_tool(store, *, line="", exec_mode="full", runner="", task_id="", full_tool_name="", arguments=None, confirmed=False):
            invoke_calls.append({
                "line": line,
                "exec_mode": exec_mode,
                "runner": runner,
                "task_id": task_id,
                "full_tool_name": full_tool_name,
                "arguments": arguments,
            })
            if full_tool_name == "mcp__demo__get_weather":
                return {"content": [{"type": "text", "text": "杭州 晴 24°C"}], "isError": False}
            if full_tool_name == "mcp__demo__write_doc":
                return {"requires_manual_confirm": True, "proposal_id": "prop_42", "message": "需人工确认"}
            return {"content": [{"type": "text", "text": "downstream timeout"}], "isError": True}

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockHubLLMHandler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                store = Store(folder)
                tid = "t-native-hub-fix"
                stream_bus.clear(tid)
                with (
                    mock.patch.object(mcp_hub, "list_hub_tools", side_effect=_fake_list_hub_tools),
                    mock.patch.object(mcp_hub, "call_hub_tool", side_effect=_fake_call_hub_tool),
                ):
                    res = native_agent.run_native_agent_stage(
                        {
                            "id": tid,
                            "phase": "调研",
                            "flow": "brief",
                            "line": "ops",
                            "_mcp_has_hub_tools": True,
                        },
                        "查询杭州天气并写文档",
                        False,
                        lambda: True,
                        provider_cfg={
                            "id": "custom",
                            "label": "Custom",
                            "protocol": "openai",
                            "base_url": f"http://127.0.0.1:{port}/v1",
                            "model": "demo-model",
                            "_secret": "sk-test",
                        },
                        effective_mode="full",
                        use_cua=False,
                        store_root=str(store.root),
                        runner="model:custom",
                    )
                self.assertEqual(res["output"], "MCP Hub 工具结果已汇总")
                self.assertIn("mcp__demo__get_weather", seen_tools_sent)
                self.assertIn("mcp__demo__write_doc", seen_tools_sent)
                self.assertEqual(len(list_calls), 1)
                self.assertEqual(list_calls[0]["line"], "ops")
                self.assertEqual(list_calls[0]["exec_mode"], "full")
                self.assertEqual(list_calls[0]["runner"], "model:custom")
                self.assertEqual(list_calls[0]["prompt_text"], "查询杭州天气并写文档")

                self.assertEqual([c["full_tool_name"] for c in invoke_calls], [
                    "mcp__demo__get_weather",
                    "mcp__demo__write_doc",
                    "mcp__demo__broken",
                ])
                self.assertEqual(invoke_calls[0]["task_id"], tid)
                self.assertEqual(invoke_calls[0]["arguments"], {"city": "Hangzhou"})
                self.assertEqual(invoke_calls[0]["runner"], "model:custom")

                self.assertEqual(len(seen_tool_msgs), 3)
                self.assertIn("杭州 晴 24°C", seen_tool_msgs[0]["content"])
                self.assertIn("prop_42", seen_tool_msgs[1]["content"])
                self.assertIn("[MCP_TOOL_ERROR]", seen_tool_msgs[2]["content"])

                snap = stream_bus.get_snapshot(tid)
                self.assertIsNotNone(snap)
                tools_by_name = {t["name"]: t for t in snap["tools"]}
                self.assertEqual(tools_by_name["mcp__demo__get_weather"]["status"], "ok")
                self.assertEqual(tools_by_name["mcp__demo__write_doc"]["status"], "ok")
                self.assertEqual(tools_by_name["mcp__demo__broken"]["status"], "error")
                stream_bus.clear(tid)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
