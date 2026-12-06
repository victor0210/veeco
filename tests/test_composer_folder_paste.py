"""Unit & API tests for pasting/dropping local folders into Veeco chat composers."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from workbench import uploads
from workbench.server import handler
from workbench.store import Store, digest, now, uid


def _req(url: str, body: dict | None = None, cookie: str = ""):
    raw = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Content-Type": "application/json"} if body is not None else {}
    if cookie:
        headers["Cookie"] = cookie
    req = Request(url, data=raw, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urlopen(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        try:
            payload = json.loads(err.read().decode("utf-8"))
        except Exception:
            payload = {}
        return err.code, payload


class TestComposerFolderPaste(unittest.TestCase):
    def test_normalize_and_inspect_local_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            folder = base / "gpt-sample"
            spaced = base / "my folder"
            folder.mkdir()
            spaced.mkdir()
            doc = folder / "README.md"
            doc.write_text("# hi\n", encoding="utf-8")
            missing = base / "no-such-dir"

            # Normalization variants
            self.assertEqual(uploads.normalize_local_path(f"'{spaced}'"), str(spaced))
            self.assertEqual(uploads.normalize_local_path(f'"{spaced}"'), str(spaced))
            escaped = str(spaced).replace(" ", r"\ ")
            self.assertEqual(uploads.normalize_local_path(escaped), str(spaced))
            self.assertEqual(
                uploads.normalize_local_path(spaced.as_uri()),
                str(spaced),
            )
            self.assertIsNone(uploads.normalize_local_path("relative/path"))
            self.assertIsNone(uploads.normalize_local_path("https://example.com/a"))
            self.assertIsNone(uploads.normalize_local_path("/tmp/bad\x00path"))

            # Inspection & deduplication
            items = uploads.inspect_local_paths([
                str(folder),
                folder.as_uri(),  # duplicate
                str(spaced),
                str(doc),
                str(missing),
            ])
            by_name = {it["name"]: it for it in items}
            self.assertEqual(len(items), 4)
            self.assertTrue(by_name["gpt-sample"]["exists"])
            self.assertTrue(by_name["gpt-sample"]["is_dir"])
            self.assertFalse(by_name["gpt-sample"]["is_file"])
            self.assertTrue(by_name["my folder"]["is_dir"])
            self.assertTrue(by_name["README.md"]["is_file"])
            self.assertFalse(by_name["README.md"]["is_dir"])
            self.assertEqual(by_name["README.md"]["size"], 5)
            self.assertFalse(by_name["no-such-dir"]["exists"])

    def test_inspect_and_clipboard_http_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample_dir = Path(tmp) / "gpt-sample"
            sample_dir.mkdir()
            store = Store(tmp)
            tok = uid()
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)",
                    (digest(tok), now() + 3600, uid(), "test-desktop"),
                )
            cookie = f"apliot={tok}"

            # 1. Local desktop enabled
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, secure=False, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base_url = f"http://127.0.0.1:{port}"
                # Unauthenticated rejected
                code, _ = _req(f"{base_url}/api/composer/inspect-paths", {"paths": [str(sample_dir)]})
                self.assertEqual(code, 401)

                # Authenticated inspect-paths works
                code, body = _req(
                    f"{base_url}/api/composer/inspect-paths",
                    {"paths": [str(sample_dir), str(sample_dir / "missing")]},
                    cookie=cookie,
                )
                self.assertEqual(code, 200)
                self.assertTrue(body["ok"])
                self.assertEqual(len(body["items"]), 2)
                self.assertTrue(body["items"][0]["is_dir"])
                self.assertEqual(body["items"][0]["name"], "gpt-sample")
                self.assertFalse(body["items"][1]["exists"])

                # Authenticated clipboard-paths delegates to read_local_clipboard_paths
                fake_clip = [{
                    "raw": str(sample_dir),
                    "path": str(sample_dir.resolve()),
                    "name": "gpt-sample",
                    "exists": True,
                    "is_dir": True,
                    "is_file": False,
                    "size": 0,
                }]
                with patch("workbench.uploads.read_local_clipboard_paths", return_value=fake_clip):
                    code, cbody = _req(f"{base_url}/api/composer/clipboard-paths", {}, cookie=cookie)
                self.assertEqual(code, 200)
                self.assertTrue(cbody["ok"])
                self.assertEqual(len(cbody["items"]), 1)
                self.assertEqual(cbody["items"][0]["name"], "gpt-sample")
            finally:
                srv.shutdown()
                srv.server_close()

            # 2. Remote / non-local_desktop mode blocks clipboard-paths cleanly
            srv2 = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, secure=False, local_desktop=False))
            port2 = srv2.server_address[1]
            t2 = threading.Thread(target=srv2.serve_forever, daemon=True)
            t2.start()
            try:
                code, cbody = _req(f"http://127.0.0.1:{port2}/api/composer/clipboard-paths", {}, cookie=cookie)
                self.assertEqual(code, 200)
                self.assertFalse(cbody["ok"])
                self.assertTrue(cbody.get("local_only"))
                self.assertEqual(cbody["items"], [])
            finally:
                srv2.shutdown()
                srv2.server_close()


if __name__ == "__main__":
    unittest.main()
