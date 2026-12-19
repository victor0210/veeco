import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

from workbench import agents, server, uploads
from workbench.store import Store, digest, now


def _make_sample_mp4(dest: Path) -> bytes:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise unittest.SkipTest("ffmpeg not available")
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=1.6:size=320x180:rate=12",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:duration=1.6",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        "-shortest",
        str(dest),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
    assert res.returncode == 0
    return dest.read_bytes()


class VideoUploadAndMobileModelsTests(unittest.TestCase):
    def _with_server(self, fn):
        with tempfile.TemporaryDirectory() as td:
            store = Store(td)
            code = "p-video-test"
            with store.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(store, local_desktop=False))
            port = srv.server_port
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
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
                    fn(conn, cookie, store, port, Path(td))
                finally:
                    conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_video_binary_upload_poster_range_head_and_validation(self):
        def run(conn, cookie, store, port, td):
            mp4_path = td / "sample_clip.mp4"
            mp4_bytes = _make_sample_mp4(mp4_path)
            self.assertGreater(len(mp4_bytes), 2048)

            # 1) Binary POST /api/office/upload cleanly accepts real MP4 with header metadata
            conn.request(
                "POST",
                "/api/office/upload",
                body=mp4_bytes,
                headers={
                    "Cookie": cookie,
                    "Content-Type": "video/mp4",
                    "X-Veeco-Line": "personal",
                    "X-Veeco-Filename": "clip%20demo.mp4",
                    "X-Veeco-Kind": "video",
                },
            )
            r_up = conn.getresponse()
            meta = json.loads(r_up.read().decode("utf-8"))
            self.assertEqual(r_up.status, 200, meta)
            self.assertEqual(meta["kind"], "video")
            self.assertEqual(meta["mime"], "video/mp4")
            self.assertEqual(meta["filename"], "clip demo.mp4")
            self.assertEqual(meta["size"], len(mp4_bytes))
            self.assertEqual(meta.get("width"), 320)
            self.assertEqual(meta.get("height"), 180)
            self.assertGreater(float(meta.get("duration") or 0), 1.0)
            self.assertTrue(str(meta.get("poster_url") or "").endswith("?poster=1"))
            aid = meta["id"]
            vid_url = meta["url"]
            poster_url = meta["poster_url"]

            # 2) Poster image endpoint returns inline JPEG
            conn.request("GET", poster_url, headers={"Cookie": cookie})
            r_poster = conn.getresponse()
            poster_bytes = r_poster.read()
            self.assertEqual(r_poster.status, 200)
            self.assertEqual(r_poster.getheader("Content-Type"), "image/jpeg")
            self.assertTrue(poster_bytes.startswith(b"\xff\xd8\xff"))
            poster_csp = str(r_poster.getheader("Content-Security-Policy") or "")
            self.assertIn("default-src", poster_csp)
            self.assertNotEqual(poster_csp.strip(), "sandbox")

            # 3) HEAD returns Accept-Ranges, Content-Length, empty body
            conn.request("HEAD", vid_url, headers={"Cookie": cookie})
            r_head = conn.getresponse()
            head_body = r_head.read()
            self.assertEqual(r_head.status, 200)
            self.assertEqual(r_head.getheader("Accept-Ranges"), "bytes")
            self.assertEqual(int(r_head.getheader("Content-Length") or -1), len(mp4_bytes))
            self.assertEqual(head_body, b"")

            # 4) Byte-range streaming returns 206 + exact byte slice
            conn.request("GET", vid_url, headers={"Cookie": cookie, "Range": "bytes=0-1023"})
            r_206 = conn.getresponse()
            slice_bytes = r_206.read()
            self.assertEqual(r_206.status, 206)
            self.assertEqual(r_206.getheader("Content-Range"), f"bytes 0-1023/{len(mp4_bytes)}")
            self.assertEqual(slice_bytes, mp4_bytes[:1024])

            # 5) Invalid range returns 416
            conn.request("GET", vid_url, headers={"Cookie": cookie, "Range": "bytes=99999999-"})
            r_416 = conn.getresponse()
            r_416.read()
            self.assertEqual(r_416.status, 416)
            self.assertEqual(r_416.getheader("Content-Range"), f"bytes */{len(mp4_bytes)}")

            # 6) Disguised HEIC and garbage bytes rejected with 400
            forged_heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
            for bad_name, bad_payload in [("heic.mp4", forged_heic), ("bad.mp4", b"not-a-video-at-all")]:
                conn.request(
                    "POST",
                    "/api/office/upload",
                    body=bad_payload,
                    headers={
                        "Cookie": cookie,
                        "Content-Type": "video/mp4",
                        "X-Veeco-Line": "personal",
                        "X-Veeco-Filename": bad_name,
                        "X-Veeco-Kind": "video",
                    },
                )
                r_bad = conn.getresponse()
                r_bad.read()
                self.assertEqual(r_bad.status, 400)

            # 7) WebM magic detection & keyframe prompt enrichment
            webm_hdr = b"\x1a\x45\xdf\xa3\x9f\x42\x86\x81\x01webm\x00\x00\x00\x00"
            self.assertEqual(uploads.detect_video_magic(webm_hdr, "demo.webm"), ("video/webm", ".webm"))

            with store.read() as db:
                disk_path, _mime, _loaded_meta = uploads.load_upload_path(db, store.root, aid)
            frames = uploads.ensure_video_keyframes(disk_path, aid, duration=float(meta["duration"]))
            self.assertGreaterEqual(len(frames), 1)
            for f in frames:
                self.assertTrue(Path(f).is_file())
                self.assertGreater(Path(f).stat().st_size, 0)

            prompt_atts = agents._enrich_video_attachments(
                [
                    {
                        "id": aid,
                        "filename": "clip demo.mp4",
                        "mime": "video/mp4",
                        "kind": "video",
                        "size": len(mp4_bytes),
                        "path": str(disk_path),
                        "duration": meta["duration"],
                        "width": 320,
                        "height": 180,
                    }
                ],
                full_local=True,
            )
            self.assertEqual(len(prompt_atts), 1)
            self.assertTrue(prompt_atts[0].get("keyframes"))
            prompt = agents._build_prompt(
                {
                    "title": "Analyze sample video",
                    "body": "Analyze sample video",
                    "criteria": "Summarize contents",
                    "phase": "执行",
                    "previous": [],
                    "materials": [],
                    "notes": [],
                    "shared": [],
                },
                True,
                [],
                prompt_atts,
            )
            self.assertIn("keyframes", prompt)
            self.assertIn("clip demo.mp4", prompt)

        self._with_server(run)

    def test_mobile_state_exposes_agent_models_and_model_params(self):
        def run(conn, cookie, _store, _port, _td):
            conn.request(
                "POST",
                "/api/candidate/run",
                body=json.dumps({
                    "line": "personal",
                    "title": "Check mobile model params",
                    "body": "Verify model_params roundtrip",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                    "exec_mode": "full",
                    "request_id": "req-mobile-model-test-1",
                    "model_params": {"model": "gpt-5.4", "effort": "high", "speed": "fast"},
                }).encode(),
                headers={"Cookie": cookie, "Content-Type": "application/json"},
            )
            r_run = conn.getresponse()
            run_body = json.loads(r_run.read().decode("utf-8"))
            self.assertEqual(r_run.status, 200, run_body)
            tid = run_body["id"]

            with mock.patch("workbench.server.available", return_value={"antigravity", "codex", "claude"}), \
                 mock.patch(
                     "workbench.providers._find_cli_binary",
                     side_effect=lambda exe, custom_override="": f"/usr/local/bin/{exe}" if exe in ("codex", "claude", "agy") else None,
                 ):
                conn.request("GET", "/api/state?scope=mobile", headers={"Cookie": cookie})
                r_mob = conn.getresponse()
                mob = json.loads(r_mob.read().decode("utf-8"))
                self.assertEqual(r_mob.status, 200)
                prov = mob["providers"]
                self.assertNotIn("items", prov)
                self.assertIn("enabled_model_agents", prov)
                agent_models = prov.get("agent_models")
                self.assertIsInstance(agent_models, list)
                self.assertGreater(len(agent_models), 0)
                codex_spec = next((m for m in agent_models if m.get("id") == "codex"), None)
                self.assertIsNotNone(codex_spec)
                self.assertIn("capabilities", codex_spec)
                self.assertIn("models", codex_spec)
                task_row = next((t for t in mob.get("tasks", []) if t.get("id") == tid), None)
                self.assertIsNotNone(task_row)
                self.assertEqual(
                    task_row.get("model_params"),
                    {"model": "gpt-5.4", "effort": "high", "speed": "fast"},
                )
                last_exec = mob.get("line_last_exec", {}).get("personal", {})
                self.assertEqual(last_exec.get("agent"), "codex")
                self.assertEqual(
                    last_exec.get("model_params"),
                    {"model": "gpt-5.4", "effort": "high", "speed": "fast"},
                )

        self._with_server(run)

    def test_light_delete_and_pin_omit_heavy_snapshot_and_clean_artifacts(self):
        def run(conn, cookie, store, _port, _td):
            # Create two tasks: one for light mobile delete, one for legacy desktop delete
            tids = []
            for idx in range(2):
                conn.request(
                    "POST",
                    "/api/candidate/run",
                    body=json.dumps({
                        "line": "personal",
                        "title": f"Delete target {idx}",
                        "body": f"Body {idx}",
                        "flow": "brief",
                        "agent": "codex",
                        "reviewer": "codex",
                        "exec_mode": "full",
                        "request_id": f"req-light-del-{idx}",
                    }).encode(),
                    headers={"Cookie": cookie, "Content-Type": "application/json"},
                )
                r = conn.getresponse()
                body = json.loads(r.read().decode("utf-8"))
                self.assertEqual(r.status, 200, body)
                tids.append(body["id"])

            art_dir = store.root / "artifacts" / "personal" / tids[0]
            art_dir.mkdir(parents=True, exist_ok=True)
            (art_dir / "note.txt").write_text("demo", encoding="utf-8")

            # 1) Light pin omits heavy snapshot but persists pin state
            conn.request(
                "POST",
                "/api/pin",
                body=json.dumps({"kind": "task", "id": tids[0], "pinned": True, "light": True}).encode(),
                headers={"Cookie": cookie, "Content-Type": "application/json"},
            )
            r_pin = conn.getresponse()
            pin_body = json.loads(r_pin.read().decode("utf-8"))
            self.assertEqual(r_pin.status, 200, pin_body)
            self.assertTrue(pin_body.get("ok"))
            self.assertNotIn("state", pin_body)
            with store.read() as db:
                row = db.execute("SELECT value FROM meta WHERE key=?", (f"pin:task:{tids[0]}",)).fetchone()
                self.assertIsNotNone(row)

            # 2) Light delete omits heavy snapshot, removes task, and cleans artifacts post-commit
            conn.request(
                "POST",
                "/api/item/delete",
                body=json.dumps({"kind": "task", "id": tids[0], "light": True}).encode(),
                headers={"Cookie": cookie, "Content-Type": "application/json"},
            )
            r_del = conn.getresponse()
            del_body = json.loads(r_del.read().decode("utf-8"))
            self.assertEqual(r_del.status, 200, del_body)
            self.assertTrue(del_body.get("ok"))
            self.assertNotIn("state", del_body)
            self.assertNotIn("_cleanup_artifacts", del_body)
            self.assertFalse(art_dir.exists())
            with store.read() as db:
                self.assertIsNone(db.execute("SELECT id FROM tasks WHERE id=?", (tids[0],)).fetchone())

            # 3) Legacy desktop delete (without light) still includes state snapshot
            conn.request(
                "POST",
                "/api/item/delete",
                body=json.dumps({"kind": "task", "id": tids[1]}).encode(),
                headers={"Cookie": cookie, "Content-Type": "application/json"},
            )
            r_del2 = conn.getresponse()
            del_body2 = json.loads(r_del2.read().decode("utf-8"))
            self.assertEqual(r_del2.status, 200, del_body2)
            self.assertIn("state", del_body2)
            self.assertNotIn("_cleanup_artifacts", del_body2)

        self._with_server(run)

    def test_streaming_video_upload_stages_outside_sqlite_tx(self):
        def run(conn, cookie, store, _port, td):
            mp4_bytes = _make_sample_mp4(td / "stream_tx_check.mp4")
            orig_probe = uploads._probe_and_extract_video_poster
            concurrent_write_ok = []

            def probe_and_verify_unlocked(video_path, poster_path):
                # Prove SQLite write lock is NOT held while ffprobe/ffmpeg runs
                with store.tx() as db:
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("upload_probe_unlock_check", "ok"))
                concurrent_write_ok.append(True)
                return orig_probe(video_path, poster_path)

            with mock.patch.object(uploads, "_probe_and_extract_video_poster", side_effect=probe_and_verify_unlocked):
                conn.request(
                    "POST",
                    "/api/office/upload",
                    body=mp4_bytes,
                    headers={
                        "Cookie": cookie,
                        "Content-Type": "video/mp4",
                        "X-Veeco-Line": "personal",
                        "X-Veeco-Filename": "unlocked.mp4",
                        "X-Veeco-Kind": "video",
                    },
                )
                r = conn.getresponse()
                meta = json.loads(r.read().decode("utf-8"))
                self.assertEqual(r.status, 200, meta)
                self.assertEqual(meta["kind"], "video")
                self.assertEqual(concurrent_write_ok, [True])

        self._with_server(run)


if __name__ == "__main__":
    unittest.main()
