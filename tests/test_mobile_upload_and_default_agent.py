import base64
import http.client
from http.server import ThreadingHTTPServer
import json
import struct
import tempfile
import threading
import unittest
import zlib
from pathlib import Path
from unittest import mock

from workbench import line_context, server
from workbench.store import Store, digest, now


def _tiny_png() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    raw = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", raw) + chunk(b"IEND", b"")


class MobileUploadAndDefaultAgentTests(unittest.TestCase):
    def _with_server(self, fn):
        with tempfile.TemporaryDirectory() as td:
            store = Store(td)
            code = "p-mobile-test"
            with store.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(store, local_desktop=False))
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                try:
                    conn.request(
                        "POST",
                        "/api/pair",
                        body=json.dumps({"code": code}).encode(),
                        headers={"Content-Type": "application/json"},
                    )
                    r = conn.getresponse()
                    self.assertEqual(r.status, 200)
                    cookie = r.getheader("Set-Cookie").split(";", 1)[0]
                    r.read()
                    fn(conn, cookie, store, port)
                finally:
                    conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_binary_and_json_office_upload(self):
        png_bytes = _tiny_png()

        def run(conn, cookie, _store, port):
            # 1) Unauthenticated binary upload returns 401
            unauth = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            unauth.request(
                "POST",
                "/api/office/upload?line=personal&filename=shot.png",
                body=b"",
                headers={"Content-Type": "image/png"},
            )
            r0 = unauth.getresponse()
            r0.read()
            unauth.close()
            self.assertEqual(r0.status, 401)

            # 2) Authenticated fast binary upload succeeds without base64 overhead
            conn.request(
                "POST",
                "/api/office/upload?line=personal&filename=mobile_shot.png",
                body=png_bytes,
                headers={"Cookie": cookie, "Content-Type": "image/png"},
            )
            r1 = conn.getresponse()
            body1 = json.loads(r1.read().decode("utf-8"))
            self.assertEqual(r1.status, 200)
            self.assertEqual(body1["mime"], "image/png")
            self.assertEqual(body1["size"], len(png_bytes))
            self.assertEqual(body1["filename"], "mobile_shot.png")
            aid = body1["id"]

            # Download back matches exact bytes
            conn.request("GET", f"/api/office/upload/{aid}", headers={"Cookie": cookie})
            r_get = conn.getresponse()
            raw_back = r_get.read()
            self.assertEqual(r_get.status, 200)
            self.assertEqual(raw_back, png_bytes)

            # 3) Invalid binary magic bytes rejected with 400
            conn.request(
                "POST",
                "/api/office/upload?line=personal&filename=bad.png",
                body=b"not-a-valid-image-payload",
                headers={"Cookie": cookie, "Content-Type": "image/png"},
            )
            r_bad = conn.getresponse()
            r_bad.read()
            self.assertEqual(r_bad.status, 400)

            # 4) Legacy JSON base64 upload remains 100% compatible
            payload = json.dumps({
                "line": "personal",
                "filename": "legacy.png",
                "data_base64": "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii"),
            }).encode()
            conn.request(
                "POST",
                "/api/office/upload",
                body=payload,
                headers={"Cookie": cookie, "Content-Type": "application/json"},
            )
            r_leg = conn.getresponse()
            body_leg = json.loads(r_leg.read().decode("utf-8"))
            self.assertEqual(r_leg.status, 200)
            self.assertEqual(body_leg["size"], len(png_bytes))

        self._with_server(run)

    def test_mobile_snapshot_syncs_preferred_and_line_default_agent(self):
        def run(conn, cookie, store, _port):
            with store.tx() as db:
                line_context.save_line_context(
                    db,
                    {"line": "personal", "default_agent": "antigravity"},
                )

            # Lightweight cross-device preferred_exec_agent sync via /api/ui/prefs
            conn.request(
                "POST",
                "/api/ui/prefs",
                body=json.dumps({
                    "preferred_exec_agent": "antigravity",
                    "line": "personal",
                    "light": True,
                }).encode(),
                headers={"Cookie": cookie, "Content-Type": "application/json"},
            )
            r_pref = conn.getresponse()
            pref_body = json.loads(r_pref.read().decode("utf-8"))
            self.assertEqual(r_pref.status, 200)
            self.assertTrue(pref_body.get("ok"))
            self.assertNotIn("state", pref_body)
            self.assertEqual(pref_body["ui_prefs"]["preferred_exec_agent"], "antigravity")

            # Compact mobile snapshot surfaces default_agent, line_last_exec, and compact providers
            with mock.patch("workbench.server.available", return_value={"antigravity", "codex", "claude"}):
                conn.request("GET", "/api/state?scope=mobile", headers={"Cookie": cookie})
                r_mob = conn.getresponse()
                mob = json.loads(r_mob.read().decode("utf-8"))
                self.assertEqual(r_mob.status, 200)
                self.assertEqual(mob.get("_scope"), "mobile")
                self.assertEqual(mob["ui_prefs"]["preferred_exec_agent"], "antigravity")
                self.assertEqual(mob["line_last_exec"]["personal"]["agent"], "antigravity")
                personal_line = next(l for l in mob["lines"] if l["id"] == "personal")
                self.assertEqual(personal_line["default_agent"], "antigravity")
                prov = mob["providers"]
                self.assertEqual(prov["preferred_exec_agent"], "antigravity")
                self.assertNotIn("items", prov)
                self.assertIn("default_engine", prov)

        self._with_server(run)


if __name__ == "__main__":
    unittest.main()
