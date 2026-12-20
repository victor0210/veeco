"""Unit tests for Veeco v0.7.0 Phase 3: Full-Screen/Window/CDP Live Stage, Pilot safety, and Cloud Relay v2."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from workbench import gateway_proxy, relay_client, remote_screen


class TestV070LiveStage(unittest.TestCase):
    def setUp(self) -> None:
        self.mgr = remote_screen.RemoteScreenManager()

    def test_start_defaults_to_fullscreen_desktop_and_switches_modes(self) -> None:
        sess = self.mgr.start_session(line_id="personal")
        self.assertEqual(sess["mode"], "desktop")
        self.assertTrue(sess["active"])
        sid = sess["session_id"]
        listed = self.mgr.list_sessions()
        self.assertEqual(len(listed), 1)
        self.assertEqual(listed[0]["session_id"], sid)

        sw = self.mgr.switch_session(sid, mode="window", window_title="Terminal", quality="hd")
        self.assertEqual(sw["mode"], "window")
        self.assertEqual(sw["quality"], "hd")
        sw_b = self.mgr.switch_session(sid, mode="browser", slot="shared")
        self.assertEqual(sw_b["mode"], "browser")
        stopped = self.mgr.stop_session(sid)
        self.assertTrue(stopped["stopped"])
        self.assertEqual(self.mgr.list_sessions(), [])

    def test_max_active_sessions_cap(self) -> None:
        from workbench.store import Problem
        sids = [self.mgr.start_session(mode="desktop")["session_id"] for _ in range(remote_screen.MAX_ACTIVE_SESSIONS)]
        with self.assertRaises(Problem) as ctx:
            self.mgr.start_session(mode="desktop")
        self.assertEqual(ctx.exception.status, 429)
        for sid in sids:
            self.mgr.stop_session(sid)

    def test_capture_frame_publishes_and_secret_type_never_echoes(self) -> None:
        sess = self.mgr.start_session(mode="desktop")
        sid = sess["session_id"]
        fake_jpeg = b"\xff\xd8\xff\xe0" + b"frame-data"
        raw = self.mgr.capture_frame(sid, capture_fn=lambda _w: fake_jpeg)
        self.assertEqual(raw, fake_jpeg)
        seen = self.mgr.list_sessions()[0]
        self.assertGreaterEqual(seen["frame_seq"], 1)

        with mock.patch.object(self.mgr, "_cua_bin", return_value=""):
            out = self.mgr.forward_input(sid, {"kind": "secret_type", "text": "super-secret-123"})
        self.assertTrue(out["ok"])
        self.assertTrue(out["secret"])
        self.assertNotIn("super-secret-123", json.dumps(out))

    def test_pilot_safety_guards_hid_idle_secure_input_and_destructive_confirm(self) -> None:
        sess = self.mgr.start_session(mode="desktop")
        sid = sess["session_id"]
        # 1) Secure input field -> paused
        r_sec = self.mgr.run_pilot_command(sid, "点击登录", secure_input=True, hid_idle_ms=5000)
        self.assertFalse(r_sec["ok"])
        self.assertEqual(r_sec["status"], "paused_secure_input")

        # 2) Physical HID active (<1200ms) -> paused
        r_hid = self.mgr.run_pilot_command(sid, "打开浏览器", secure_input=False, hid_idle_ms=400)
        self.assertFalse(r_hid["ok"])
        self.assertEqual(r_hid["status"], "paused_user_active")

        # 3) Destructive command requires confirmation
        r_dest = self.mgr.run_pilot_command(sid, "执行 rm -rf 清理目录", secure_input=False, hid_idle_ms=5000)
        self.assertFalse(r_dest["ok"])
        self.assertEqual(r_dest["status"], "confirm_required")

        # 4) Confirmed -> queued, second call hits 45s spatial anchor cache
        r_ok1 = self.mgr.run_pilot_command(sid, "点击保存按钮", secure_input=False, hid_idle_ms=5000)
        self.assertTrue(r_ok1["ok"])
        self.assertFalse(r_ok1["cache_hit"])
        r_ok2 = self.mgr.run_pilot_command(sid, "点击保存按钮", secure_input=False, hid_idle_ms=5000)
        self.assertTrue(r_ok2["ok"])
        self.assertTrue(r_ok2["cache_hit"])
        self.assertFalse(self.mgr.stop_pilot(sid)["pilot_active"])

    def test_relay_allows_live_stage_but_keeps_internal_and_legacy_blocked(self) -> None:
        self.assertFalse(relay_client.is_blocked_relay_path("/api/live-stage/preflight"))
        self.assertFalse(relay_client.is_blocked_relay_path("/api/live-stage/stream"))
        self.assertTrue(relay_client.is_blocked_relay_path("/api/remote-screen/status"))
        self.assertTrue(relay_client.is_blocked_relay_path("/api/browser/stream/shared"))
        self.assertTrue(relay_client.is_blocked_relay_path("/api/internal/secret"))
        self.assertTrue(relay_client.is_blocked_relay_path("/api/desktop/quit"))
        self.assertFalse(gateway_proxy.is_blocked_remote_path("/api/live-stage/start"))
        frame = relay_client._pack_res_binary("0123456789abcdef", b"jpeg", kind=relay_client._BIN_KIND_LIVE_FRAME)
        self.assertEqual(frame[0], 0x03)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "macOS swiftc required")
    def test_macos_screen_helper_swift_typechecks(self) -> None:
        src = Path(__file__).resolve().parent.parent / "workbench" / "macos_screen_helper.swift"
        res = subprocess.run(["swiftc", "-typecheck", str(src)], capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(res.returncode, 0, msg=res.stderr or res.stdout)

    def test_forward_input_falls_back_to_cua_on_accessibility_denied(self) -> None:
        sess = self.mgr.start_session(mode="desktop")
        sid = sess["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid]["_helper_bin"] = "/bin/echo"
        called: list[tuple[str, dict]] = []

        def fake_run(cmd, **kwargs):
            if cmd[0] == "/bin/echo":
                return subprocess.CompletedProcess(cmd, 0, stdout='{"ok":false,"error":"accessibility_permission_required"}\n', stderr="")
            if cmd[1:3] == ["call", "get_screen_size"]:
                return subprocess.CompletedProcess(cmd, 0, stdout='{"width":1728,"height":1117,"scale_factor":2.0}', stderr="")
            called.append((cmd[2], json.loads(kwargs.get("input") or "{}")))
            return subprocess.CompletedProcess(cmd, 0, stdout='{"ok":true}', stderr="")

        with mock.patch.object(self.mgr, "_cua_bin", return_value="/usr/bin/fake-cua"), \
             mock.patch("workbench.remote_screen.subprocess.run", side_effect=fake_run):
            res = self.mgr.forward_input(sid, {"kind": "click", "x": 0.5, "y": 0.5})
            self.assertTrue(res["ok"])
            self.assertEqual(res["backend"], "cua_driver")
            self.assertEqual(called[0][0], "click")
            self.assertEqual(called[0][1]["x"], 1728)
            self.assertEqual(called[0][1]["y"], 1117)
            self.assertTrue(self.mgr._sessions[sid].get("_prefer_cua_input"))
        self.mgr.stop_session(sid)

    def test_ultra_quality_profile_focus_window_and_targeted_cua_scroll(self) -> None:
        self.assertIn("ultra", remote_screen.VALID_QUALITIES)
        self.assertIn("focus_window", remote_screen.VALID_INPUT_KINDS)
        prof_default = remote_screen._quality_profile("auto")
        self.assertEqual(prof_default["fps"], 20.0)
        self.assertEqual(prof_default["max_dim"], 1344)
        self.assertAlmostEqual(prof_default["quality"], 0.60)
        prof_smooth = remote_screen._quality_profile("smooth")
        self.assertEqual(prof_smooth["max_dim"], 1080)
        self.assertAlmostEqual(prof_smooth["quality"], 0.50)
        prof_hd = remote_screen._quality_profile("hd")
        self.assertEqual(prof_hd["max_dim"], 1920)
        self.assertAlmostEqual(prof_hd["quality"], 0.80)
        prof_30 = remote_screen._quality_profile("auto", fps=30)
        self.assertEqual(prof_30["fps"], 30.0)
        prof_clamp = remote_screen._quality_profile("auto", fps=99)
        self.assertEqual(prof_clamp["fps"], 30.0)

        sess = self.mgr.start_session(mode="window", window_id="566", window_title="Feishu · 飞书", fps=20, auto_stream=False)
        sid = sess["session_id"]
        self.assertEqual(sess["fps"], 20)
        sw = self.mgr.switch_session(sid, fps=30, auto_stream=False)
        self.assertEqual(sw["fps"], 30)
        with self.mgr._lock:
            self.mgr._sessions[sid]["_helper_bin"] = "/bin/echo"
            self.mgr._sessions[sid]["_prefer_cua_input"] = True
            self.mgr._win_bounds_cache["566"] = (remote_screen.time.time(), 100.0, 50.0, 800.0, 600.0, 4242)
        called: list[tuple[str, dict]] = []

        def fake_run(cmd, **kwargs):
            if cmd[1:3] == ["call", "get_screen_size"]:
                return subprocess.CompletedProcess(cmd, 0, stdout='{"width":1728,"height":1117,"scale_factor":2.0}', stderr="")
            called.append((cmd[2], json.loads(kwargs.get("input") or "{}")))
            return subprocess.CompletedProcess(cmd, 0, stdout='{"ok":true}', stderr="")

        with mock.patch.object(self.mgr, "_cua_bin", return_value="/usr/bin/fake-cua"), \
             mock.patch("workbench.remote_screen.subprocess.run", side_effect=fake_run):
            res_f = self.mgr.forward_input(sid, {"kind": "focus_window"})
            self.assertTrue(res_f["ok"])
            self.assertEqual(called[-1], ("bring_to_front", {"pid": 4242, "window_id": 566}))

            res_s = self.mgr.forward_input(sid, {"kind": "scroll", "dx": 40, "dy": -120, "x": 0.5, "y": 0.5})
            self.assertTrue(res_s["ok"])
            # 2D scroll fires dominant vertical axis first, then horizontal axis at the exact window midpoint.
            self.assertEqual(called[-2][0], "scroll")
            self.assertEqual(called[-2][1]["x"], 1000)
            self.assertEqual(called[-2][1]["y"], 700)
            self.assertEqual(called[-2][1]["direction"], "down")
            self.assertEqual(called[-1][0], "scroll")
            self.assertEqual(called[-1][1]["direction"], "left")
        self.mgr.stop_session(sid)

    def test_pilot_engine_discovery_and_risk_confirmation_gate(self) -> None:
        from workbench import agents, providers
        fake_prov_dict = {
            "enabled_cli_agents": ["codex", "claude"],
            "default_engine": {"agent": "codex"},
            "items": [],
        }
        fake_caps = {"supported": ["antigravity", "codex", "claude"], "driver": {"available": True}}
        with mock.patch.object(agents, "computer_use_capabilities", return_value=fake_caps), \
             mock.patch.object(providers, "list_providers", return_value=fake_prov_dict):
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                eng = remote_screen.resolve_pilot_engine(Path(td))
                self.assertTrue(eng["ready"])
                self.assertEqual(eng["kind"], "cli")
                self.assertEqual(eng["id"], "codex")
                self.assertEqual(eng["label"], "Codex")

        sess = self.mgr.start_session(mode="desktop", auto_stream=False)
        sid = sess["session_id"]
        # Normal reversible command proceeds directly
        r_open = self.mgr.run_pilot_command(sid, "打开我的飞书", secure_input=False, hid_idle_ms=5000)
        self.assertTrue(r_open["ok"])
        # Destructive / irreversible / outbound-send commands require secondary confirmation
        for bad_cmd in ("删除我的旧项目", "帮我删掉桌面的文件", "git reset --hard HEAD~1", "给老板发邮件说我明天请假"):
            r_bad = self.mgr.run_pilot_command(sid, bad_cmd, secure_input=False, hid_idle_ms=5000)
            self.assertFalse(r_bad["ok"], msg=bad_cmd)
            self.assertEqual(r_bad["status"], "confirm_required", msg=bad_cmd)
        # Confirmed bypasses gate
        r_conf = self.mgr.run_pilot_command(sid, "删除我的旧项目", confirmed=True, secure_input=False, hid_idle_ms=5000)
        self.assertTrue(r_conf["ok"])
        # get_pilot_status exposes active window_id/window_title for iOS auto-follow sync
        pst = self.mgr.get_pilot_status(sid)
        self.assertIn("window_id", pst)
        self.assertIn("window_title", pst)
        # Respect disabled CLIs and prefer ready API provider over disabled CLI
        with mock.patch.object(agents, "computer_use_capabilities", return_value=fake_caps), \
             mock.patch.object(providers, "list_providers", return_value={
                 "enabled_cli_agents": [],
                 "default_engine": {},
                 "items": [{"id": "openai", "label": "OpenAI", "enabled": True, "ready": True}],
             }):
            import tempfile
            with tempfile.TemporaryDirectory() as td:
                eng_p = remote_screen.resolve_pilot_engine(Path(td))
                self.assertTrue(eng_p["ready"])
                self.assertEqual(eng_p["kind"], "provider")
                self.assertEqual(eng_p["id"], "openai")
        self.mgr.stop_session(sid)

    def test_http_live_stage_routes_no_unbound_local_error(self) -> None:
        import struct
        import tempfile
        import threading
        import urllib.request
        from workbench import server as srv_mod
        from workbench.store import Store, digest, now

        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            token = "tok-livestage-e2e-test-123456"
            with st.tx() as db:
                db.execute(
                    "INSERT INTO sessions(id, token, name, until) VALUES(?,?,?,?)",
                    ("s1", digest(token), "手机测试", now() + 3600),
                )
            httpd = srv_mod.ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.handler(st, secure=False, local_desktop=False))
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            orig_mgr = remote_screen.MANAGER
            try:
                base = f"http://127.0.0.1:{port}"
                hdrs = {"Cookie": f"apliot={token}", "Content-Type": "application/json"}

                req = urllib.request.Request(
                    f"{base}/api/live-stage/start",
                    data=json.dumps({"mode": "desktop", "keep_awake": False}).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    sid = json.loads(r.read().decode())["session"]["session_id"]

                fake_jpg = b"\xff\xd8\xff\xe0hello-jpeg"
                orig_mgr.publish_frame(sid, fake_jpg, mime="image/jpeg")

                # Query-param frame route (previously crashed with UnboundLocalError on `parsed`)
                req_f = urllib.request.Request(f"{base}/api/live-stage/frame?session_id={sid}", headers={"Cookie": f"apliot={token}"})
                with urllib.request.urlopen(req_f, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(r.read(), fake_jpg)

                # Query-param pilot status route (previously crashed with UnboundLocalError on `parsed`)
                req_p = urllib.request.Request(f"{base}/api/live-stage/pilot?session_id={sid}", headers={"Cookie": f"apliot={token}"})
                with urllib.request.urlopen(req_p, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(json.loads(r.read().decode())["ok"])

                # Binary stream route (previously crashed with UnboundLocalError on `parsed`)
                req_s = urllib.request.Request(f"{base}/api/live-stage/stream?session_id={sid}&format=bin", headers={"Cookie": f"apliot={token}"})
                with urllib.request.urlopen(req_s, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    hdr = r.read(4)
                    (flen,) = struct.unpack(">I", hdr)
                    self.assertEqual(r.read(flen), fake_jpg)

                req_stop = urllib.request.Request(
                    f"{base}/api/live-stage/stop",
                    data=json.dumps({"session_id": sid}).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with urllib.request.urlopen(req_stop, timeout=5) as r:
                    self.assertEqual(r.status, 200)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_latest_frame_slot_drops_stale_frames(self) -> None:
        slot = relay_client._LatestFrameSlot()
        slot.put(b"frame-1")
        slot.put(b"frame-2")
        slot.put(b"frame-3")
        self.assertEqual(slot.dropped, 2)
        self.assertEqual(slot.get(timeout=0.1), b"frame-3")
        slot.close()
        self.assertTrue(slot.closed)
        self.assertIsNone(slot.get(timeout=0.05))

    def test_input_loop_reuses_persistent_helper_and_falls_back_on_error(self) -> None:
        sess = self.mgr.start_session(mode="desktop", auto_stream=False)
        sid = sess["session_id"]
        with mock.patch("workbench.remote_screen.subprocess.Popen", side_effect=OSError("no exec")):
            res = self.mgr._send_via_input_loop(sid, "/nonexistent/helper", {"kind": "scroll", "dy": -10})
            self.assertIsNone(res)
        self.mgr.stop_session(sid)

        # Verify `forward_input` prefers `_send_via_input_loop` fast path when available.
        sess2 = self.mgr.start_session(mode="desktop", auto_stream=False)
        sid2 = sess2["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid2]["_helper_bin"] = "/bin/echo"
        with mock.patch.object(self.mgr, "_send_via_input_loop", return_value={"ok": True, "kind": "scroll", "fast": True}) as m_loop, \
             mock.patch("workbench.remote_screen.subprocess.run") as m_run:
            out = self.mgr.forward_input(sid2, {"kind": "scroll", "dy": -40})
            self.assertTrue(out["ok"])
            self.assertTrue(out.get("fast"))
            m_loop.assert_called_once()
            m_run.assert_not_called()
        self.mgr.stop_session(sid2)


if __name__ == "__main__":
    unittest.main()
