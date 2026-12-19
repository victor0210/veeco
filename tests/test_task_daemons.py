import http.server
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from workbench import daemons, mcp_hub, mcp_server, secretary_prep, secretary_store as ss, server, store as st_mod
from workbench.store import Problem, Store, confirm, create_candidate, digest, now, one


def _wait_until(pred, timeout=5.0, step=0.05):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if pred():
            return True
        time.sleep(step)
    return bool(pred())


def _create_line_and_task(store: Store, line_id: str, line_name: str, title: str) -> str:
    with store.tx() as db:
        db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", (line_id, line_name))
        cid = create_candidate(
            db,
            {
                "line": line_id,
                "title": title,
                "body": "daemon integration test task",
                "criteria": "done",
                "flow": "quick",
                "agent": "codex",
                "reviewer": "claude",
            },
        )
        c_row = one(db, "SELECT version FROM candidates WHERE id=?", (cid,))
        confirm(db, [{"id": cid, "version": c_row["version"]}])
    return cid


def _set_task_status(store: Store, tid: str, status: str) -> None:
    with store.tx() as db:
        db.execute("UPDATE tasks SET status=?, updated=? WHERE id=?", (status, now(), tid))


class _HealthServer:
    def __init__(self, code=200):
        self.code = code
        outer = self

        class _H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                self.send_response(outer.code)
                self.end_headers()
                self.wfile.write(b"ok" if outer.code < 400 else b"fail")

            def log_message(self, fmt, *args):  # noqa: ARG002
                return

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
        self.port = self.srv.server_port
        self.url = f"http://127.0.0.1:{self.port}/health"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class TaskDaemonsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root)
        self.started_ids: list[str] = []

    def tearDown(self):
        for did in list(self.started_ids):
            try:
                daemons.stop_daemon(self.store, did, timeout_sec=1.5)
            except Exception:
                pass
        daemons.stop_monitor(self.root)
        self.tmp.cleanup()

    def _start(self, **kwargs):
        dm = daemons.start_daemon(self.store, **kwargs)
        self.started_ids.append(dm["id"])
        return dm

    def test_schema_columns_and_idempotent_reopen(self):
        with self.store.read() as db:
            ver = db.execute("PRAGMA user_version").fetchone()[0]
            self.assertEqual(ver, 5)
            cols = [r[1] for r in db.execute("PRAGMA table_info(task_daemons)").fetchall()]
        expected = [
            "id", "task_id", "line", "label", "command_json", "cwd", "pid", "pgid",
            "log_path", "health_url", "status", "exit_reason", "started_at", "updated_at", "stopped_at",
            "restart_policy", "restart_count", "max_restarts", "last_alert_at",
        ]
        self.assertEqual(cols, expected)
        # Reopening Store must stay backward-compatible and idempotent
        reopened = Store(self.root)
        self.assertTrue(reopened.path.exists())

    def test_restart_policy_auto_restart_alert_and_manual_stop_guard(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "Auto restart")
        with self.store.tx() as db:
            db.execute("INSERT INTO agent_threads(id,line,title,created,updated) VALUES(?,?,?,?,?)", ("th_bot_1", "line_a", "Bot", now(), now()))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('bot_hub:thread_id','th_bot_1')")

        # on_failure daemon that crashes with code 5 -> auto-restart up to max_restarts=1, then exit + alert
        dm = self._start(
            task_id=tid,
            line="line_a",
            label="flaky-worker",
            command=[sys.executable, "-c", "import time; time.sleep(0.06); raise SystemExit(5)"],
            restart_policy="on_failure",
            max_restarts=1,
        )
        first_pid = dm["pid"]
        self.assertEqual(dm["restart_policy"], "on_failure")
        self.assertEqual(dm["max_restarts"], 1)

        # Wait for first crash -> reconcile triggers auto-restart (restart_count == 1, new pid)
        self.assertTrue(_wait_until(lambda: not daemons._check_process_status(dm, fast=False)[0], timeout=3.0))
        daemons.reconcile_running(self.store, task_id=tid, line="line_a", check_health=False)
        after_first = daemons.get_daemon(self.store, dm["id"], line="line_a")
        self.assertEqual(after_first["status"], "running")
        self.assertEqual(after_first["restart_count"], 1)
        self.assertNotEqual(after_first["pid"], first_pid)

        # Wait for second crash -> exceeds max_restarts=1 -> exits and sends Bot alert card
        self.assertTrue(_wait_until(lambda: not daemons._check_process_status(after_first, fast=False)[0], timeout=3.0))
        daemons.reconcile_running(self.store, task_id=tid, line="line_a", check_health=False)
        after_second = daemons.get_daemon(self.store, dm["id"], line="line_a")
        self.assertEqual(after_second["status"], "exited")
        self.assertTrue(after_second["is_abnormal"])
        self.assertGreater(after_second["last_alert_at"], 0)
        with self.store.read() as db:
            alert_msgs = db.execute("SELECT content, cards FROM agent_messages WHERE thread='th_bot_1'").fetchall()
        self.assertTrue(any("flaky-worker" in r["content"] and "daemon_exited" in r["cards"] for r in alert_msgs))

        # Manual stop_daemon must NOT auto-restart even with restart_policy='always'
        dm_always = self._start(
            task_id=tid,
            line="line_a",
            label="always-svc",
            command=[sys.executable, "-c", "import time; time.sleep(60)"],
            restart_policy="always",
            max_restarts=3,
        )
        stopped = daemons.stop_daemon(self.store, dm_always["id"], line="line_a")
        self.assertEqual(stopped["status"], "stopped")
        daemons.reconcile_running(self.store, task_id=tid, line="line_a", check_health=False)
        still_stopped = daemons.get_daemon(self.store, dm_always["id"], line="line_a")
        self.assertEqual(still_stopped["status"], "stopped")
        self.assertEqual(still_stopped["restart_count"], 0)

    def test_log_rotation_and_task_stop_preserves_daemon(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "Rotate & preserve")
        log_file = self.root / "rotate-test.log"
        log_file.write_bytes(b"a" * 2048)
        self.assertTrue(daemons._rotate_log_if_needed(log_file, max_bytes=1024))
        self.assertFalse(log_file.exists())
        backup = log_file.with_name(log_file.name + ".1")
        self.assertTrue(backup.exists())
        self.assertEqual(backup.stat().st_size, 2048)

        # Stopping main task must NOT kill associated running daemon
        _set_task_status(self.store, tid, "running")
        dm = self._start(
            task_id=tid,
            line="line_a",
            label="survive-stop-svc",
            command=[sys.executable, "-c", "import time; time.sleep(60)"],
        )
        with self.store.tx() as db:
            cur_rev = one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]
            st_mod.task_action(db, tid, "stop", {"revision": cur_rev})
            t_after = one(db, "SELECT status FROM tasks WHERE id=?", (tid,))
        self.assertEqual(t_after["status"], "paused")
        self.assertTrue(daemons._pid_exists_raw(dm["pid"]))
        self.assertEqual(daemons.get_daemon(self.store, dm["id"], line="line_a")["status"], "running")

        # Notch status exposes running_daemons_count
        with self.store.read() as db:
            notch = server.build_notch_status(db, self.root)
        self.assertEqual(notch["running_daemons_count"], 1)

    def test_cli_prompt_contains_daemon_guidance(self):
        from workbench import agents, agy_core
        import inspect
        self.assertIn("veeco_start_daemon", inspect.getsource(agents))
        self.assertIn("veeco_start_daemon", inspect.getsource(agy_core))

    def test_start_probe_logs_health_and_stop(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "Long runner")
        hs = _HealthServer(200)
        self.addCleanup(hs.close)

        script = (
            "import sys, time\n"
            "for i in range(1, 6):\n"
            "    print(f'line-{i}', flush=True)\n"
            "while True:\n"
            "    time.sleep(0.2)\n"
        )
        dm = self._start(
            task_id=tid,
            line="line_a",
            label="worker-alpha",
            command=[sys.executable, "-c", script],
            health_url=hs.url,
        )
        self.assertEqual(dm["status"], "running")
        self.assertGreater(dm["pid"], 1)
        self.assertEqual(dm["pgid"], dm["pid"])
        self.assertNotEqual(dm["pgid"], os.getpgrp())

        # Wait for log lines
        self.assertTrue(
            _wait_until(lambda: "line-5" in daemons.read_daemon_logs(self.store, dm["id"], lines=20)["content"])
        )
        tail = daemons.read_daemon_logs(self.store, dm["id"], line="line_a", lines=2)
        self.assertEqual(tail["lines"], ["line-4", "line-5"])
        self.assertTrue(tail["truncated"])

        # Health 200 -> healthy
        listed = daemons.list_daemons(self.store, task_id=tid, line="line_a", probe=True, check_health=True)
        self.assertEqual(len(listed), 1)
        self.assertTrue(listed[0]["health_ok"])
        self.assertEqual(listed[0]["health_code"], 200)
        self.assertEqual(listed[0]["health_fail_count"], 0)

        # Health 503 -> unhealthy while still running
        hs.code = 503
        listed2 = daemons.list_daemons(self.store, task_id=tid, line="line_a", probe=True, check_health=True)
        self.assertEqual(listed2[0]["status"], "running")
        self.assertFalse(listed2[0]["health_ok"])
        self.assertEqual(listed2[0]["health_code"], 503)
        self.assertEqual(listed2[0]["health_fail_count"], 1)

        # Stop -> stopped + idempotent repeat stop
        stopped = daemons.stop_daemon(self.store, dm["id"], line="line_a")
        self.assertEqual(stopped["status"], "stopped")
        self.assertEqual(stopped["exit_reason"], "stopped_by_user")
        self.assertGreater(stopped["stopped_at"], 0)
        self.assertTrue(_wait_until(lambda: not daemons._pid_exists_raw(dm["pid"]), timeout=3.0))
        stopped_again = daemons.stop_daemon(self.store, dm["id"], line="line_a")
        self.assertEqual(stopped_again["status"], "stopped")

    def test_survives_acp_worker_killpg(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "ACP detached")
        mock_acp = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
        )
        try:
            dm = self._start(
                task_id=tid,
                line="line_a",
                label="detached-service",
                command=[sys.executable, "-c", "import time; time.sleep(60)"],
            )
            os.killpg(mock_acp.pid, signal.SIGKILL)
            mock_acp.wait(timeout=2)
            # Daemon is in its own session/pgid and must survive ACP killpg
            self.assertNotEqual(dm["pgid"], mock_acp.pid)
            self.assertTrue(daemons._pid_exists_raw(dm["pid"]))
            listed = daemons.list_daemons(self.store, task_id=tid, line="line_a", probe=True, check_health=False)
            self.assertEqual(listed[0]["status"], "running")
        finally:
            if mock_acp.poll() is None:
                os.killpg(mock_acp.pid, signal.SIGKILL)
                mock_acp.wait(timeout=2)

    def test_natural_exit_records_exited_and_exit_reason(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "Natural exits")
        dm_ok = self._start(
            task_id=tid,
            line="line_a",
            label="clean-exit",
            command=[sys.executable, "-c", "import time; time.sleep(0.08); raise SystemExit(0)"],
        )
        dm_err = self._start(
            task_id=tid,
            line="line_a",
            label="crash-exit",
            command=[sys.executable, "-c", "import time; time.sleep(0.08); raise SystemExit(7)"],
        )

        def _both_exited():
            items = {d["id"]: d for d in daemons.list_daemons(self.store, task_id=tid, line="line_a", probe=True, check_health=False)}
            return items[dm_ok["id"]]["status"] == "exited" and items[dm_err["id"]]["status"] == "exited"

        self.assertTrue(_wait_until(_both_exited, timeout=5.0))
        by_id = {d["id"]: d for d in daemons.list_daemons(self.store, task_id=tid, line="line_a", probe=False)}
        self.assertEqual(by_id[dm_ok["id"]]["exit_reason"], "returncode:0")
        self.assertFalse(by_id[dm_ok["id"]]["is_abnormal"])
        self.assertEqual(by_id[dm_err["id"]]["exit_reason"], "returncode:7")
        self.assertTrue(by_id[dm_err["id"]]["is_abnormal"])

        # Summary projection keeps abnormal exit visible and hides clean exit
        with self.store.read() as db:
            summ = daemons.summary_by_task(db, line="line_a")
        self.assertEqual(summ[tid]["running_count"], 0)
        self.assertEqual(summ[tid]["abnormal_count"], 1)
        self.assertEqual([d["id"] for d in summ[tid]["daemons"]], [dm_err["id"]])

    def test_health_url_rejects_ssrf_targets(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "SSRF guard")
        for bad_url in ("http://example.com/health", "file:///etc/passwd", "http://169.254.169.254/latest/meta-data/"):
            with self.assertRaises(Problem) as ctx:
                daemons.start_daemon(
                    self.store,
                    task_id=tid,
                    line="line_a",
                    label="bad-health",
                    command=[sys.executable, "-c", "import time; time.sleep(5)"],
                    health_url=bad_url,
                )
            self.assertEqual(ctx.exception.status, 400)

    def test_archive_guard_accept_recent_done_and_dead_daemon_release(self):
        tid = _create_line_and_task(self.store, "line_a", "Line A", "Archive guard")
        _set_task_status(self.store, tid, "done")
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid, "delivered ok", "h1", now()))
            mat = ss.upsert_matter(
                db,
                matter_id="",
                line="line_a",
                bucket="todo",
                sub_bucket="verify",
                title="Archive guard",
                one_line_meta="待验收",
                digest_md="delivered ok",
                source_fingerprint=f"task:{tid}",
                updated_at=now(),
            )
            ss.link_source_to_matter(db, mat["id"], "task", tid)
            mid = mat["id"]

        dm = self._start(
            task_id=tid,
            line="line_a",
            label="bg-worker",
            command=[sys.executable, "-c", "import time; time.sleep(60)"],
        )

        # Direct archive blocked with 409 active_daemons
        with self.assertRaises(Problem) as ctx:
            with self.store.tx() as db:
                st_mod.set_archived(db, "task", tid, True)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.extra.get("code"), "active_daemons")
        self.assertEqual(len(ctx.exception.extra.get("running_daemons") or []), 1)

        # `accept` keeps matter in `todo/recent_done` while daemon runs
        with self.store.tx() as db:
            acc = secretary_prep.execute_matter_action(db, mid, {"action": "accept"})
        self.assertTrue(acc.get("kept_in_recent_done"))
        self.assertEqual(acc["matter"]["bucket"], "todo")
        self.assertEqual(acc["matter"]["sub_bucket"], "recent_done")

        # `archive` action on matter blocked with 409 active_daemons
        with self.assertRaises(Problem) as ctx_m:
            with self.store.tx() as db:
                secretary_prep.execute_matter_action(db, mid, {"action": "archive"})
        self.assertEqual(ctx_m.exception.status, 409)
        self.assertEqual(ctx_m.exception.extra.get("code"), "active_daemons")

        # Auto-archive quota/expiry sync must NOT evict recent_done with live daemon
        old_ts = now() - 72 * 3600
        with self.store.tx() as db:
            db.execute("UPDATE bot_matters SET updated_at=?, created_at=? WHERE id=?", (old_ts, old_ts, mid))
            db.execute("UPDATE tasks SET updated=? WHERE id=?", (old_ts, tid))
            secretary_prep.sync_matters_from_sources(db, store_root=self.root)
            refreshed = ss.get_matter(db, mid)
        self.assertEqual(refreshed["bucket"], "todo")
        self.assertEqual(refreshed["sub_bucket"], "recent_done")

        # Force archive succeeds while leaving daemon running
        with self.store.tx() as db:
            forced = secretary_prep.execute_matter_action(db, mid, {"action": "archive", "force": True})
        self.assertEqual(forced["matter"]["bucket"], "archived")
        self.assertTrue(daemons._pid_exists_raw(dm["pid"]))

        # Stop daemon -> task archive succeeds without force
        daemons.stop_daemon(self.store, dm["id"], line="line_a")
        with self.store.tx() as db:
            res_arch = st_mod.set_archived(db, "task", tid, True)
        self.assertTrue(res_arch["archived"])

        # Unarchiving and attaching a naturally exited daemon must NOT block archive
        with self.store.tx() as db:
            st_mod.set_archived(db, "task", tid, False)
        dm_short = self._start(
            task_id=tid,
            line="line_a",
            label="short-exit",
            command=[sys.executable, "-c", "raise SystemExit(0)"],
        )
        # Wait briefly for child to terminate; set_archived must reap & release via proc.poll()
        self.assertTrue(
            _wait_until(
                lambda: not daemons._check_process_status(dm_short, fast=False)[0],
                timeout=3.0,
            )
        )
        with self.store.tx() as db:
            res_arch2 = st_mod.set_archived(db, "task", tid, True)
            dm_row_after = one(db, "SELECT status, exit_reason FROM task_daemons WHERE id=?", (dm_short["id"],))
        self.assertTrue(res_arch2["archived"])
        self.assertEqual(dm_row_after["status"], "exited")
        self.assertEqual(dm_row_after["exit_reason"], "returncode:0")

    def test_mcp_tools_lifecycle_and_cross_line_isolation(self):
        tid_a = _create_line_and_task(self.store, "line_a", "Line A", "Task A")
        tid_b = _create_line_and_task(self.store, "line_b", "Line B", "Task B")
        _set_task_status(self.store, tid_a, "running")
        _set_task_status(self.store, tid_b, "running")

        tb_a = mcp_server.ScopedToolbox(self.store, line="line_a", task_id=tid_a, exec_mode="full")
        tb_b = mcp_server.ScopedToolbox(self.store, line="line_b", task_id=tid_b, exec_mode="full")
        tb_sandbox = mcp_server.ScopedToolbox(self.store, line="line_a", task_id=tid_a, exec_mode="sandbox")

        # Tool discovery
        tools_a = {t["name"] for t in mcp_server.handle_mcp_request(tb_a, {"id": 1, "method": "tools/list"})["result"]["tools"]}
        self.assertTrue({"veeco_start_daemon", "veeco_list_daemons", "veeco_stop_daemon"}.issubset(tools_a))
        tools_sb = {t["name"] for t in mcp_server.handle_mcp_request(tb_sandbox, {"id": 2, "method": "tools/list"})["result"]["tools"]}
        self.assertFalse("veeco_start_daemon" in tools_sb)

        # Start via MCP on Line A
        start_resp = mcp_server.handle_mcp_request(
            tb_a,
            {
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "veeco_start_daemon",
                    "arguments": {
                        "label": "mcp-svc",
                        "command": [sys.executable, "-c", "import time; time.sleep(60)"],
                    },
                },
            },
        )["result"]
        self.assertFalse(start_resp["isError"])
        dm = json.loads(start_resp["content"][0]["text"])["daemon"]
        self.started_ids.append(dm["id"])

        # List on Line A sees it
        list_a = json.loads(
            mcp_server.handle_mcp_request(
                tb_a, {"id": 4, "method": "tools/call", "params": {"name": "veeco_list_daemons", "arguments": {}}}
            )["result"]["content"][0]["text"]
        )
        self.assertEqual(list_a["running_count"], 1)

        # Line B cannot see Line A's daemon or stop it
        list_b = json.loads(
            mcp_server.handle_mcp_request(
                tb_b, {"id": 5, "method": "tools/call", "params": {"name": "veeco_list_daemons", "arguments": {}}}
            )["result"]["content"][0]["text"]
        )
        self.assertEqual(list_b["count"], 0)

        cross_list = mcp_server.handle_mcp_request(
            tb_b,
            {"id": 6, "method": "tools/call", "params": {"name": "veeco_list_daemons", "arguments": {"task_id": tid_a}}},
        )["result"]
        self.assertTrue(cross_list["isError"])

        cross_stop = mcp_server.handle_mcp_request(
            tb_b,
            {"id": 7, "method": "tools/call", "params": {"name": "veeco_stop_daemon", "arguments": {"daemon_id": dm["id"]}}},
        )["result"]
        self.assertTrue(cross_stop["isError"])

        # Line A stops its own daemon
        stop_a = mcp_server.handle_mcp_request(
            tb_a,
            {"id": 8, "method": "tools/call", "params": {"name": "veeco_stop_daemon", "arguments": {"daemon_id": dm["id"]}}},
        )["result"]
        self.assertFalse(stop_a["isError"])
        self.assertEqual(json.loads(stop_a["content"][0]["text"])["daemon"]["status"], "stopped")

        # Restart via MCP (cross-line blocked with 403, same-line succeeds with new PID)
        cross_restart = mcp_server.handle_mcp_request(
            tb_b,
            {"id": 9, "method": "tools/call", "params": {"name": "veeco_restart_daemon", "arguments": {"daemon_id": dm["id"]}}},
        )["result"]
        self.assertTrue(cross_restart["isError"])
        restart_a = mcp_server.handle_mcp_request(
            tb_a,
            {"id": 10, "method": "tools/call", "params": {"name": "veeco_restart_daemon", "arguments": {"daemon_id": dm["id"]}}},
        )["result"]
        self.assertFalse(restart_a["isError"])
        dm_r = json.loads(restart_a["content"][0]["text"])["daemon"]
        self.assertEqual(dm_r["status"], "running")
        self.assertNotEqual(dm_r["pid"], dm["pid"])

    def test_rest_api_and_line_scoped_session_isolation(self):
        tid_a = _create_line_and_task(self.store, "line_a", "Line A", "REST A")
        tid_b = _create_line_and_task(self.store, "line_b", "Line B", "REST B")
        _set_task_status(self.store, tid_a, "done")
        _set_task_status(self.store, tid_b, "done")

        full_tok = "tok-full-" + "a" * 24
        scoped_tok = "tok-scoped-" + "b" * 24
        with self.store.tx() as db:
            until = now() + 3600
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest(full_tok), until, "s_full", "admin"))
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest(scoped_tok), until, "s_scoped", "scoped-b"))
            db.execute(
                """INSERT INTO session_meta(
                     token, peer_device_id, client_kind, platform, access_scope, allowed_lines_json, allow_host_exec, created_at, last_seen_at
                   ) VALUES(?,?,?,?,?,?,?,?,?)""",
                (digest(scoped_tok), "dev-b", "web", "test", "lines", json.dumps(["line_b"]), 0, now(), now()),
            )

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(self.store, False, local_desktop=True))
        port = httpd.server_port
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        self.addCleanup(lambda: (httpd.shutdown(), httpd.server_close()))

        def req(method, path, tok, body=None):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Cookie": f"apliot={tok}"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            r = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(r, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read().decode("utf-8"))

        dm_a = self._start(
            task_id=tid_a,
            line="line_a",
            label="rest-a-svc",
            command=[sys.executable, "-c", "import time; print('hello-rest', flush=True); time.sleep(60)"],
        )
        self.assertTrue(_wait_until(lambda: "hello-rest" in daemons.read_daemon_logs(self.store, dm_a["id"])["content"]))

        # Full session reads active, task daemons, and logs
        st, body = req("GET", "/api/daemons/active", full_tok)
        self.assertEqual(st, 200)
        self.assertEqual(body["count"], 1)

        st, body = req("GET", f"/api/tasks/{tid_a}/daemons", full_tok)
        self.assertEqual(st, 200)
        self.assertEqual(body["running_count"], 1)

        st, body = req("GET", f"/api/daemons/{dm_a['id']}/logs?lines=5", full_tok)
        self.assertEqual(st, 200)
        self.assertIn("hello-rest", body["content"])

        # Archive without force -> 409 active_daemons
        st, body = req("POST", "/api/archive", full_tok, {"kind": "task", "id": tid_a, "archived": True})
        self.assertEqual(st, 409)
        self.assertEqual(body["code"], "active_daemons")

        # Line-scoped session for line_b must NOT see or control line_a daemon
        st, body = req("GET", "/api/daemons/active", scoped_tok)
        self.assertEqual(st, 200)
        self.assertEqual(body["count"], 0)
        st, _ = req("GET", f"/api/tasks/{tid_a}/daemons", scoped_tok)
        self.assertEqual(st, 403)
        st, _ = req("GET", f"/api/daemons/{dm_a['id']}/logs", scoped_tok)
        self.assertEqual(st, 403)
        st, _ = req("POST", f"/api/daemons/{dm_a['id']}/stop", scoped_tok, {})
        self.assertEqual(st, 403)
        st, _ = req("POST", f"/api/daemons/{dm_a['id']}/restart", scoped_tok, {})
        self.assertEqual(st, 403)

        # Full session restarts daemon -> new PID, running
        st, body = req("POST", f"/api/daemons/{dm_a['id']}/restart", full_tok, {"reason": "test_restart"})
        self.assertEqual(st, 200)
        self.assertEqual(body["daemon"]["status"], "running")
        self.assertNotEqual(body["daemon"]["pid"], dm_a["pid"])

        # Full session stops daemon -> archive succeeds
        st, body = req("POST", f"/api/daemons/{dm_a['id']}/stop", full_tok, {"reason": "test_done"})
        self.assertEqual(st, 200)
        self.assertEqual(body["daemon"]["status"], "stopped")
        st, body = req("POST", "/api/archive", full_tok, {"kind": "task", "id": tid_a, "archived": True})
        self.assertEqual(st, 200)
        self.assertTrue(body["archived"])


if __name__ == "__main__":
    unittest.main()
