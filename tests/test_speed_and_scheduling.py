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
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, infer_flow, now, task_action, task_phases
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


if __name__ == "__main__":
    unittest.main()
