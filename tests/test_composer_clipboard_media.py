import base64
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.request import Request, urlopen

from workbench import bot_hub, uploads
from workbench.server import handler
from workbench.store import Store, digest, now

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class ComposerClipboardMediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = Store(self.root)
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("clip-test-code"), now() + 900))
            row = db.execute("SELECT id FROM lines LIMIT 1").fetchone()
            self.line_id = str(row["id"])
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        self.port = self.srv.server_address[1]
        self.t = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.t.start()
        req_pair = Request(
            f"http://127.0.0.1:{self.port}/api/pair",
            data=json.dumps({"code": "clip-test-code", "device": "clip-test"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req_pair, timeout=5) as resp:
            raw_cookie = resp.headers.get("Set-Cookie") or ""
            self.cookie = raw_cookie.split(";", 1)[0]

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def _post(self, path: str, payload: dict) -> dict:
        req = Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json", "Cookie": self.cookie},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def test_import_local_files_saves_png_and_ignores_directories(self):
        img_path = self.root / "wechat-sample.png"
        img_path.write_bytes(TINY_PNG)
        sub_dir = self.root / "some-folder"
        sub_dir.mkdir()

        res = self._post(
            "/api/composer/import-local-files",
            {"line": self.line_id, "paths": [f"file://{img_path}", str(sub_dir)]},
        )
        self.assertTrue(res["ok"])
        self.assertEqual(len(res["attachments"]), 1)
        att = res["attachments"][0]
        self.assertEqual(att["filename"], "wechat-sample.png")
        self.assertEqual(att["mime"], "image/png")
        self.assertEqual(att["kind"], "image")
        self.assertTrue(att["url"].startswith("/api/office/upload/"))

    def test_clipboard_media_imports_native_image_when_no_file_paths(self):
        with (
            mock.patch.object(uploads, "read_local_clipboard_paths", return_value=[]),
            mock.patch.object(uploads, "read_local_clipboard_image", return_value=(TINY_PNG, "pasted-image.png")),
        ):
            res = self._post("/api/composer/clipboard-media", {"line": self.line_id})
        self.assertTrue(res["ok"])
        self.assertEqual(res["source"], "image")
        self.assertEqual(len(res["attachments"]), 1)
        self.assertEqual(res["attachments"][0]["mime"], "image/png")

    def test_record_task_in_bot_thread_preserves_active_thread_for_matter_chat(self):
        cand = self._post(
            "/api/candidate",
            {"line": self.line_id, "title": "示例任务", "body": "内容", "flow": "auto", "request_id": "req-preserve-1"},
        )
        with self.store.tx() as db:
            free_th = bot_hub.ensure_bot_thread(db, store_root=self.root)
            matter_th = bot_hub.new_bot_thread(db, store_root=self.root)
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (bot_hub.BOT_ACTIVE_THREAD_KEY, free_th["id"]))
        res = self._post(
            "/api/bot/thread/record-task",
            {
                "thread_id": matter_th["id"],
                "user_text": "在事项里顺手建个任务",
                "line": self.line_id,
                "candidate_id": cand["id"],
                "confirmed": False,
                "preserve_active_thread": True,
            },
        )
        self.assertEqual(res["thread"]["id"], matter_th["id"])
        with self.store.tx() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", (bot_hub.BOT_ACTIVE_THREAD_KEY,)).fetchone()
            self.assertEqual(row["value"], free_th["id"])


if __name__ == "__main__":
    unittest.main()
