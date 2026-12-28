"""Synthetic data only, two real TLS loopback instances plus fault injection."""
import base64
import hashlib
import io
import wave
import socket
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path

from workbench import artifacts, peers
from workbench.store import Problem
from tests import test_peer_mesh_v050 as mesh


# Reuse setup/cleanup, not the inherited test collection.
class CrossDeviceDelivery(unittest.TestCase):
    setUp = mesh.PeerMeshV050Tests.setUp
    tearDown = mesh.PeerMeshV050Tests.tearDown

    def pair(self, scope="full"):
        payload = {"access_scope": scope}
        if scope == "lines":
            payload["allowed_lines"] = ["veeco"]
        status, code, _ = self.node_b.local_api("POST", "/api/device/pair", payload)
        self.assertEqual(status, 200)
        out = peers.pair_with_remote_peer(self.node_a.store, {
            "lan_url": self.node_b.tls_url, "code": code["code"],
            "cert_sha256": self.node_b.cert_sha256, "bidirectional": False,
        })
        self.assertTrue(out["ok"])
        return f"/api/peers/{self.node_b.ident['device_id']}/proxy"

    def test_delivery_preview_hash_and_absence(self):
        proxy = self.pair()
        tid = self.b_veeco_cid
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items":[{"id":tid, "version":1}]})[0], 200)
        # Unregistered external report is intentionally invisible even when its name matches.
        private = self.node_b.root / "private-board.md"
        private.write_bytes(b"# Never scanned outside task")
        status, result, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifacts")
        self.assertEqual((status, result["items"]), (200, []))
        for filename, data in [
            ("board.md", b"# Synthetic result and evidence gap\n"+b"- line\n"*7500),
            ("board.html", b"<p>Synthetic board</p>"+b" " * 50000),
        ]:
            # Explicitly select bytes to deliver; no API reads a host absolute path.
            status, meta, _ = self.node_b.local_api("POST", "/api/artifact/upload", {
                "task": tid, "filename":filename, "data_base64":base64.b64encode(data).decode()
            })
            self.assertEqual(status, 200, meta)
            self.assertEqual(meta["sha256"], hashlib.sha256(data).hexdigest())
            status, preview, _ = self.node_a.local_api("GET", proxy + meta["url"])
            self.assertEqual(status, 200, preview)
            self.assertNotIn("abs_path", preview["meta"])
            self.assertEqual(preview["content"].encode(), data)
            status, downloaded, hdr = self.node_a.local_api("GET", proxy + meta["download_url"])
            self.assertEqual(status, 200)
            self.assertEqual(hashlib.sha256(downloaded).hexdigest(), meta["sha256"])
            self.assertIn("attachment", hdr["content-disposition"])
            if filename.endswith("html"):
                self.assertEqual(hdr["content-security-policy"], "sandbox")
            # Missing data yields explicit error instead of silently opening a same-name local file.
            Path(meta["abs_path"]).unlink()
            self.assertEqual(self.node_a.local_api("GET", proxy + meta["url"])[0], 404)
            self.assertEqual(self.node_a.local_api("GET", proxy + meta["download_url"])[0], 404)
        self.assertEqual(private.read_bytes(), b"# Never scanned outside task")

    def test_wav_audio_preview_and_range_local_and_remote(self):
        proxy = self.pair()
        tid = self.b_veeco_cid
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items":[{"id":tid, "version":1}]})[0],200)
        wav = io.BytesIO()
        with wave.open(wav,"wb") as stream:
            stream.setnchannels(1); stream.setsampwidth(2); stream.setframerate(16000)
            stream.writeframes(b"\0" * 32000)  # one second of synthetic silence
        data=wav.getvalue()
        with self.node_b.store.tx() as db:
            meta=artifacts.save_user_artifact(db,self.node_b.store.root,tid,"silence.wav",data)
            self.assertEqual(meta["kind"],"audio")
            # A pre-upgrade DB row must also preview without a rewrite or resend.
            db.execute("UPDATE task_artifacts SET kind='file',mime='audio/x-wav' WHERE id=?", (meta["id"],))
        for node,prefix in ((self.node_b,""),(self.node_a,proxy)):
            status,preview,_=node.local_api("GET",prefix+meta["url"])
            self.assertEqual(status,200,preview)
            self.assertEqual((preview["kind"],preview["meta"]["mime"],preview["meta"]["previewable"]),("audio","audio/wav",True))
            self.assertEqual(preview["url"],meta["raw_url"])
            status,raw,headers=node.local_api("GET",prefix+meta["raw_url"])
            self.assertEqual((status,raw),(200,data))
            self.assertEqual(headers["content-type"],"audio/wav")
            self.assertEqual(headers.get("accept-ranges"),"bytes")
            self.assertNotIn("content-disposition",headers)
            status,raw,headers=node.local_api("GET",prefix+meta["raw_url"],extra_headers={"Range":"bytes=8-39"})
            self.assertEqual((status,raw),(206,data[8:40]))
            self.assertEqual(headers.get("content-range"),f"bytes 8-39/{len(data)}")
            status,raw,headers=node.local_api("GET",prefix+meta["raw_url"],extra_headers={"Range":"bytes=-16"})
            self.assertEqual((status,raw),(206,data[-16:]))
            status,_,headers=node.local_api("GET",prefix+meta["raw_url"],extra_headers={"Range":f"bytes={len(data)}-"})
            self.assertEqual(status,416)
            self.assertEqual(headers.get("content-range"),f"bytes */{len(data)}")
            status,raw,headers=node.local_api("HEAD",prefix+meta["raw_url"])
            self.assertEqual((status,raw),(200,b""))
            self.assertEqual(int(headers["content-length"]),len(data))
            status,raw,headers=node.local_api("GET",prefix+meta["download_url"])
            self.assertEqual((status,raw),(200,data))
            self.assertIn("attachment",headers["content-disposition"])
        # Historical audio range is served only after actual full snapshot verification.
        with self.node_b.store.tx() as db:
            ws=artifacts.task_workspace(self.node_b.store.root,"veeco",tid)
            artifacts.preserve_previous_round(ws,[meta],2)
            (ws/"silence.wav").write_bytes(data+b"new")
            artifacts.scan_and_sync_artifacts(db,self.node_b.store.root,"veeco",tid,round_no=2)
            dest=ws/artifacts._version_path(meta)
            forged=bytearray(data);forged[-1]=1
            dest.write_bytes(forged)
        self.assertEqual(self.node_a.local_api("GET",proxy+meta["raw_url"],extra_headers={"Range":"bytes=0-7"})[0],409)

    def test_same_size_historical_snapshot_tampering_fails_closed(self):
        proxy = self.pair()
        tid = self.b_veeco_cid
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items":[{"id":tid, "version":1}]})[0], 200)
        original = b"real report!"
        corrupt = b"X" * len(original)
        with self.node_b.store.tx() as db:
            meta = artifacts.save_user_artifact(db, self.node_b.store.root, tid, "report.txt", original)
            ws = artifacts.task_workspace(self.node_b.store.root, "veeco", tid)
            artifacts.preserve_previous_round(ws, [meta], 2)
            dest = ws / artifacts._version_path(meta)
            dest.write_bytes(corrupt)
            with self.assertRaisesRegex(Problem, "SHA-256"):
                artifacts.preserve_previous_round(ws, [meta], 2)
            (ws/"report.txt").write_bytes(b"new report")
            with self.assertRaisesRegex(Problem, "SHA-256"):
                artifacts.scan_and_sync_artifacts(db, self.node_b.store.root, "veeco", tid, round_no=2)
            self.assertEqual(db.execute("SELECT rel_path FROM task_artifacts WHERE id=?", (meta["id"],)).fetchone()[0], "report.txt")
            dest.write_bytes(original)
            artifacts.scan_and_sync_artifacts(db, self.node_b.store.root, "veeco", tid, round_no=2)
            self.assertEqual(artifacts.load_raw_artifact(db, self.node_b.store.root, meta["id"])[0], original)
            # Valid archived record now exists. Further same-size tampering must be rejected on both endpoints.
            dest.write_bytes(corrupt)
            with self.assertRaisesRegex(Problem, "SHA-256"):
                artifacts.preview_artifact(db, self.node_b.store.root, meta["id"])
            with self.assertRaisesRegex(Problem, "SHA-256"):
                artifacts.load_raw_artifact(db, self.node_b.store.root, meta["id"])
        self.assertEqual(self.node_a.local_api("GET", proxy+meta["url"])[0],409)
        self.assertEqual(self.node_a.local_api("GET", proxy+meta["download_url"])[0],409)

    def test_size_only_history_cannot_claim_fingerprint(self):
        tid = self.b_veeco_cid
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items":[{"id":tid, "version":1}]})[0], 200)
        with self.node_b.store.tx() as db:
            meta = artifacts.save_user_artifact(db, self.node_b.store.root, tid, "report.txt", b"fixture")
            ws = artifacts.task_workspace(self.node_b.store.root, "veeco", tid)
            # simulate legacy sizecap row without allocating a >50MB fixture
            meta["sha256"] = "sizecap-7"
            with self.assertRaisesRegex(Problem, "缺少可验证 SHA-256"):
                artifacts.preserve_previous_round(ws, [meta], 2)
            self.assertFalse((ws/artifacts._version_path(meta)).exists())
            self.assertEqual((ws/"report.txt").read_bytes(), b"fixture")

    def test_scope_denial_and_symlink_rejection(self):
        # Create a private task and one shared task on the source computer.
        with self.node_b.store.read() as db:
            private_tid = db.execute("SELECT id FROM candidates WHERE line='personal' LIMIT 1").fetchone()[0]
        for tid in (self.b_veeco_cid, private_tid):
            self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items":[{"id":tid, "version":1}]})[0], 200)
        with self.node_b.store.tx() as db:
            secret = artifacts.save_user_artifact(db, self.node_b.store.root, private_tid, "private.md", b"not shared")
            shared = artifacts.save_user_artifact(db, self.node_b.store.root, self.b_veeco_cid, "shared.md", b"shared")
            ws = artifacts.task_workspace(self.node_b.store.root, "veeco", self.b_veeco_cid)
            (ws/"not-registered.md").symlink_to(Path(secret["abs_path"]))
            indexed=artifacts.scan_and_sync_artifacts(db, self.node_b.store.root, "veeco", self.b_veeco_cid)
            self.assertNotIn("not-registered.md", [it["rel_path"] for it in indexed])
            with self.assertRaises(Problem):
                artifacts.save_user_artifact(db, self.node_b.store.root, self.b_veeco_cid, "not-registered.md", b"no")
            self.assertEqual(Path(secret["abs_path"]).read_bytes(), b"not shared")
        proxy = self.pair("lines")
        for route in ("preview","raw"):
            self.assertEqual(self.node_a.local_api("GET", proxy+f"/api/artifact/{secret['id']}/{route}")[0], 403)
            self.assertEqual(self.node_a.local_api("GET", proxy+f"/api/artifact/{shared['id']}/{route}")[0], 200)
        self.assertEqual(self.node_a.local_api("POST", proxy+"/api/artifact/upload", {
            "task":private_tid,"filename":"no.md","data_base64":"YWJj"
        })[0],403)


class PeerReachability(unittest.TestCase):
    def test_timeout_denied_unreachable_and_recovered(self):
        peer={"id":"synthetic-probe","name":"Synthetic","cert_sha256":""}
        store=SimpleNamespace(root=Path("/unused"))
        with patch.object(peers,"get_peer_token",return_value="synthetic"), patch.object(peers,"_ordered_channels_for_dict",return_value=[("lan","https://fixture")]), patch.object(peers,"_extract_peer_attention_items",return_value={}):
            for failure, expected in [(socket.timeout(),"timeout"),(ConnectionRefusedError(),"unreachable"),(Problem("invalid certificate"),"unavailable")]:
                with patch.object(peers,"_peer_json_request",side_effect=failure):
                    self.assertEqual(peers._poll_one_peer_summary(store,peer)["status"],expected)
            with patch.object(peers,"_peer_json_request",return_value=(403,{},{},"")):
                self.assertEqual(peers._poll_one_peer_summary(store,peer)["status"],"unauthorized")
            with patch.object(peers,"_peer_json_request",return_value=(200,{"tasks":[]},{"etag":"x"},"")):
                good=peers._poll_one_peer_summary(store,peer); self.assertEqual(good["status"],"online")
            with patch.object(peers,"_peer_json_request",side_effect=socket.timeout()):
                later=peers._poll_one_peer_summary(store,peer)
                self.assertEqual(later["status"],"timeout"); self.assertEqual(later["last_success_at"],good["last_success_at"])
            with patch.object(peers,"_peer_json_request",return_value=(304,{},{},"")):
                self.assertEqual(peers._poll_one_peer_summary(store,peer)["status"],"online")
        peers._PEER_ETAG_CACHE.pop(peer["id"],None)
        peers._PEER_LAST_SUCCESS.pop(peer["id"],None)


class RelativeResolveAndHtmlPreview(unittest.TestCase):
    setUp = mesh.PeerMeshV050Tests.setUp
    tearDown = mesh.PeerMeshV050Tests.tearDown

    def pair(self, scope="full"):
        payload = {"access_scope": scope}
        if scope == "lines":
            payload["allowed_lines"] = ["veeco"]
        status, code, _ = self.node_b.local_api("POST", "/api/device/pair", payload)
        self.assertEqual(status, 200)
        out = peers.pair_with_remote_peer(self.node_a.store, {
            "lan_url": self.node_b.tls_url, "code": code["code"],
            "cert_sha256": self.node_b.cert_sha256, "bidirectional": False,
        })
        self.assertTrue(out["ok"])
        return f"/api/peers/{self.node_b.ident['device_id']}/proxy"

    def _make_wav(self, seconds: float = 0.2) -> bytes:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as stream:
            stream.setnchannels(1)
            stream.setsampwidth(2)
            stream.setframerate(8000)
            stream.writeframes(b"\0" * int(16000 * seconds))
        return buf.getvalue()

    def test_unbound_task_relative_links_and_guards(self):
        from urllib.parse import quote
        proxy = self.pair()
        tid = self.b_veeco_cid
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items": [{"id": tid, "version": 1}]})[0], 200)
        wav_bytes = self._make_wav(0.3)
        with self.node_b.store.tx() as db:
            db.execute("UPDATE line_contexts SET root_path='' WHERE line='veeco'")
            ws = artifacts.task_workspace(self.node_b.store.root, "veeco", tid)
            (ws / "docs").mkdir(parents=True, exist_ok=True)
            (ws / "samples").mkdir(parents=True, exist_ok=True)
            (ws / "a").mkdir(parents=True, exist_ok=True)
            (ws / "b").mkdir(parents=True, exist_ok=True)
            (ws / "docs" / "report.md").write_text("# Report\n[audio](../samples/silence.wav)\n", encoding="utf-8")
            (ws / "samples" / "silence.wav").write_bytes(wav_bytes)
            (ws / "samples" / "空格 音频.wav").write_bytes(wav_bytes)
            (ws / "comparison.html").write_text("<table><tr><td>OK</td></tr></table>", encoding="utf-8")
            (ws / "a" / "dup.wav").write_bytes(wav_bytes)
            (ws / "b" / "dup.wav").write_bytes(wav_bytes)
            items = artifacts.scan_and_sync_artifacts(db, self.node_b.store.root, "veeco", tid, round_no=1)
        by_rel = {it["rel_path"]: it for it in items}
        report_id = by_rel["docs/report.md"]["id"]
        wav_id = by_rel["samples/silence.wav"]["id"]
        html_id = by_rel["comparison.html"]["id"]

        # Relative ../ from docs/report.md -> samples/silence.wav
        st, res, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=../samples/silence.wav&source_artifact={report_id}")
        self.assertEqual(st, 200, res)
        self.assertEqual(res["artifact"]["id"], wav_id)
        # ./comparison.html from root
        st, res, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=./comparison.html")
        self.assertEqual((st, res["artifact"]["id"], res["artifact"]["kind"]), (200, html_id, "html"))
        # Percent-encoded filename
        st, res, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path={quote('samples/空格 音频.wav')}")
        self.assertEqual(st, 200, res)
        # Ambiguous bare basename -> 409
        st, err, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=dup.wav")
        self.assertEqual(st, 409, err)
        self.assertEqual(err.get("code"), "ambiguous")
        # Path escape / absolute / external scheme -> rejected
        for bad in ("../../etc/passwd", "/etc/passwd", "https://evil.test/x.wav", "file:///etc/passwd"):
            st, _, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path={quote(bad)}")
            self.assertIn(st, (400, 403), bad)
        # Missing -> 404 (and ./file must NOT match subdirectory file via bare-name fallback)
        st, err, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=samples/missing.wav")
        self.assertEqual(st, 404, err)
        st, err, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=./silence.wav")
        self.assertEqual(st, 404, err)
        st, err, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=./dup.wav")
        self.assertEqual(st, 404, err)
        # Cross-task source_artifact -> 403
        with self.node_b.store.read() as db:
            other_tid = db.execute("SELECT id FROM candidates WHERE line='personal' LIMIT 1").fetchone()[0]
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items": [{"id": other_tid, "version": 1}]})[0], 200)
        with self.node_b.store.tx() as db:
            other_art = artifacts.save_user_artifact(db, self.node_b.store.root, other_tid, "other.md", b"# Other")
        st, _, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=comparison.html&source_artifact={other_art['id']}")
        self.assertEqual(st, 403)
        # Cross-round check
        with self.node_b.store.tx() as db:
            ws = artifacts.task_workspace(self.node_b.store.root, "veeco", tid)
            (ws / "r2_only.wav").write_bytes(wav_bytes)
            artifacts.scan_and_sync_artifacts(db, self.node_b.store.root, "veeco", tid, round_no=2)
        st, err, _ = self.node_a.local_api("GET", proxy + f"/api/task/{tid}/artifact-resolve?path=r2_only.wav&round=1")
        self.assertEqual(st, 409, err)
        self.assertEqual(err.get("code"), "cross_round")

    def test_safe_html_preview_sanitization_tokens_and_video_range(self):
        import re as _re
        import urllib.request
        proxy = self.pair()
        tid = self.b_veeco_cid
        self.assertEqual(self.node_b.local_api("POST", "/api/confirm", {"items": [{"id": tid, "version": 1}]})[0], 200)
        wav_bytes = self._make_wav(0.25)
        mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"\x00" * 512)
        with self.node_b.store.tx() as db:
            ws = artifacts.task_workspace(self.node_b.store.root, "veeco", tid)
            (ws / "samples").mkdir(parents=True, exist_ok=True)
            (ws / "secret.txt").write_bytes(b"TOP_SECRET_DATA")
            (ws / "samples" / "silence.wav").write_bytes(wav_bytes)
            (ws / "samples" / "clip.mp4").write_bytes(mp4_bytes)
            synced = {it["rel_path"]: it for it in artifacts.scan_and_sync_artifacts(db, self.node_b.store.root, "veeco", tid, round_no=1)}
            secret_env = synced["secret.txt"]
            wav = synced["samples/silence.wav"]
            vid = synced["samples/clip.mp4"]
            evil_html = (
                "<!doctype html><html><head>"
                "<meta http-equiv='refresh' content='0;url=https://evil.test'>"
                "<style>body{color:red} .x{background:u/**/rl(https://evil.test/1)} .y{background:\\75 rl(https://evil.test/2)} </style><script>alert(1)</script>"
                "</head><body>"
                "<script>window.HACKED=1</script>"
                "<svg><script>alert(2)</script></svg>"
                "<iframe src='https://evil.test'></iframe>"
                "<form action='https://evil.test'><input name='x'></form>"
                f"<p onclick='alert(3)'>fake link text ../{secret_env['id']}/raw?mt=fake</p>"
                "<img src='https://evil.test/pixel.png' onerror='alert(4)'>"
                "<audio controls src='https://evil.test/ext.wav'></audio>"
                "<details open><summary>Fold</summary><p>OK</p></details>"
                "<table><tr><th>Item</th></tr><tr><td>Safe</td></tr></table>"
                "<audio id='a1' autoplay src='samples/silence.wav'></audio>"
                "<video id='v1'><source src='samples/clip.mp4' type='video/mp4'></video>"
                "</body></html>"
            ).encode("utf-8")
            html_art = artifacts.save_user_artifact(db, self.node_b.store.root, tid, "comparison.html", evil_html)

        # Preview JSON still returns raw content + preview_url
        st, prev, _ = self.node_a.local_api("GET", proxy + html_art["url"])
        self.assertEqual(st, 200, prev)
        self.assertEqual(prev["kind"], "html")
        self.assertIn("preview_url", prev)
        self.assertIn("comparison", prev["meta"]["name"])

        # Proxied safe HTML preview over dual TLS (even with Accept-Encoding: gzip)
        st, safe_bytes, hdrs = self.node_a.local_api(
            "GET",
            proxy + f"/api/artifact/{html_art['id']}/html-preview",
            extra_headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(st, 200)
        safe_html = safe_bytes.decode("utf-8")
        self.assertEqual(hdrs.get("x-veeco-html-preview"), "1")
        self.assertIn("sandbox", hdrs.get("content-security-policy", ""))
        self.assertIn("script-src 'none'", hdrs.get("content-security-policy", ""))
        self.assertEqual(hdrs.get("cache-control"), "no-store")
        for forbidden in ("<script", "<svg", "<iframe", "<form", "<meta http-equiv", "onclick=", "onerror=", "autoplay", "https://evil.test"):
            self.assertNotIn(forbidden.lower(), safe_html.lower())
        # Forged body text must NOT receive a pmt token!
        self.assertNotIn(f"../{secret_env['id']}/raw?mt=fake&pmt=", safe_html)
        # Verified audio and video source attrs MUST have both mt and pmt!
        m_audio = _re.search(rf'src="(\.\./{wav["id"]}/raw\?mt=[^"&]+&amp;pmt=[^"]+)"', safe_html)
        self.assertIsNotNone(m_audio, safe_html)
        m_vid = _re.search(rf'src="(\.\./{vid["id"]}/raw\?mt=[^"&]+&amp;pmt=[^"]+)"', safe_html)
        self.assertIsNotNone(m_vid, safe_html)

        # Unauthenticated opaque-origin fetch using ONLY mt+pmt succeeds for audio and video Range/HEAD
        audio_rel = m_audio.group(1).replace("&amp;", "&").removeprefix("../")
        audio_url = f"{self.node_a.local_url}{proxy}/api/artifact/{audio_rel}"
        req = urllib.request.Request(audio_url, headers={"Range": "bytes=0-31"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 206)
            self.assertEqual(resp.read(), wav_bytes[:32])
        vid_rel = m_vid.group(1).replace("&amp;", "&").removeprefix("../")
        vid_url = f"{self.node_a.local_url}{proxy}/api/artifact/{vid_rel}"
        req_vh = urllib.request.Request(vid_url, method="HEAD")
        with urllib.request.urlopen(req_vh, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "video/mp4")
            self.assertEqual(int(resp.headers.get("Content-Length")), len(mp4_bytes))

        # Forged pmt / download=1 / non-media with X-Veeco-Media-Token-Only must fail 403
        st_bad_dl, _, _ = self.node_a.local_api("GET", proxy + f"/api/artifact/{audio_rel}&download=1")
        self.assertEqual(st_bad_dl, 403)
        st_bad_mt, _, _ = self.node_b.local_api(
            "GET",
            f"/api/artifact/{secret_env['id']}/raw?mt=invalid",
            extra_headers={"X-Veeco-Media-Token-Only": "1"},
        )
        self.assertEqual(st_bad_mt, 403)
        # Valid mt minted for secret.txt must STILL be rejected on /raw (non-media)
        from workbench import html_preview
        secret_mt = html_preview.mint_media_token(self.node_b.store.root, aid=secret_env["id"], line="veeco")
        st_non_media, _, _ = self.node_b.local_api(
            "GET",
            f"/api/artifact/{secret_env['id']}/raw?mt={secret_mt}",
            extra_headers={"X-Veeco-Media-Token-Only": "1"},
        )
        self.assertEqual(st_non_media, 403)
        # Relay CSP derives origin from relay_client.get_relay_tunnel_status
        fake_req = SimpleNamespace(headers={"X-Veeco-Remote-Relay": "1", "Host": "127.0.0.1:8765"})
        with patch.object(html_preview.relay_client, "get_relay_tunnel_status", return_value={"public_url": "https://relay.example.test/t/abc"}):
            csp = html_preview.build_html_preview_csp(fake_req, self.node_b.store.root, secure=True)
        self.assertIn("img-src https://relay.example.test", csp)
        self.assertNotIn("127.0.0.1", csp)

    def test_remote_access_mobile_handler_do_head_enforces_owner(self):
        from email.message import Message
        import remote_access
        cls = remote_access.mobile_handler(self.node_b.store, "owner@example.com")
        sent = []
        inst = object.__new__(cls)
        inst.path = "/api/artifact/0123456789abcdef01234567/raw"
        inst.headers = Message()
        inst.send_response = lambda code: sent.append(code)
        inst.send_header = lambda k, v: None
        inst.end_headers = lambda: None
        inst.do_HEAD()
        self.assertEqual(sent, [403])

