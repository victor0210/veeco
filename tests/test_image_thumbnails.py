import io
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

from workbench import artifacts, uploads
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def _make_large_png(width: int = 1600, height: int = 1200) -> bytes:
    """Create a realistic high-entropy RGBA PNG (~500KB+) so JPEG thumbnail compression is genuinely smaller."""
    # Random pixel tile repeated slightly with per-row variation produces realistic photo/UI PNG entropy.
    raw = os.urandom(width * height * 3)
    img = Image.frombytes("RGB", (width, height), raw).convert("RGBA")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_gif() -> bytes:
    f1 = Image.new("RGB", (64, 64), (255, 0, 0))
    f2 = Image.new("RGB", (64, 64), (0, 255, 0))
    buf = io.BytesIO()
    f1.save(buf, format="GIF", save_all=True, append_images=[f2], duration=100, loop=0)
    return buf.getvalue()


class ImageThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines (id, name, share, learn) VALUES (?, ?, 0, 1)", ("demo", "Demo"))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("pair:" + digest("thumb-pair"), str(now() + 3600)))

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()
        self.addCleanup(self._stop_server)

        # Pair to get a session cookie
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", "/api/pair", body='{"code":"thumb-pair","device":"test"}', headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        resp.read()
        self.assertEqual(resp.status, 200)
        sc = resp.getheader("Set-Cookie") or ""
        self.cookie = sc.split(";", 1)[0]
        conn.close()

    def _stop_server(self):
        self.srv.shutdown()
        self.srv.server_close()

    def _get(self, path: str, headers: dict | None = None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        hdrs = {"Cookie": self.cookie, **(headers or {})}
        conn.request("GET", path, headers=hdrs)
        resp = conn.getresponse()
        body = resp.read()
        out_hdrs = {k.lower(): v for k, v in resp.getheaders()}
        conn.close()
        return resp.status, out_hdrs, body

    def test_bucket_normalization(self):
        self.assertEqual(uploads.normalize_thumb_width(None), 0)
        self.assertEqual(uploads.normalize_thumb_width(""), 0)
        self.assertEqual(uploads.normalize_thumb_width("abc"), 0)
        self.assertEqual(uploads.normalize_thumb_width("-10"), 0)
        self.assertEqual(uploads.normalize_thumb_width("100"), 160)
        self.assertEqual(uploads.normalize_thumb_width("160"), 160)
        self.assertEqual(uploads.normalize_thumb_width("480"), 640)
        self.assertEqual(uploads.normalize_thumb_width("1400"), 1600)
        self.assertEqual(uploads.normalize_thumb_width("9999"), 1600)

    def test_upload_thumbnail_buckets_etag_304_and_gif_passthrough(self):
        png_bytes = _make_large_png(2400, 1600)
        gif_bytes = _make_gif()
        with self.store.tx() as db:
            up_png = uploads.save_upload_bytes(db, Path(self.temp.name), "demo", png_bytes, "retina.png")
            up_gif = uploads.save_upload_bytes(db, Path(self.temp.name), "demo", gif_bytes, "anim.gif")

        # 1. Original (no ?w=) returns exact PNG bytes + ETag + immutable Cache-Control
        st0, hdr0, body0 = self._get(f"/api/office/upload/{up_png['id']}")
        self.assertEqual(st0, 200)
        self.assertEqual(hdr0["content-type"], "image/png")
        self.assertEqual(body0, png_bytes)
        self.assertIn("max-age=86400", hdr0["cache-control"])
        self.assertTrue(hdr0.get("etag"))

        # 2. ?w=160 & ?w=640 return JPEG thumbnails much smaller than original PNG
        st160, hdr160, body160 = self._get(f"/api/office/upload/{up_png['id']}?w=160")
        self.assertEqual(st160, 200)
        self.assertEqual(hdr160["content-type"], "image/jpeg")
        self.assertLess(len(body160), len(body0))
        with Image.open(io.BytesIO(body160)) as im160:
            self.assertLessEqual(im160.size[0], 160)

        st640, hdr640, body640 = self._get(f"/api/office/upload/{up_png['id']}?w=640")
        self.assertEqual(st640, 200)
        self.assertEqual(hdr640["content-type"], "image/jpeg")
        self.assertGreater(len(body640), len(body160))
        with Image.open(io.BytesIO(body640)) as im640:
            self.assertLessEqual(im640.size[0], 640)

        # 3. ETag / If-None-Match -> 304 Not Modified
        st304, _, body304 = self._get(f"/api/office/upload/{up_png['id']}?w=640", headers={"If-None-Match": hdr640["etag"]})
        self.assertEqual(st304, 304)
        self.assertEqual(body304, b"")

        # 4. Animated GIF stays image/gif even with ?w=640
        st_g, hdr_g, body_g = self._get(f"/api/office/upload/{up_gif['id']}?w=640")
        self.assertEqual(st_g, 200)
        self.assertEqual(hdr_g["content-type"], "image/gif")
        self.assertEqual(body_g, gif_bytes)

    def test_artifact_raw_thumbnail_etag_and_download_original(self):
        png_bytes = _make_large_png(1000, 700)
        with self.store.tx() as db:
            cid = create_candidate(db, {"line": "demo", "title": "截图任务", "body": "产出高清截图", "flow": "brief"})
            confirm(db, [{"id": cid, "version": 1}])
            art = artifacts.save_user_artifact(db, Path(self.temp.name), cid, "shot.png", png_bytes)

        aid = art["id"]
        st_t, hdr_t, body_t = self._get(f"/api/artifact/{aid}/raw?w=640")
        self.assertEqual(st_t, 200)
        self.assertEqual(hdr_t["content-type"], "image/jpeg")
        self.assertIn("max-age=86400", hdr_t["cache-control"])
        with Image.open(io.BytesIO(body_t)) as im:
            self.assertLessEqual(im.size[0], 640)

        st_304, _, _ = self._get(f"/api/artifact/{aid}/raw?w=640", headers={"If-None-Match": hdr_t["etag"]})
        self.assertEqual(st_304, 304)

        # download=1 must ignore ?w= and return original PNG with Content-Disposition attachment
        st_dl, hdr_dl, body_dl = self._get(f"/api/artifact/{aid}/raw?w=640&download=1")
        self.assertEqual(st_dl, 200)
        self.assertEqual(hdr_dl["content-type"], "image/png")
        self.assertEqual(body_dl, png_bytes)
        self.assertIn("attachment", hdr_dl.get("content-disposition", ""))


if __name__ == "__main__":
    unittest.main()
