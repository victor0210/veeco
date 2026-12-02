"""Comprehensive tests for Veeco Unified MCP Registry, Hub Pool, Multi-Engine Isolation, and Noise Filter."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from unittest.mock import patch

from workbench import agents, cua, mcp_hub, mcp_server
from workbench.server import handler as make_handler
from workbench.store import Problem, Store, digest, now

_MOCK_STDIO_MCP_SCRIPT = r"""
import json, sys

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    mid = msg.get("id")
    method = msg.get("method")
    if mid is None:
        continue
    if method == "initialize":
        resp = {"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "mock-stdio", "version": "1.0"}}}
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "tools": [
                    {
                        "name": "get_status",
                        "description": "Read service status",
                        "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}}},
                        "annotations": {"readOnlyHint": True},
                    },
                    {
                        "name": "delete_record",
                        "description": "Delete a record",
                        "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}},
                    },
                ]
            },
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        tname = params.get("name")
        targs = params.get("arguments") or {}
        resp = {
            "jsonrpc": "2.0",
            "id": mid,
            "result": {
                "content": [{"type": "text", "text": json.dumps({"called": tname, "args": targs})}],
                "isError": False,
            },
        }
    else:
        resp = {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "not found"}}
    sys.stdout.write(json.dumps(resp) + "\n")
    sys.stdout.flush()
"""


class McpHubTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="veeco-mcp-test-")
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")
        self.script_path = self.root / "mock_stdio_mcp.py"
        self.script_path.write_text(_MOCK_STDIO_MCP_SCRIPT, encoding="utf-8")
        mcp_hub.HUB_POOL.close_all()

    def tearDown(self):
        mcp_hub.HUB_POOL.close_all()
        mcp_hub.set_runtime_hub_endpoint("", "")
        self.tmp.cleanup()

    def test_discovery_secret_isolation_and_private_host_exclusion(self):
        fake_home = self.root / "home"
        (fake_home / ".codex").mkdir(parents=True)
        (fake_home / ".codex" / "config.toml").write_text(
            '\n'.join([
                '[mcp_servers.cloudflare]',
                'url = "https://mcp.cloudflare.com/mcp"',
                '',
                '[mcp_servers.vmeg_gateway]',
                'url = "https://dev.example.com/mcp"',
                'http_headers = { Authorization = "Bearer super_secret_token_999" }',
                '',
                '[mcp_servers.codex_app]',
                'command = "/usr/local/bin/launch_codex_app_tools_mcp"',
                '',
                '[mcp_servers.local_stdio]',
                'command = "python3"',
                'args = ["server.py"]',
                'env = { NORMAL_FLAG = "1", API_TOKEN = "tok_secret_12345" }',
            ]),
            encoding="utf-8",
        )
        (fake_home / ".claude.json").write_text(
            json.dumps({
                "mcpServers": {
                    "claude_only": {"command": "npx", "args": ["-y", "demo-mcp"]},
                }
            }),
            encoding="utf-8",
        )
        (fake_home / ".gemini" / "antigravity").mkdir(parents=True)
        (fake_home / ".gemini" / "antigravity" / "mcp_config.json").write_text(
            json.dumps({
                "mcpServers": {
                    "gemini_only": {"url": "https://gemini.example.com/mcp"},
                }
            }),
            encoding="utf-8",
        )

        with self.store.tx() as db:
            res = mcp_hub.discover_local_mcps(db, self.store.root, home_dir=fake_home)
            raw_meta = db.execute("SELECT value FROM meta WHERE key=?", (mcp_hub.SERVERS_META_KEY,)).fetchone()["value"]

        # Secrets MUST NEVER appear in SQLite meta or public API views
        self.assertNotIn("super_secret_token_999", raw_meta)
        self.assertNotIn("tok_secret_12345", raw_meta)
        pub_json = json.dumps(res, ensure_ascii=False)
        self.assertNotIn("super_secret_token_999", pub_json)
        self.assertNotIn("tok_secret_12345", pub_json)

        by_id = {s["id"]: s for s in res["servers"]}
        self.assertIn("cloudflare", by_id)
        self.assertEqual(by_id["cloudflare"]["health_status"], "auth_required")
        self.assertFalse(by_id["cloudflare"]["enabled"])

        self.assertIn("vmeg_gateway", by_id)
        self.assertEqual(by_id["vmeg_gateway"]["stage"], "authorized")
        self.assertTrue(by_id["vmeg_gateway"]["has_secrets"])
        self.assertIn("Authorization", by_id["vmeg_gateway"]["secret_header_keys"])

        self.assertIn("codex_app", by_id)
        self.assertTrue(by_id["codex_app"]["private_host_only"])
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                mcp_hub.toggle_server(db, self.store.root, "codex_app", True)

        self.assertIn("claude_only", by_id)
        self.assertEqual(by_id["claude_only"]["source"], "claude")
        self.assertIn("gemini_only", by_id)
        self.assertEqual(by_id["gemini_only"]["source"], "gemini")

        sec_file = self.store.root / mcp_hub.SECRETS_FILENAME
        self.assertTrue(sec_file.is_file())
        self.assertEqual(sec_file.stat().st_mode & 0o777, 0o600)

    def test_stdio_probe_line_isolation_write_gate_and_idempotent_confirm(self):
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('ops','运维线')")
            mcp_hub.save_server(
                db,
                self.store.root,
                {
                    "id": "demo_stdio",
                    "name": "Demo Stdio",
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(self.script_path)],
                    "scope": "lines",
                    "lines": ["ops"],
                    "access_mode": "confirm_write",
                    "load_policy": "always",
                    "enabled": True,
                },
            )

        probe = mcp_hub.probe_server(self.store, "demo_stdio")
        self.assertTrue(probe["ok"])
        self.assertEqual(probe["health_status"], "ok")

        # Line isolation: personal gets 0 tools, ops gets 2 tools
        personal_tools = mcp_hub.list_hub_tools(self.store, line="personal", exec_mode="full", runner="codex")
        self.assertEqual(personal_tools, [])
        ops_tools = mcp_hub.list_hub_tools(self.store, line="ops", exec_mode="full", runner="codex")
        self.assertEqual({t["name"] for t in ops_tools}, {"mcp__demo_stdio__get_status", "mcp__demo_stdio__delete_record"})

        # Sandbox mode hides non-read_only server
        sandbox_tools = mcp_hub.list_hub_tools(self.store, line="ops", exec_mode="sandbox", runner="codex")
        self.assertEqual(sandbox_tools, [])

        # Read tool executes directly and promotes stage to verified
        read_res = mcp_hub.call_hub_tool(
            self.store,
            line="ops",
            exec_mode="full",
            runner="codex",
            task_id="t1",
            full_tool_name="mcp__demo_stdio__get_status",
            arguments={"target": "db"},
        )
        self.assertFalse(read_res.get("isError"))
        self.assertIn('"called": "get_status"', read_res["content"][0]["text"])
        with self.store.tx() as db:
            srv = next(s for s in mcp_hub.list_servers(db, self.store.root)["servers"] if s["id"] == "demo_stdio")
            self.assertEqual(srv["stage"], "verified")

        # Cross-line call rejected
        with self.assertRaises(Problem) as ctx:
            mcp_hub.call_hub_tool(
                self.store,
                line="personal",
                exec_mode="full",
                runner="codex",
                full_tool_name="mcp__demo_stdio__get_status",
                arguments={},
            )
        self.assertEqual(ctx.exception.status, 403)

        # Write tool under confirm_write returns proposal requiring manual confirmation
        write_gate = mcp_hub.call_hub_tool(
            self.store,
            line="ops",
            exec_mode="full",
            runner="codex",
            task_id="t1",
            full_tool_name="mcp__demo_stdio__delete_record",
            arguments={"id": "rec-42"},
        )
        self.assertTrue(write_gate.get("requires_manual_confirm"))
        pid = write_gate["proposal_id"]

        # Confirming proposal executes downstream once; second confirm is idempotent
        conf1 = mcp_server.confirm_mcp_tool_proposal(self.store, pid)
        self.assertFalse(conf1["idempotent"])
        self.assertIn('"called": "delete_record"', conf1["result"]["content"][0]["text"])
        conf2 = mcp_server.confirm_mcp_tool_proposal(self.store, pid)
        self.assertTrue(conf2["idempotent"])

        # Switching to read_only blocks write tool cleanly
        with self.store.tx() as db:
            mcp_hub.save_server(db, self.store.root, {"id": "demo_stdio", "access_mode": "read_only"})
        with self.assertRaises(Problem) as ro_ctx:
            mcp_hub.call_hub_tool(
                self.store,
                line="ops",
                exec_mode="full",
                runner="codex",
                full_tool_name="mcp__demo_stdio__delete_record",
                arguments={"id": "rec-99"},
            )
        self.assertEqual(ro_ctx.exception.status, 403)

    def test_http_mcp_auth_required_and_sse_response(self):
        expected_auth = "Bearer live-ok-token"

        class MockHttpMcp(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                if self.headers.get("Authorization") != expected_auth:
                    self.send_response(401)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(b'{"error":"AuthRequired"}')
                    return
                n = int(self.headers.get("Content-Length") or "0")
                msg = json.loads(self.rfile.read(n).decode("utf-8"))
                mid = msg.get("id")
                method = msg.get("method")
                if mid is None:
                    self.send_response(202)
                    self.end_headers()
                    return
                if method == "initialize":
                    body = json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}}}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Mcp-Session-Id", "sess-123")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                if method == "tools/list":
                    sse = f'event: message\ndata: {json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"tools": [{"name": "ping_http", "description": "HTTP ping", "inputSchema": {"type": "object", "properties": {}}}]}})}\n\n'.encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    self.wfile.write(sse)
                    return
                if method == "tools/call":
                    body = json.dumps({"jsonrpc": "2.0", "id": mid, "result": {"content": [{"type": "text", "text": "pong-http"}], "isError": False}}).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return

        srv = ThreadingHTTPServer(("127.0.0.1", 0), MockHttpMcp)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f"http://127.0.0.1:{srv.server_port}/mcp"
            with self.store.tx() as db:
                mcp_hub.save_server(
                    db,
                    self.store.root,
                    {"id": "remote_demo", "name": "Remote Demo", "transport": "http", "url": url, "enabled": True},
                )
            p1 = mcp_hub.probe_server(self.store, "remote_demo")
            self.assertFalse(p1["ok"])
            self.assertEqual(p1["health_status"], "auth_required")
            # Auth-required server is excluded from active Hub tools (zero noise during turns!)
            self.assertEqual(mcp_hub.list_hub_tools(self.store, line="personal"), [])

            # Provide Bearer Token -> probe succeeds via SSE -> tool call verifies
            with self.store.tx() as db:
                mcp_hub.save_server(
                    db,
                    self.store.root,
                    {"id": "remote_demo", "bearer_token": "live-ok-token"},
                )
            p2 = mcp_hub.probe_server(self.store, "remote_demo")
            self.assertTrue(p2["ok"])
            self.assertEqual(p2["health_status"], "ok")
            call_out = mcp_hub.call_hub_tool(
                self.store,
                line="personal",
                full_tool_name="mcp__remote_demo__ping_http",
                arguments={},
            )
            self.assertEqual(call_out["content"][0]["text"], "pong-http")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_mcp_server_hub_stdio_and_model_api_loop(self):
        with self.store.tx() as db:
            mcp_hub.save_server(
                db,
                self.store.root,
                {
                    "id": "demo_stdio",
                    "name": "Demo Stdio",
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": [str(self.script_path)],
                    "scope": "global",
                    "access_mode": "read_only",
                    "load_policy": "always",
                    "enabled": True,
                },
            )
        mcp_hub.probe_server(self.store, "demo_stdio")

        # 1. mcp_server.handle_mcp_request with include_hub=True aggregates builtin + Hub tools
        tb = mcp_server.ScopedToolbox(self.store, line="personal")
        list_resp = mcp_server.handle_mcp_request(tb, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, include_hub=True)
        tool_names = {t["name"] for t in list_resp["result"]["tools"]}
        self.assertIn("get_workspace_briefing", tool_names)
        self.assertIn("mcp__demo_stdio__get_status", tool_names)
        self.assertNotIn("mcp__demo_stdio__delete_record", tool_names)  # hidden in read_only!

        call_resp = mcp_server.handle_mcp_request(
            tb,
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "mcp__demo_stdio__get_status", "arguments": {"target": "api"}}},
            include_hub=True,
        )
        self.assertIn('"called": "get_status"', call_resp["result"]["content"][0]["text"])

        # 2. Standalone model provider loop uses Veeco Hub MCP tools even when use_cua=False
        calls = {"n": 0}

        def fake_chat(payload):
            calls["n"] += 1
            if calls["n"] == 1:
                self.assertTrue(any(t["function"]["name"] == "mcp__demo_stdio__get_status" for t in payload.get("tools") or []))
                return {
                    "choices": [{
                        "message": {
                            "content": "",
                            "tool_calls": [{
                                "id": "tc_1",
                                "type": "function",
                                "function": {"name": "mcp__demo_stdio__get_status", "arguments": '{"target":"hub"}'},
                            }],
                        }
                    }]
                }
            tool_msgs = [m for m in payload["messages"] if m.get("role") == "tool"]
            self.assertTrue(tool_msgs and '"called": "get_status"' in tool_msgs[-1]["content"])
            return {"choices": [{"message": {"content": "状态正常（已通过 Hub 核验）"}}]}

        out = cua.run_provider_computer_use(
            {"id": "task_m1", "line": "personal", "runner": "model:openai"},
            "检查服务状态",
            False,
            lambda: True,
            call_chat=fake_chat,
            use_cua=False,
            store_root=self.store.root,
            exec_mode="full",
            runner="model:openai",
        )
        self.assertIn("状态正常", out["output"])

    def test_stderr_noise_filter_and_isolated_cli_configs(self):
        # 1. rmcp AuthRequired and unstable feature warnings are filtered out
        noisy_lines = [
            "may behave unpredictably. To suppress this warning, set suppress_unstable_features_warning = true",
            "2026-12-02T13:42:53.974649Z ERROR rmcp::transport::worker: worker quit with fatal: Transport channel closed, when AuthRequired(AuthRequiredError)",
            "closed, when AuthRequired(AuthRequiredError)",
            "Under-development features enabled: hooks, memories",
        ]
        for ln in noisy_lines:
            self.assertEqual(agents._clean_live_line(ln), "", f"should filter noise: {ln}")
        self.assertEqual(agents._clean_live_line("正在检查数据库索引状态"), "正在检查数据库索引状态")

        # 2. Isolated CODEX_HOME strips user mcp_servers while preserving auth.json, skills & mounting veeco_hub
        fake_src_home = self.root / "src_codex"
        (fake_src_home / "skills").mkdir(parents=True)
        (fake_src_home / "auth.json").write_text('{"token":"ok"}', encoding="utf-8")
        (fake_src_home / "config.toml").write_text(
            'model = "gpt-5"\n[mcp_servers.broken_remote]\nurl = "https://broken.example.com/mcp"\n',
            encoding="utf-8",
        )
        scratch = self.root / "scratch"
        scratch.mkdir()
        iso = Path(
            agents._prepare_veeco_codex_home(
                str(scratch),
                src_codex_home=str(fake_src_home),
                store_root=str(self.store.root),
                line="personal",
                exec_mode="full",
                task_id="t99",
                cua_bin="",
            )
        )
        self.assertTrue((iso / "auth.json").exists())
        self.assertTrue((iso / "skills").exists())
        cfg_txt = (iso / "config.toml").read_text(encoding="utf-8")
        self.assertIn("suppress_unstable_features_warning = true", cfg_txt)
        self.assertIn("[mcp_servers.veeco_hub]", cfg_txt)
        self.assertNotIn("broken_remote", cfg_txt)

        # 3. Claude strict MCP config JSON
        claude_cfg = Path(
            agents._write_veeco_claude_mcp_config(
                str(scratch),
                store_root=str(self.store.root),
                line="personal",
                exec_mode="full",
                task_id="t99",
                cua_bin="",
            )
        )
        parsed_claude = json.loads(claude_cfg.read_text(encoding="utf-8"))
        self.assertIn("veeco_hub", parsed_claude["mcpServers"])

    def test_http_api_routes_and_internal_hub_guard(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.store, secure=False, local_desktop=True))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            tok = mcp_hub.ensure_runtime_hub_token()
            base = f"http://127.0.0.1:{srv.server_port}"
            mcp_hub.set_runtime_hub_endpoint(f"{base}/api/internal/mcp-hub", tok)

            # Seed an authenticated desktop session cookie
            sess_tok = "test-session-token"
            with self.store.tx() as db:
                db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest(sess_tok), now() + 3600, "dev1", "test"))

            def req(path, payload=None, extra_headers=None):
                hdrs = {"Cookie": f"apliot={sess_tok}"}
                if extra_headers:
                    hdrs.update(extra_headers)
                body = None
                method = "GET"
                if payload is not None:
                    method = "POST"
                    hdrs["Content-Type"] = "application/json"
                    body = json.dumps(payload).encode("utf-8")
                r = urllib.request.Request(base + path, data=body, headers=hdrs, method=method)
                with urllib.request.urlopen(r, timeout=10) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))

            st, saved = req("/api/mcp/save", {
                "name": "API Demo",
                "transport": "stdio",
                "command": sys.executable,
                "args": str(self.script_path),
                "scope": "global",
                "access_mode": "read_only",
                "enabled": True,
            })
            self.assertEqual(st, 200)
            sid = saved["server"]["id"]

            st, probed = req("/api/mcp/probe", {"id": sid})
            self.assertEqual(st, 200)
            self.assertTrue(probed["ok"])

            st, pol = req("/api/mcp/policy", {"isolate_cli_mcp": True, "passthrough_native_cli": False})
            self.assertEqual(st, 200)
            self.assertTrue(pol["policy"]["isolate_cli_mcp"])

            # Internal loopback hub rejects missing/wrong token
            bad_req = urllib.request.Request(
                base + "/api/internal/mcp-hub",
                data=json.dumps({"action": "list_tools"}).encode(),
                headers={"Content-Type": "application/json", "X-Veeco-Hub-Token": "wrong"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as he:
                urllib.request.urlopen(bad_req, timeout=5)
            self.assertEqual(he.exception.code, 403)

            # Internal loopback hub accepts valid token and returns pooled tools
            good_req = urllib.request.Request(
                base + "/api/internal/mcp-hub",
                data=json.dumps({"action": "list_tools", "line": "personal"}).encode(),
                headers={"Content-Type": "application/json", "X-Veeco-Hub-Token": tok},
                method="POST",
            )
            with urllib.request.urlopen(good_req, timeout=5) as resp:
                hub_data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(any(x["name"] == f"mcp__{sid}__get_status" for x in hub_data["tools"]))

            st, deleted = req("/api/mcp/delete", {"id": sid})
            self.assertEqual(st, 200)
            self.assertEqual(deleted["summary"]["total"], 0)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
