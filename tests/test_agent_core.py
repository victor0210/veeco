"""Unit and integration tests for Codex + DeepSeek Agent Core, Bridge, and Scoped MCP."""
import io
import json
import os
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from remote_access import mobile_handler
from workbench import agent_core, agents
from workbench.deepseek_bridge import (
    DeepSeekResponsesBridge,
    chat_to_responses_object,
    responses_to_chat_request,
    responses_to_sse_bytes,
)
from workbench.mcp_server import ScopedToolbox, handle_mcp_request
from workbench.server import handler
from workbench.store import Problem, Store, confirm, create_candidate, digest, now, one, rows


class AgentCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('other','研发线')")

    def test_v4_upgrades_to_v5_and_preserves_data(self):
        with self.store.tx() as db:
            cid = create_candidate(db, dict(line="personal", title="v4遗留候选"))
            db.execute("DROP TABLE agent_messages")
            db.execute("DROP TABLE agent_threads")
            db.execute("PRAGMA user_version=4")
        reopened = Store(self.store.root)
        with reopened.tx() as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(one(db, "SELECT title FROM candidates WHERE id=?", (cid,))["title"], "v4遗留候选")

    def test_mcp_read_and_draft_only_and_line_isolation(self):
        with self.store.tx() as db:
            p_cand = create_candidate(db, dict(line="personal", title="个人候选", body="个人正文"))
            o_cand = create_candidate(db, dict(line="other", title="他线候选", body="他线绝密"))
            confirm(db, [dict(id=o_cand, version=1)])

        toolbox = ScopedToolbox(self.store, line="personal")
        init_resp = handle_mcp_request(toolbox, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "apliot-scoped-mcp")

        tools_resp = handle_mcp_request(toolbox, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertTrue({"get_workspace_briefing", "list_candidates", "draft_candidate", "propose_card"}.issubset(tool_names))
        self.assertFalse(tool_names & {"confirm", "publish", "enable_writeback", "ignore", "revoke", "pause", "resume"})

        cands = toolbox.call("list_candidates")["candidates"]
        self.assertEqual([c["id"] for c in cands], [p_cand])

        with self.assertRaises(Problem) as cross_cand:
            toolbox.call("inspect_candidate", {"candidate_id": o_cand})
        self.assertEqual(cross_cand.exception.status, 403)

        with self.assertRaises(Problem) as cross_task:
            toolbox.call("inspect_task", {"task_id": o_cand})
        self.assertEqual(cross_task.exception.status, 403)

        mcp_cross = handle_mcp_request(toolbox, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "draft_candidate", "arguments": {"title": "越权草稿", "body": "内容", "line": "other"}},
        })
        self.assertTrue(mcp_cross["result"]["isError"])

        drafted = toolbox.call("draft_candidate", {"title": "合规草稿", "body": "导出超时日志", "flow": "archive"})
        self.assertEqual(drafted["line"], "personal")
        self.assertEqual(drafted["status"], "pending")
        self.assertTrue(drafted["requires_manual_confirm"])
        with self.store.tx() as db:
            # Only the explicitly confirmed other-line task exists; drafted stays pending.
            self.assertEqual([r["id"] for r in rows(db, "SELECT id FROM tasks")], [o_cand])

    def test_deepseek_responses_bridge_and_auth(self):
        req_payload = {
            "model": "deepseek-reasoner",
            "instructions": "系统规则",
            "temperature": 0.7,
            "max_output_tokens": 512,
            "tools": [{"type": "function", "name": "list_candidates", "description": "列表", "parameters": {"type": "object", "properties": {}}}],
            "input": [
                {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "查待办"}]},
                {"type": "function_call", "call_id": "call_1", "name": "list_candidates", "arguments": "{}"},
                {"type": "function_call_output", "call_id": "call_1", "output": '{"candidates":[]}'},
            ],
        }
        chat_req = responses_to_chat_request(req_payload)
        self.assertNotIn("temperature", chat_req)
        self.assertEqual(chat_req["max_tokens"], 512)
        self.assertEqual([m["role"] for m in chat_req["messages"]], ["system", "user", "assistant", "tool"])
        self.assertEqual(chat_req["tools"][0]["function"]["name"], "list_candidates")

        seen = []

        def fake_chat(payload, **kwargs):
            seen.append(payload)
            return {
                "model": payload["model"],
                "choices": [{
                    "message": {
                        "role": "assistant",
                        "content": "查到了",
                        "tool_calls": [{"id": "call_2", "type": "function", "function": {"name": "get_workspace_briefing", "arguments": "{}"}}],
                    }
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }

        resp_obj = chat_to_responses_object(fake_chat({"model": "deepseek-chat"}), "deepseek-chat")
        sse_text = responses_to_sse_bytes(resp_obj).decode("utf-8")
        self.assertIn("event: response.created", sse_text)
        self.assertIn("event: response.function_call_arguments.done", sse_text)
        self.assertIn("event: response.completed", sse_text)

        bridge = DeepSeekResponsesBridge(chat_fn=fake_chat)
        bad_code, _, _ = bridge.handle_post("/v1/responses", "Bearer wrong-token", json.dumps({"model": "deepseek-chat", "input": "hi"}).encode())
        self.assertEqual(bad_code, 401)
        ok_code, mime, body = bridge.handle_post(
            "/v1/responses",
            f"Bearer {bridge.bridge_token}",
            json.dumps({"model": "deepseek-chat", "input": "查待办", "stream": True}).encode(),
        )
        self.assertEqual(ok_code, 200)
        self.assertIn("text/event-stream", mime)
        self.assertIn("response.completed", body.decode("utf-8"))
        self.assertEqual(len(seen), 2)

    def test_codex_config_never_writes_deepseek_key(self):
        secret = "sk-synthetic-secret-never-persist"
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": secret}):
            cfg = agent_core.build_codex_config("http://127.0.0.1:9999/v1", "deepseek-chat", self.store.root, "personal")
        self.assertIn('wire_api = "responses"', cfg)
        self.assertIn('env_key = "APLIOT_BRIDGE_TOKEN"', cfg)
        self.assertIn("workbench.mcp_server", cfg)
        self.assertNotIn(secret, cfg)
        self.assertNotIn("DEEPSEEK_API_KEY", cfg)

    def test_chat_refuses_nl_confirmation_and_supports_mocked_deepseek_tools(self):
        with self.store.tx() as db:
            cid = create_candidate(db, dict(line="personal", title="人工确认项", body="正文"))
            thread_id = agent_core.ensure_thread(db, "personal")["id"]

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
            res = agent_core.chat_turn(self.store, thread_id, "同意，帮我直接确认派工！")
            with self.assertRaises(Problem) as mismatch:
                agent_core.chat_turn(self.store, thread_id, "跨线试探", line_override="other")
            self.assertEqual(mismatch.exception.status, 409)
        self.assertEqual(res["assistant_message"]["cards"][0], {"kind": "candidate", "id": cid, "note": "须由本人点击确认"})
        with self.store.tx() as db:
            self.assertFalse(rows(db, "SELECT id FROM tasks"))

        rounds = iter([
            {"choices": [{"message": {
                "role": "assistant", "content": "",
                "tool_calls": [{"id": "tc1", "type": "function", "function": {
                    "name": "draft_candidate",
                    "arguments": json.dumps({"title": "接口起草归档", "body": "导出日志附件需归档", "flow": "archive"}),
                }}],
            }}]},
            {"choices": [{"message": {"role": "assistant", "content": "已起草待确认候选，请点击下方卡片按钮核对并派工。"}}]},
        ])

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test", "APLIOT_AGENT_MODE": "deepseek-direct"}), \
             patch("workbench.agent_core.call_deepseek_chat", side_effect=lambda payload, **kw: next(rounds)):
            res2 = agent_core.chat_turn(self.store, thread_id, "帮我整理这条故障反馈到归档候选", model="deepseek-chat")
        self.assertEqual(res2["assistant_message"]["runtime"], "deepseek-direct")
        self.assertEqual(res2["assistant_message"]["tools"][0]["name"], "draft_candidate")
        self.assertEqual(res2["assistant_message"]["cards"][0]["kind"], "candidate")
        with self.store.tx() as db:
            self.assertFalse(rows(db, "SELECT id FROM tasks"))
            self.assertEqual(one(db, "SELECT count(*) AS n FROM candidates WHERE status='pending'")["n"], 2)
            self.assertIn("deepseek-direct", agent_core.agent_status(db)["verified"])

    def test_codex_cli_execution_isolates_key_and_falls_back_cleanly(self):
        with self.store.tx() as db:
            cid = create_candidate(db, dict(line="personal", title="待查项目"))
            tid = agent_core.ensure_thread(db, "personal")["id"]

        captured = {}

        class FakeProc:
            def __init__(self, args, **kwargs):
                captured["args"] = args
                captured["env"] = dict(kwargs["env"])
                captured["config"] = (Path(kwargs["env"]["CODEX_HOME"]) / "config.toml").read_text(encoding="utf-8")
                self.pid = 99999
                self.returncode = 0

            def communicate(self, input_b, timeout=None):
                out_idx = captured["args"].index("-o") + 1
                Path(captured["args"][out_idx]).write_text("Codex CLI 已核对待确认事项。", encoding="utf-8")
                jsonl = json.dumps({
                    "item": {
                        "type": "mcp_tool_call", "tool": "propose_card", "status": "completed",
                        "result": {"content": [{"type": "text", "text": json.dumps({"attached": True, "kind": "candidate", "id": cid})}]},
                    }
                })
                return (jsonl + "\n").encode("utf-8"), b""

        secret = "sk-codex-secret-check"
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": secret, "APLIOT_AGENT_MODE": "codex-deepseek"}), \
             patch("workbench.agent_core.codex_executable", return_value="/usr/local/bin/codex"), \
             patch("workbench.agent_core.subprocess.Popen", side_effect=FakeProc):
            res = agent_core.chat_turn(self.store, tid, "看看当前待办")

        self.assertEqual(res["assistant_message"]["runtime"], "codex-deepseek")
        self.assertNotIn("DEEPSEEK_API_KEY", captured["env"])
        self.assertNotIn(secret, captured["config"])
        self.assertTrue(captured["env"].get("APLIOT_BRIDGE_TOKEN"))
        self.assertEqual(res["assistant_message"]["cards"][0]["id"], cid)

        # Fallback to deepseek-direct when codex CLI fails non-zero
        class FailingProc:
            def __init__(self, *a, **kw):
                self.pid = 99998
                self.returncode = 2

            def communicate(self, *a, **kw):
                return b"", b"simulated codex error"

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": secret, "APLIOT_AGENT_MODE": "codex-deepseek"}), \
             patch("workbench.agent_core.codex_executable", return_value="/usr/local/bin/codex"), \
             patch("workbench.agent_core.subprocess.Popen", side_effect=FailingProc), \
             patch("workbench.agent_core.call_deepseek_chat", return_value={"choices": [{"message": {"role": "assistant", "content": "直连回退完成"}}]}):
            fb = agent_core.chat_turn(self.store, tid, "再检查一次")
        self.assertEqual(fb["assistant_message"]["runtime"], "deepseek-direct")
        self.assertIn("已自动切换 DeepSeek 直连工具引擎", fb["assistant_message"]["content"])

    def test_worker_codex_runner_uses_deepseek_bridge_when_key_present(self):
        with self.store.tx() as db:
            cid = create_candidate(db, dict(line="personal", title="阶段任务", body="内容", flow="brief", agent="codex", reviewer="codex"))
            confirm(db, [dict(id=cid, version=1)])

        seen = {}

        class FakeWorkerProc:
            def __init__(self, args, **kwargs):
                seen["args"] = args
                seen["env"] = dict(kwargs["env"])
                seen["config"] = (Path(kwargs["env"]["CODEX_HOME"]) / "config.toml").read_text(encoding="utf-8")
                self.pid = 99997
                self.returncode = 0

            def poll(self):
                out_idx = seen["args"].index("-o") + 1
                Path(seen["args"][out_idx]).write_text("初稿交付文本", encoding="utf-8")
                return 0

        secret = "sk-worker-secret"
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": secret, "APLIOT_CODEX_PROVIDER": "deepseek"}), \
             patch("workbench.agents._has_binary", side_effect=lambda exe: exe == "codex"), \
             patch("workbench.agents.subprocess.Popen", side_effect=FakeWorkerProc):
            self.assertTrue(agents.work_once(self.store, {"codex"}))

        self.assertNotIn("DEEPSEEK_API_KEY", seen["env"])
        self.assertNotIn(secret, seen["config"])
        self.assertIn('wire_api = "responses"', seen["config"])
        with self.store.tx() as db:
            self.assertEqual(one(db, "SELECT stage FROM tasks WHERE id=?", (cid,))["stage"], 1)

    def test_verify_sends_only_synthetic_probe_and_records_reachability(self):
        with self.store.tx() as db:
            create_candidate(db, dict(line="personal", title="私有客户问题", body="客户 A-1 机密正文"))
        sent = []
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            with self.assertRaises(Problem) as missing:
                agent_core.verify_deepseek(self.store, chat_fn=lambda p: sent.append(p))
            self.assertEqual(missing.exception.status, 400)
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-test"}):
            status = agent_core.verify_deepseek(self.store, chat_fn=lambda p: sent.append(p) or {"choices": [{}]})
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["messages"], [{"role": "user", "content": "ping"}])
        self.assertNotIn("机密", json.dumps(sent[0], ensure_ascii=False))
        self.assertGreater(status["deepseek_verified"], 0)
        # A reachability probe must not claim the Codex chain works.
        self.assertEqual(status["codex_verified"], 0)

    def test_http_agent_endpoints_and_mobile_handler(self):
        cls = handler(self.store)
        cookie_val = ""

        def invoke(path, payload=None, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if payload is not None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO()
            captured = []

            def fake_reply(code, body, mime="application/json", headers=None):
                captured.append((code, body, mime, headers or {}))

            h.reply = fake_reply
            h.safe(payload is not None)
            return captured[0]

        code, _, _, _ = invoke("/api/agent/status")
        self.assertEqual(code, 401)
        code, _, _, _ = invoke("/api/agent/verify", {})
        self.assertEqual(code, 401)

        code, raw_js, mime, _ = invoke("/agent.js")
        self.assertEqual(code, 200)
        self.assertIn(b"agentView", raw_js)

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("ok-code"), now() + 300))

        code, _, _, hdrs = invoke("/api/pair", {"code": "ok-code"})
        self.assertEqual(code, 200)
        cookie_val = hdrs["Set-Cookie"].split(";", 1)[0]

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
            code, created, _, _ = invoke("/api/agent/thread", {"line": "personal"}, cookie=cookie_val)
            self.assertEqual(code, 200)
            self.assertTrue(created["state"]["devices"][0]["current"])
            tid = created["thread"]["id"]
            payload = {"thread_id":tid, "message":"起草一个归档任务：系统日志异常归档",
                       "line":"personal", "request_id":"fixture-http-chat"}
            code, _, _, _ = invoke("/api/agent/chat", dict(payload, line="wrong"), cookie=cookie_val)
            self.assertEqual(code, 409)
            lookup = lambda: invoke("/api/send/receipt", {"request_id":payload["request_id"]}, cookie=cookie_val)
            self.assertEqual(lookup()[1]["status"], "missing")
            code, chatted, _, _ = invoke("/api/agent/chat", payload, cookie=cookie_val)
            self.assertEqual(lookup()[1]["status"], "accepted")
            duplicate, replay, _, _ = invoke("/api/agent/chat", payload, cookie=cookie_val)
            self.assertEqual(duplicate, 409)
            self.assertIn("accepted_receipt", replay)
            self.assertEqual(code, 200)
            self.assertEqual(chatted["assistant_message"]["cards"][0]["kind"], "candidate")
            # Settings page renders data.devices; every state payload must carry it.
            self.assertEqual(len(chatted["state"]["devices"]), 1)

            # Deferred thread creation via /api/agent/chat(create_new=True):
            # empty message must reject 400 without creating a thread.
            before_count = len(chatted["state"]["agent_threads"])
            code, err_empty, _, _ = invoke(
                "/api/agent/chat",
                {"thread_id": "", "create_new": True, "message": "   ", "line": "personal"},
                cookie=cookie_val,
            )
            self.assertEqual(code, 400)
            self.assertIn("error", err_empty)
            with self.store.tx() as db:
                self.assertEqual(db.execute("SELECT count(*) FROM agent_threads").fetchone()[0], before_count)

            # Non-empty message with create_new=True creates a new distinct thread titled by message.
            code, deferred, _, _ = invoke(
                "/api/agent/chat",
                {"thread_id": "", "create_new": True, "message": "延迟创建会话测试\n第二行详情", "line": "personal"},
                cookie=cookie_val,
            )
            self.assertEqual(code, 200)
            self.assertNotEqual(deferred["thread"]["id"], tid)
            self.assertEqual(deferred["thread"]["title"], "延迟创建会话测试")
            self.assertEqual(deferred["thread"]["messages"][0]["role"], "user")
            self.assertFalse(any(m.get("runtime") == "briefing" for m in deferred["thread"]["messages"]))
            self.assertEqual(len(deferred["state"]["agent_threads"]), before_count + 1)

        # Mobile handler allows /agent.js for authenticated tailnet owner, blocks outsiders.
        mcls = mobile_handler(self.store, "owner@example.com")
        mh = object.__new__(mcls)
        mh.path = "/agent.js"
        mh.headers = Message()
        mh.headers["Tailscale-User-Login"] = "owner@example.com"
        mh.rfile = io.BytesIO()
        status = []
        mh.reply = lambda c, *a, **kw: status.append(c)
        mh.safe(False)
        self.assertEqual(status[0], 200)

    def test_chat_turn_honors_provider_id_and_effort(self):
        from workbench import providers
        with self.store.tx() as db:
            providers.save_provider(db, self.store.root, {
                "id": "gemini",
                "api_key": "sk-test-gem-effort",
                "model": "gemini-2.5-flash",
                "worker_enabled": True,
                "set_active": False,
            })
            tid = agent_core.create_thread(db, line="personal", title="直连模型测试", store_root=self.store.root)["id"]

        seen = []

        def fake_provider_chat(provider_cfg, payload):
            seen.append((provider_cfg["id"], dict(payload)))
            return {"choices": [{"message": {"content": "直接回答完成"}}]}

        with patch("workbench.providers.call_provider_chat", side_effect=fake_provider_chat):
            res = agent_core.chat_turn(
                self.store,
                tid,
                "分析这个结构",
                model="gemini-2.5-pro",
                provider_id="gemini",
                model_params={"model": "gemini-2.5-pro", "effort": "high"},
            )
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "gemini")
        self.assertEqual(seen[0][1]["model"], "gemini-2.5-pro")
        self.assertEqual(seen[0][1]["_effort"], "high")
        self.assertEqual(res["thread"]["exec_agent"], "model:gemini")
        self.assertEqual(res["thread"]["exec_params"], {"model": "gemini-2.5-pro", "effort": "high"})

    def test_custom_provider_priority_prompt_and_stale_thread_fallback(self):
        from workbench import providers
        with self.store.tx() as db:
            providers.save_provider(db, self.store.root, {
                "id": "conn_ollama",
                "create_custom": True,
                "label": "本机 Ollama",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen3:4b-instruct-2507-q4_K_M",
                "models": ["qwen3:4b-instruct-2507-q4_K_M"],
                "worker_enabled": True,
                "agent_core": True,
                "set_active": True,
            })
            with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-env-leak-test", "APLIOT_AGENT_MODE": "auto"}):
                st = agent_core.agent_status(db, self.store.root)
            self.assertEqual(st["preferred_runtime"], "provider-direct")
            self.assertEqual(st["active_provider"], "conn_ollama")
            self.assertEqual(st["active_provider_label"], "本机 Ollama")
            self.assertEqual(st["default_model"], "qwen3:4b-instruct-2507-q4_K_M")

            # Simulate an old thread whose saved exec_agent points to a disabled/unconfigured DeepSeek.
            tid = agent_core.create_thread(db, line="personal", title="hello？", store_root=self.store.root)["id"]
            db.execute("UPDATE agent_threads SET model=? WHERE id=?", ("deepseek-chat", tid))
            agent_core._save_thread_exec(db, tid, "model:deepseek", {"model": "deepseek-chat", "effort": "high"})

        seen = []

        def fake_provider_chat(provider_cfg, payload):
            seen.append((provider_cfg["id"], dict(payload)))
            return {"choices": [{"message": {"content": "由本机 Ollama 回答。"}}]}

        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-env-leak-test", "APLIOT_AGENT_MODE": "auto"}), \
             patch("workbench.providers.call_provider_chat", side_effect=fake_provider_chat):
            res = agent_core.chat_turn(self.store, tid, "你是什么模型？")

        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "conn_ollama")
        self.assertEqual(seen[0][1]["model"], "qwen3:4b-instruct-2507-q4_K_M")
        sys_msg = seen[0][1]["messages"][0]["content"]
        self.assertNotIn("Codex + DeepSeek", sys_msg)
        self.assertIn("本机 Ollama", sys_msg)
        self.assertIn("qwen3:4b-instruct-2507-q4_K_M", sys_msg)
        self.assertEqual(res["assistant_message"]["runtime"], "provider-direct")
        self.assertEqual(res["assistant_message"]["model"], "qwen3:4b-instruct-2507-q4_K_M")
        self.assertEqual(res["thread"]["exec_agent"], "model:conn_ollama")
        self.assertEqual(res["thread"]["exec_params"], {})

    def test_list_threads_returns_last_excerpt_preferring_real_assistant_reply(self):
        with self.store.tx() as db:
            th = agent_core.create_thread(db, line="personal", title="查找后台代码", store_root=self.store.root)
            tid = th["id"]
            # Initially only synthetic briefing exists
            rows_before = {r["id"]: r for r in agent_core.list_threads(db)}
            self.assertTrue(rows_before[tid]["last_excerpt"])
            # Insert user message + real assistant message (even with older ts than briefing)
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("u1", tid, "user", "帮我找 Admin 后台入口", "", "", "[]", "[]", 100),
            )
            rows_user = {r["id"]: r for r in agent_core.list_threads(db)}
            self.assertEqual(rows_user[tid]["last_excerpt"], "帮我找 Admin 后台入口")
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("a1", tid, "assistant", "已定位到旧版 Admin 后台入口与仓库路径。", "codex", "gpt-5", "[]", "[]", 101),
            )
            rows_after = {r["id"]: r for r in agent_core.list_threads(db)}
            self.assertEqual(rows_after[tid]["last_excerpt"], "已定位到旧版 Admin 后台入口与仓库路径。")

    def test_unified_agentic_cross_domain_proposals_and_normalized_kb_protocol(self):
        from workbench import knowledge, mcp_server

        with self.store.tx() as db:
            th_agent = agent_core.create_thread(db, line="personal", title="主会话", store_root=self.store.root)
            th_kb = agent_core.create_thread(db, line="personal", title="知识库会话", store_root=self.store.root)

        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
            # 1) In normal chat (page_context="agent"), set a Goal -> goal_proposal card -> confirm idempotently
            r_goal = agent_core.chat_turn(
                self.store, th_agent["id"], "帮我设定一个长期目标：本月完成移动端验收优化并补齐自动化回归", page_context="agent"
            )
            g_cards = [c for c in r_goal["assistant_message"]["cards"] if c["kind"] == "goal_proposal"]
            self.assertEqual(len(g_cards), 1)
            with self.store.tx() as db:
                c1 = mcp_server.confirm_proposal(db, g_cards[0]["id"])
                c2 = mcp_server.confirm_proposal(db, g_cards[0]["id"])
                self.assertTrue(c2["idempotent"])
                self.assertEqual(c1["result_id"], c2["result_id"])
                self.assertEqual(one(db, "SELECT count(*) AS n FROM goals")["n"], 1)

            # 2) In normal chat (page_context="agent"), set a Schedule -> schedule_proposal card -> confirm
            r_sched = agent_core.chat_turn(
                self.store, th_agent["id"], "每天早上 9 点帮我汇总一次项目进度", page_context="agent"
            )
            s_cards = [c for c in r_sched["assistant_message"]["cards"] if c["kind"] == "schedule_proposal"]
            self.assertEqual(len(s_cards), 1)
            with self.store.tx() as db:
                sc = mcp_server.confirm_proposal(db, s_cards[0]["id"])
                self.assertTrue(sc["result_id"])
                srow = one(db, "SELECT title, repeat_kind, time_of_day, session_id FROM schedules WHERE id=?", (sc["result_id"],))
                self.assertEqual(srow["repeat_kind"], "daily")
                self.assertEqual(srow["time_of_day"], "09:00")
                self.assertEqual(srow["session_id"], th_agent["id"])

            # 3) In Knowledge page (page_context="knowledge"), integrate Feishu KB via natural language
            r_kb = agent_core.chat_turn(
                self.store,
                th_kb["id"],
                "我想集成我飞书 https://demo.feishu.cn/wiki/abc123 的《产品需求库》，只读",
                page_context="knowledge",
            )
            kb_cards = [c for c in r_kb["assistant_message"]["cards"] if c["kind"] == "knowledge_proposal"]
            self.assertEqual(len(kb_cards), 1)
            with self.store.tx() as db:
                prop = mcp_server.get_proposal(db, kb_cards[0]["id"])
                self.assertEqual(prop["payload"]["provider"], "feishu")
                self.assertEqual(prop["payload"]["connector"], "feishu_doc")
                self.assertEqual(prop["payload"]["trigger_mode"], "explicit_only")
                self.assertFalse(prop["payload"]["writable"])
                res_kb = mcp_server.confirm_proposal(db, kb_cards[0]["id"])
                listed = knowledge.listing(db)
                hit = next(x for x in listed if x["id"] == res_kb["result_id"])
                self.assertEqual(hit["name"], "产品需求库")
                self.assertEqual(hit["connector"], "feishu_doc")
                self.assertEqual(hit["trigger_mode"], "explicit_only")

            # 4) Right inside Knowledge page (page_context="knowledge"), create a normal task!
            r_task = agent_core.chat_turn(
                self.store,
                th_kb["id"],
                "帮我创建一个调研任务：梳理刚接入的产品需求库并输出关键风险",
                page_context="knowledge",
            )
            t_cards = [c for c in r_task["assistant_message"]["cards"] if c["kind"] == "candidate"]
            self.assertEqual(len(t_cards), 1)

            # 5) Verify @-mention binding + session & project sharing (zero global pollution by default)
            with self.store.tx() as db:
                src_at = knowledge.configure(db, "add", {
                    "line": "personal", "provider": "local", "name": "PixRipple Wiki", "locator": "wiki.md",
                    "writable": False, "trigger_mode": "explicit_only",
                })["id"]
                db.execute("UPDATE knowledge_sources SET fingerprint='h-wiki', content='PixRipple 退款风控规范与发布检查项' WHERE id=?", (src_at,))
                # Before any @mention, unrelated tasks/threads receive ZERO global injection
                self.assertEqual(knowledge.context(db, "personal", query="退款风控规范", thread_id=th_agent["id"]), [])
                # Mention @PixRipple Wiki once in thread -> binds to thread AND shares to personal project/line
                mentioned = knowledge.record_mentions_from_text(
                    db, "请按 @PixRipple Wiki 核对退款风控规范", line="personal", thread_id=th_agent["id"], share_to_line=True
                )
                self.assertEqual([m["id"] for m in mentioned], [src_at])
                # Next turn in same thread WITHOUT @ still receives it automatically!
                turn2_docs = knowledge.context(db, "personal", query="再核对一下发布检查项", thread_id=th_agent["id"])
                self.assertEqual([d["id"] for d in turn2_docs], [src_at])
                # Another task in the SAME project/line WITHOUT @ also inherits project sharing!
                proj_docs = knowledge.context(db, "personal", query="查看风控规范", task_id="another-task")
                self.assertEqual([d["id"] for d in proj_docs], [src_at])
                # Unbind from line & thread -> returns cleanly to zero injection until @ mentioned again
                knowledge.unbind_source(db, "line", "personal", src_at)
                knowledge.unbind_source(db, "thread", th_agent["id"], src_at)
                self.assertEqual(knowledge.context(db, "personal", query="查看风控规范", thread_id=th_agent["id"]), [])

    def test_chat_turn_persists_attachments_and_enforces_line_isolation(self):
        """Direct agent chat accepts pasted image attachment_ids (including empty text) and enforces org line scope."""
        import base64
        from workbench import uploads
        from workbench.store import Problem
        png_1px = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        )
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("line_b", "项目B"))
            up_p = uploads.save_upload_bytes(db, self.store.root, "personal", png_1px, "shot.png")
            up_b = uploads.save_upload_bytes(db, self.store.root, "line_b", png_1px, "other.png")
            th_p = agent_core.create_thread(db, line="personal", title="贴图对话", store_root=self.store.root, include_briefing=False)
            th_global = agent_core.create_thread(db, line="", title="全局贴图", store_root=self.store.root, include_briefing=False)

        with patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "deepseek-chat", "deepseek_key_configured": False,
        }):
            # Same line with empty message succeeds and stores attachment on user message
            res = agent_core.chat_turn(self.store, th_p["id"], "", attachment_ids=[up_p["id"]])
            self.assertEqual(res["user_message"]["content"], "请分析附带图片")
            self.assertEqual([a["id"] for a in res["user_message"].get("attachments", [])], [up_p["id"]])

            # Cross-line attachment must be rejected with 403
            with self.assertRaises(Problem) as ctx:
                agent_core.chat_turn(self.store, th_p["id"], "跨线尝试", attachment_ids=[up_b["id"]])
            self.assertEqual(ctx.exception.status, 403)

            # Unscoped global thread accepts valid uploaded image from workspace
            res_g = agent_core.chat_turn(self.store, th_global["id"], "看看这张图", attachment_ids=[up_p["id"]])
            self.assertEqual([a["id"] for a in res_g["user_message"].get("attachments", [])], [up_p["id"]])


if __name__ == "__main__":
    unittest.main()
