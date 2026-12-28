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
