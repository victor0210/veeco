"""Regression tests for Wave A speed, scheduling, ACP warmup/cancel, and HTTP ETag/gzip/lite."""
import gzip
import io
import json
import os
import stat
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from workbench import acp_client, agents, perf_trace, server, task_queue
from workbench.store import Store, archive, claim, confirm, create_candidate, digest, finish, infer_flow, now, task_action, task_phases
from tests.test_acp_client import FAKE_ACP_SCRIPT


class SpeedAndSchedulingTests(unittest.TestCase):
    def test_quick_everyday_lookups_route_to_quick_not_3stage_research(self):
        self.assertEqual(infer_flow("", "查一下今天北京天气"), "quick")
        self.assertEqual(infer_flow("", "查查上海明天冷不冷"), "quick")
        self.assertEqual(infer_flow("", "查一下美元汇率"), "quick")
        self.assertEqual(infer_flow("", "现在几点了"), "quick")
        # Real deep research must still route to research
        self.assertEqual(infer_flow("", "调研对比三款竞品"), "research")
        self.assertEqual(infer_flow("竞品调研", "分析三款同类产品优缺点"), "research")
        self.assertEqual(infer_flow("", "帮我写一份市场趋势分析报告"), "research")

    def test_auto_inferred_brief_skips_same_engine_self_review(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            with s.tx() as db:
                res = server.mutate(
                    db,
                    "/api/candidate/run",
                    {
                        "line": "personal",
                        "title": "整理今天同步结论",
                        "body": "把今天同步会议的核心结论整理成 3 条要点",
                        "flow": "auto",
                        "agent": "antigravity",
                        "reviewer": "antigravity",
                        "request_id": "req-brief-no-self-review",
                    },
                    store_root=s.root,
                )
                tid = res["id"]
                auto_flag = db.execute("SELECT value FROM meta WHERE key=?", ("auto_flow_inferred:" + tid,)).fetchone()
                self.assertIsNotNone(auto_flag)
                self.assertEqual(auto_flag["value"], "1")
                phases = task_phases(db, tid, "brief")
                self.assertEqual(phases, ["直接回复"])

    def test_store_read_indexes_and_batch_task_queue(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            with s.tx() as db:
                cid = create_candidate(db, {"line": "personal", "title": "测试队列", "body": "内容", "flow": "brief", "agent": "local"})
                confirm(db, [{"id": cid, "version": 1}])
                task_queue.enqueue_message(db, cid, "追加一条指令")
                task_queue.set_pending_question(db, cid, {"id": "q1", "question": "要继续吗？", "options": []})

            with s.read() as db:
                qmap = task_queue.list_queues_map(db)
                pmap = task_queue.pending_questions_map(db)
                self.assertEqual(len(qmap.get(cid) or []), 1)
                self.assertEqual(pmap.get(cid, {}).get("question"), "要继续吗？")
                plan = db.execute("EXPLAIN QUERY PLAN SELECT id FROM events WHERE task=? AND kind='start' ORDER BY id DESC LIMIT 1", (cid,)).fetchone()[3]
                self.assertIn("idx_events_task_kind_id", plan)

    def test_perf_trace_marks_running_interrupted_on_material_interrupt(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            with s.tx() as db:
                cid = create_candidate(db, {"line": "personal", "title": "测试中断", "body": "先做一版", "flow": "brief", "agent": "local"})
                confirm(db, [{"id": cid, "version": 1}])
                job = claim(db, {"local"})
                self.assertIsNotNone(job)
                t_row = db.execute("SELECT revision FROM tasks WHERE id=?", (cid,)).fetchone()
                res = task_action(db, cid, "material", {"body": "改一下方向", "revision": t_row["revision"]})
                self.assertTrue(res.get("interrupted"))
                trace = perf_trace.get_raw_trace(db, cid)
                self.assertTrue(trace["stages"])
                self.assertEqual(trace["stages"][-1]["status"], "interrupted")

    def test_wake_workers_unblocks_wait_immediately(self):
        stop = threading.Event()
        woke = threading.Event()

        def waiter():
            agents._wait_for_work(stop, timeout=5.0)
            woke.set()

        th = threading.Thread(target=waiter, daemon=True)
        th.start()
        time.sleep(0.03)
        t0 = time.monotonic()
        agents.wake_workers()
        self.assertTrue(woke.wait(timeout=0.5))
        self.assertLess(time.monotonic() - t0, 0.3)

    def test_acp_graceful_cancel_keeps_warm_worker_alive(self):
        acp_client.shutdown_all()
        with tempfile.TemporaryDirectory() as folder:
            bin_path = Path(folder) / "fake_agy"
            bin_path.write_text(FAKE_ACP_SCRIPT, encoding="utf-8")
            bin_path.chmod(bin_path.stat().st_mode | stat.S_IXUSR)
            r1 = acp_client.run_agy_acp_turn(
                agy_bin=str(bin_path),
                tid="t1",
                prompt="hello 1",
                work_dir=folder,
                full_local=True,
                env=dict(os.environ),
            )
            pid1 = r1["text"].split()[0]

            # Interrupt during SLOW_CANCEL (fake script responds within 2.5s -> keep warm worker!)
            checks = iter([True, False])
            with self.assertRaises(Exception):
                acp_client.run_agy_acp_turn(
                    agy_bin=str(bin_path),
                    tid="t_cancel",
                    prompt="SLOW_CANCEL",
                    work_dir=folder,
                    full_local=True,
                    env=dict(os.environ),
                    still_owned=lambda: next(checks, False),
                )

            r2 = acp_client.run_agy_acp_turn(
                agy_bin=str(bin_path),
                tid="t2",
                prompt="hello after cancel",
                work_dir=folder,
                full_local=True,
                env=dict(os.environ),
            )
            pid2 = r2["text"].split()[0]
            self.assertTrue(r2["acp_warm"])
            self.assertEqual(pid1, pid2)
        acp_client.shutdown_all()

    def test_http_state_lite_etag_304_and_gzip(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(s, local_desktop=True))
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{srv.server_port}"
                with s.tx() as db:
                    db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("sec"), now() + 900))
                req = urllib.request.Request(
                    base + "/api/pair",
                    data=json.dumps({"code": "sec"}).encode(),
                    headers={"Content-Type": "application/json"},
                )
                with urllib.request.urlopen(req) as resp:
                    cookie = resp.headers.get("Set-Cookie").split(";", 1)[0]

                # 1) Full state with gzip + ETag
                req1 = urllib.request.Request(
                    base + "/api/state",
                    headers={"Cookie": cookie, "Accept-Encoding": "gzip"},
                )
                with urllib.request.urlopen(req1) as r1:
                    self.assertEqual(r1.headers.get("Content-Encoding"), "gzip")
                    etag1 = r1.headers.get("ETag")
                    self.assertTrue(etag1)
                    body1 = json.loads(gzip.decompress(r1.read()).decode("utf-8"))
                    self.assertIn("office_skins", body1)
                    self.assertNotIn("_lite", body1)

                # 2) Conditional GET with If-None-Match -> 304 Not Modified
                req2 = urllib.request.Request(
                    base + "/api/state",
                    headers={"Cookie": cookie, "If-None-Match": etag1},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx304:
                    urllib.request.urlopen(req2)
                self.assertEqual(ctx304.exception.code, 304)

                # 3) Lite poll omits static catalogs
                req3 = urllib.request.Request(
                    base + "/api/state?lite=1",
                    headers={"Cookie": cookie, "Accept-Encoding": "gzip"},
                )
                with urllib.request.urlopen(req3) as r3:
                    body3 = json.loads(gzip.decompress(r3.read()).decode("utf-8"))
                    self.assertTrue(body3.get("_lite"))
                    self.assertNotIn("office_skins", body3)
                    self.assertNotIn("my_workflow_registry", body3)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_non_retryable_auth_error_blocks_immediately(self):
        """Permanent auth/config CLI errors must block on attempt 1 instead of looping 3 retries."""
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                cid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "检查 Cursor CLI 鉴权失败不重试",
                        "body": "核对鉴权错误应直接停靠而非反复冷却重试",
                        "flow": "quick",
                        "agent": "codex",
                    },
                )
                confirm(db, [{"id": cid, "version": 1}])
                job = claim(db, ["codex"])
                self.assertIsNotNone(job)
                finish(
                    db,
                    job,
                    error="Cursor Agent CLI 执行失败 (1): Error: Authentication required. Please run 'agent login' first, or set CURSOR_API_KEY environment variable.",
                )
                row = db.execute("SELECT status, tries, wake, reason FROM tasks WHERE id=?", (cid,)).fetchone()
                self.assertEqual(row["status"], "blocked")
                self.assertEqual(row["tries"], 1)
                self.assertEqual(row["wake"], 0)
                self.assertIn("Authentication required", row["reason"])

    def test_transient_allowlist_retries_vs_deterministic_fail_fast(self):
        """Only transient network/429/5xx errors retry with exponential backoff; deterministic errors fail fast."""
        from workbench.store import is_transient_retryable_error

        # Deterministic errors must NEVER retry
        for det_err in (
            "Cursor 执行失败 (1): ⚠ Workspace Trust Required\nDo you trust the contents of this directory?",
            "Codex 执行失败 (1): Error: Model 'gpt-99' not found (model_not_found)",
            "OpenAI API Error (429): insufficient_quota - You exceeded your current quota, check your billing details",
            "Claude Code 执行失败 (1): error: unknown option '--bad-flag'",
            "Hermes 执行失败 (1): Unhandled deterministic exit",
        ):
            self.assertFalse(is_transient_retryable_error(det_err), f"Should NOT retry: {det_err}")

        # Transient network / rate-limit / 5xx errors MUST retry up to 3 attempts
        for trans_err in (
            "Codex 连接超时 (ETIMEDOUT)",
            "API Error (429): Rate limit reached for requests per minute, please try again later",
            "Upstream HTTP 503 Service Unavailable (overloaded)",
            "ConnectionResetError: [Errno 54] Connection reset by peer (ECONNRESET)",
        ):
            self.assertTrue(is_transient_retryable_error(trans_err), f"Should retry: {trans_err}")

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            with store.tx() as db:
                # 1. Workspace Trust Required -> blocked on attempt 1 (0 retries)
                cid_trust = create_candidate(
                    db,
                    {"line": "personal", "title": "测试目录信任失败直停", "body": "你好", "flow": "quick", "agent": "codex"},
                )
                confirm(db, [{"id": cid_trust, "version": 1}])
                j_trust = claim(db, ["codex"])
                finish(db, j_trust, error="Cursor 执行失败 (1): ⚠ Workspace Trust Required")
                r_trust = db.execute("SELECT status, tries, wake FROM tasks WHERE id=?", (cid_trust,)).fetchone()
                self.assertEqual(r_trust["status"], "blocked")
                self.assertEqual(r_trust["tries"], 1)
                self.assertEqual(r_trust["wake"], 0)

                # 2. Transient ECONNRESET -> queued with backoff on tries 1 & 2, blocked on try 3
                cid_net = create_candidate(
                    db,
                    {"line": "personal", "title": "测试网络瞬断退避重试", "body": "查天气", "flow": "quick", "agent": "codex"},
                )
                confirm(db, [{"id": cid_net, "version": 1}])
                j1 = claim(db, ["codex"])
                t_before = now()
                finish(db, j1, error="Upstream ECONNRESET: connection reset by peer")
                r1 = db.execute("SELECT status, tries, wake FROM tasks WHERE id=?", (cid_net,)).fetchone()
                self.assertEqual(r1["status"], "queued")
                self.assertEqual(r1["tries"], 1)
                self.assertGreaterEqual(r1["wake"], t_before + 4)

                db.execute("UPDATE tasks SET wake=0 WHERE id=?", (cid_net,))
                j2 = claim(db, ["codex"])
                t_before2 = now()
                finish(db, j2, error="HTTP 429 Too Many Requests: rate_limit")
                r2 = db.execute("SELECT status, tries, wake FROM tasks WHERE id=?", (cid_net,)).fetchone()
                self.assertEqual(r2["status"], "queued")
                self.assertEqual(r2["tries"], 2)
                self.assertGreaterEqual(r2["wake"], t_before2 + 20)

                db.execute("UPDATE tasks SET wake=0 WHERE id=?", (cid_net,))
                j3 = claim(db, ["codex"])
                finish(db, j3, error="Upstream HTTP 502 Bad Gateway")
                r3 = db.execute("SELECT status, tries, wake FROM tasks WHERE id=?", (cid_net,)).fetchone()
                self.assertEqual(r3["status"], "blocked")
                self.assertEqual(r3["tries"], 3)
                self.assertEqual(r3["wake"], 0)

    def test_http11_keepalive_static_etag_mobile_scope_and_priority(self):
        import http.client

        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(s, local_desktop=True))
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with s.tx() as db:
                    db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("p1"), now() + 900))
                    long_body = "A" * 4200
                    long_cid = create_candidate(
                        db,
                        {"line": "personal", "title": "长正文候选", "body": long_body, "flow": "brief", "agent": "local"},
                    )

                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                try:
                    # 1) Static asset returns HTTP/1.1 + ETag + Cache-Control: no-cache + gzip
                    conn.request("GET", "/mobile_codex.js", headers={"Accept-Encoding": "gzip"})
                    r_js = conn.getresponse()
                    self.assertEqual(r_js.version, 11)
                    self.assertEqual(r_js.status, 200)
                    self.assertEqual(r_js.getheader("Cache-Control"), "no-cache")
                    self.assertEqual(r_js.getheader("Content-Encoding"), "gzip")
                    js_etag = r_js.getheader("ETag")
                    self.assertTrue(js_etag)
                    js_bytes = gzip.decompress(r_js.read())
                    self.assertGreater(len(js_bytes), 1000)

                    # 2) Same TCP socket reused for 304 Not Modified on static asset
                    sock_fd_before = conn.sock.fileno()
                    conn.request("GET", "/mobile_codex.js", headers={"If-None-Match": js_etag})
                    r_js_304 = conn.getresponse()
                    self.assertEqual(r_js_304.status, 304)
                    self.assertEqual(r_js_304.read(), b"")
                    self.assertEqual(conn.sock.fileno(), sock_fd_before)

                    # 3) Pair on the same keep-alive socket
                    pair_body = json.dumps({"code": "p1"}).encode()
                    conn.request("POST", "/api/pair", body=pair_body, headers={"Content-Type": "application/json"})
                    r_pair = conn.getresponse()
                    self.assertEqual(r_pair.status, 200)
                    cookie = r_pair.getheader("Set-Cookie").split(";", 1)[0]
                    r_pair.read()

                    # 4) Compact mobile state omits desktop catalogs & truncates huge candidate body
                    conn.request("GET", "/api/state?scope=mobile", headers={"Cookie": cookie, "Accept-Encoding": "gzip"})
                    r_mob = conn.getresponse()
                    self.assertEqual(r_mob.status, 200)
                    mob_etag = r_mob.getheader("ETag")
                    raw_mob = r_mob.read()
                    if r_mob.getheader("Content-Encoding") == "gzip":
                        raw_mob = gzip.decompress(raw_mob)
                    mob = json.loads(raw_mob.decode("utf-8"))
                    self.assertEqual(mob.get("_scope"), "mobile")
                    self.assertNotIn("notes", mob)
                    self.assertNotIn("items", mob.get("providers") or {})
                    self.assertNotIn("office_layouts", mob)
                    self.assertEqual(len(mob["candidates"]), 1)
                    self.assertTrue(mob["candidates"][0]["body_truncated"])
                    self.assertLess(len(mob["candidates"][0]["body"]), 3000)

                    # 5) On-demand full candidate fetch returns full 4200-char body
                    conn.request("GET", f"/api/candidate/{long_cid}", headers={"Cookie": cookie})
                    r_cd = conn.getresponse()
                    self.assertEqual(r_cd.status, 200)
                    cd = json.loads(r_cd.read().decode("utf-8"))
                    self.assertEqual(len(cd["body"]), 4200)

                    # 6) Mobile state ETag 304 on same socket
                    conn.request("GET", "/api/state?scope=mobile", headers={"Cookie": cookie, "If-None-Match": mob_etag})
                    r_mob_304 = conn.getresponse()
                    self.assertEqual(r_mob_304.status, 304)
                    r_mob_304.read()
                    self.assertEqual(conn.sock.fileno(), sock_fd_before)

                    # 7) /api/candidate/run accepts priority directly (no second RTT)
                    run_payload = json.dumps({
                        "line": "personal",
                        "title": "高优直发测试",
                        "body": "测试直接携带 priority=2",
                        "flow": "archive",
                        "agent": "local",
                        "priority": 2,
                        "request_id": "req-prio-direct",
                    }).encode()
                    conn.request("POST", "/api/candidate/run", body=run_payload, headers={"Cookie": cookie, "Content-Type": "application/json"})
                    r_run = conn.getresponse()
                    self.assertEqual(r_run.status, 200)
                    run_res = json.loads(r_run.read().decode("utf-8"))
                    with s.read() as db:
                        prio_row = db.execute("SELECT priority FROM tasks WHERE id=?", (run_res["id"],)).fetchone()
                        self.assertEqual(prio_row["priority"], 2)

                    # 8) /api/agent/chat with state_scope=mobile returns thread + compact mobile state
                    chat_payload = json.dumps({
                        "line": "personal",
                        "message": "汇总当前待确认事项",
                        "provider_id": "chat",
                        "create_new": True,
                        "state_scope": "mobile",
                    }).encode()
                    conn.request("POST", "/api/agent/chat", body=chat_payload, headers={"Cookie": cookie, "Content-Type": "application/json"})
                    r_chat = conn.getresponse()
                    self.assertEqual(r_chat.status, 200)
                    chat_res = json.loads(r_chat.read().decode("utf-8"))
                    self.assertIn("thread", chat_res)
                    self.assertEqual(chat_res["state"].get("_scope"), "mobile")
                    self.assertNotIn("notes", chat_res["state"])
                finally:
                    conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_mobile_lite_snapshot_bot_group_and_bot_thread_etags(self):
        import http.client
        from workbench import bot_group

        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(s, local_desktop=True))
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                with s.tx() as db:
                    db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("p2"), now() + 900))
                    bot_group.ensure_master_member(db, store_root=s.root)
                    bot_group.create_member(
                        db,
                        {"name": "Tiki", "line": "personal", "shape": "closeup-otter", "color": "#8eb36e"},
                        store_root=s.root,
                    )
                    arch_cid = create_candidate(
                        db,
                        {
                            "line": "personal",
                            "title": "已归档测试任务",
                            "body": "B" * 180,
                            "flow": "quick",
                            "agent": "local",
                        },
                    )
                    confirm(db, [{"id": arch_cid, "version": 1}])
                    archive(db, arch_cid, "归档交付正文 " * 20, "", "工作台")
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), arch_cid))
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"archive:task:{arch_cid}", str(now())))

                    active_cid = create_candidate(
                        db,
                        {
                            "line": "personal",
                            "title": "活跃交付测试任务",
                            "body": "活跃正文",
                            "flow": "quick",
                            "agent": "local",
                        },
                    )
                    confirm(db, [{"id": active_cid, "version": 1}])
                    archive(db, active_cid, "重点结论：\n- 第一项验证通过", "", "工作台")
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), active_cid))
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (f"task_params:{active_cid}", json.dumps({"model": "gpt-5.4"})))
                    db.execute(
                        "INSERT INTO tips(id, line, flow, origin, advice, state, created) VALUES(?,?,?,?,?,?,?)",
                        ("tip_active_1", "personal", "quick", active_cid, "保持增量兼容", "active", now()),
                    )
                    db.execute(
                        "INSERT INTO tips(id, line, flow, origin, advice, state, created) VALUES(?,?,?,?,?,?,?)",
                        ("tip_retired_1", "personal", "quick", active_cid, "已淘汰经验", "retired", now() - 10),
                    )

                conn = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=10)
                try:
                    conn.request(
                        "POST",
                        "/api/pair",
                        body=json.dumps({"code": "p2"}).encode(),
                        headers={"Content-Type": "application/json"},
                    )
                    r_pair = conn.getresponse()
                    self.assertEqual(r_pair.status, 200)
                    cookie = r_pair.getheader("Set-Cookie").split(";", 1)[0]
                    r_pair.read()

                    conn.request("GET", "/api/state?scope=mobile", headers={"Cookie": cookie})
                    r_full = conn.getresponse()
                    self.assertEqual(r_full.status, 200)
                    full_raw = r_full.read()
                    full_mob = json.loads(full_raw.decode("utf-8"))

                    conn.request(
                        "GET",
                        "/api/state?scope=mobile&lite=1",
                        headers={"Cookie": cookie, "Accept-Encoding": "gzip"},
                    )
                    r_lite = conn.getresponse()
                    self.assertEqual(r_lite.status, 200)
                    lite_etag = r_lite.getheader("ETag")
                    self.assertTrue(lite_etag)
                    lite_raw = r_lite.read()
                    if r_lite.getheader("Content-Encoding") == "gzip":
                        lite_raw = gzip.decompress(lite_raw)
                    self.assertLess(len(lite_raw), len(full_raw))
                    lite_mob = json.loads(lite_raw.decode("utf-8"))

                    self.assertEqual(lite_mob.get("_scope"), "mobile")
                    self.assertIn("bot_group", lite_mob)
                    members = lite_mob["bot_group"]["members"]
                    self.assertGreaterEqual(len(members), 2)
                    tiki = next(m for m in members if m["name"] == "Tiki")
                    self.assertEqual(tiki["shape"], "closeup-otter")
                    self.assertEqual(tiki["color"], "#8eb36e")
                    self.assertIn("thread_id", tiki)
                    self.assertIn("status", tiki)
                    self.assertNotIn("private_context", tiki)
                    self.assertNotIn("summary_panel", tiki)
                    self.assertNotIn("project_model_rules", lite_mob)
                    self.assertNotIn("work_tracks_radar", lite_mob)

                    by_id = {t["id"]: t for t in lite_mob["tasks"]}
                    self.assertNotIn("delivery_summary", by_id[active_cid])
                    self.assertNotIn("changed_files_count", by_id[active_cid])
                    self.assertNotIn("semantic_kind", by_id[active_cid])
                    self.assertNotIn("live_seq", by_id[active_cid])
                    self.assertNotIn("current_title", by_id[active_cid])
                    self.assertNotIn("model_params", by_id[active_cid])
                    # Lite omits empty fields, but must retain the active delivery preview.
                    self.assertIn("第一项验证通过", by_id[active_cid]["delivery_excerpt"])
                    self.assertNotIn("delivery_excerpt", by_id[arch_cid])
                    self.assertNotIn("body_excerpt", by_id[arch_cid])
                    self.assertNotIn("track", by_id[arch_cid])

                    tips_lite = lite_mob.get("tips", [])
                    self.assertEqual(len(tips_lite), 1)
                    self.assertEqual(tips_lite[0]["body"], "保持增量兼容")
                    self.assertEqual(tips_lite[0]["enabled"], 1)
                    self.assertNotIn("advice", tips_lite[0])

                    # /api/task/<id> supports ETag + 304 and invalidates on mutation
                    conn.request("GET", f"/api/task/{active_cid}", headers={"Cookie": cookie})
                    r_td = conn.getresponse()
                    self.assertEqual(r_td.status, 200)
                    td_etag = r_td.getheader("ETag")
                    self.assertTrue(td_etag)
                    td_obj = json.loads(r_td.read().decode("utf-8"))
                    self.assertEqual(td_obj["id"], active_cid)

                    conn.request(
                        "GET",
                        f"/api/task/{active_cid}",
                        headers={"Cookie": cookie, "If-None-Match": td_etag},
                    )
                    r_td_304 = conn.getresponse()
                    self.assertEqual(r_td_304.status, 304)
                    r_td_304.read()

                    with s.tx() as db:
                        from workbench.store import event as add_event
                        add_event(db, active_cid, "note", "触发详情 ETag 变更")
                    conn.request(
                        "GET",
                        f"/api/task/{active_cid}",
                        headers={"Cookie": cookie, "If-None-Match": td_etag},
                    )
                    r_td_200 = conn.getresponse()
                    self.assertEqual(r_td_200.status, 200)
                    self.assertNotEqual(r_td_200.getheader("ETag"), td_etag)
                    r_td_200.read()

                    # 304 on repeat lite poll
                    conn.request(
                        "GET",
                        "/api/state?scope=mobile&lite=1",
                        headers={"Cookie": cookie, "If-None-Match": lite_etag},
                    )
                    r_lite_304 = conn.getresponse()
                    self.assertEqual(r_lite_304.status, 304)
                    r_lite_304.read()

                    # DB mutation invalidates cached ETag immediately
                    with s.tx() as db:
                        create_candidate(
                            db,
                            {"line": "personal", "title": "新触发变更", "body": "触发缓存失效", "flow": "quick", "agent": "local"},
                        )
                    conn.request(
                        "GET",
                        "/api/state?scope=mobile&lite=1",
                        headers={"Cookie": cookie, "If-None-Match": lite_etag},
                    )
                    r_after_mut = conn.getresponse()
                    self.assertEqual(r_after_mut.status, 200)
                    self.assertNotEqual(r_after_mut.getheader("ETag"), lite_etag)
                    r_after_mut.read()

                    # /api/bot/thread?lite=1 omits overview and supports ETag 304
                    conn.request("GET", "/api/bot/thread?lite=1", headers={"Cookie": cookie})
                    r_bt = conn.getresponse()
                    self.assertEqual(r_bt.status, 200)
                    bt_etag = r_bt.getheader("ETag")
                    self.assertTrue(bt_etag)
                    bt_obj = json.loads(r_bt.read().decode("utf-8"))
                    self.assertIn("thread", bt_obj)
                    self.assertNotIn("overview", bt_obj)

                    conn.request(
                        "GET",
                        "/api/bot/thread?lite=1",
                        headers={"Cookie": cookie, "If-None-Match": bt_etag},
                    )
                    r_bt_304 = conn.getresponse()
                    self.assertEqual(r_bt_304.status, 304)
                    r_bt_304.read()

                    # /api/bot/group supports ETag 304
                    conn.request("GET", "/api/bot/group", headers={"Cookie": cookie})
                    r_bg = conn.getresponse()
                    self.assertEqual(r_bg.status, 200)
                    bg_etag = r_bg.getheader("ETag")
                    self.assertTrue(bg_etag)
                    r_bg.read()

                    conn.request("GET", "/api/bot/group", headers={"Cookie": cookie, "If-None-Match": bg_etag})
                    r_bg_304 = conn.getresponse()
                    self.assertEqual(r_bg_304.status, 304)
                    r_bg_304.read()

                    # /api/bot/group/members/<id>/thread?lite=1 omits member and supports ETag 304
                    tiki_id = tiki["id"]
                    conn.request("GET", f"/api/bot/group/members/{tiki_id}/thread?lite=1", headers={"Cookie": cookie})
                    r_mt_lite = conn.getresponse()
                    self.assertEqual(r_mt_lite.status, 200)
                    mt_lite_etag = r_mt_lite.getheader("ETag")
                    self.assertTrue(mt_lite_etag)
                    mt_lite_obj = json.loads(r_mt_lite.read().decode("utf-8"))
                    self.assertIn("thread", mt_lite_obj)
                    self.assertIn("history_meta", mt_lite_obj)
                    self.assertNotIn("member", mt_lite_obj)

                    conn.request(
                        "GET",
                        f"/api/bot/group/members/{tiki_id}/thread?lite=1",
                        headers={"Cookie": cookie, "If-None-Match": mt_lite_etag},
                    )
                    r_mt_304 = conn.getresponse()
                    self.assertEqual(r_mt_304.status, 304)
                    r_mt_304.read()

                    # Non-lite specialist thread preserves member for legacy callers
                    conn.request("GET", f"/api/bot/group/members/{tiki_id}/thread", headers={"Cookie": cookie})
                    r_mt_full = conn.getresponse()
                    self.assertEqual(r_mt_full.status, 200)
                    mt_full_obj = json.loads(r_mt_full.read().decode("utf-8"))
                    self.assertIn("member", mt_full_obj)
                    self.assertEqual(mt_full_obj["member"]["id"], tiki_id)
                finally:
                    conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_lan_tls_nonblocking_handshake_survives_stalled_peer(self):
        import http.client
        import socket
        import ssl
        from workbench import lan_tls

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            s = Store(root / "data")
            ctx, _fp, cert, _key = lan_tls.ensure_lan_cert(root / "certs", "192.168.1.50")
            srv = lan_tls._ReuseThreadingHTTPServer(("127.0.0.1", 0), server.handler(s, secure=True))
            srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            stalled = None
            try:
                # Open a TCP socket that deliberately stalls before sending ClientHello.
                stalled = socket.create_connection(("127.0.0.1", port), timeout=2.0)

                client_ctx = ssl.create_default_context(cafile=str(cert))
                client_ctx.check_hostname = False
                conn = http.client.HTTPSConnection("127.0.0.1", port, context=client_ctx, timeout=3.0)
                try:
                    conn.request("GET", "/health")
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    payload = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(payload.get("ok"))
                finally:
                    conn.close()
            finally:
                if stalled is not None:
                    try:
                        stalled.close()
                    except OSError:
                        pass
                srv.shutdown()
                srv.server_close()

    def test_remote_gateway_proxy_streams_live_sse_and_downgrades_privileges(self):
        import http.client
        from cf_tunnel import cloudflare_handler
        from workbench import stream_bus

        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            core_srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(s, local_desktop=True))
            core_t = threading.Thread(target=core_srv.serve_forever, daemon=True)
            core_t.start()
            upstream_url = f"http://127.0.0.1:{core_srv.server_port}"

            cf_srv = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                cloudflare_handler(s, "m.veeco.test", upstream_url=upstream_url),
            )
            cf_t = threading.Thread(target=cf_srv.serve_forever, daemon=True)
            cf_t.start()
            try:
                with s.tx() as db:
                    db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mobcode"), now() + 900))
                    # Create a local desktop session (MUST be rejected through remote gateway!)
                    desk_tok = "desktop-only-tok"
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(desk_tok), now() + 3600, "desk1", "本机桌面"))
                    tid = create_candidate(
                        db,
                        {"line": "personal", "title": "流式透传测试", "body": "测试隧道实时 SSE", "flow": "quick", "agent": "local"},
                    )
                    confirm(db, [{"id": tid, "version": 1}])
                    db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))

                host_hdr = {"Host": "m.veeco.test"}

                # 1) Local-only endpoints blocked at edge
                conn = http.client.HTTPConnection("127.0.0.1", cf_srv.server_port, timeout=10)
                try:
                    conn.request("POST", "/api/desktop/session", body=b"{}", headers={**host_hdr, "Content-Type": "application/json"})
                    r_desk = conn.getresponse()
                    self.assertEqual(r_desk.status, 404)
                    r_desk.read()

                    # 2) Desktop session cookie rejected (401) because X-Veeco-Remote-Gateway downgrades local_desktop
                    conn.request("GET", "/api/state?scope=mobile", headers={**host_hdr, "Cookie": f"apliot={desk_tok}"})
                    r_unauth = conn.getresponse()
                    self.assertEqual(r_unauth.status, 401)
                    r_unauth.read()

                    # 3) Pair via CF gateway sets Secure cookie + HSTS
                    conn.request(
                        "POST",
                        "/api/pair",
                        body=json.dumps({"code": "mobcode"}).encode(),
                        headers={**host_hdr, "Content-Type": "application/json", "User-Agent": "Veeco-iOS/1.0 (iPhone)"},
                    )
                    r_pair = conn.getresponse()
                    self.assertEqual(r_pair.status, 200)
                    sc = r_pair.getheader("Set-Cookie") or ""
                    self.assertIn("Secure", sc)
                    self.assertTrue(r_pair.getheader("Strict-Transport-Security"))
                    mob_cookie = sc.split(";", 1)[0]
                    r_pair.read()
                finally:
                    conn.close()

                # 4) Live SSE through CF gateway receives core server's stream_bus tokens immediately (< 1s)
                stream_bus.clear(tid)
                sse_conn = http.client.HTTPConnection("127.0.0.1", cf_srv.server_port, timeout=5)
                try:
                    sse_conn.request(
                        "GET",
                        f"/api/task/{tid}/stream",
                        headers={**host_hdr, "Cookie": mob_cookie, "Accept": "text/event-stream"},
                    )

                    def _emit():
                        time.sleep(0.1)
                        stream_bus.start_stage(tid, phase="直接回复", runner="antigravity")
                        stream_bus.publish(tid, "text_delta", {"delta": "你好，实时流已打通！"})
                        stream_bus.publish(tid, "done", {"tid": tid, "status": "done"})

                    emitter = threading.Thread(target=_emit, daemon=True)
                    emitter.start()

                    t0 = time.monotonic()
                    r_sse = sse_conn.getresponse()
                    self.assertEqual(r_sse.status, 200)
                    self.assertIn("text/event-stream", r_sse.getheader("Content-Type") or "")
                    self.assertEqual(r_sse.getheader("X-Accel-Buffering"), "no")
                    raw_sse = r_sse.read().decode("utf-8", "replace")
                    elapsed = time.monotonic() - t0
                    self.assertIn("你好，实时流已打通！", raw_sse)
                    self.assertLess(elapsed, 2.0)
                finally:
                    sse_conn.close()
                    stream_bus.clear(tid)
            finally:
                cf_srv.shutdown()
                cf_srv.server_close()
                core_srv.shutdown()
                core_srv.server_close()

    def test_remote_gateway_falls_back_safely_when_upstream_lacks_gateway_cap(self):
        import http.client
        from http.server import BaseHTTPRequestHandler
        from cf_tunnel import cloudflare_handler
        from workbench import gateway_proxy

        class LegacyCoreHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                raw = json.dumps({"ok": True}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                raise AssertionError("Legacy upstream without remote_gateway cap must never receive proxied POST")

        with tempfile.TemporaryDirectory() as folder:
            s = Store(folder)
            legacy_srv = ThreadingHTTPServer(("127.0.0.1", 0), LegacyCoreHandler)
            threading.Thread(target=legacy_srv.serve_forever, daemon=True).start()
            upstream_url = f"http://127.0.0.1:{legacy_srv.server_port}"
            cf_srv = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                cloudflare_handler(s, "m.veeco.test", upstream_url=upstream_url),
            )
            threading.Thread(target=cf_srv.serve_forever, daemon=True).start()
            try:
                gateway_proxy._UPSTREAM_CAP_CACHE.clear()
                with s.tx() as db:
                    db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("legacycode"), now() + 900))
                    db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("desk-tok"), now() + 3600, "d1", "本机桌面"))

                host_hdr = {"Host": "m.veeco.test"}
                conn = http.client.HTTPConnection("127.0.0.1", cf_srv.server_port, timeout=10)
                try:
                    # Desktop session must still be rejected in local fallback
                    conn.request("GET", "/api/state?scope=mobile", headers={**host_hdr, "Cookie": "apliot=desk-tok"})
                    r_unauth = conn.getresponse()
                    self.assertEqual(r_unauth.status, 401)
                    r_unauth.read()

                    # Valid pair code must succeed via local hardened handler with Secure cookie
                    conn.request(
                        "POST",
                        "/api/pair",
                        body=json.dumps({"code": "legacycode"}).encode(),
                        headers={**host_hdr, "Content-Type": "application/json", "User-Agent": "Veeco-iOS/1.0 (iPhone)"},
                    )
                    r_pair = conn.getresponse()
                    self.assertEqual(r_pair.status, 200)
                    sc = r_pair.getheader("Set-Cookie") or ""
                    self.assertIn("apliot=", sc)
                    self.assertIn("Secure", sc)
                    r_pair.read()
                finally:
                    conn.close()
            finally:
                cf_srv.shutdown()
                cf_srv.server_close()
                legacy_srv.shutdown()
                legacy_srv.server_close()

    def test_edge_stall_detector_triggers_only_on_sustained_failures(self):
        from cf_tunnel import _EdgeStallDetector

        det = _EdgeStallDetector(threshold=4, min_span_sec=20.0)
        self.assertFalse(det.observe('ERR Unable to establish connection with Cloudflare edge error="TLS handshake with edge error: EOF"', now_ts=100.0))
        self.assertFalse(det.observe('ERR Connection terminated error="there are no free edge addresses left to resolve to"', now_ts=105.0))
        self.assertFalse(det.observe('ERR Unable to establish connection with Cloudflare edge error="TLS handshake with edge error: EOF"', now_ts=110.0))
        # 4th failure within 15s (< 20s span) must not thrash yet
        self.assertFalse(det.observe('ERR Connection terminated error="TLS handshake with edge error: EOF"', now_ts=115.0))
        # Once span >= 20s, detector trips
        self.assertTrue(det.observe('ERR Connection terminated error="TLS handshake with edge error: EOF"', now_ts=121.0))

        # Successful registration resets state cleanly
        self.assertFalse(det.observe('INF Registered tunnel connection connIndex=0 location=lax13 protocol=http2', now_ts=125.0))
        self.assertEqual(det.fail_count, 0)
        self.assertIsNone(det.first_fail_ts)
        self.assertFalse(det.observe('ERR Connection terminated error="TLS handshake with edge error: EOF"', now_ts=130.0))

    def test_dynamic_dispatcher_runs_many_tasks_concurrently_without_total_cap(self):
        from unittest.mock import patch

        old_workers = os.environ.get("APLIOT_WORKERS")
        try:
            os.environ.pop("APLIOT_WORKERS", None)
            self.assertIsNone(agents.configured_max_workers())
            with tempfile.TemporaryDirectory() as folder:
                s = Store(folder)
                total_tasks = 12
                cids = []
                with s.tx() as db:
                    for i in range(total_tasks):
                        cid = create_candidate(
                            db,
                            {
                                "line": "personal",
                                "title": f"并发任务 {i}",
                                "body": f"并发执行内容 {i}",
                                "flow": "quick",
                                "agent": "local",
                            },
                        )
                        cids.append(cid)
                    confirm(db, [{"id": cid, "version": 1} for cid in cids])

                lock = threading.Lock()
                state = {"cur": 0, "peak": 0, "done": 0}
                all_started = threading.Event()
                all_done = threading.Event()

                def _fake_run_agent(job, heartbeat, **_kw):
                    with lock:
                        state["cur"] += 1
                        state["peak"] = max(state["peak"], state["cur"])
                        if state["cur"] >= total_tasks:
                            all_started.set()
                    all_started.wait(timeout=3.0)
                    time.sleep(0.05)
                    with lock:
                        state["cur"] -= 1
                        state["done"] += 1
                        if state["done"] >= total_tasks:
                            all_done.set()
                    return {"output": f"ok-{job['id']}"}

                stop = threading.Event()
                with (patch.object(agents, "run_agent", side_effect=_fake_run_agent),
                      patch("workbench.followup_hints.schedule_followup_hint_async", return_value=None)):
                    th = threading.Thread(
                        target=agents.loop,
                        args=(s, stop),
                        kwargs={"handle_release": False, "capabilities": {"local"}},
                        daemon=True,
                    )
                    th.start()
                    agents.wake_workers()
                    try:
                        self.assertTrue(all_started.wait(timeout=4.0), f"Expected all {total_tasks} tasks running concurrently, peak={state['peak']}")
                        self.assertTrue(all_done.wait(timeout=4.0))
                        # Wait briefly for finish() DB commits to settle
                        deadline = time.monotonic() + 3.0
                        while time.monotonic() < deadline:
                            with s.read() as db:
                                done_cnt = db.execute("SELECT count(*) FROM tasks WHERE status='done'").fetchone()[0]
                            if done_cnt == total_tasks:
                                break
                            time.sleep(0.05)
                        self.assertEqual(done_cnt, total_tasks)
                        self.assertEqual(state["peak"], total_tasks)
                    finally:
                        stop.set()
                        agents.wake_workers()
                        th.join(timeout=2.0)
                        # 'done' is committed before post-processing. Drain this test's
                        # workers before removing the temporary database.
                        names = {"veeco-job-" + cid[:8] for cid in cids}
                        for worker in threading.enumerate():
                            if worker.name in names:
                                worker.join(timeout=2)
                                self.assertFalse(worker.is_alive(), worker.name)
        finally:
            if old_workers is None:
                os.environ.pop("APLIOT_WORKERS", None)
            else:
                os.environ["APLIOT_WORKERS"] = old_workers

    def test_dynamic_dispatcher_respects_optional_apliot_workers_cap(self):
        from unittest.mock import patch

        old_workers = os.environ.get("APLIOT_WORKERS")
        try:
            os.environ["APLIOT_WORKERS"] = "2"
            self.assertEqual(agents.configured_max_workers(), 2)
            with tempfile.TemporaryDirectory() as folder:
                s = Store(folder)
                total_tasks = 6
                cids = []
                with s.tx() as db:
                    for i in range(total_tasks):
                        cid = create_candidate(
                            db,
                            {
                                "line": "personal",
                                "title": f"限流任务 {i}",
                                "body": f"测试可选上限 {i}",
                                "flow": "quick",
                                "agent": "local",
                            },
                        )
                        cids.append(cid)
                    confirm(db, [{"id": cid, "version": 1} for cid in cids])

                lock = threading.Lock()
                state = {"cur": 0, "peak": 0, "done": 0}
                all_done = threading.Event()

                def _fake_run_agent(job, heartbeat, **_kw):
                    with lock:
                        state["cur"] += 1
                        state["peak"] = max(state["peak"], state["cur"])
                    time.sleep(0.08)
                    with lock:
                        state["cur"] -= 1
                        state["done"] += 1
                        if state["done"] >= total_tasks:
                            all_done.set()
                    return {"output": f"cap-{job['id']}"}

                stop = threading.Event()
                with (patch.object(agents, "run_agent", side_effect=_fake_run_agent),
                      patch("workbench.followup_hints.schedule_followup_hint_async", return_value=None)):
                    th = threading.Thread(
                        target=agents.loop,
                        args=(s, stop),
                        kwargs={"handle_release": False, "capabilities": {"local"}},
                        daemon=True,
                    )
                    th.start()
                    agents.wake_workers()
                    try:
                        self.assertTrue(all_done.wait(timeout=5.0))
                        deadline = time.monotonic() + 3.0
                        while time.monotonic() < deadline:
                            with s.read() as db:
                                done_cnt = db.execute("SELECT count(*) FROM tasks WHERE status='done'").fetchone()[0]
                            if done_cnt == total_tasks:
                                break
                            time.sleep(0.05)
                        self.assertEqual(done_cnt, total_tasks)
                        self.assertLessEqual(state["peak"], 2)
                        self.assertEqual(state["peak"], 2)
                    finally:
                        stop.set()
                        agents.wake_workers()
                        th.join(timeout=2.0)
                        # 'done' is committed before post-processing. Drain this test's
                        # workers before removing the temporary database.
                        names = {"veeco-job-" + cid[:8] for cid in cids}
                        for worker in threading.enumerate():
                            if worker.name in names:
                                worker.join(timeout=2)
                                self.assertFalse(worker.is_alive(), worker.name)
        finally:
            if old_workers is None:
                os.environ.pop("APLIOT_WORKERS", None)
            else:
                os.environ["APLIOT_WORKERS"] = old_workers


if __name__ == "__main__":
    unittest.main()
