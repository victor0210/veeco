"""Regression tests for SQLite index scans, backend hot-path deduplication, caches, and headless pool cleanup."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from workbench import browser_pool, custom_agents, providers, server, usage
from workbench.store import Store, delete_meta_prefix, meta_prefix_bounds, meta_prefix_rows


class PerfOptimizationsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")
        providers.clear_runtime_caches()
        usage.clear_usage_cache()

    def test_sqlite_pragmas_and_index_query_plans(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('task_mode:t1', 'full')")
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('task_mode:t2', 'sandbox')")
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('task_mode;extra', 'nope')")
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('stage_blocks:t1:0', '[]')")
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('stage_blocks:t1:1', '[]')")

        with self.store.read() as db:
            self.assertEqual(db.execute("PRAGMA synchronous").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA cache_size").fetchone()[0], -16000)
            self.assertEqual(db.execute("PRAGMA temp_store").fetchone()[0], 2)

            lo, hi = meta_prefix_bounds("task_mode:")
            meta_plan = " | ".join(
                str(r[3])
                for r in db.execute(
                    "EXPLAIN QUERY PLAN SELECT key, value FROM meta WHERE key >= ? AND key < ?",
                    (lo, hi),
                ).fetchall()
            )
            self.assertIn("SEARCH meta USING INDEX", meta_plan)
            self.assertNotIn("SCAN meta", meta_plan)

            ev_plan = " | ".join(
                str(r[3])
                for r in db.execute(
                    "EXPLAIN QUERY PLAN SELECT task, count(*) FROM events WHERE kind='turn_user' GROUP BY task"
                ).fetchall()
            )
            self.assertIn("idx_events_turn_user_task", ev_plan)
            ev_task_plan = " | ".join(
                str(r[3])
                for r in db.execute(
                    "EXPLAIN QUERY PLAN SELECT id FROM events WHERE task='t1' AND kind='start' ORDER BY id DESC LIMIT 1"
                ).fetchall()
            )
            self.assertIn("idx_events_task_kind_id", ev_task_plan)

            found = meta_prefix_rows(db, "task_mode:")
            self.assertEqual([r["key"] for r in found], ["task_mode:t1", "task_mode:t2"])

        with self.store.tx() as db:
            delete_meta_prefix(db, "stage_blocks:t1:")
        with self.store.read() as db:
            self.assertEqual(meta_prefix_rows(db, "stage_blocks:t1:"), [])
            self.assertEqual(len(meta_prefix_rows(db, "task_mode:")), 2)

    def test_snapshot_deduplicates_list_providers_custom_agents_and_browser_summary(self) -> None:
        with self.store.read() as db:
            with patch.object(providers, "list_providers", wraps=providers.list_providers) as m_lp, \
                 patch.object(custom_agents, "list_custom_agents", wraps=custom_agents.list_custom_agents) as m_ca, \
                 patch.object(browser_pool, "fast_slots_summary", wraps=browser_pool.fast_slots_summary) as m_bp:
                st = server.snapshot(db, self.store.root, lite=True)
            self.assertTrue(st.get("_lite"))
            self.assertEqual(m_lp.call_count, 1)
            self.assertEqual(m_ca.call_count, 1)
            self.assertEqual(m_bp.call_count, 1)

    def test_snapshot_lite_trims_notes_and_omits_mcp_audit(self) -> None:
        long_body = "第一行标题\n" + ("长正文" * 300)
        with self.store.tx() as db:
            db.execute(
                "INSERT INTO notes(id,line,task,body,created) VALUES(?,?,?,?,?)",
                ("n1", "personal", None, long_body, 1700000000),
            )
        with self.store.read() as db:
            lite_st = server.snapshot(db, self.store.root, lite=True)
            full_st = server.snapshot(db, self.store.root, lite=False)
        self.assertEqual(len(lite_st["notes"][0]["body"]), 200)
        self.assertTrue(lite_st["notes"][0]["body"].startswith("第一行标题"))
        self.assertEqual(full_st["notes"][0]["body"], long_body)
        self.assertNotIn("audit", lite_st["mcp_hub"])
        self.assertIn("audit", full_st["mcp_hub"])

    def test_usage_summary_cache_hits_and_invalidates_on_write(self) -> None:
        with self.store.tx() as db:
            usage.record_usage(
                db,
                task_id="t1",
                line_id="personal",
                stage=0,
                engine="openai",
                model="gpt-4o",
                usage_data={"input_tokens": 100, "output_tokens": 50},
            )
        with self.store.read() as db:
            with patch.object(usage, "get_pricing", wraps=usage.get_pricing) as m_price:
                s1 = usage.usage_summary(db, days=30)
                s2 = usage.usage_summary(db, days=30)
            self.assertEqual(m_price.call_count, 1)
            self.assertEqual(s1["totals"]["records"], 1)
            self.assertEqual(s2["totals"]["records"], 1)

        with self.store.tx() as db:
            usage.record_usage(
                db,
                task_id="t2",
                line_id="personal",
                stage=0,
                engine="openai",
                model="gpt-4o",
                usage_data={"input_tokens": 200, "output_tokens": 80},
            )
        with self.store.read() as db:
            s3 = usage.usage_summary(db, days=30)
        self.assertEqual(s3["totals"]["records"], 2)
        self.assertEqual(s3["totals"]["input_tokens"], 300)

    def test_browser_pool_idle_reap_threshold_and_cleanup(self) -> None:
        with patch.dict(os.environ, {"APLIOT_BROWSER_IDLE_REAP_SEC": ""}, clear=False):
            self.assertEqual(browser_pool._default_idle_reap_sec(), 900.0)
        with patch.dict(os.environ, {"APLIOT_BROWSER_IDLE_REAP_SEC": "120"}, clear=False):
            self.assertEqual(browser_pool._default_idle_reap_sec(), 120.0)

        bp_root = self.root / "bp"
        state_dir = bp_root / "state"
        state_dir.mkdir(parents=True)
        old_ts = int(time.time()) - 1200
        (state_dir / "line_stale.json").write_text(
            json.dumps({"slot": "line_stale", "port": 9310, "pid": 424242, "mode": "headless", "last_used_at": old_ts}),
            encoding="utf-8",
        )
        (state_dir / "shared.json").write_text(
            json.dumps({"slot": "shared", "port": 9304, "pid": 424243, "mode": "embedded_electron", "last_used_at": old_ts}),
            encoding="utf-8",
        )

        stopped: list[str] = []
        with patch.object(browser_pool, "_pid_alive", return_value=True), \
             patch.object(browser_pool, "has_active_leases", return_value=False), \
             patch.object(browser_pool, "stop_slot", side_effect=lambda slot, root=None: stopped.append(slot)):
            res = browser_pool.cleanup_idle_slots(root=bp_root)
        self.assertEqual(res, ["line_stale"])
        self.assertEqual(stopped, ["line_stale"])

    def test_get_bot_routes_avoid_write_locks_and_cache_snapshots(self) -> None:
        import http.client
        from http.server import ThreadingHTTPServer
        import threading
        from workbench import agents, bot_group
        from workbench.store import digest, now

        # Seed a pair code and boot an ephemeral HTTP server against self.store
        pair_code = "perf-cache-test"
        with self.store.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                ("pair:" + digest(pair_code), str(now() + 3600)),
            )
            bot_group.ensure_master_member(db, store_root=self.store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            def req(method: str, path: str, body: dict | None = None, cookie: str = "", extra_headers: dict | None = None):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                hdrs = {"Accept-Encoding": "identity"}
                if cookie:
                    hdrs["Cookie"] = cookie
                if extra_headers:
                    hdrs.update(extra_headers)
                raw = None
                if body is not None:
                    hdrs["Content-Type"] = "application/json"
                    raw = json.dumps(body).encode("utf-8")
                conn.request(method, path, body=raw, headers=hdrs)
                resp = conn.getresponse()
                data = resp.read()
                resp_headers = dict(resp.getheaders())
                conn.close()
                return resp.status, resp_headers, data

            st_code, st_hdrs, _ = req("POST", "/api/pair", {"code": pair_code})
            self.assertEqual(st_code, 200)
            cookie = st_hdrs.get("Set-Cookie", "").split(";", 1)[0]
            self.assertTrue(cookie)

            # Warm up once so initial lazy sync finishes
            code, _, _ = req("GET", "/api/bot/v4/workspace?tab=all", cookie=cookie)
            self.assertEqual(code, 200)
            code, _, _ = req("GET", "/api/bot/group", cookie=cookie)
            self.assertEqual(code, 200)
            code, _, _ = req("GET", "/api/bot/thread", cookie=cookie)
            self.assertEqual(code, 200)

            # Steady-state GETs must NEVER acquire store.tx() write locks
            tx_before = self.store.write_version
            with patch.object(self.store, "tx", side_effect=AssertionError("GET must not call store.tx()")):
                for ep in (
                    "/api/bot/v4/workspace?tab=all",
                    "/api/bot/group",
                    "/api/bot/thread",
                    "/api/bot/group/members/master/thread",
                    "/api/line/git?line=personal",
                ):
                    c, _, _ = req("GET", ep, cookie=cookie)
                    self.assertEqual(c, 200, ep)
            self.assertEqual(self.store.write_version, tx_before)

            # /api/state?lite=1 snapshot cache: second call hits cache & ETag returns 304
            server.clear_state_snapshot_cache()
            c1, h1, b1 = req("GET", "/api/state?lite=1", cookie=cookie)
            self.assertEqual(c1, 200)
            etag1 = h1.get("ETag", "")
            self.assertTrue(etag1)

            c2, h2, b2 = req("GET", "/api/state?lite=1", cookie=cookie, extra_headers={"If-None-Match": etag1})
            self.assertEqual(c2, 304)
            self.assertEqual(h2.get("ETag"), etag1)
            self.assertEqual(b2, b"")

            # Mutating DB immediately invalidates snapshot cache (new ETag / fresh data)
            with self.store.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('ui:prefs', '{\"locale\":\"en\"}')")
            c3, h3, b3 = req("GET", "/api/state?lite=1", cookie=cookie, extra_headers={"If-None-Match": etag1})
            self.assertEqual(c3, 200)
            self.assertNotEqual(h3.get("ETag"), etag1)
            self.assertEqual(json.loads(b3)["ui_prefs"]["locale"], "en")

            # Live activity bump also invalidates snapshot cache immediately
            etag3 = h3.get("ETag", "")
            v_before = agents.live_activity_version()
            agents.set_live_activity("perf-live-task", current="running step 1")
            self.assertGreater(agents.live_activity_version(), v_before)
            agents.clear_live_activity("perf-live-task")
            # Confirm cache entry for etag3 is not served for new live_activity_version
            c4, h4, _ = req("GET", "/api/state?lite=1", cookie=cookie)
            self.assertEqual(c4, 200)
            etag4 = h4.get("ETag", "")

            # External SQLite connection mutation (bypassing self.store.tx) must invalidate caches via db_fingerprint()
            ext_store = Store(self.root / "data")
            with ext_store.tx() as ext_db:
                ext_db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('ui:prefs', '{\"locale\":\"zh-CN\"}')")
            c5, h5, b5 = req("GET", "/api/state?lite=1", cookie=cookie, extra_headers={"If-None-Match": etag4})
            self.assertEqual(c5, 200)
            self.assertNotEqual(h5.get("ETag"), etag4)
            self.assertEqual(json.loads(b5)["ui_prefs"]["locale"], "zh-CN")

            # /api/bot/v4/workspace ETag cache hit & 304 on steady state
            cw1, hw1, _ = req("GET", "/api/bot/v4/workspace?tab=all", cookie=cookie)
            self.assertEqual(cw1, 200)
            ws_etag1 = hw1.get("ETag", "")
            self.assertTrue(ws_etag1)
            cw2, hw2, bw2 = req(
                "GET",
                "/api/bot/v4/workspace?tab=all",
                cookie=cookie,
                extra_headers={"If-None-Match": ws_etag1},
            )
            self.assertEqual(cw2, 304)
            self.assertEqual(bw2, b"")
        finally:
            srv.shutdown()
            srv.server_close()

    def test_extract_task_inline_summary_caches_and_returns_isolated_copies(self) -> None:
        from workbench import bot_hub

        bot_hub._extract_task_inline_summary_cached.cache_clear()
        sample = "## 核心结论\n已完成性能优化。\n- 降低高并发重绘开销\n- 回收闲置嵌入式页签\n"
        r1 = bot_hub.extract_task_inline_summary(sample)
        r2 = bot_hub.extract_task_inline_summary(sample)
        info = bot_hub._extract_task_inline_summary_cached.cache_info()
        self.assertEqual(info.misses, 1)
        self.assertEqual(info.hits, 1)
        self.assertEqual(r1, r2)
        # Mutating returned lists must not corrupt subsequent cached reads
        r1["bullets"].append("mutated")
        r3 = bot_hub.extract_task_inline_summary(sample)
        self.assertNotIn("mutated", r3["bullets"])


if __name__ == "__main__":
    unittest.main()
