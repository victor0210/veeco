"""Unit and API tests for Veeco software update checker, mirror probe, and verified downloader."""
from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import urllib.error
import urllib.request

from workbench import app_update, relay_push
from workbench.server import handler
from workbench.store import Problem, Store


class _FakeDownloadResponse(io.BytesIO):
    def __init__(self, payload: bytes):
        super().__init__(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()
        return False


class AppUpdateTests(unittest.TestCase):
    def test_semver_parse_and_comparison(self):
        self.assertTrue(app_update.is_newer("0.2.0", "0.1.0"))
        self.assertTrue(app_update.is_newer("v1.0.0", "0.9.9"))
        self.assertTrue(app_update.is_newer("0.2.0", "0.2.0-beta.1"))
        self.assertTrue(app_update.is_newer("0.2.0-beta.2", "0.2.0-beta.1"))
        self.assertFalse(app_update.is_newer("0.1.0", "0.1.0"))
        self.assertFalse(app_update.is_newer("0.0.9", "0.1.0"))
        self.assertFalse(app_update.is_newer("0.2.0-rc.1", "0.2.0"))

    def test_asset_matching_and_checksums(self):
        sums = app_update.parse_sha256_sums(
            "a" * 64 + "  Veeco-0.2.0-arm64.dmg\n"
            + "b" * 64 + " *Veeco-0.2.0-x64.dmg\n"
        )
        raw = [
            {"name": "SHA256SUMS.txt", "browser_download_url": "https://github.com/victor0210/veeco/releases/download/v0.2.0/SHA256SUMS.txt", "size": 128},
            {"name": "Veeco-0.2.0-arm64.dmg", "browser_download_url": "https://github.com/victor0210/veeco/releases/download/v0.2.0/Veeco-0.2.0-arm64.dmg", "size": 90_000_000},
            {"name": "Veeco-0.2.0-x64.dmg", "browser_download_url": "https://github.com/victor0210/veeco/releases/download/v0.2.0/Veeco-0.2.0-x64.dmg", "size": 95_000_000},
            {"name": "Veeco-0.2.0-x86_64.AppImage", "browser_download_url": "https://github.com/victor0210/veeco/releases/download/v0.2.0/Veeco-0.2.0-x86_64.AppImage", "size": 102_000_000},
        ]
        norm = app_update.normalize_assets(raw, sums)
        self.assertEqual(len(norm), 3)
        mac_arm = app_update.match_best_asset(norm, {"os": "macos", "arch": "arm64"})
        self.assertEqual(mac_arm["name"], "Veeco-0.2.0-arm64.dmg")
        self.assertEqual(mac_arm["sha256"], "a" * 64)

        mac_x64 = app_update.match_best_asset(norm, {"os": "macos", "arch": "x64"})
        self.assertEqual(mac_x64["name"], "Veeco-0.2.0-x64.dmg")
        self.assertEqual(mac_x64["sha256"], "b" * 64)

        lin_x64 = app_update.match_best_asset(norm, {"os": "linux", "arch": "x64"})
        self.assertEqual(lin_x64["name"], "Veeco-0.2.0-x86_64.AppImage")

    def test_custom_mirror_ssrf_and_download_url_guards(self):
        with self.assertRaises(Problem):
            app_update._validate_mirror_prefix("http://gh-proxy.com/")
        with self.assertRaises(Problem):
            app_update._validate_mirror_prefix("https://127.0.0.1:8443/")
        with self.assertRaises(Problem):
            app_update._validate_mirror_prefix("https://169.254.169.254/")
        with self.assertRaises(Problem):
            app_update._validate_mirror_prefix("https://metadata.google.internal/")
        self.assertEqual(
            app_update._validate_mirror_prefix("https://mirror.example.com/"),
            "https://mirror.example.com/",
        )
        with self.assertRaises(Problem):
            app_update.validate_download_url("https://evil.example.com/payload.dmg")
        ok_url = "https://github.com/victor0210/veeco/releases/download/v0.2.0/Veeco-0.2.0-arm64.dmg"
        self.assertEqual(app_update.validate_download_url(ok_url), ok_url)

    def test_etag_check_fallback_to_mirror_manifest_and_relay_push(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            with store.tx() as db:
                relay_push.save_relay_config(
                    db,
                    {
                        "enabled": True,
                        "push_webhook_url": "https://push.example.com/hook",
                        "push_events": ["app_update"],
                    },
                )

            pushes = []
            calls = []

            def fake_fetch(url, headers=None, timeout=5.0):
                calls.append((url, dict(headers or {})))
                if "api.github.com" in url:
                    if (headers or {}).get("If-None-Match") == '"etag-1"':
                        return 304, {}, b""
                    return 403, {}, b""
                if url.startswith("https://gh-proxy.com/"):
                    manifest = {
                        "version": "9.9.0",
                        "tag": "v9.9.0",
                        "name": "Veeco v9.9.0",
                        "notes": "Mirror fallback test release",
                        "published_at": "2026-12-06T00:00:00Z",
                        "assets": [
                            {
                                "name": "Veeco-9.9.0-arm64.dmg",
                                "url": "https://github.com/victor0210/veeco/releases/download/v9.9.0/Veeco-9.9.0-arm64.dmg",
                                "size": 1234,
                                "sha256": "c" * 64,
                            }
                        ],
                    }
                    return 200, {}, json.dumps(manifest).encode("utf-8")
                return 503, {}, b""

            def fake_push(url, body):
                pushes.append((url, body))
                return {"sent": True, "status": 200}

            res = app_update.check_for_update(store, force=True, fetch_fn=fake_fetch, push_fn=fake_push)
            self.assertTrue(res["has_update"])
            self.assertEqual(res["latest_version"], "9.9.0")
            self.assertEqual(res["check_source"], "manifest:gh-proxy")
            self.assertEqual(len(pushes), 1)
            self.assertEqual(pushes[0][1]["event"], "app_update")

            # Second check should NOT send duplicate push for the same version
            res2 = app_update.check_for_update(store, force=True, fetch_fn=fake_fetch, push_fn=fake_push)
            self.assertEqual(len(pushes), 1)
            self.assertTrue(res2["has_update"])

            # Verify ETag 304 flow when GitHub API succeeds
            with store.tx() as db:
                cur_cache = app_update._get_cached_release(db)
                cur_cache["etag"] = '"etag-1"'
                app_update._save_cached_release(db, cur_cache)
            res3 = app_update.check_for_update(store, force=True, fetch_fn=fake_fetch, push_fn=fake_push)
            self.assertEqual(res3["check_source"], "github_api_304")
            self.assertEqual(res3["latest_version"], "9.9.0")

    def test_probe_mirrors_and_download_failover_sha256(self):
        asset_url = "https://github.com/victor0210/veeco/releases/download/v0.2.0/Veeco-0.2.0-arm64.dmg"

        def fake_probe(url, timeout=3.5):
            if "ghproxy.net" in url:
                return True, 35, 200
            if "gh-proxy.com" in url:
                return True, 90, 200
            if "ghfast.top" in url:
                return False, 3500, 0
            return True, 420, 200

        probed = app_update.probe_mirrors(asset_url, probe_fn=fake_probe)
        self.assertEqual(probed[0]["id"], "ghproxy-net")
        self.assertTrue(probed[0]["recommended"])
        self.assertFalse(probed[-1]["ok"])

        payload = b"veeco-dmg-binary-fixture-" * 200
        good_sha = hashlib.sha256(payload).hexdigest()
        bad_sha = "0" * 64

        with tempfile.TemporaryDirectory() as dl_tmp:
            dl_dir = Path(dl_tmp)
            attempts = []

            def fake_urlopen(req, timeout=20):
                attempts.append(req.full_url)
                if "ghproxy.net" in req.full_url:
                    raise OSError("simulated mirror reset")
                return _FakeDownloadResponse(payload)

            mgr = app_update.DownloadManager()
            st = mgr.start_download(
                asset_url,
                "Veeco-0.2.0-arm64.dmg",
                expected_sha256=good_sha,
                mirror_id="auto",
                downloads_dir=dl_dir,
                urlopen_fn=fake_urlopen,
                probe_fn=fake_probe,
                wait=True,
            )
            self.assertEqual(st["status"], "ready")
            self.assertTrue(st["sha256_verified"])
            self.assertEqual(st["sha256_actual"], good_sha)
            self.assertEqual(st["active_mirror"], "gh-proxy")
            self.assertTrue(Path(st["file_path"]).is_file())
            self.assertGreaterEqual(len(attempts), 2)

            # SHA-256 mismatch must fail and clean up .part
            bad_st = mgr.start_download(
                asset_url,
                "Veeco-0.2.0-bad.dmg",
                expected_sha256=bad_sha,
                mirror_id="direct",
                downloads_dir=dl_dir,
                urlopen_fn=lambda req, timeout=20: _FakeDownloadResponse(payload),
                wait=True,
            )
            self.assertEqual(bad_st["status"], "error")
            self.assertFalse(bad_st["sha256_verified"])
            self.assertFalse((dl_dir / "Veeco-0.2.0-bad.dmg").exists())
            self.assertFalse((dl_dir / "Veeco-0.2.0-bad.dmg.part").exists())

    def test_ready_installer_only_for_pending_release(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app_update, "DOWNLOAD_MANAGER", app_update.DownloadManager()):
            store = Store(Path(tmp))
            name = "Veeco-0.5.4-arm64.dmg"
            app_update.DOWNLOAD_MANAGER.start_download(
                "https://github.com/victor0210/veeco/releases/download/v0.5.4/" + name, name,
                target_version="0.5.4", downloads_dir=Path(tmp), mirror_id="direct",
                urlopen_fn=lambda *a, **kw: _FakeDownloadResponse(b"fixture"), wait=True,
            )
            with store.tx() as db:
                for current, latest, want in [
                    ("0.5.0", "0.5.4", "ready"), ("0.5.4", "0.5.4", "idle"),
                    ("0.5.4", "0.5.5", "idle"),
                ]:
                    app_update._save_cached_release(db, {"latest_version": latest})
                    with patch.object(app_update, "current_version", return_value=current):
                        result = app_update.get_update_status(db)
                        self.assertEqual(result["download"]["status"], want)
                        self.assertEqual(app_update.download_status(db), result["download"])
                        self.assertEqual(bool(result["download"]["file_path"]), want == "ready")
            self.assertTrue((Path(tmp) / name).is_file())

    def test_http_update_endpoints_health_and_remote_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            with store.tx() as db:
                app_update._save_cached_release(
                    db,
                    {
                        "latest_version": "9.8.0",
                        "latest_tag": "v9.8.0",
                        "name": "Veeco v9.8.0",
                        "body": "Mocked release body",
                        "published_at": "2026-12-06T00:00:00Z",
                        "release_url": "https://github.com/victor0210/veeco/releases/tag/v9.8.0",
                        "assets": [
                            {
                                "name": "Veeco-9.8.0-arm64.dmg",
                                "url": "https://github.com/victor0210/veeco/releases/download/v9.8.0/Veeco-9.8.0-arm64.dmg",
                                "size": 4096,
                                "sha256": "d" * 64,
                                "platform": "macos",
                                "arch": "arm64",
                            }
                        ],
                        "checked_at": 1796460000,
                        "check_source": "github_api",
                    },
                )

            with patch("workbench.server.desktop.owner_browser", return_value=True):
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
                threading.Thread(target=httpd.serve_forever, daemon=True).start()
                base = f"http://127.0.0.1:{httpd.server_port}"

                remote_httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, secure=True, local_desktop=False))
                threading.Thread(target=remote_httpd.serve_forever, daemon=True).start()
                remote_base = f"http://127.0.0.1:{remote_httpd.server_port}"

                try:
                    with urllib.request.urlopen(base + "/health", timeout=3) as r:
                        h = json.loads(r.read().decode("utf-8"))
                        self.assertTrue(h["ok"])
                        self.assertEqual(h["version"], app_update.current_version())

                    with patch.object(app_update, "PACKAGED_VERSION", "0.5.0"):
                        with urllib.request.urlopen(base + "/health", timeout=3) as r:
                            running = json.load(r)
                            self.assertEqual(running["desktop_backend_pid"], os.getpid())
                            self.assertEqual(running["version"], "0.5.0")
                        with urllib.request.urlopen(remote_base + "/health", timeout=3) as r:
                            self.assertNotIn("desktop_backend_pid", json.load(r))

                    with urllib.request.urlopen(base + "/app_update.js", timeout=3) as r:
                        self.assertEqual(r.status, 200)
                    with urllib.request.urlopen(base + "/app_update.css", timeout=3) as r:
                        self.assertEqual(r.status, 200)

                    with urllib.request.urlopen(base + "/api/update/status", timeout=3) as r:
                        st = json.loads(r.read().decode("utf-8"))
                        self.assertTrue(st["has_update"])
                        self.assertEqual(st["latest_version"], "9.8.0")
                        self.assertFalse(st["dismissed"])

                    # Seed desktop session for authenticated POST mutations
                    from workbench.store import digest
                    with store.tx() as db:
                        db.execute("INSERT OR REPLACE INTO sessions VALUES(?, ?, 'u0', '桌面浏览器')", (digest("desk-tok"), 9999999999))

                    # Dismiss persists
                    req_dis = urllib.request.Request(
                        base + "/api/update/dismiss",
                        data=json.dumps({"version": "9.8.0"}).encode("utf-8"),
                        method="POST",
                        headers={"Content-Type": "application/json", "Origin": base, "Sec-Fetch-Site": "same-origin", "Cookie": "apliot=desk-tok"},
                    )
                    with urllib.request.urlopen(req_dis, timeout=3) as r:
                        st_dis = json.loads(r.read().decode("utf-8"))
                        self.assertTrue(st_dis["dismissed"])

                    # Update prefs
                    req_pref = urllib.request.Request(
                        base + "/api/update/prefs",
                        data=json.dumps({"preferred_mirror": "ghfast"}).encode("utf-8"),
                        method="POST",
                        headers={"Content-Type": "application/json", "Origin": base, "Sec-Fetch-Site": "same-origin", "Cookie": "apliot=desk-tok"},
                    )
                    with urllib.request.urlopen(req_pref, timeout=3) as r:
                        st_pref = json.loads(r.read().decode("utf-8"))
                        self.assertEqual(st_pref["prefs"]["preferred_mirror"], "ghfast")

                    # Remote non-desktop client cannot write downloads to host filesystem
                    with store.tx() as db:
                        db.execute("INSERT OR REPLACE INTO sessions VALUES(?, ?, 'u1', '手机')", (digest("mob-tok"), 9999999999))
                    req_rem = urllib.request.Request(
                        remote_base + "/api/update/download",
                        data=json.dumps({"asset_name": "Veeco-9.8.0-arm64.dmg"}).encode("utf-8"),
                        method="POST",
                        headers={"Content-Type": "application/json", "Cookie": "apliot=mob-tok"},
                    )
                    with self.assertRaises(urllib.error.HTTPError) as ctx_err:
                        urllib.request.urlopen(req_rem, timeout=3)
                    self.assertEqual(ctx_err.exception.code, 403)
                finally:
                    httpd.shutdown()
                    httpd.server_close()
                    remote_httpd.shutdown()
                    remote_httpd.server_close()


if __name__ == "__main__":
    unittest.main()
