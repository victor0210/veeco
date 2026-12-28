"""End-to-end tests for Direct Proxy mode (`approval_mode='direct'` / `flow='direct'`).

Covers all P0/P1 invariants across real SQLite Store, agent_core.chat_turn,
store.claim/continue_task/finish/archive, agents prompt builders & env hygiene,
native_agent.LocalWorkspaceTools read-only extra project roots, line reassignment
session reset, secretary_prep verification classification, and HTTP 403 guard.
"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workbench import (
    agent_core,
    agents,
    bot_hub,
    harness,
    line_routing,
    native_agent,
    secretary_prep,
    store as store_mod,
    task_sessions,
)
from workbench.store import Problem, Store, claim, confirm, continue_task, create_candidate, finish


class DirectProxyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="veeco-direct-test-")
        self.root = Path(self.tmp.name)
        self.data_dir = self.root / "data"
        self.store = Store(self.data_dir)
        self.proj_a = self.root / "proj_alpha"
        self.proj_b = self.root / "proj_beta"
        self.proj_a.mkdir(parents=True)
        self.proj_b.mkdir(parents=True)
        (self.proj_a / "AGENTS.md").write_text("# Alpha Rules\n", encoding="utf-8")
        (self.proj_a / "hello.py").write_text("VALUE = 42\n", encoding="utf-8")
        (self.proj_b / "beta.txt").write_text("beta secret note\n", encoding="utf-8")
        # Create fake .git/HEAD to verify pure file I/O branch detection
        (self.proj_a / ".git").mkdir()
        (self.proj_a / ".git" / "HEAD").write_text("ref: refs/heads/feat/alpha-main\n", encoding="utf-8")
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO lines(id,name,share) VALUES('alpha','Alpha',0)")
            db.execute("INSERT OR REPLACE INTO lines(id,name,share) VALUES('beta','Beta',0)")
            db.execute(
                "INSERT OR REPLACE INTO line_contexts(line,root_path,git_mode,instructions,auto_docs,default_flow,default_agent,updated) "
                "VALUES('alpha',?,'direct','VERY_VERBOSE_TEMPLATE_SHOULD_NOT_LEAK',1,'build','auto',1)",
                (str(self.proj_a),),
            )
            db.execute(
                "INSERT OR REPLACE INTO line_contexts(line,root_path,git_mode,instructions,auto_docs,default_flow,default_agent,updated) "
                "VALUES('beta',?,'direct','',1,'build','auto',1)",
                (str(self.proj_b),),
            )
            self.bot_thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_bot_hub_approval_mode_accepts_direct_and_keeps_default_turbo(self) -> None:
        self.assertIn("direct", bot_hub.APPROVAL_MODES)
        self.assertEqual(bot_hub.DEFAULT_APPROVAL_MODE, "turbo")
        with self.store.tx() as db:
            cfg = bot_hub.update_config(db, {"approval_mode": "direct"})
            self.assertEqual(cfg["approval_mode"], "direct")
            self.assertTrue(cfg["auto_start_low_risk"])
            reloaded = bot_hub.get_config(db)
            self.assertEqual(reloaded["approval_mode"], "direct")

    def test_chat_turn_direct_bypasses_harness_resolves_auto_and_writes_receipt(self) -> None:
        with mock.patch.object(harness, "turn", side_effect=AssertionError("harness.turn must not run in direct mode")), \
             mock.patch.object(agents, "available", return_value={"codex", "antigravity", "local"}), \
             mock.patch.object(agents, "wake_workers") as wake_mock:
            res = agent_core.chat_turn(
                self.store,
                self.bot_thread["id"],
                "帮我查一下 Alpha 项目里的 VALUE 是多少",
                line_override="",
                cli_agent="auto",
                page_context="bot",
                approval_mode="direct",
                remember_selection=False,
            )
        dtid = res.get("direct_task_id")
        self.assertTrue(dtid)
        self.assertTrue(res.get("auto_started"))
        wake_mock.assert_called_once()
        # Assistant receipt & standard task card written for backward-compat mobile clients
        cards = res["assistant_message"]["cards"]
        self.assertEqual(cards[0]["kind"], "task")
        self.assertEqual(cards[0]["id"], dtid)
        self.assertTrue(res["assistant_message"]["runtime"].startswith("direct:"))

        with self.store.read() as db:
            c = db.execute("SELECT flow, agent, reviewer, criteria FROM candidates WHERE id=?", (dtid,)).fetchone()
            self.assertEqual(c["flow"], "direct")
            self.assertNotEqual(c["agent"], "auto")
            self.assertIn(c["agent"], ("antigravity", "codex"))
            self.assertEqual(c["reviewer"], c["agent"])
            self.assertEqual(c["criteria"], "")
            phases = store_mod.task_phases(db, dtid, "direct")
            self.assertEqual(phases, ["直接回复"])
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", (f"task_stage_specs:{dtid}",)).fetchone())
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", (f"task_todolist:{dtid}",)).fetchone())

    def test_claim_direct_strips_middleware_and_provides_projects_index_when_unbound(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT INTO notes VALUES('n1','alpha',NULL,'OLD_STALE_MEMORY_TIP',1)")
            cid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "查两个项目",
                    "body": "帮我看看两个项目",
                    "flow": "direct",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                source="直连代理",
            )
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?, '1')", (f"task_direct_proxy:{cid}",))
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex", "local"})
        self.assertIsNotNone(job)
        self.assertTrue(job["direct_proxy"])
        self.assertIs(job.get("_mcp_isolate"), False)
        self.assertEqual(job["notes"], [])
        self.assertEqual(job["shared"], [])
        self.assertEqual(job["peer_contexts"], [])
        self.assertIsNone(job["todolist"])
        self.assertIsNone(job["handoff_context"])
        self.assertEqual(job["team_directory_hint"], "")
        idx = job["direct_projects_index"]
        names = {p["name"] for p in idx}
        self.assertEqual(names, {"Alpha", "Beta"})
        alpha = next(p for p in idx if p["name"] == "Alpha")
        self.assertEqual(alpha["git_branch"], "feat/alpha-main")

        # Prompt must contain raw user input + projects index, zero criteria / old memory / boilerplate
        prompt = agents._build_prompt(job, True, False, [])
        self.assertIn("帮我看看两个项目", prompt)
        self.assertIn("本机项目目录索引", prompt)
        self.assertIn("feat/alpha-main", prompt)
        self.assertNotIn("OLD_STALE_MEMORY_TIP", prompt)
        self.assertNotIn("VERY_VERBOSE_TEMPLATE_SHOULD_NOT_LEAK", prompt)
        self.assertNotIn("VEECO_QUESTION", prompt)
        self.assertNotIn("apliot-browser", prompt)

    def test_claim_bound_project_strips_instructions_and_excerpts(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "读 Alpha",
                    "body": "看下 hello.py",
                    "flow": "direct",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                source="直连代理",
            )
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex", "local"})
        self.assertEqual(job["project_context"]["root_path"], str(self.proj_a))
        self.assertEqual(job["project_context"]["git_branch"], "feat/alpha-main")
        self.assertNotIn("instructions", job["project_context"])
        self.assertNotIn("doc_excerpts", job["project_context"])
        self.assertEqual(job["direct_projects_index"], [])

    def test_continue_task_locks_direct_flow_and_non_resuming_cli_gets_plain_history(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "初始查询",
                    "body": "第一句问题",
                    "flow": "direct",
                    "agent": "gemini",
                    "reviewer": "gemini",
                },
                source="直连代理",
            )
            confirm(db, [{"id": cid, "version": 1}])
            job1 = claim(db, {"gemini", "local"})
            finish(db, job1, result={"output": "第一句回答"})
            # Neither quick phrase nor build-like phrase may mutate flow away from `direct`
            continue_task(db, cid, {"prompt": "hi"})
            self.assertEqual(db.execute("SELECT flow FROM candidates WHERE id=?", (cid,)).fetchone()[0], "direct")
            job2 = claim(db, {"gemini", "local"})
            finish(db, job2, result={"output": "hi reply"})
            continue_task(db, cid, {"prompt": "帮我修改 hello.py 并运行 pytest 验证"})
            c_row = db.execute("SELECT flow, criteria FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual(c_row["flow"], "direct")
            self.assertEqual(c_row["criteria"], "")
            job3 = claim(db, {"gemini", "local"})
            # Also confirm archive did not pollute notes memory
            self.assertEqual(db.execute("SELECT count(*) FROM notes WHERE task=?", (cid,)).fetchone()[0], 0)
        p_gemini = agents._build_prompt(job3, True, False, [])
        self.assertIn("用户: 第一句问题", p_gemini)
        self.assertIn("助手: 第一句回答", p_gemini)
        self.assertIn("帮我修改 hello.py 并运行 pytest 验证", p_gemini)
        self.assertNotIn('"criteria"', p_gemini)

        # Native resume continuation prompt is minimal raw text (no JSON / Veeco headers)
        cont = agents._build_continuation_prompt(
            {**job3, "runner": "codex"},
            True,
            False,
            [],
            session_plan={"resume_reason": "followup_round", "delta_materials": []},
        )
        self.assertEqual(cont, "帮我修改 hello.py 并运行 pytest 验证")

    def test_finish_direct_disables_auto_failover_and_verify_bucket_is_direct_qa(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "指定 Codex 直连",
                    "body": "帮我执行一个检查",
                    "flow": "direct",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                source="直连代理",
            )
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex", "antigravity", "local"})
            finish(db, job, error="HTTP 429 rate limit exceeded insufficient_quota")
            # Must NOT bounce to antigravity via task_runner_override
            ov = db.execute("SELECT value FROM meta WHERE key=?", (f"task_runner_override:{cid}:0",)).fetchone()
            self.assertIsNone(ov)
        disp, code, _ = secretary_prep.classify_done_task_verification(
            title="修复线上数据库",
            body="deploy production",
            flow="direct",
            policy_mode="tier_a",
        )
        self.assertEqual(disp, "direct_qa")
        self.assertEqual(code, "direct_proxy")

    def test_reassign_task_line_clears_cli_session_handle(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "切目录",
                    "body": "看看代码",
                    "flow": "direct",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                source="直连代理",
            )
            confirm(db, [{"id": cid, "version": 1}])
            task_sessions.record_session_turn(
                db,
                cid,
                lane="exec",
                runner="codex",
                exec_mode="full",
                plan_readonly=False,
                work_dir=str(self.proj_a),
                session_id="thread-alpha-123",
                round_no=1,
                stage=0,
                phase="直接回复",
            )
            self.assertTrue(task_sessions.load_task_sessions(db, cid)["lanes"].get("exec"))
            res = line_routing.reassign_task_line(db, cid, "beta", record_learning=False)
            self.assertTrue(res["changed"])
            self.assertEqual(task_sessions.load_task_sessions(db, cid), {"lanes": {}})

    def test_native_agent_extra_read_roots_allows_read_blocks_write(self) -> None:
        sandbox_ws = self.root / "empty_ws"
        sandbox_ws.mkdir()
        tools = native_agent.LocalWorkspaceTools(
            sandbox_ws,
            allow_write=True,
            allow_shell=False,
            extra_read_roots=[self.proj_a, self.proj_b],
        )
        ok_read, out_read = tools.execute("read_file", {"path": str(self.proj_a / "hello.py")})
        self.assertTrue(ok_read)
        self.assertIn("VALUE = 42", out_read)

        ok_glob, out_glob = tools.execute("glob_files", {"dir": str(self.proj_b), "pattern": "*.txt"})
        self.assertTrue(ok_glob)
        self.assertIn("beta.txt", out_glob)

        ok_grep, out_grep = tools.execute("grep_files", {"dir": str(self.proj_b), "pattern": "beta secret"})
        self.assertTrue(ok_grep)
        self.assertIn("beta.txt", out_grep)

        # Writes outside workspace root MUST remain blocked
        ok_write, err_write = tools.execute("write_file", {"path": str(self.proj_b / "hack.txt"), "content": "x"})
        self.assertFalse(ok_write)
        self.assertIn("越界", err_write)
        self.assertFalse((self.proj_b / "hack.txt").exists())

        # Reads outside all allowed roots MUST remain blocked
        outside = self.root / "outside.txt"
        outside.write_text("nope", encoding="utf-8")
        ok_out, _ = tools.execute("read_file", {"path": str(outside)})
        self.assertFalse(ok_out)

    def test_host_harness_env_stripped_in_child_env(self) -> None:
        self.assertIn("APLIOT_HARNESS_SECRETARY", agents._HOST_INTERNAL_HARNESS_ENV_KEYS)
        self.assertIn("APLIOT_HARNESS_CLI", agents._HOST_INTERNAL_HARNESS_ENV_KEYS)
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "环境清理",
                    "body": "echo test",
                    "flow": "direct",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                source="直连代理",
            )
            confirm(db, [{"id": cid, "version": 1}])
            job = claim(db, {"codex", "local"})
        captured_env = {}

        def _fake_codex(**kwargs):
            captured_env.update(kwargs.get("env") or {})
            return {"text": "ok", "session_id": "t1"}

        with mock.patch.dict(os.environ, {"APLIOT_HARNESS_SECRETARY": "1", "APLIOT_HARNESS_CLI": "1"}), \
             mock.patch.object(agents, "_resolve_binary", return_value="/usr/bin/true"), \
             mock.patch("workbench.codex_client.is_enabled", return_value=True), \
             mock.patch("workbench.codex_client.run_codex_app_server_turn", side_effect=_fake_codex):
            agents.run_agent(job, lambda: True)
        self.assertNotIn("APLIOT_HARNESS_SECRETARY", captured_env)
        self.assertNotIn("APLIOT_HARNESS_CLI", captured_env)

    def test_http_restricted_session_rejects_direct_mode_403(self) -> None:
        import threading
        import urllib.error
        import urllib.request
        from http.server import ThreadingHTTPServer
        from workbench import server as srv_mod
        from workbench.store import digest, now

        tok = "tok-restricted-direct-test"
        with self.store.tx() as db:
            ts_now = now()
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(tok), ts_now + 3600, "dev-no-exec", "受限全量"))
            db.execute(
                """INSERT OR REPLACE INTO session_meta(
                     token, peer_device_id, client_kind, platform, access_scope,
                     allowed_lines_json, allow_host_exec, created_at, last_seen_at
                   ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (digest(tok), "", "web", "web", "full", "[]", 0, ts_now, ts_now),
            )
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.handler(self.store, secure=False, local_desktop=False))
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/agent/chat",
                data=json.dumps({
                    "thread_id": self.bot_thread["id"],
                    "page_context": "bot",
                    "message": "查一下",
                    "approval_mode": "direct",
                }).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "Cookie": f"apliot={tok}",
                },
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=5)
            self.assertEqual(ctx.exception.code, 403)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_light_ask_brief_disables_shadow_steps_and_todolist(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                {
                    "line": "alpha",
                    "title": "查询今日订单数",
                    "body": "帮我查一下今天的订单多少",
                    "flow": "ask",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                source="Agent 起草",
            )
            confirm(db, [{"id": cid, "version": 1}])
            disp_raw = db.execute("SELECT value FROM meta WHERE key=?", (f"task_dispatch:{cid}",)).fetchone()
            self.assertIsNotNone(disp_raw)
            disp = json.loads(disp_raw[0])
            self.assertEqual(disp["tier"], "L1")
            self.assertIs(disp["shadow_steps"], False)
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", (f"task_todolist:{cid}",)).fetchone())
            job = claim(db, {"codex", "local"})
            self.assertIsNotNone(job)
            self.assertIs(job["shadow_steps"], False)
            self.assertIsNone(job["todolist"])


if __name__ == "__main__":
    unittest.main()
