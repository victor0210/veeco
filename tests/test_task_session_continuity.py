"""Tests for Veeco unified scheduler session continuity, delta prompts,
multi-engine native session reuse + fallback, Q&A context handoff, and
redundant post-Q&A self-review short-circuiting.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import textwrap
import threading
import unittest

from workbench import (
    acp_client,
    agents,
    claude_client,
    codex_client,
    goals_plans,
    native_agent,
    stream_bus,
    task_queue,
    task_sessions,
)
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    delete_item,
    finish,
    task_phases,
)


FAKE_ACP_RESUME_SCRIPT = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys

    if len(sys.argv) < 2 or sys.argv[1] != "acp":
        sys.exit(2)

    pid = os.getpid()
    sess_counter = 0
    sessions = {{}}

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
            send({{"jsonrpc": "2.0", "id": mid, "result": {{"protocolVersion": 1, "agentInfo": {{"name": "FakeResumeACP", "version": "1.0"}}}}}})
        elif method == "session/new":
            sess_counter += 1
            sid = f"acp-{{pid}}-{{sess_counter}}"
            sessions[sid] = []
            send({{"jsonrpc": "2.0", "id": mid, "result": {{"sessionId": sid, "models": {{"currentModelId": "gemini-4-neon-high", "availableModels": []}}}}}})
        elif method == "session/resume":
            sid = str(params.get("sessionId") or "")
            if sid.startswith("EXPIRED-"):
                send({{"jsonrpc": "2.0", "id": mid, "error": {{"code": -32000, "message": "session expired"}}}})
            else:
                sessions.setdefault(sid, ["PERSISTED_MEM"])
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"sessionId": sid, "models": {{"currentModelId": "gemini-4-neon-high", "availableModels": []}}}}}})
        elif method == "session/close":
            send({{"jsonrpc": "2.0", "id": mid, "result": {{}}}})
        elif method == "session/prompt":
            sid = str(params.get("sessionId") or "")
            txt = ((params.get("prompt") or [{{}}])[0]).get("text", "")
            hist = sessions.setdefault(sid, [])
            hist.append(txt)
            reply = f"SID={{sid}} TURNS={{len(hist)}} HIST={{'|'.join(hist)}}"
            send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{"sessionUpdate": "agent_message_chunk", "content": {{"type": "text", "text": reply}}}}}}}})
            send({{"jsonrpc": "2.0", "id": mid, "result": {{"stopReason": "end_turn"}}}})
""")


FAKE_CODEX_APP_SCRIPT = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys

    if "--help" in sys.argv:
        sys.stdout.write("Usage: codex [COMMAND]\\n  app-server  Run app server\\n")
        sys.exit(0)
    if len(sys.argv) < 2 or sys.argv[1] != "app-server":
        sys.exit(2)

    pid = os.getpid()
    th_counter = 0
    threads = {{}}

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
            send({{"jsonrpc": "2.0", "id": mid, "result": {{"userAgent": "fake-codex"}}}})
        elif method == "initialized":
            continue
        elif method == "thread/start":
            th_counter += 1
            tid = f"cdx-{{pid}}-{{th_counter}}"
            threads[tid] = {{"ephemeral": params.get("ephemeral"), "turns": []}}
            send({{"jsonrpc": "2.0", "id": mid, "result": {{"model": "gpt-5", "thread": {{"id": tid}}}}}})
        elif method == "thread/resume":
            tid = str(params.get("threadId") or "")
            if tid.startswith("EXPIRED-"):
                send({{"jsonrpc": "2.0", "id": mid, "error": {{"code": -32600, "message": "no rollout found"}}}})
            else:
                threads.setdefault(tid, {{"ephemeral": False, "turns": ["DISK_MEM"]}})
                send({{"jsonrpc": "2.0", "id": mid, "result": {{"model": "gpt-5", "thread": {{"id": tid}}}}}})
        elif method == "turn/start":
            tid = str(params.get("threadId") or "")
            inp = params.get("input") or []
            txt = inp[0].get("text", "") if inp else ""
            rec = threads.setdefault(tid, {{"ephemeral": False, "turns": []}})
            rec["turns"].append(txt)
            reply = f"TID={{tid}} EPH={{rec['ephemeral']}} TURNS={{len(rec['turns'])}} LAST={{txt}}"
            send({{"jsonrpc": "2.0", "id": mid, "result": {{"turn": {{"id": "turn-1", "status": "inProgress"}}}}}})
            send({{"jsonrpc": "2.0", "method": "item/agentMessage/delta", "params": {{"threadId": tid, "itemId": "m1", "delta": reply}}}})
            send({{"jsonrpc": "2.0", "method": "turn/completed", "params": {{"threadId": tid, "turn": {{"id": "turn-1", "status": "completed"}}}}}})
""")


FAKE_CLAUDE_SCRIPT = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, sys

    args = sys.argv[1:]
    resume_sid = ""
    if "--resume" in args:
        idx = args.index("--resume")
        if idx + 1 < len(args):
            resume_sid = args[idx + 1]
    prompt = sys.stdin.read()
    if resume_sid == "EXPIRED-CLAUDE":
        sys.stderr.write("session not found for resume\\n")
        sys.exit(1)
    sid = resume_sid or "claude-sess-new-1"
    sys.stdout.write(json.dumps({{"type": "system", "session_id": sid, "model": "claude-sonnet-4"}}) + "\\n")
    sys.stdout.write(json.dumps({{"type": "result", "session_id": sid, "result": f"SID={{sid}} RESUMED={{bool(resume_sid)}} PROMPT={{prompt}}"}}) + "\\n")
    sys.stdout.flush()
""")


class TaskSessionContinuityTests(unittest.TestCase):
    def setUp(self) -> None:
        acp_client.shutdown_all()
        codex_client.shutdown_all()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self) -> None:
        acp_client.shutdown_all()
        codex_client.shutdown_all()
        self.tmp.cleanup()

    def _make_exec(self, name: str, content: str) -> str:
        p = self.root / name
        p.write_text(content, encoding="utf-8")
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
        return str(p)

    def test_scheduler_qa_session_reuse_delta_prompt_and_lane_isolation(self) -> None:
        store = Store(self.root / "data")
        with store.tx() as db:
            tid = create_candidate(db, {
                "line": "personal",
                "title": "修复并发布服务",
                "body": "帮我修改接口并发布到 dev，然后问我是否发 prod",
                "flow": "research",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": tid, "version": 1}])
            job1 = claim(db, {"antigravity"})
            self.assertIsNotNone(job1)
            self.assertFalse(job1["session_plan"]["can_resume"])
            self.assertEqual(job1["session_plan"]["lane"], "exec")

            # Stage 0 produces detailed work then pauses on [VEECO_QUESTION]
            q_out = (
                "已完成三个修复并发布到 Dev 环境，Redis 限流键前缀为 `quota:dev:{uid}`。\n\n"
                '[VEECO_QUESTION]{"question":"Dev 已验证就绪，是否继续发布 Prod？",'
                '"options":[{"label":"继续发布 Prod","recommended":true},{"label":"先暂停"}]'
                ',"category":"high_risk","risk":"high"}[/VEECO_QUESTION]'
            )
            finish(db, job1, {
                "output": q_out,
                "usage": {"context_tokens": 120000, "context_window": 1000000, "input_tokens": 1000, "output_tokens": 200},
                "_session": {
                    "lane": "exec",
                    "runner": "antigravity",
                    "exec_mode": "full",
                    "plan_readonly": False,
                    "work_dir": "/tmp/demo-repo",
                    "session_id": "sess-agy-001",
                    "resumed": False,
                    "sent_att_ids": ["att-old-1"],
                },
            })

            t_wait = db.execute("SELECT status, reason FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_wait["status"], "waiting")
            self.assertEqual(t_wait["reason"], "agent_question")

            # User answers the question
            task_queue.answer_pending_question(db, tid, "我 dev 额度用完了，先帮我清理一下我再验证")

            # Next claim MUST resolve can_resume=True with question_answer delta & prior_stage_progress!
            job2 = claim(db, {"antigravity"})
            self.assertIsNotNone(job2)
            sp2 = job2["session_plan"]
            self.assertTrue(sp2["can_resume"])
            self.assertEqual(sp2["session_id"], "sess-agy-001")
            self.assertEqual(sp2["resume_reason"], "question_answer")
            self.assertTrue(any("清理一下" in m["body"] for m in sp2["delta_materials"]))
            self.assertEqual(sp2["sent_att_ids"], ["att-old-1"])

            # Fallback full prompt also preserves pre-question detail_body so even cold/switched sessions never lose work!
            self.assertIsNotNone(job2["prior_stage_progress"])
            self.assertIn("quota:dev:{uid}", job2["prior_stage_progress"]["detail_body"])
            full_p = agents._build_prompt(job2, True, False, [])
            self.assertIn("quota:dev:{uid}", full_p)
            self.assertIn("本阶段提问前已完成的工作进展", full_p)

            # Continuation delta prompt is compact and omits duplicated old system preamble
            delta_p = agents._build_continuation_prompt(job2, True, False, [], session_plan=sp2)
            self.assertIn("续接当前会话 · 用户已答复提问", delta_p)
            self.assertIn("清理一下", delta_p)
            self.assertLess(len(delta_p), len(full_p))

            # Finish Stage 0 (方案) -> advance to Stage 1 (研发), which continues on the SAME exec session!
            finish(db, job2, {
                "output": "已清理 dev 额度并确认生效。",
                "_session": {
                    "lane": "exec",
                    "runner": "antigravity",
                    "exec_mode": "full",
                    "plan_readonly": False,
                    "work_dir": "/tmp/demo-repo",
                    "session_id": "sess-agy-001",
                    "resumed": True,
                    "sent_att_ids": ["att-old-1"],
                },
            })

            job_exec = claim(db, {"antigravity"})
            self.assertIsNotNone(job_exec)
            self.assertEqual(job_exec["session_plan"]["lane"], "exec")
            self.assertTrue(job_exec["session_plan"]["can_resume"])
            self.assertEqual(job_exec["session_plan"]["session_id"], "sess-agy-001")
            self.assertEqual(job_exec["session_plan"]["resume_reason"], "stage_continue")

            finish(db, job_exec, {
                "output": "研发改动与自测已完成。",
                "_session": {
                    "lane": "exec",
                    "runner": "antigravity",
                    "exec_mode": "full",
                    "plan_readonly": False,
                    "work_dir": "/tmp/demo-repo",
                    "session_id": "sess-agy-001",
                    "resumed": True,
                    "sent_att_ids": ["att-old-1"],
                },
            })

            # Stage 2 (验收 review lane) MUST NOT reuse exec lane session!
            job_rev = claim(db, {"antigravity"})
            self.assertIsNotNone(job_rev)
            self.assertEqual(job_rev["session_plan"]["lane"], "review")
            self.assertFalse(job_rev["session_plan"]["can_resume"])

            # If review rejects, Stage 1 rework resumes the warm exec session with resume_reason=review_rework!
            finish(db, job_rev, {"pass": False, "output": "缺少边界单测"})
            job_rework = claim(db, {"antigravity"})
            self.assertIsNotNone(job_rework)
            self.assertEqual(job_rework["session_plan"]["lane"], "exec")
            self.assertTrue(job_rework["session_plan"]["can_resume"])
            self.assertEqual(job_rework["session_plan"]["session_id"], "sess-agy-001")
            self.assertEqual(job_rework["session_plan"]["resume_reason"], "review_rework")

    def test_session_continuity_across_continue_task_and_invalidation_guards(self) -> None:
        store = Store(self.root / "data2")
        with store.tx() as db:
            tid = create_candidate(db, {
                "line": "personal",
                "title": "调研问题",
                "body": "查一下模块结构",
                "flow": "auto",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])
            j1 = claim(db, {"codex"})
            finish(db, j1, {
                "output": "已完成模块分析。",
                "usage": {"context_tokens": 50000, "context_window": 400000},
                "_session": {
                    "lane": "exec",
                    "runner": "codex",
                    "exec_mode": "full",
                    "plan_readonly": False,
                    "work_dir": "/tmp/repo-a",
                    "session_id": "cdx-thread-1",
                    "resumed": False,
                },
            })

            # Round 2 follow-up on same runner reuses the warm session!
            continue_task(db, tid, {"prompt": "顺便再看下测试目录"})
            j2 = claim(db, {"codex"})
            self.assertTrue(j2["session_plan"]["can_resume"])
            self.assertEqual(j2["session_plan"]["session_id"], "cdx-thread-1")
            self.assertEqual(j2["session_plan"]["resume_reason"], "followup_round")

            # Runner change invalidates reuse
            plan_other = task_sessions.resolve_session_plan(
                db, tid, runner="claude", flow="brief", is_review=False,
                exec_mode="full", plan_readonly=False, work_dir="/tmp/repo-a",
            )
            self.assertFalse(plan_other["can_resume"])
            self.assertEqual(plan_other["reason_not_resumed"], "runner_changed")

            # exec_mode / sandbox change invalidates reuse
            plan_sb = task_sessions.resolve_session_plan(
                db, tid, runner="codex", flow="brief", is_review=False,
                exec_mode="sandbox", plan_readonly=False, work_dir="/tmp/repo-a",
            )
            self.assertFalse(plan_sb["can_resume"])
            self.assertEqual(plan_sb["reason_not_resumed"], "exec_mode_changed")

            # work_dir change invalidates reuse
            plan_wd = task_sessions.resolve_session_plan(
                db, tid, runner="codex", flow="brief", is_review=False,
                exec_mode="full", plan_readonly=False, work_dir="/tmp/repo-b",
            )
            self.assertFalse(plan_wd["can_resume"])
            self.assertEqual(plan_wd["reason_not_resumed"], "work_dir_changed")

            # Context saturation (>= 85%) invalidates reuse cleanly
            finish(db, j2, {
                "output": "测试目录也看完了。",
                "usage": {"context_tokens": 360000, "context_window": 400000},
                "_session": {
                    "lane": "exec",
                    "runner": "codex",
                    "exec_mode": "full",
                    "plan_readonly": False,
                    "work_dir": "/tmp/repo-a",
                    "session_id": "cdx-thread-1",
                    "resumed": True,
                },
            })
            plan_sat = task_sessions.resolve_session_plan(
                db, tid, runner="codex", flow="brief", is_review=False,
                exec_mode="full", plan_readonly=False, work_dir="/tmp/repo-a",
            )
            self.assertFalse(plan_sat["can_resume"])
            self.assertEqual(plan_sat["reason_not_resumed"], "context_near_limit")

            # compact_session clears persisted session bindings
            goals_plans.compact_session(db, "task", tid)
            self.assertEqual(task_sessions.load_task_sessions(db, tid)["lanes"], {})

            # delete_item cleans up session bindings cleanly
            delete_item(db, "task", tid)
            self.assertEqual(task_sessions.load_task_sessions(db, tid)["lanes"], {})

    def test_acp_client_open_session_reuse_resume_and_fallback(self) -> None:
        fake_bin = self._make_exec("fake_agy", FAKE_ACP_RESUME_SCRIPT)
        r1 = acp_client.run_agy_acp_turn(
            agy_bin=fake_bin,
            tid="t-acp-1",
            prompt="FIRST_TURN",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            keep_session_open=True,
        )
        sid1 = r1["session_id"]
        self.assertTrue(sid1.startswith("acp-"))
        self.assertFalse(r1["session_resumed"])
        self.assertIn("TURNS=1", r1["text"])

        # Turn 2 reuses the SAME open session on the warm worker (0ms, no session/new!)
        r2 = acp_client.run_agy_acp_turn(
            agy_bin=fake_bin,
            tid="t-acp-1",
            prompt="SECOND_DELTA",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_session_id=sid1,
            fallback_prompt="FULL_FALLBACK",
            keep_session_open=True,
        )
        self.assertTrue(r2["session_resumed"])
        self.assertEqual(r2["session_id"], sid1)
        self.assertIn("TURNS=2", r2["text"])
        self.assertIn("FIRST_TURN|SECOND_DELTA", r2["text"])

        # Even after worker pool shutdown (simulating restart), session/resume restores persisted session!
        acp_client.shutdown_all()
        r3 = acp_client.run_agy_acp_turn(
            agy_bin=fake_bin,
            tid="t-acp-1",
            prompt="THIRD_AFTER_RESTART",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_session_id=sid1,
            fallback_prompt="FULL_FALLBACK",
            keep_session_open=True,
        )
        self.assertTrue(r3["session_resumed"])
        self.assertEqual(r3["session_id"], sid1)
        self.assertIn("PERSISTED_MEM|THIRD_AFTER_RESTART", r3["text"])

        # Expired session transparently falls back to session/new with fallback_prompt!
        r_fb = acp_client.run_agy_acp_turn(
            agy_bin=fake_bin,
            tid="t-acp-fb",
            prompt="DELTA_ONLY",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_session_id="EXPIRED-SID",
            fallback_prompt="FULL_FALLBACK_PROMPT",
        )
        self.assertFalse(r_fb["session_resumed"])
        self.assertNotEqual(r_fb["session_id"], "EXPIRED-SID")
        self.assertIn("FULL_FALLBACK_PROMPT", r_fb["text"])

    def test_codex_client_thread_reuse_resume_and_fallback(self) -> None:
        fake_bin = self._make_exec("fake_codex", FAKE_CODEX_APP_SCRIPT)
        r1 = codex_client.run_codex_app_server_turn(
            codex_bin=fake_bin,
            tid="t-cdx-1",
            prompt="CDX_TURN_1",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            persist_thread=True,
        )
        th1 = r1["session_id"]
        self.assertTrue(th1.startswith("cdx-"))
        self.assertFalse(r1["session_resumed"])
        self.assertIn("EPH=False", r1["text"])

        # Turn 2 on warm client reuses loaded thread in memory directly!
        r2 = codex_client.run_codex_app_server_turn(
            codex_bin=fake_bin,
            tid="t-cdx-1",
            prompt="CDX_DELTA_2",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_thread_id=th1,
            fallback_prompt="CDX_FULL_FALLBACK",
            persist_thread=True,
        )
        self.assertTrue(r2["session_resumed"])
        self.assertEqual(r2["session_id"], th1)
        self.assertIn("TURNS=2", r2["text"])

        # After pool shutdown, thread/resume restores from disk!
        codex_client.shutdown_all()
        r3 = codex_client.run_codex_app_server_turn(
            codex_bin=fake_bin,
            tid="t-cdx-1",
            prompt="CDX_DELTA_3",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_thread_id=th1,
            fallback_prompt="CDX_FULL_FALLBACK",
            persist_thread=True,
        )
        self.assertTrue(r3["session_resumed"])
        self.assertEqual(r3["session_id"], th1)
        self.assertIn("TURNS=2", r3["text"])

        # Expired thread transparently falls back to thread/start + fallback_prompt!
        r_fb = codex_client.run_codex_app_server_turn(
            codex_bin=fake_bin,
            tid="t-cdx-fb",
            prompt="CDX_DELTA_ONLY",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_thread_id="EXPIRED-THREAD",
            fallback_prompt="CDX_FULL_FALLBACK_OK",
            persist_thread=True,
        )
        self.assertFalse(r_fb["session_resumed"])
        self.assertIn("CDX_FULL_FALLBACK_OK", r_fb["text"])

    def test_claude_client_resume_id_and_stale_fallback(self) -> None:
        fake_bin = self._make_exec("fake_claude", FAKE_CLAUDE_SCRIPT)
        r_ok = claude_client.run_claude_stream_turn(
            claude_bin=fake_bin,
            tid="t-cl-1",
            prompt="DELTA_MSG",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_session=True,
            resume_session_id="claude-persisted-42",
            fallback_prompt="FULL_MSG",
        )
        self.assertTrue(r_ok["resumed"])
        self.assertEqual(r_ok["session_id"], "claude-persisted-42")
        self.assertIn("PROMPT=DELTA_MSG", r_ok["text"])

        r_fb = claude_client.run_claude_stream_turn(
            claude_bin=fake_bin,
            tid="t-cl-2",
            prompt="DELTA_MSG",
            work_dir=str(self.root),
            full_local=True,
            env=dict(os.environ),
            resume_session=True,
            resume_session_id="EXPIRED-CLAUDE",
            fallback_prompt="FULL_RECOVERED_MSG",
        )
        self.assertFalse(r_fb["resumed"])
        self.assertEqual(r_fb["session_id"], "claude-sess-new-1")
        self.assertIn("PROMPT=FULL_RECOVERED_MSG", r_fb["text"])

    def test_native_agent_persists_and_resumes_message_history(self) -> None:
        seen_payloads: list[dict] = []

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                return

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(n).decode("utf-8"))
                seen_payloads.append(body)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.end_headers()
                reply = f"RECV_MSGS={len(body.get('messages') or [])}"
                chunk = {"choices": [{"delta": {"content": reply}}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n".encode("utf-8"))
                self.wfile.flush()

        srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            prov = {
                "id": "demo",
                "label": "Demo",
                "protocol": "openai",
                "base_url": f"http://127.0.0.1:{port}/v1",
                "model": "demo-chat",
                "_secret": "sk-test",
            }
            stream_bus.clear("t-nat-1")
            r1 = native_agent.run_native_agent_stage(
                {"id": "t-nat-1", "phase": "研发", "flow": "brief", "line": "personal"},
                "INITIAL_FULL_PROMPT",
                False,
                lambda: True,
                provider_cfg=prov,
                work_dir=self.root,
            )
            self.assertFalse(r1["_session_resumed"])
            self.assertEqual(len(r1["_session_messages"]), 2)  # user + assistant

            r2 = native_agent.run_native_agent_stage(
                {"id": "t-nat-1", "phase": "研发", "flow": "brief", "line": "personal"},
                "SHOULD_NOT_BE_USED",
                False,
                lambda: True,
                provider_cfg=prov,
                work_dir=self.root,
                session_messages=r1["_session_messages"],
                delta_prompt="USER_QA_ANSWER",
            )
            self.assertTrue(r2["_session_resumed"])
            self.assertEqual(r2["_perf"]["transport"], "native_stream_resumed")
            # Second HTTP call received system + [initial_user, initial_assistant, delta_user]
            sent_roles = [m["role"] for m in seen_payloads[1]["messages"]]
            self.assertEqual(sent_roles, ["system", "user", "assistant", "user"])
            self.assertEqual(seen_payloads[1]["messages"][-1]["content"], "USER_QA_ANSWER")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_post_qa_non_code_turn_skips_redundant_self_review_safely(self) -> None:
        store = Store(self.root / "data3")
        with store.tx() as db:
            # Auto-inferred L2 build task (["研发与实现", "独立验收"], same engine, no target)
            tid = create_candidate(db, {
                "line": "personal",
                "title": "修复限流并重构发布",
                "body": "帮我重构限流代码、补单元测试并发布上线",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": tid, "version": 1}])
            phases = task_phases(db, tid, "build")
            self.assertEqual(len(phases), 2)

            j1 = claim(db, {"antigravity"})
            finish(db, j1, {
                "output": (
                    "已发布 Dev 环境。\n"
                    '[VEECO_QUESTION]{"question":"是否继续发布 Prod？",'
                    '"options":[{"label":"发布 Prod","recommended":true},{"label":"暂不发布"}],'
                    '"category":"high_risk","risk":"high"}[/VEECO_QUESTION]'
                )
            })
            task_queue.answer_pending_question(db, tid, "我dev的额度用完了，先帮我清理一下我再验证")

            # Case 1: Resumed turn made ZERO code changes and ZERO new artifacts -> skips redundant self-review!
            j2 = claim(db, {"antigravity"})
            finish(db, j2, {
                "output": "已清理 Dev Redis 额度，当前可继续验证。",
                "_turn_had_code_changes": False,
                "_turn_had_new_artifacts": False,
            })
            t_done = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid,)).fetchone()
            self.assertEqual(t_done["status"], "done")
            self.assertEqual(t_done["stage"], len(phases))
            skip_ev = db.execute("SELECT body FROM events WHERE task=? AND kind='stage_skip'", (tid,)).fetchone()
            self.assertIsNotNone(skip_ev)

        # Case 2: If resumed turn DID change code (_turn_had_code_changes=True), review MUST still run!
        store2 = Store(self.root / "data3_case2")
        with store2.tx() as db:
            tid2 = create_candidate(db, {
                "line": "personal",
                "title": "修复限流并重构发布2",
                "body": "帮我重构限流代码、补单元测试并发布上线",
                "flow": "auto",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": tid2, "version": 1}])
            j1 = claim(db, {"antigravity"})
            finish(db, j1, {
                "output": (
                    '[VEECO_QUESTION]{"question":"是否继续发布 Prod？",'
                    '"options":[{"label":"发布 Prod","recommended":true}],'
                    '"category":"high_risk","risk":"high"}[/VEECO_QUESTION]'
                )
            })
            task_queue.answer_pending_question(db, tid2, "先帮我清理额度")
            j2 = claim(db, {"antigravity"})
            finish(db, j2, {
                "output": "顺便修了另一个 bug 并改了代码。",
                "_turn_had_code_changes": True,
                "_turn_had_new_artifacts": False,
            })
            t_next = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid2,)).fetchone()
            self.assertEqual(t_next["status"], "queued")
            self.assertEqual(t_next["stage"], 1)

        # Case 3: Explicit multi-stage brief flow MUST NOT skip review even with zero code changes!
        store3 = Store(self.root / "data3_case3")
        with store3.tx() as db:
            tid3 = create_candidate(db, {
                "line": "personal",
                "title": "显式双阶段构建",
                "body": "显式要求 brief 双阶段交付",
                "flow": "brief",
                "agent": "antigravity",
                "reviewer": "antigravity",
            })
            confirm(db, [{"id": tid3, "version": 1}])
            j1 = claim(db, {"antigravity"})
            finish(db, j1, {
                "output": (
                    '[VEECO_QUESTION]{"question":"是否继续发布生产配置？",'
                    '"options":[{"label":"发布 Prod","recommended":true},{"label":"暂不发布"}],'
                    '"category":"high_risk","risk":"high"}[/VEECO_QUESTION]'
                )
            })
            task_queue.answer_pending_question(db, tid3, "帮我清下缓存")
            j2 = claim(db, {"antigravity"})
            finish(db, j2, {
                "output": "已清理缓存。",
                "_turn_had_code_changes": False,
                "_turn_had_new_artifacts": False,
            })
            t_exp = db.execute("SELECT status, stage FROM tasks WHERE id=?", (tid3,)).fetchone()
            self.assertEqual(t_exp["status"], "queued")
            self.assertEqual(t_exp["stage"], 1)

    def test_review_lane_recheck_prompt_and_clear_evicts_real_engine_handles(self):
        store = Store(self.root / "data_hardening")
        with store.tx() as db:
            tid = create_candidate(db, {
                "line": "personal",
                "title": "验收返工与句柄清理",
                "body": "实现并验收核心模块",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])

            # Exec completes stage 0
            j0 = claim(db, {"codex"})
            finish(db, j0, {
                "output": "首次实现完成",
                "_session": {"lane": "exec", "runner": "codex", "exec_mode": "full", "session_id": "thr-exec-1"},
            })

            # Review stage 1 rejects -> sends back to stage 0
            j1 = claim(db, {"codex"})
            self.assertEqual(j1["session_plan"]["lane"], "review")
            finish(db, j1, {
                "pass": False,
                "output": "缺少边界单测",
                "_session": {"lane": "review", "runner": "codex", "exec_mode": "full", "session_id": "thr-rev-1"},
            })

            # Exec stage 0 resumes as review_rework
            j2 = claim(db, {"codex"})
            self.assertTrue(j2["session_plan"]["can_resume"])
            self.assertEqual(j2["session_plan"]["session_id"], "thr-exec-1")
            self.assertEqual(j2["session_plan"]["resume_reason"], "review_rework")
            finish(db, j2, {
                "output": "已补齐边界单测，全绿通过。",
                "_session": {"lane": "exec", "runner": "codex", "exec_mode": "full", "session_id": "thr-exec-1", "resumed": True},
            })

            # Review stage 1 resumes its own review lane with reason=review_recheck & latest_delivery!
            j3 = claim(db, {"codex"})
            self.assertTrue(j3["session_plan"]["can_resume"])
            self.assertEqual(j3["session_plan"]["lane"], "review")
            self.assertEqual(j3["session_plan"]["session_id"], "thr-rev-1")
            self.assertEqual(j3["session_plan"]["resume_reason"], "review_recheck")
            rev_delta = agents._build_continuation_prompt(
                j3, True, True, [], session_plan=j3["session_plan"]
            )
            self.assertIn("续接独立验收会话", rev_delta)
            self.assertIn("latest_delivery", rev_delta)
            self.assertIn("已补齐边界单测", rev_delta)

            # Register real Codex thread_id and ACP open session_id in pools, then verify clear_task_sessions evicts them
            fake_cdx_client = codex_client._CodexAppServerClient(
                codex_bin="codex", codex_home="", full_local=True, env={}, lane="main",
            )
            fake_cdx_client._loaded_threads.add("thr-exec-1")
            fake_cdx_client._loaded_threads.add("thr-rev-1")
            codex_client._POOL[("codex", "", "main", True)] = fake_cdx_client

            fake_acp_w = acp_client._AcpWorker("agy", "test-w", full_local=True, env={})
            fake_acp_w._open_session_id = "acp-open-99"
            acp_client._POOL[("agy", "full", "main")] = [fake_acp_w]

            task_sessions.record_session_turn(
                db, tid, lane="exec", runner="antigravity", exec_mode="full", plan_readonly=False,
                session_id="acp-open-99",
            )
            try:
                task_sessions.clear_task_sessions(db, tid)
                self.assertNotIn("thr-rev-1", fake_cdx_client._loaded_threads)
                self.assertEqual(fake_acp_w._open_session_id, "")
            finally:
                codex_client._POOL.clear()
                acp_client._POOL.clear()

    def test_acp_pool_prefers_clean_idle_worker_and_codex_fallback_restores_images(self):
        # 1. ACP pool should pick a clean idle worker before evicting another task's open session
        w_busy_sess = acp_client._AcpWorker("agy", "w1", full_local=True, env={})
        w_busy_sess._open_session_id = "sid-task-a"
        w_busy_sess.is_alive = lambda: True  # type: ignore[method-assign]
        w_busy_sess.is_expired = lambda: False  # type: ignore[method-assign]

        w_clean = acp_client._AcpWorker("agy", "w2", full_local=True, env={})
        w_clean._open_session_id = ""
        w_clean.is_alive = lambda: True  # type: ignore[method-assign]
        w_clean.is_expired = lambda: False  # type: ignore[method-assign]

        key = ("agy", "full", "main")
        acp_client._POOL.clear()
        acp_client._POOL[key] = [w_busy_sess, w_clean]
        try:
            with acp_client._POOL_COND:
                picked = acp_client._try_claim_worker_locked(
                    key, "agy", "full", "main", full_local=True, env={}, preferred_session_id="",
                )
            self.assertIs(picked, w_clean)
            picked.lock.release()
            with acp_client._POOL_COND:
                picked_a = acp_client._try_claim_worker_locked(
                    key, "agy", "full", "main", full_local=True, env={}, preferred_session_id="sid-task-a",
                )
            self.assertIs(picked_a, w_busy_sess)
            picked_a.lock.release()
        finally:
            acp_client._POOL.clear()

        # 2. Codex resume fallback restores fallback_image_paths when thread/resume fails
        fake_codex_src = (
            f"#!{sys.executable}\n"
            "import json, sys\n"
            "if '--help' in sys.argv:\n"
            "    sys.stdout.write('Usage: codex [COMMAND]\\n  app-server  Run app server\\n')\n"
            "    sys.exit(0)\n"
            "for line in sys.stdin:\n"
            "    line = line.strip()\n"
            "    if not line:\n"
            "        continue\n"
            "    req = json.loads(line)\n"
            "    rid = req.get('id')\n"
            "    m = req.get('method', '')\n"
            "    p = req.get('params') or {}\n"
            "    if m == 'initialize':\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'id': rid, 'result': {'userAgent': 'fake'}}), flush=True)\n"
            "    elif m == 'initialized':\n"
            "        continue\n"
            "    elif m == 'thread/resume':\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'id': rid, 'error': {'code': -32000, 'message': 'not found'}}), flush=True)\n"
            "    elif m == 'thread/start':\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'id': rid, 'result': {'thread': {'id': 'thr-fresh-img'}, 'model': 'gpt-5.4'}}), flush=True)\n"
            "    elif m == 'turn/start':\n"
            "        imgs = [x.get('path') for x in (p.get('input') or []) if isinstance(x, dict) and x.get('type') == 'localImage']\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'id': rid, 'result': {'turn': {'id': 't1', 'status': 'inProgress'}}}), flush=True)\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'method': 'item/agentMessage/delta', 'params': {'threadId': 'thr-fresh-img', 'itemId': 'm1', 'delta': 'IMGS=' + ','.join(imgs)}}), flush=True)\n"
            "        print(json.dumps({'jsonrpc': '2.0', 'method': 'turn/completed', 'params': {'threadId': 'thr-fresh-img', 'turn': {'id': 't1', 'status': 'completed'}}}), flush=True)\n"
        )
        fake_codex = self._make_exec("fake_codex_img_fb", fake_codex_src)
        codex_client.shutdown_all()
        try:
            res = codex_client.run_codex_app_server_turn(
                codex_bin=fake_codex,
                tid="task-img-fb",
                prompt="delta without old img",
                work_dir=str(self.root),
                full_local=True,
                env=os.environ.copy(),
                image_paths=[],
                fallback_image_paths=["/tmp/old_shot.png"],
                resume_thread_id="thr-expired",
                fallback_prompt="full prompt with old img",
                persist_thread=True,
            )
            self.assertFalse(res["session_resumed"])
            self.assertIn("/tmp/old_shot.png", res["text"])
        finally:
            codex_client.shutdown_all()

        # 3. Claude stream turn respects resume_session=False even if in-memory cache still has an old sid
        fake_claude = self._make_exec("fake_claude_guard", FAKE_CLAUDE_SCRIPT)
        claude_client._TASK_SESSIONS["t-cl-guard"] = "stale-mem-sid"
        try:
            r_fresh = claude_client.run_claude_stream_turn(
                claude_bin=fake_claude,
                tid="t-cl-guard",
                prompt="FULL_FRESH_AFTER_INVALIDATION",
                work_dir=str(self.root),
                full_local=True,
                env=dict(os.environ),
                resume_session=False,
                resume_session_id="",
            )
            self.assertFalse(r_fresh["resumed"])
            self.assertIn("RESUMED=False PROMPT=FULL_FRESH_AFTER_INVALIDATION", r_fresh["text"])
        finally:
            claude_client.clear_task_session("t-cl-guard")


if __name__ == "__main__":
    unittest.main()
