"""Dual-instance real-TLS integration & security tests for v0.5.0 M2 Bidirectional Peer Mesh."""
from __future__ import annotations

import base64
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from workbench import device_identity, lan_tls, peers, stream_bus
from workbench.server import clear_state_snapshot_cache, handler
from workbench.store import Problem, Store, create_candidate, digest, now, one


class _PeerNodeHarness:
    """Spins up a real Veeco local desktop server + real CA-pinned TLS server for integration testing."""

    def __init__(self, root: Path, display_name: str):
        self.root = root
        self.store = Store(root / "data")
        device_identity.set_device_display_name(self.store.root, display_name)
        self.ident = device_identity.get_device_identity(self.store.root)

        self.local_srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, False, local_desktop=True))
        self.local_port = self.local_srv.server_port
        self.local_url = f"http://127.0.0.1:{self.local_port}"

        tls_ctx, ca_fp, _, _ = lan_tls.ensure_lan_cert(self.store.root, "127.0.0.1", allow_loopback=True)
        self.tls_srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, True, local_desktop=False))
        self.tls_srv.socket = tls_ctx.wrap_socket(self.tls_srv.socket, server_side=True)
        self.tls_port = self.tls_srv.server_port
        self.tls_url = f"https://127.0.0.1:{self.tls_port}"
        self.cert_sha256 = ca_fp

        # Bootstrap owner desktop session token on this node
        self.desktop_token = f"desk_tok_{display_name}"
        with self.store.tx() as db:
            db.execute(
                "INSERT INTO sessions VALUES(?,?,?,?)",
                (digest(self.desktop_token), now() + 86400, f"sid_{display_name}", "本机桌面"),
            )

        self._t1 = threading.Thread(target=self.local_srv.serve_forever, daemon=True)
        self._t2 = threading.Thread(target=self.tls_srv.serve_forever, daemon=True)
        self._t1.start()
        self._t2.start()

    def close(self) -> None:
        for s in (self.local_srv, self.tls_srv):
            try:
                s.shutdown()
                s.server_close()
            except Exception:
                pass

    def local_api(self, method: str, path: str, body: dict | bytes | None = None, *, extra_headers: dict | None = None) -> tuple[int, dict | bytes, dict]:
        hdrs = {"Cookie": f"apliot={self.desktop_token}"}
        if extra_headers:
            hdrs.update(extra_headers)
        raw_body = None
        if isinstance(body, dict):
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        elif isinstance(body, bytes):
            raw_body = body
        req = urllib.request.Request(f"{self.local_url}{path}", data=raw_body, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                raw = resp.read()
                r_hdrs = {k.lower(): v for k, v in resp.headers.items()}
                ctype = r_hdrs.get("content-type", "")
                if "application/json" in ctype and raw:
                    return resp.status, json.loads(raw.decode("utf-8", "replace")), r_hdrs
                return resp.status, raw, r_hdrs
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            r_hdrs = {k.lower(): v for k, v in exc.headers.items()}
            try:
                return exc.code, json.loads(raw.decode("utf-8", "replace")), r_hdrs
            except Exception:
                return exc.code, {"error": raw.decode("utf-8", "replace")}, r_hdrs


class PeerMeshV050Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="veeco-mesh050-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self._prev_env = os.environ.get("VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST")
        os.environ["VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST"] = "1"
        clear_state_snapshot_cache()
        peers.invalidate_overview_cache()

        self.node_a = _PeerNodeHarness(self.tmp / "mac_a", "MacBook-A")
        self.node_b = _PeerNodeHarness(self.tmp / "mac_b", "MacStudio-B")
        self.addCleanup(self.node_a.close)
        self.addCleanup(self.node_b.close)

        with self.node_b.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('veeco', 'Veeco 协作线', 1)")
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('secret_ops', '机密运维线', 0)")
            create_candidate(db, {"line": "personal", "title": "私人日记整理", "body": "私人内容", "flow": "quick", "agent": "local", "reviewer": "local"})
            create_candidate(db, {"line": "secret_ops", "title": "生产密钥轮换", "body": "机密", "flow": "quick", "agent": "local", "reviewer": "local"})
            self.b_veeco_cid = create_candidate(db, {"line": "veeco", "title": "联调多端互联任务", "body": "请确认启动", "flow": "quick", "agent": "local", "reviewer": "local"})

    def tearDown(self) -> None:
        if self._prev_env is None:
            os.environ.pop("VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST", None)
        else:
            os.environ["VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST"] = self._prev_env

    def test_sessions_four_column_backward_compatibility_and_ssrf_guards(self) -> None:
        with self.node_a.store.tx() as db:
            cols = [r["name"] for r in db.execute("PRAGMA table_info(sessions)").fetchall()]
            self.assertEqual(cols, ["token", "until", "id", "name"])
            # Positional 4-col insert from master must succeed without OperationalError (`P0-1`)
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", ("legacy_tok_hash", now() + 600, "leg_1", "旧版手机"))

        # Production SSRF validator (`allow_test_loopback=False`) blocks http, loopback, link-local & Fake-IP (`P0-5`)
        for bad_url, ch in (
            ("http://192.168.1.20:8766", "lan"),
            ("https://127.0.0.1:8766", "lan"),
            ("https://169.254.169.254:443", "remote"),
            ("https://198.18.0.10:8766", "lan"),
            ("https://localhost:8766", "remote"),
        ):
            with self.assertRaises(Problem, msg=f"Expected SSRF block for {bad_url}"):
                peers.validate_peer_endpoint_url(bad_url, channel=ch, allow_test_loopback=False)

    def test_root_ca_mitm_pinning_and_one_step_bidirectional_full_mesh(self) -> None:
        # Issue a 1-time full-scope pair code on Computer B
        st_code, pair_info, _ = self.node_b.local_api("POST", "/api/device/pair", {"access_scope": "full"})
        self.assertEqual(st_code, 200)
        b_code = pair_info["code"]

        # 1. Tampered CA SHA-256 fingerprint must be rejected BEFORE consuming B's pair code (`P0-3`)!
        wrong_fp = "0" * 64
        st_mitm, err_mitm, _ = self.node_a.local_api("POST", "/api/peers/pair", {
            "lan_url": self.node_b.tls_url,
            "code": b_code,
            "cert_sha256": wrong_fp,
        })
        self.assertEqual(st_mitm, 502)
        self.assertIn("指纹", str(err_mitm.get("error") or ""))

        # 2. Pair Computer A <-> Computer B with real CA fingerprint & 1-step bidirectional offer!
        res_pair = peers.pair_with_remote_peer(
            self.node_a.store,
            {
                "lan_url": self.node_b.tls_url,
                "code": b_code,
                "cert_sha256": self.node_b.cert_sha256,
                "bidirectional": True,
            },
            local_terminal_info={
                "lan_url": self.node_a.tls_url,
                "remote_url": "",
                "relay_url": "",
                "lan_cert_sha256": self.node_a.cert_sha256,
            },
        )
        self.assertTrue(res_pair["ok"])
        self.assertTrue(res_pair["reciprocal_paired"])
        b_id = self.node_b.ident["device_id"]
        a_id = self.node_a.ident["device_id"]

        # Token stored in `0o600` file, NEVER in SQLite `peer_hosts`
        sec_path = self.node_a.store.root / "peer_secrets.json"
        self.assertEqual(sec_path.stat().st_mode & 0o777, 0o600)

        # 3. Computer A proxies `/api/state` to Computer B; response strips `Set-Cookie` (`P0-5`)!
        st_b, snap_b, hdrs_b = self.node_a.local_api("GET", f"/api/peers/{b_id}/proxy/api/state?scope=mobile&lite=1")
        self.assertEqual(st_b, 200)
        self.assertNotIn("set-cookie", hdrs_b)
        self.assertEqual(hdrs_b.get("x-veeco-proxied-peer"), b_id)
        b_titles = {c["title"] for c in snap_b["candidates"]}
        self.assertIn("联调多端互联任务", b_titles)
        self.assertIn("私人日记整理", b_titles)  # `full` scope sees all own lines

        # 4. Multi-hop recursion `/api/peers/<B>/proxy/api/peers/list` is hard-blocked (`403`)!
        st_hop, _, _ = self.node_a.local_api("GET", f"/api/peers/{b_id}/proxy/api/peers/list")
        self.assertEqual(st_hop, 403)

        # 5. Computer A confirms & runs Computer B's candidate, uploads an image to B, and streams B's SSE!
        st_conf, _, _ = self.node_a.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/confirm",
            {"items": [{"id": self.b_veeco_cid, "version": 1}]},
        )
        self.assertEqual(st_conf, 200)

        png_1x1 = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        st_up, up_res, _ = self.node_a.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/office/upload?line=veeco&filename=pixel.png",
            png_1x1,
            extra_headers={"Content-Type": "image/png"},
        )
        self.assertEqual(st_up, 200, up_res)
        up_id = up_res["id"]
        st_dl, dl_bytes, _ = self.node_a.local_api("GET", f"/api/peers/{b_id}/proxy/api/office/upload/{up_id}")
        self.assertEqual(st_dl, 200)
        self.assertEqual(dl_bytes, png_1x1)

        # Live SSE stream over Computer A -> Computer B proxy
        with self.node_b.store.tx() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (self.b_veeco_cid,))
        stream_bus.start_stage(self.b_veeco_cid, phase="直接回复", runner="codex")

        def _emit_later():
            import time
            time.sleep(0.15)
            stream_bus.publish(self.b_veeco_cid, "delta", {"text": "来自电脑B的实时流"})
            stream_bus.publish(self.b_veeco_cid, "done", {"tid": self.b_veeco_cid, "status": "done"})

        threading.Thread(target=_emit_later, daemon=True).start()
        st_sse, sse_raw, sse_hdrs = self.node_a.local_api("GET", f"/api/peers/{b_id}/proxy/api/task/{self.b_veeco_cid}/stream")
        self.assertEqual(st_sse, 200)
        self.assertIn("text/event-stream", sse_hdrs.get("content-type", ""))
        self.assertIn("来自电脑B的实时流", sse_raw.decode("utf-8", "replace"))

        # 6. Bidirectional check: Computer B can ALSO immediately query Computer A without a 2nd code!
        st_a_from_b, snap_a, _ = self.node_b.local_api("GET", f"/api/peers/{a_id}/proxy/api/state?scope=mobile&lite=1")
        self.assertEqual(st_a_from_b, 200)
        self.assertEqual(snap_a["terminal"]["device_id"], a_id)

        # 7. Aggregated overview on Computer A reports Computer B online
        st_ov, ov, _ = self.node_a.local_api("GET", "/api/peers/overview?force=1")
        self.assertEqual(st_ov, 200)
        self.assertEqual(ov["online_count"], 1)

    def test_colleague_lines_scoped_isolation_cache_separation_and_rce_block(self) -> None:
        node_colleague = _PeerNodeHarness(self.tmp / "colleague_c", "Colleague-Mac")
        self.addCleanup(node_colleague.close)

        # Cannot issue colleague `lines` pair code containing `personal` (`VEECO-PROD-002`)
        st_bad, _, _ = self.node_b.local_api("POST", "/api/device/pair", {
            "access_scope": "lines",
            "allowed_lines": ["personal", "veeco"],
        })
        self.assertEqual(st_bad, 400)

        # Issue colleague `lines` pair code strictly for `veeco`
        st_ok, pair_info, _ = self.node_b.local_api("POST", "/api/device/pair", {
            "access_scope": "lines",
            "allowed_lines": ["veeco"],
        })
        self.assertEqual(st_ok, 200)

        # Prime Computer B's `/api/state` and `/api/bot/v4/workspace` caches with a FULL owner session first!
        st_full, full_snap, _ = self.node_b.local_api("GET", "/api/state")
        self.assertEqual(st_full, 200)
        self.assertGreaterEqual(len(full_snap["lines"]), 3)
        self.node_b.local_api("GET", "/api/bot/v4/workspace")

        # Colleague pairs with Computer B (attempting sneaky `bidirectional=True`, which Computer B must IGNORE! `P0-5`)
        res_c = peers.pair_with_remote_peer(
            node_colleague.store,
            {
                "lan_url": self.node_b.tls_url,
                "code": pair_info["code"],
                "cert_sha256": self.node_b.cert_sha256,
                "bidirectional": True,
            },
            local_terminal_info={
                "lan_url": node_colleague.tls_url,
                "lan_cert_sha256": node_colleague.cert_sha256,
            },
        )
        self.assertTrue(res_c["ok"])
        self.assertFalse(res_c["reciprocal_paired"])  # Computer B refused reciprocal callback on `lines` code!
        b_id = self.node_b.ident["device_id"]

        # 1. Colleague `/api/state` sees ONLY `veeco` — zero `personal` or `secret_ops` tasks/lines/root_path!
        st_cs, col_snap, _ = node_colleague.local_api("GET", f"/api/peers/{b_id}/proxy/api/state")
        self.assertEqual(st_cs, 200)
        self.assertEqual([ln["id"] for ln in col_snap["lines"]], ["veeco"])
        self.assertEqual([c["title"] for c in col_snap["candidates"]], ["联调多端互联任务"])
        self.assertEqual(col_snap["ssh_nodes"], [])
        self.assertEqual(col_snap["peers"], [])

        # 2. Colleague `/api/bot/v4/workspace` & `/api/bot/group` are cache-isolated and hide `master` & other lines!
        st_ws, col_ws, _ = node_colleague.local_api("GET", f"/api/peers/{b_id}/proxy/api/bot/v4/workspace")
        self.assertEqual(st_ws, 200)
        for item in (col_ws.get("matters") or []) + (col_ws.get("items") or []):
            self.assertEqual(item.get("line"), "veeco")

        st_mth, _, _ = node_colleague.local_api("GET", f"/api/peers/{b_id}/proxy/api/bot/group/members/master/thread")
        self.assertEqual(st_mth, 403)

        # 3. All host-admin / RCE / filesystem-rebind endpoints return `403` (`P0-2`)!
        for method, blocked_subpath, payload in (
            ("GET", "/api/mcp/servers", None),
            ("GET", "/api/providers", None),
            ("GET", "/api/skills", None),
            ("POST", "/api/ssh/nodes/save", {"name": "x", "host": "1.2.3.4"}),
            ("POST", "/api/device/pair", {}),
            ("POST", "/api/line/context", {"line": "veeco", "root_path": "/etc"}),
            ("POST", "/api/candidate", {"request_id": "req_cross", "line": "personal", "title": "越权", "body": "越权"}),
        ):
            code_blk, _, _ = node_colleague.local_api(method, f"/api/peers/{b_id}/proxy{blocked_subpath}", payload)
            self.assertEqual(code_blk, 403, f"Expected 403 for colleague {method} {blocked_subpath}, got {code_blk}")

        # 4. Authorized colleague task creation in `veeco` succeeds AND forces `task_mode == 'sandbox'`!
        st_new, new_res, _ = node_colleague.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/candidate/run",
            {
                "request_id": "req_colleague_1",
                "line": "veeco",
                "title": "同事提交的需求",
                "body": "补充接口说明",
                "flow": "quick",
                "agent": "local",
                "reviewer": "local",
                "exec_mode": "computer_use",  # Attempt privilege escalation -> must be clamped to `sandbox`!
            },
        )
        self.assertEqual(st_new, 200, new_res)
        created_id = new_res["id"]
        with self.node_b.store.read() as db:
            mode_row = one(db, "SELECT value FROM meta WHERE key=?", (f"task_mode:{created_id}",))
            self.assertEqual(mode_row["value"], "sandbox")

        # 5. Deep `P0-1 / P0-2 / P0-3` colleague leak & privilege escalation guards:
        # 5a. `GET /api/bot/v4/workspace` must filter `groups`, `bot_group.members`, `lines`, and counts strictly to `veeco`
        self.assertEqual([ln["id"] for ln in (col_ws.get("lines") or [])], ["veeco"])
        for grp in (col_ws.get("groups") or []):
            for gm in (grp.get("items") or []):
                self.assertEqual(gm.get("line"), "veeco")
                self.assertEqual(gm.get("line_root_path"), "")
        for bm in (col_ws.get("bot_group", {}).get("members") or []):
            self.assertFalse(bm.get("is_master"))
            self.assertNotEqual(bm.get("id"), "master")
            self.assertEqual(bm.get("line"), "veeco")

        # 5b. `POST /api/agent/thread` returns scrubbed `state` (only `veeco` line, only `current` device, zero `personal` candidates)
        st_ath, ath_res, _ = node_colleague.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/agent/thread",
            {"line": "veeco", "title": "同事项目会话"},
        )
        self.assertEqual(st_ath, 200, ath_res)
        self.assertEqual([ln["id"] for ln in ath_res["state"]["lines"]], ["veeco"])
        for cand in ath_res["state"]["candidates"]:
            self.assertEqual(cand["line"], "veeco")
        self.assertTrue(all(d.get("current") for d in ath_res["state"]["devices"]))

        # 5c. Seed a Master Bot private message + a `browser_auth` waiting task on Host B's `veeco` line
        from workbench import bot_hub, browser_auth
        from workbench.store import claim, confirm, finish
        with self.node_b.store.tx() as db_b:
            master_th = bot_hub.ensure_bot_thread(db_b, store_root=self.node_b.store.root)
            db_b.execute(
                "INSERT INTO agent_messages(id, thread, role, content, created) VALUES(?,?,?,?,?)",
                ("msg_priv_1", master_th["id"], "user", "宿主私人银行账单机密记录", now()),
            )
            auth_tid = create_candidate(
                db_b,
                {"line": "veeco", "title": "宿主发起的发布任务", "body": "需登录 GitHub", "flow": "build", "agent": "codex", "reviewer": "codex"},
            )
            confirm(db_b, [{"id": auth_tid, "version": 1}])
            job_b = claim(db_b, {"codex"})
            browser_auth.record_task_auth_request(db_b, task_id=auth_tid, line="veeco", url="https://github.com/apliot/veeco", reason="401")
            finish(db_b, job_b, {"output": "等待登录态授权"})
            auth_rev = one(db_b, "SELECT revision FROM tasks WHERE id=?", (auth_tid,))["revision"]

        # Colleague attempting to read/post into Master Bot `thread_id` must get `403`!
        st_steal_m, _, _ = node_colleague.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/agent/chat",
            {"page_context": "bot", "line": "veeco", "thread_id": master_th["id"], "message": "偷看"},
        )
        self.assertEqual(st_steal_m, 403)

        # Colleague calling `POST /api/agent/chat` (`page_context="bot"`, no `bot_member_id`/`thread_id`) must succeed (`200`) and NEVER touch Master Bot!
        st_bot_chat, bot_chat_res, _ = node_colleague.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/agent/chat",
            {"page_context": "bot", "line": "veeco", "workspace_action": "briefing", "message": "查看待办"},
        )
        self.assertEqual(st_bot_chat, 200, bot_chat_res)
        self.assertNotEqual((bot_chat_res.get("thread") or {}).get("id"), master_th["id"])
        self.assertEqual([ln["id"] for ln in (bot_chat_res.get("state", {}).get("lines") or [])], ["veeco"])
        # Full-JSON substring scan across `/api/state`, `/api/bot/v4/workspace`, `/api/agent/chat`, and `/api/bot/dispatch`
        _, legacy_disp_res, _ = node_colleague.local_api(
            "POST",
            f"/api/peers/{b_id}/proxy/api/bot/dispatch",
            {"line": "veeco", "mode": "briefing", "text": "查看待办"},
        )
        for dumped_label, dumped_obj in (
            ("state", col_snap),
            ("workspace", col_ws),
            ("agent_chat", bot_chat_res),
            ("bot_dispatch", legacy_disp_res),
        ):
            raw_dump = json.dumps(dumped_obj, ensure_ascii=False)
            for forbidden_secret in ("私人日记整理", "生产密钥轮换", "宿主私人银行账单机密记录", "secret_ops"):
                self.assertNotIn(forbidden_secret, raw_dump, f"Leaked {forbidden_secret} inside {dumped_label}!")

        # Colleague attempting to click `opt_local_remember` or `opt_local_once` on Host B's `browser_auth` card MUST get `403`!
        for forbidden_opt in ("opt_local_once", "opt_local_remember"):
            st_ba, _, _ = node_colleague.local_api(
                "POST",
                f"/api/peers/{b_id}/proxy/api/task/question/answer",
                {"id": auth_tid, "option_id": forbidden_opt, "revision": auth_rev},
            )
            self.assertEqual(st_ba, 403)
        with self.node_b.store.read() as db_b:
            self.assertIsNone(browser_auth.get_task_grant(db_b, auth_tid))
            self.assertEqual(browser_auth.get_line_policy(db_b, "veeco")["rules"], [])

        # Colleague cannot access Host B's `/api/peers/overview` (`403`)
        st_col_ov, _, _ = node_colleague.local_api("GET", f"/api/peers/{b_id}/proxy/api/peers/overview")
        self.assertEqual(st_col_ov, 403)

    def test_mobile_pwa_over_tls_can_view_overview_and_single_hop_proxy_while_blocking_multihop(self) -> None:
        """`P0-4`: Owner `full` mobile session over `:8766` HTTPS can switch peers & view overview, while 2-hop loops stay `403`."""
        import ssl

        # Pair MacBook-A <-> MacStudio-B first
        _, pb, _ = self.node_b.local_api("POST", "/api/device/pair", {"access_scope": "full"})
        res_ab = peers.pair_with_remote_peer(
            self.node_a.store,
            {"lan_url": self.node_b.tls_url, "code": pb["code"], "cert_sha256": self.node_b.cert_sha256, "bidirectional": True},
            local_terminal_info={"lan_url": self.node_a.tls_url, "lan_cert_sha256": self.node_a.cert_sha256},
        )
        self.assertTrue(res_ab["ok"])
        b_id = self.node_b.ident["device_id"]
        a_id = self.node_a.ident["device_id"]

        # Pair an iPhone mobile PWA session directly against MacBook-A's `:8766` TLS server (`secure=True`)
        _, pa_mob, _ = self.node_a.local_api("POST", "/api/device/pair", {"access_scope": "full"})
        ssl_ctx, _ = peers.fetch_and_verify_lan_ca(self.node_a.tls_url, self.node_a.cert_sha256)
        pair_req = urllib.request.Request(
            f"{self.node_a.tls_url}/api/pair",
            data=json.dumps({"code": pa_mob["code"], "client_kind": "mobile_pwa", "device_name": "Mengtao iPhone"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(pair_req, context=ssl_ctx, timeout=8.0) as resp:
            self.assertEqual(resp.status, 200)
            mob_tok = json.loads(resp.read().decode("utf-8"))["token"]

        def mob_tls_get(subpath: str, extra_hdrs: dict | None = None) -> tuple[int, dict]:
            hdrs = {"Cookie": f"apliot={mob_tok}", **(extra_hdrs or {})}
            req = urllib.request.Request(f"{self.node_a.tls_url}{subpath}", headers=hdrs, method="GET")
            try:
                with urllib.request.urlopen(req, context=ssl_ctx, timeout=8.0) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, {}

        # 1. Owner mobile PWA over TLS CAN fetch `/api/peers/overview` and 1-hop `/api/peers/<B>/proxy/api/state?scope=mobile&lite=1`!
        st_ov, ov_data = mob_tls_get("/api/peers/overview")
        self.assertEqual(st_ov, 200)
        self.assertEqual(len(ov_data.get("peers") or []), 1)

        st_prx, prx_state = mob_tls_get(f"/api/peers/{b_id}/proxy/api/state?scope=mobile&lite=1")
        self.assertEqual(st_prx, 200)
        self.assertIn("联调多端互联任务", [c["title"] for c in prx_state.get("candidates") or []])

        # 2. Multi-hop (`A -> B -> A` or `X-Veeco-Peer-Proxy: 1` or `desktop_peer` calling `/api/peers/overview`) is strictly `403`!
        st_hop2, _ = mob_tls_get(f"/api/peers/{b_id}/proxy/api/peers/{a_id}/proxy/api/state")
        self.assertEqual(st_hop2, 403)
        st_hdr_loop, _ = mob_tls_get("/api/peers/overview", {"X-Veeco-Peer-Proxy": "1"})
        self.assertEqual(st_hdr_loop, 403)
        st_desk_peer_ov, _, _ = self.node_a.local_api("GET", f"/api/peers/{b_id}/proxy/api/peers/overview")
        self.assertEqual(st_desk_peer_ov, 403)


if __name__ == "__main__":
    unittest.main()
