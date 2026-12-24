"""End-to-end tests for Veeco Multi-Tenant HTTPS Relay, Python relay_client, large uploads, sliding sessions, and LAN Root CA."""
from __future__ import annotations

import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer

from workbench import lan_tls, relay_client, uploads
from workbench.server import _build_app_pair_uri, _is_invalid_builtin_relay_url, _terminal_info, handler
from workbench.store import Store, digest, now, uid

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_http(host: str, port: int, path: str = "/_relay/health", timeout: float = 8.0) -> dict:
    deadline = time.monotonic() + timeout
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        conn = http.client.HTTPConnection(host, port, timeout=1.5)
        try:
            conn.request("GET", path)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status == 200:
                return json.loads(raw.decode("utf-8"))
        except Exception as exc:
            last_err = exc
        finally:
            conn.close()
        time.sleep(0.1)
    raise AssertionError(f"Service {host}:{port}{path} did not become ready: {last_err}")


class TestRelayTunnelAndStability(unittest.TestCase):
    def test_default_relay_blank_and_domain_hidden_in_ui_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 1. Fresh config uses built-in default internally without exposing it as custom
            cfg = relay_client.load_or_create_node_config(root)
            self.assertEqual(cfg["relay_base_url"], relay_client.DEFAULT_RELAY_BASE_URL)
            self.assertEqual(cfg["custom_relay_url"], "")
            self.assertFalse(cfg["is_custom_relay"])
            stored = json.loads((root / "relay-node.json").read_text(encoding="utf-8"))
            self.assertEqual(stored["relay_base_url"], "")

            ui_st = relay_client.format_relay_ui_status(relay_client.get_relay_tunnel_status(root))
            self.assertFalse(ui_st["is_custom_relay"])
            self.assertEqual(ui_st["relay_base_url"], "")
            self.assertEqual(ui_st["custom_relay_url"], "")
            self.assertEqual(ui_st["public_url"], "")

            # 2. Legacy config explicitly storing default domain is still treated as default
            stored["relay_base_url"] = relay_client.DEFAULT_RELAY_BASE_URL
            (root / "relay-node.json").write_text(json.dumps(stored), encoding="utf-8")
            ui_legacy = relay_client.format_relay_ui_status(relay_client.get_relay_tunnel_status(root))
            self.assertFalse(ui_legacy["is_custom_relay"])
            self.assertEqual(ui_legacy["relay_base_url"], "")
            self.assertEqual(ui_legacy["public_url"], "")

            # 3. Setting a custom self-hosted URL persists and surfaces cleanly
            st_custom = relay_client.update_relay_tunnel_config(
                root, enabled=True, relay_base_url="https://relay.example.com/"
            )
            self.assertTrue(st_custom["is_custom_relay"])
            self.assertEqual(st_custom["relay_base_url"], "https://relay.example.com")
            ui_custom = relay_client.format_relay_ui_status(st_custom)
            self.assertTrue(ui_custom["is_custom_relay"])
            self.assertEqual(ui_custom["relay_base_url"], "https://relay.example.com")
            self.assertTrue(ui_custom["public_url"].startswith("https://relay.example.com/t/"))

            # 4. Clearing to blank resets cleanly to built-in default without error
            st_reset = relay_client.update_relay_tunnel_config(root, enabled=True, relay_base_url="")
            self.assertFalse(st_reset["is_custom_relay"])
            self.assertEqual(st_reset["relay_base_url"], relay_client.DEFAULT_RELAY_BASE_URL)
            ui_reset = relay_client.format_relay_ui_status(st_reset)
            self.assertEqual(ui_reset["relay_base_url"], "")
            self.assertEqual(ui_reset["public_url"], "")

            # 5. Non-empty invalid URL still rejected
            with self.assertRaises(ValueError):
                relay_client.update_relay_tunnel_config(root, enabled=True, relay_base_url="not-a-valid-url")

    def test_tunnel_and_first_snapshots_share_one_node(self):
        from concurrent.futures import ThreadPoolExecutor
        with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=12) as pool:
            root = Path(tmp)
            start = threading.Barrier(12)

            def open_endpoint(i):
                start.wait(timeout=10)
                if i == 0:
                    return relay_client.RelayTunnelClient(root).status_snapshot()["node_id"]
                return relay_client.get_relay_tunnel_status(root)["node_id"]

            ids = set(pool.map(open_endpoint, range(12)))
            path = root / "relay-node.json"
            self.assertEqual(ids, {json.loads(path.read_text())["node_id"]})
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertFalse(list(root.glob("relay-node.json.*")))

    def test_region_change_wakes_reader_before_old_socket_is_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = relay_client.RelayTunnelClient(Path(tmp))
            ws = relay_client._StdlibWSClient("ws://127.0.0.1/_relay/connect")
            reader, peer = socket.socketpair()
            with reader, peer:
                reader.settimeout(6)
                ws.sock = reader
                client._ws = ws
                entered = threading.Event()
                def receive():
                    entered.set()
                    try:
                        ws.recv_message()
                    except (EOFError, OSError):
                        pass
                thread = threading.Thread(target=receive, daemon=True)
                thread.start()
                self.assertTrue(entered.wait(2))
                client.notify_config_changed()
                thread.join(2)
                self.assertFalse(thread.is_alive())
                self.assertFalse(ws.closed)
                ws.close()
                self.assertEqual(reader.fileno(), -1)

    def test_region_migration_and_explicit_switch(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "APLIOT_RELAY_URL": "", "APLIOT_REMOTE_URL": "", "APLIOT_TAILSCALE_URL": "",
            "APLIOT_DISABLE_RELAY": "0",
        }):
            root = Path(tmp)
            cfg = relay_client.load_or_create_node_config(root)
            self.assertEqual(cfg["region"], "CN")
            path = root / "relay-node.json"
            legacy = json.loads(path.read_text())
            legacy.pop("region")
            path.write_text(json.dumps(legacy))
            self.assertEqual(relay_client.load_or_create_node_config(root)["region"], "US")
            for code in ("CN", "US", "CN"):
                status = relay_client.update_relay_tunnel_config(root, region=code.lower())
                origin = relay_client.RELAY_REGIONS[code]
                terminal = _terminal_info(agents=[], cu_enabled=False, data_root=root)
                self.assertEqual(terminal["remote_region"], code)
                self.assertEqual(terminal["remote_url"], origin + "/t/" + cfg["node_id"])
                self.assertTrue(_is_invalid_builtin_relay_url(origin))
                self.assertFalse(_is_invalid_builtin_relay_url(terminal["remote_url"]))
                status["last_error"] = "Timeout: " + status["public_url"]
                ui = relay_client.format_relay_ui_status(status)
                self.assertEqual(ui["region"], code)
                self.assertNotIn(origin, json.dumps(ui))
                self.assertNotIn(cfg["node_id"], json.dumps(ui))
                self.assertFalse(ui["is_custom_relay"])
                relay_client.update_relay_tunnel_config(root, enabled=False)
                self.assertEqual(relay_client.load_or_create_node_config(root)["region"], code)
                relay_client.update_relay_tunnel_config(root, enabled=True)
                self.assertEqual(relay_client.load_or_create_node_config(root)["node_secret"], cfg["node_secret"])
            before = path.read_bytes()
            for kw in (dict(region="other"), dict(region="US", relay_base_url="https://example.com"),
                       dict(relay_base_url=origin + "/t/bad")):
                with self.assertRaises(ValueError):
                    relay_client.update_relay_tunnel_config(root, **kw)
            with patch.dict(os.environ, {"APLIOT_RELAY_URL": relay_client.RELAY_REGIONS["US"]}):
                ui = relay_client.format_relay_ui_status(relay_client.get_relay_tunnel_status(root))
                self.assertEqual(ui["region"], "US")
                self.assertTrue(ui["managed"])
                with self.assertRaises(ValueError):
                    relay_client.update_relay_tunnel_config(root, region="CN")
            self.assertEqual(path.read_bytes(), before)

    def test_terminal_info_and_pair_uri_reject_bare_builtin_relay_override(self):
        valid_node = "https://m.veeco.dev/t/Ab_c-123Ab_c-123"
        for bad in (
            "https://m.veeco.dev",
            "https://m.veeco.dev/",
            "https://M.VEECO.DEV.",
            "https://m.veeco.dev/t/short15charxxxx",
            f"{valid_node}/api/pair",
            f"{valid_node}?q=1",
            f"http://m.veeco.dev/t/Ab_c-123Ab_c-123",
            f"https://user@m.veeco.dev/t/Ab_c-123Ab_c-123",
        ):
            self.assertTrue(_is_invalid_builtin_relay_url(bad), bad)
        for ok_url in (
            valid_node,
            valid_node + "/",
            "https://relay.example.com/proxy/t/Ab_c-123Ab_c-123",
            "https://desk.ts.net",
            "https://192.168.1.2:8766",
            "",
        ):
            self.assertFalse(_is_invalid_builtin_relay_url(ok_url), ok_url)

        uri_bare = _build_app_pair_uri(
            "demo-code",
            {"hostname": "Mac", "lan_url": "https://192.168.1.2:8766", "tailscale_url": "https://m.veeco.dev"},
        )
        self.assertNotIn("ts=", uri_bare)
        self.assertIn("lan=https%3A%2F%2F192.168.1.2%3A8766", uri_bare)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            relay_client.update_relay_tunnel_config(root, enabled=True, relay_base_url="")
            (root / "remote-url").write_text("https://m.veeco.dev/\n", encoding="utf-8")
            old_env = (os.environ.get("APLIOT_REMOTE_URL"), os.environ.get("APLIOT_TAILSCALE_URL"))
            try:
                os.environ["APLIOT_REMOTE_URL"] = "https://m.veeco.dev"
                os.environ.pop("APLIOT_TAILSCALE_URL", None)
                info = _terminal_info(agents=[], cu_enabled=False, data_root=root)
            finally:
                if old_env[0] is None:
                    os.environ.pop("APLIOT_REMOTE_URL", None)
                else:
                    os.environ["APLIOT_REMOTE_URL"] = old_env[0]
                if old_env[1] is None:
                    os.environ.pop("APLIOT_TAILSCALE_URL", None)
                else:
                    os.environ["APLIOT_TAILSCALE_URL"] = old_env[1]
            self.assertTrue(info["tailscale_url"].startswith(relay_client.RELAY_REGIONS["CN"] + "/t/"))
            self.assertEqual(info["remote_kind"], "relay")

    def test_mask_bytes_edge_lengths(self):
        mask = b"\x37\xfa\x21\x3d"
        for n in (0, 1, 2, 3, 4, 5, 13, 257, 65537):
            data = os.urandom(n)
            expected = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            actual = relay_client._mask_bytes(data, mask)
            self.assertEqual(actual, expected)
            self.assertEqual(relay_client._mask_bytes(actual, mask), data)

    def test_lan_persistent_ca_survives_ip_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx1, fp1, cert1, _ = lan_tls.ensure_lan_cert(root, "192.168.1.6")
            self.assertIsNotNone(ctx1)
            self.assertEqual(len(fp1), 64)
            pem1 = cert1.read_text(encoding="utf-8")
            self.assertEqual(pem1.count("-----BEGIN CERTIFICATE-----"), 2)

            # Simulate DHCP IP drift: leaf is re-signed for new IP, CA fingerprint stays identical!
            ctx2, fp2, cert2, _ = lan_tls.ensure_lan_cert(root, "192.168.1.7")
            self.assertIsNotNone(ctx2)
            self.assertEqual(fp1, fp2)
            self.assertEqual(lan_tls.read_lan_cert_fingerprint(root), fp1)
            pem2 = cert2.read_text(encoding="utf-8")
            self.assertNotEqual(pem1, pem2)

    def test_full_node_relay_python_client_and_large_upload_roundtrip(self):
        relay_port = _free_port()
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp = Path(tmp_dir)
            relay_data = tmp / "relay-data"
            app_data = tmp / "app-data"
            app_data.mkdir(parents=True, exist_ok=True)

            # 1. Start real Node.js relay/server.mjs
            env = dict(os.environ)
            env.update(
                {
                    "RELAY_HOST": "127.0.0.1",
                    "RELAY_PORT": str(relay_port),
                    "RELAY_PUBLIC_ORIGIN": f"http://127.0.0.1:{relay_port}",
                    "RELAY_DATA_DIR": str(relay_data),
                    "RELAY_MAX_BODY_BYTES": str(134_217_728),
                }
            )
            relay_proc = subprocess.Popen(
                ["node", str(ROOT / "relay" / "server.mjs")],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            store = Store(app_data)
            app_srv = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                handler(store, secure=False, local_desktop=True),
            )
            app_port = int(app_srv.server_port)
            app_thread = threading.Thread(target=app_srv.serve_forever, daemon=True)
            app_thread.start()

            stop_ev = threading.Event()
            client = None
            client_thread = None
            try:
                h = _wait_http("127.0.0.1", relay_port, "/_relay/health")
                self.assertTrue(h["ok"])

                # Configure node to point at local test relay
                relay_client.update_relay_tunnel_config(
                    app_data,
                    enabled=True,
                    relay_base_url=f"http://127.0.0.1:{relay_port}",
                )
                client = relay_client.RelayTunnelClient(
                    app_data, local_host="127.0.0.1", local_port=app_port
                )
                client_thread = threading.Thread(
                    target=client.run_forever, args=(stop_ev,), daemon=True
                )
                client_thread.start()

                deadline = time.monotonic() + 8.0
                status = client.status_snapshot()
                while not status["connected"] and time.monotonic() < deadline:
                    time.sleep(0.1)
                    status = client.status_snapshot()
                self.assertTrue(status["connected"], f"relay client failed to connect: {status}")
                node_id = status["node_id"]
                prefix = f"/t/{node_id}"

                # 2. /health over relay
                conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
                conn.request("GET", f"{prefix}/health")
                r = conn.getresponse()
                body = json.loads(r.read().decode("utf-8"))
                conn.close()
                self.assertEqual(r.status, 200)
                self.assertTrue(body["ok"])

                # 3. Blocked streaming & web routes rejected
                for bad_path, expected_code in (
                    (f"{prefix}/", 404),
                    (f"{prefix}/api/browser/stream/main", 403),
                    (f"{prefix}/api/remote-screen/stream", 403),
                    (f"{prefix}/api/desktop/reveal", 403),
                ):
                    conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
                    conn.request("GET", bad_path)
                    r = conn.getresponse()
                    r.read()
                    conn.close()
                    self.assertEqual(r.status, expected_code, f"path={bad_path}")

                # 4. Pair over relay -> Set-Cookie + authenticated /api/state
                pair_code = "pair-" + uid()
                with store.tx() as db:
                    db.execute(
                        "INSERT INTO meta VALUES(?,?)",
                        ("pair:" + digest(pair_code), now() + 900),
                    )
                conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=5)
                pair_payload = json.dumps({"code": pair_code, "name": "iPhone Test"}).encode("utf-8")
                conn.request(
                    "POST",
                    f"{prefix}/api/pair",
                    body=pair_payload,
                    headers={"Content-Type": "application/json", "Content-Length": str(len(pair_payload))},
                )
                r = conn.getresponse()
                r.read()
                set_cookie = r.getheader("Set-Cookie") or ""
                conn.close()
                self.assertEqual(r.status, 200)
                self.assertIn("apliot=", set_cookie)
                cookie_kv = set_cookie.split(";", 1)[0]
                token_val = cookie_kv.split("=", 1)[1]

                # Backdate session expiry to 10 days from now -> verify sliding renewal extends to ~30 days
                with store.tx() as db:
                    db.execute(
                        "UPDATE sessions SET until=? WHERE token=?",
                        (now() + 10 * 86400, digest(token_val)),
                    )

                conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=10)
                conn.request("GET", f"{prefix}/api/state?scope=mobile", headers={"Cookie": cookie_kv})
                r = conn.getresponse()
                state_json = json.loads(r.read().decode("utf-8"))
                conn.close()
                self.assertEqual(r.status, 200)
                self.assertIn("lines", state_json)

                # Wait briefly for async sliding session renewal
                time.sleep(0.25)
                with store.read() as db:
                    row = db.execute("SELECT until FROM sessions WHERE token=?", (digest(token_val),)).fetchone()
                self.assertIsNotNone(row)
                self.assertGreater(int(row["until"]), now() + 28 * 86400)

                # 5. Upload a 7 MB PNG image (previously rejected by 5MB limit!) over relay and download back
                png_header = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
                big_png = png_header + os.urandom(7 * 1024 * 1024)
                expected_sha = hashlib.sha256(big_png).hexdigest()
                conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=30)
                conn.request(
                    "POST",
                    f"{prefix}/api/office/upload?line=personal&filename=big_shot.png",
                    body=big_png,
                    headers={
                        "Cookie": cookie_kv,
                        "Content-Type": "image/png",
                        "Content-Length": str(len(big_png)),
                    },
                )
                r = conn.getresponse()
                up_resp = json.loads(r.read().decode("utf-8"))
                conn.close()
                self.assertEqual(r.status, 200, up_resp)
                self.assertEqual(up_resp["size"], len(big_png))
                self.assertEqual(up_resp["kind"], "image")

                # Download uploaded 7 MB PNG back through relay
                conn = http.client.HTTPConnection("127.0.0.1", relay_port, timeout=30)
                conn.request("GET", f"{prefix}{up_resp['url']}", headers={"Cookie": cookie_kv})
                r = conn.getresponse()
                downloaded = r.read()
                conn.close()
                self.assertEqual(r.status, 200)
                self.assertEqual(len(downloaded), len(big_png))
                self.assertEqual(hashlib.sha256(downloaded).hexdigest(), expected_sha)
                self.assertEqual(uploads.MAX_IMAGE_BYTES, 25 * 1024 * 1024)
                self.assertEqual(uploads.MAX_VIDEO_BYTES, 120 * 1024 * 1024)
            finally:
                stop_ev.set()
                if client is not None:
                    client.notify_config_changed()
                if client_thread is not None:
                    client_thread.join(timeout=3)
                app_srv.shutdown()
                app_srv.server_close()
                relay_proc.terminate()
                try:
                    relay_proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    relay_proc.kill()

    def test_ws_heartbeat_timeout_and_stale_rx_reconnect(self) -> None:
        import socket as _socket
        import tempfile as _tempfile
        import threading as _threading
        import time as _time
        from workbench import relay_client

        class FakeWS:
            def __init__(self, last_rx_ts: float) -> None:
                self.closed = False
                self.last_rx_ts = last_rx_ts
                self.pings: list[bytes] = []
                self._calls = 0

            def recv_message(self):
                self._calls += 1
                if self._calls == 1:
                    raise _socket.timeout("idle")
                return None

            def send_ping(self, payload: bytes = b"") -> None:
                self.pings.append(payload)

        with _tempfile.TemporaryDirectory() as td:
            client = relay_client.RelayTunnelClient(
                Path(td),
                local_host="127.0.0.1",
                local_port=8765,
            )
            # Fresh rx -> sends ping and continues cleanly
            ws_ok = FakeWS(last_rx_ts=_time.monotonic())
            client._serve_ws(ws_ok, _threading.Event())
            self.assertEqual(ws_ok.pings, [b"hb"])

            # Stale rx (>55s) -> raises TimeoutError to trigger clean reconnect
            ws_stale = FakeWS(last_rx_ts=_time.monotonic() - 60.0)
            with self.assertRaises(TimeoutError):
                client._serve_ws(ws_stale, _threading.Event())


if __name__ == "__main__":
    unittest.main()
