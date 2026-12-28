from __future__ import annotations

import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from workbench import device_identity
from workbench.server import ThreadingHTTPServer, handler
from workbench.store import Store, digest, now


class PairedDeviceDedupTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = Store(self.root / "data")
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        self.port = self.httpd.server_port
        self.base = f"http://127.0.0.1:{self.port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.desktop_cookie = self._desktop_login()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._tmp.cleanup()

    def _desktop_login(self) -> str:
        with patch("workbench.server.desktop.owner_browser", return_value=True):
            req = urllib.request.Request(
                f"{self.base}/api/desktop/session",
                data=b"{}",
                headers={"Content-Type": "application/json", "Origin": self.base},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.headers["Set-Cookie"].split(";", 1)[0]

    def _req(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        cookie: str = "",
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict, dict[str, str]]:
        hdrs = dict(headers or {})
        if cookie:
            hdrs["Cookie"] = cookie
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        req = urllib.request.Request(f"{self.base}{path}", data=raw, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}"), dict(resp.headers.items())
        except urllib.error.HTTPError as err:
            payload = err.read().decode("utf-8") or "{}"
            try:
                parsed = json.loads(payload)
            except ValueError:
                parsed = {"error": payload}
            return err.code, parsed, dict(err.headers.items())

    def _issue_code(self, code: str, *, access_scope: str = "full", allowed_lines: list[str] | None = None) -> str:
        with self.store.tx() as db:
            if access_scope == "lines":
                for lid in (allowed_lines or []):
                    db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", (lid, f"Line {lid}"))
            device_identity.issue_scoped_pair_code(
                db,
                code=code,
                access_scope=access_scope,
                allowed_lines=allowed_lines,
            )
        return code

    def test_receipt_owner_and_amendment_scope(self):
        post = lambda path, body, cookie=self.desktop_cookie: self._req(
            "POST", path, body, cookie=cookie, headers={"Origin":self.base})
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES(?,?)", ("fixture","测试项目"))
        original = dict(line="fixture", title="隔离测试", body="测试验收条件",
                        flow="build", agent="codex", request_id="only-owner")
        status, result, _ = post("/api/candidate/run", original)
        self.assertEqual(status, 200, result.get("error"))
        tid = result["id"]
        request = {"request_id":"only-owner"}
        receipt = "/api/send/receipt"
        self.assertEqual(post(receipt, request)[1]["result"]["id"], tid)
        self.assertEqual(post(receipt, request, "")[0], 401)
        for scope in ("full", "lines"):
            code = self._issue_code("other-"+scope, access_scope=scope,
                                    allowed_lines=["fixture"] if scope=="lines" else None)
            status, _, headers = post("/api/pair", {"code":code}, "")
            self.assertEqual(status, 200)
            cookie = headers["Set-Cookie"].split(";",1)[0]
            status, missing, _ = post(receipt, request, cookie)
            self.assertEqual(status, 200)
            self.assertEqual(missing["status"], "missing")
            self.assertFalse(missing.get("result"))
        with self.store.tx() as db:
            revision = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()[0]
        proposal = dict(id=tid, stage=0, confirmed=True, base_version=0, revision=revision,
                        condition="必须提供日志", request_id="scope-test")
        path = "/api/task/acceptance"
        self.assertEqual(post(path, proposal, cookie)[0], 403)
        for stage in (-1, 99, True, 3):
            self.assertEqual(post(path, dict(proposal, stage=stage))[0], 400)
        with self.store.tx() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?",("acceptance:"+tid,)).fetchone())
        self.assertEqual(post(receipt, {"request_id":"scope-test"})[1]["status"], "missing")

    def test_l1_cookie_replaces_old_session_not_desktop(self) -> None:
        c1 = self._issue_code("l1-code-1")
        st1, body1, hdr1 = self._req("POST", "/api/pair", {"code": c1}, headers={"User-Agent": "UA-A"})
        self.assertEqual(st1, 200)
        self.assertEqual(body1.get("replaced_sessions"), 0)
        ck1 = hdr1["Set-Cookie"].split(";", 1)[0]

        # Re-pair same browser sending old cookie (even with changed UA) replaces ck1
        c2 = self._issue_code("l1-code-2")
        st2, body2, hdr2 = self._req("POST", "/api/pair", {"code": c2}, cookie=ck1, headers={"User-Agent": "UA-B"})
        self.assertEqual(st2, 200)
        self.assertEqual(body2.get("replaced_sessions"), 1)
        ck2 = hdr2["Set-Cookie"].split(";", 1)[0]

        # Old cookie rejected, new cookie works
        self.assertEqual(self._req("GET", "/api/state", cookie=ck1)[0], 401)
        self.assertEqual(self._req("GET", "/api/state", cookie=ck2)[0], 200)

        # Sending local desktop cookie during /api/pair must NOT evict 本机桌面
        c3 = self._issue_code("l1-code-3")
        st3, body3, _ = self._req("POST", "/api/pair", {"code": c3}, cookie=self.desktop_cookie, headers={"User-Agent": "UA-C"})
        self.assertEqual(st3, 200)
        self.assertEqual(body3.get("replaced_sessions"), 0)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions WHERE name='本机桌面'").fetchone()[0], 1)

    def test_l2_device_id_dedup_and_scope_upgrade(self) -> None:
        c1 = self._issue_code("l2-1", access_scope="lines", allowed_lines=["proj_a"])
        st1, _, hdr1 = self._req(
            "POST",
            "/api/pair",
            {"code": c1, "device_id": "web_dev_1", "client_kind": "web"},
            headers={"User-Agent": "Mozilla/5.0 Chrome/120"},
        )
        self.assertEqual(st1, 200)
        ck1 = hdr1["Set-Cookie"].split(";", 1)[0]

        # Different device_id with identical UA coexists
        c2 = self._issue_code("l2-2")
        st2, body2, hdr2 = self._req(
            "POST",
            "/api/pair",
            {"code": c2, "device_id": "web_dev_2", "client_kind": "web"},
            headers={"User-Agent": "Mozilla/5.0 Chrome/120"},
        )
        self.assertEqual(st2, 200)
        self.assertEqual(body2.get("replaced_sessions"), 0)
        ck2 = hdr2["Set-Cookie"].split(";", 1)[0]

        # Same device_id re-pairs without cookie and upgrades scope -> revokes ck1, keeps ck2
        c3 = self._issue_code("l2-3")
        st3, body3, hdr3 = self._req(
            "POST",
            "/api/pair",
            {"code": c3, "device_id": "web_dev_1", "client_kind": "web"},
            headers={"User-Agent": "Mozilla/5.0 Chrome/121"},
        )
        self.assertEqual(st3, 200)
        self.assertEqual(body3.get("replaced_sessions"), 1)
        ck3 = hdr3["Set-Cookie"].split(";", 1)[0]

        self.assertEqual(self._req("GET", "/api/state", cookie=ck1)[0], 401)
        self.assertEqual(self._req("GET", "/api/state", cookie=ck2)[0], 200)
        self.assertEqual(self._req("GET", "/api/state", cookie=ck3)[0], 200)

    def test_l3_ua_fallback_respects_device_id_and_line_scope(self) -> None:
        iphone_ua = "Veeco-iOS/1.0 (iPhone; Native SwiftUI)"
        # Existing session WITH device_id using same UA
        st_id, _, hdr_id = self._req(
            "POST",
            "/api/pair",
            {"code": self._issue_code("l3-id"), "device_id": "ios_stable_1", "client_kind": "mobile_web"},
            headers={"User-Agent": iphone_ua},
        )
        self.assertEqual(st_id, 200)
        ck_id = hdr_id["Set-Cookie"].split(";", 1)[0]

        # Legacy session WITHOUT device_id using same UA
        st_a, body_a, hdr_a = self._req(
            "POST",
            "/api/pair",
            {"code": self._issue_code("l3-a")},
            headers={"User-Agent": iphone_ua},
        )
        self.assertEqual(st_a, 200)
        self.assertEqual(body_a.get("replaced_sessions"), 0)
        ck_a = hdr_a["Set-Cookie"].split(";", 1)[0]

        # Re-pair legacy session without device_id -> replaces ck_a, keeps ck_id
        st_b, body_b, hdr_b = self._req(
            "POST",
            "/api/pair",
            {"code": self._issue_code("l3-b")},
            headers={"User-Agent": iphone_ua},
        )
        self.assertEqual(st_b, 200)
        self.assertEqual(body_b.get("replaced_sessions"), 1)
        ck_b = hdr_b["Set-Cookie"].split(";", 1)[0]
        self.assertEqual(self._req("GET", "/api/state", cookie=ck_a)[0], 401)
        self.assertEqual(self._req("GET", "/api/state", cookie=ck_id)[0], 200)
        self.assertEqual(self._req("GET", "/api/state", cookie=ck_b)[0], 200)

        # Different `device` alias on same UA must coexist (protects multi-context clients/tests)
        st_d1, _, hdr_d1 = self._req(
            "POST", "/api/pair", {"code": self._issue_code("l3-d1"), "device": "ctx-a"}, headers={"User-Agent": iphone_ua}
        )
        st_d2, body_d2, hdr_d2 = self._req(
            "POST", "/api/pair", {"code": self._issue_code("l3-d2"), "device": "ctx-b"}, headers={"User-Agent": iphone_ua}
        )
        self.assertEqual(st_d1, 200)
        self.assertEqual(st_d2, 200)
        self.assertEqual(body_d2.get("replaced_sessions"), 0)
        self.assertEqual(self._req("GET", "/api/state", cookie=hdr_d1["Set-Cookie"].split(";", 1)[0])[0], 200)
        self.assertEqual(self._req("GET", "/api/state", cookie=hdr_d2["Set-Cookie"].split(";", 1)[0])[0], 200)

        # Scoped `lines` sessions with different allowed_lines must NOT kick each other out
        st_s1, _, hdr_s1 = self._req(
            "POST",
            "/api/pair",
            {"code": self._issue_code("l3-s1", access_scope="lines", allowed_lines=["line_x"])},
            headers={"User-Agent": iphone_ua},
        )
        st_s2, body_s2, hdr_s2 = self._req(
            "POST",
            "/api/pair",
            {"code": self._issue_code("l3-s2", access_scope="lines", allowed_lines=["line_y"])},
            headers={"User-Agent": iphone_ua},
        )
        self.assertEqual(st_s1, 200)
        self.assertEqual(st_s2, 200)
        self.assertEqual(body_s2.get("replaced_sessions"), 0)
        self.assertEqual(self._req("GET", "/api/state", cookie=hdr_s1["Set-Cookie"].split(";", 1)[0])[0], 200)
        self.assertEqual(self._req("GET", "/api/state", cookie=hdr_s2["Set-Cookie"].split(";", 1)[0])[0], 200)

    def test_concurrent_same_pair_code_only_succeeds_once(self) -> None:
        code = self._issue_code("race-code")
        barrier = threading.Barrier(5)
        results: list[int] = []
        lock = threading.Lock()

        def worker(idx: int) -> None:
            barrier.wait()
            st, _, _ = self._req("POST", "/api/pair", {"code": code, "device_id": f"race_{idx}"})
            with lock:
                results.append(st)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(200), 1)
        self.assertEqual(results.count(403), 4)
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sessions WHERE name!='本机桌面'").fetchone()[0], 1)

    def test_issue_scoped_pair_code_caps_same_signature(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('p1','P1')")
            issued_full = [device_identity.issue_scoped_pair_code(db, lifetime=900 + i)["code"] for i in range(5)]
            other_code = device_identity.issue_scoped_pair_code(db, access_scope="lines", allowed_lines=["p1"])["code"]
            # 3 newest full codes + 1 lines code = 4 active
            self.assertEqual(device_identity.count_active_pair_codes(db), 4)
            self.assertIsNotNone(db.execute("SELECT 1 FROM meta WHERE key=?", ("pair:" + digest(issued_full[-1]),)).fetchone())
            self.assertIsNotNone(db.execute("SELECT 1 FROM meta WHERE key=?", ("pair:" + digest(other_code),)).fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key=?", ("pair:" + digest(issued_full[0]),)).fetchone())

    def test_devices_metadata_last_seen_and_cleanup_modes(self) -> None:
        ts = now()
        with self.store.tx() as db:
            # Expired session
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("exp-1"), ts - 10, "exp-1", "手机浏览器"))
            # 3 legacy 手机浏览器 sessions without session_meta
            for i in range(3):
                db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(f"leg-{i}"), ts + 1000 + i * 100, f"leg-{i}", "手机浏览器"))
            # 1 newer 手机浏览器 with empty ua_hash (same legacy group -> 4 total, 3 duplicates)
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("leg-meta"), ts + 5000, "leg-meta", "手机浏览器"))
            db.execute(
                "INSERT INTO session_meta(token,peer_device_id,client_kind,platform,access_scope,allowed_lines_json,allow_host_exec,created_at,last_seen_at,ua_hash) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (digest("leg-meta"), "", "mobile_web", "", "full", "[]", 1, ts - 600, ts - 600, ""),
            )
            # 1 inactive distinct device (15 days ago)
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("idle-1"), ts + 864000, "idle-1", "iPad"))
            db.execute(
                "INSERT INTO session_meta(token,peer_device_id,client_kind,platform,access_scope,allowed_lines_json,allow_host_exec,created_at,last_seen_at,ua_hash) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (digest("idle-1"), "ipad_1", "web", "iPadOS", "full", "[]", 1, ts - 15 * 86400, ts - 15 * 86400, "h_ipad"),
            )
            # 1 stale desktop browser
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("desk-b"), ts + 3600, "desk-b", "桌面浏览器"))

        st_s, state, _ = self._req("GET", "/api/state", cookie=self.desktop_cookie)
        self.assertEqual(st_s, 200)
        devs = state["devices"]
        self.assertTrue(all("_ua_hash" not in d and "ua_hash" not in d for d in devs))
        dup_ids = {d["id"] for d in devs if d.get("is_duplicate")}
        self.assertEqual(dup_ids, {"leg-0", "leg-1", "leg-2"})

        # Default cleanup (`stale_desktop`) removes exp-1 + desk-b, keeps mobile & ipad
        st_c0, c0, _ = self._req("POST", "/api/device/cleanup", {}, cookie=self.desktop_cookie)
        self.assertEqual(st_c0, 200)
        self.assertEqual(c0["mode"], "stale_desktop")
        self.assertEqual(c0["removed"], 2)

        # `duplicates` removes leg-0, leg-1, leg-2, keeps leg-meta
        st_c1, c1, _ = self._req("POST", "/api/device/cleanup", {"mode": "duplicates"}, cookie=self.desktop_cookie)
        self.assertEqual(st_c1, 200)
        self.assertEqual(c1["removed"], 3)
        rem_ids = {d["id"] for d in c1["devices"]}
        self.assertIn("leg-meta", rem_ids)
        self.assertIn("idle-1", rem_ids)

        # `inactive` with 7 days removes idle-1, keeps leg-meta (600s old) and desktop
        st_c2, c2, _ = self._req("POST", "/api/device/cleanup", {"mode": "inactive", "inactive_days": 7}, cookie=self.desktop_cookie)
        self.assertEqual(st_c2, 200)
        self.assertEqual(c2["removed"], 1)
        self.assertNotIn("idle-1", {d["id"] for d in c2["devices"]})

        # Calling /api/state as leg-meta triggers throttled last_seen_at touch (was 600s ago)
        st_t, _, _ = self._req("POST", "/api/ui/prefs", {}, cookie="apliot=leg-meta")
        self.assertIn(st_t, (200, 400))
        with self.store.read() as db:
            touched = db.execute("SELECT last_seen_at FROM session_meta WHERE token=?", (digest("leg-meta"),)).fetchone()[0]
        self.assertGreaterEqual(touched, ts)

        # Invalid mode returns 400
        self.assertEqual(self._req("POST", "/api/device/cleanup", {"mode": "bogus"}, cookie=self.desktop_cookie)[0], 400)

        # `all_other` removes leg-meta, keeps desktop
        st_c3, c3, _ = self._req("POST", "/api/device/cleanup", {"mode": "all_other"}, cookie=self.desktop_cookie)
        self.assertEqual(st_c3, 200)
        self.assertEqual(c3["removed"], 1)
        self.assertEqual(len(c3["devices"]), 1)
        self.assertTrue(c3["devices"][0]["current"])

    def test_revoke_validation_batch_and_scoped_guard(self) -> None:
        # Missing id -> 400 (not 500 KeyError)
        self.assertEqual(self._req("POST", "/api/device/revoke", {}, cookie=self.desktop_cookie)[0], 400)
        self.assertEqual(self._req("POST", "/api/device/revoke", {"ids": []}, cookie=self.desktop_cookie)[0], 400)

        with self.store.tx() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("r1"), now() + 3600, "r1", "Dev1"))
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest("r2"), now() + 3600, "r2", "Dev2"))
        cur_id = [d["id"] for d in self._req("GET", "/api/state", cookie=self.desktop_cookie)[1]["devices"] if d["current"]][0]

        st_rb, rb, _ = self._req("POST", "/api/device/revoke", {"ids": ["r1", "r2", cur_id]}, cookie=self.desktop_cookie)
        self.assertEqual(st_rb, 200)
        self.assertEqual(rb["removed"], 2)
        self.assertEqual(len(rb["devices"]), 1)

        # Line-scoped session must be forbidden from /api/device/cleanup
        st_sc, _, hdr_sc = self._req(
            "POST", "/api/pair", {"code": self._issue_code("sc-guard", access_scope="lines", allowed_lines=["lx"])}
        )
        self.assertEqual(st_sc, 200)
        ck_sc = hdr_sc["Set-Cookie"].split(";", 1)[0]
        self.assertEqual(self._req("POST", "/api/device/cleanup", {"mode": "all_other"}, cookie=ck_sc)[0], 403)

    def test_additive_migration_adds_ua_hash_keeping_v5(self) -> None:
        mig_dir = self.root / "legacy_v5"
        mig_dir.mkdir()
        mig_path = mig_dir / "workbench.sqlite3"
        conn = sqlite3.connect(mig_path)
        conn.executescript(
            """
            CREATE TABLE session_meta(
              token TEXT PRIMARY KEY,
              peer_device_id TEXT NOT NULL DEFAULT '',
              client_kind TEXT NOT NULL DEFAULT 'web',
              platform TEXT NOT NULL DEFAULT '',
              access_scope TEXT NOT NULL DEFAULT 'full',
              allowed_lines_json TEXT NOT NULL DEFAULT '[]',
              allow_host_exec INTEGER NOT NULL DEFAULT 0,
              created_at INTEGER NOT NULL DEFAULT 0,
              last_seen_at INTEGER NOT NULL DEFAULT 0
            );
            PRAGMA user_version = 5;
            """
        )
        conn.close()
        migrated = Store(mig_dir)
        with migrated.read() as db:
            cols = {r[1] for r in db.execute("PRAGMA table_info(session_meta)").fetchall()}
            ver = db.execute("PRAGMA user_version").fetchone()[0]
        self.assertIn("ua_hash", cols)
        self.assertEqual(ver, 5)


if __name__ == "__main__":
    unittest.main()
