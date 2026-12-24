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
                with urllib.request.urlopen(req, timeout=20) as r:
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

    def test_filter_capturable_windows_and_pick_frontmost(self) -> None:
        raw_windows = [
            {"id": "15760", "pid": "7811", "owner": "Cua Driver", "title": "Cua Driver"},
            {"id": "10", "pid": "99", "owner": "Window Server", "title": "Menubar"},
            {"id": "20", "pid": "100", "owner": "Dock", "title": "Dock"},
            {"id": "566", "pid": "7426", "owner": "Feishu", "title": "Feishu · 飞书"},
            {"id": "9001", "pid": "8888", "owner": "Google Chrome", "title": "Google Chrome · New Tab"},
        ]
        filtered = remote_screen._filter_capturable_windows(raw_windows)
        owners = [w["owner"] for w in filtered]
        self.assertEqual(owners, ["Feishu", "Google Chrome"])

        # Prefer frontmost_pid match over z-order index 0
        picked = remote_screen._pick_frontmost_window({"frontmost_pid": 8888, "windows": raw_windows})
        self.assertIsNotNone(picked)
        assert picked is not None
        self.assertEqual(picked["id"], "9001")
        self.assertEqual(picked["owner"], "Google Chrome")

        # Falls back to first capturable window when frontmost_pid is absent/overlay
        picked_fb = remote_screen._pick_frontmost_window({"frontmost_pid": 7811, "windows": raw_windows})
        self.assertIsNotNone(picked_fb)
        assert picked_fb is not None
        self.assertEqual(picked_fb["id"], "566")

    def test_auto_follow_skips_cua_driver_and_switches_from_browser(self) -> None:
        sess = self.mgr.start_session(mode="window", window_id="566", window_title="Feishu · 飞书", auto_stream=False)
        sid = sess["session_id"]
        before_pf = {
            "frontmost_pid": 7426,
            "windows": [{"id": "566", "pid": "7426", "owner": "Feishu", "title": "Feishu · 飞书"}],
        }
        after_pf = {
            "frontmost_pid": 8888,
            "windows": [
                {"id": "15760", "pid": "7811", "owner": "Cua Driver", "title": "Cua Driver"},
                {"id": "9001", "pid": "8888", "owner": "Google Chrome", "title": "Google Chrome · 新标签页"},
                {"id": "566", "pid": "7426", "owner": "Feishu", "title": "Feishu · 飞书"},
            ],
        }
        with mock.patch.object(self.mgr, "_query_helper_preflight", return_value=after_pf), \
             mock.patch.object(self.mgr, "_focus_session_window_sync"), \
             mock.patch.object(self.mgr, "_focus_session_window_async"):
            self.mgr._auto_follow_frontmost_window(sid, "/bin/echo", prev_mode="window", prev_win_id="566", before_pf=before_pf)
        cur = self.mgr.get_pilot_status(sid)
        self.assertEqual(cur["mode"], "window")
        self.assertEqual(cur["window_id"], "9001")
        self.assertIn("Google Chrome", cur["window_title"])

        # From isolated browser mode, opening desktop Chrome switches session to Chrome window
        self.mgr.switch_session(sid, mode="browser", window_id="", window_title="", auto_stream=False)
        with mock.patch.object(self.mgr, "_query_helper_preflight", return_value=after_pf), \
             mock.patch.object(self.mgr, "_focus_session_window_sync"), \
             mock.patch.object(self.mgr, "_focus_session_window_async"):
            self.mgr._auto_follow_frontmost_window(sid, "/bin/echo", prev_mode="browser", prev_win_id="", before_pf=before_pf)
        cur2 = self.mgr.get_pilot_status(sid)
        self.assertEqual(cur2["mode"], "window")
        self.assertEqual(cur2["window_id"], "9001")
        self.mgr.stop_session(sid)

    def test_brain1_fast_router_actions_confirm_interrupt_and_fallback(self) -> None:
        sess = self.mgr.start_session(mode="window", window_id="566", window_title="Feishu · 飞书", auto_stream=False)
        sid = sess["session_id"]
        fake_eng = {"ready": True, "kind": "cli", "id": "antigravity", "label": "Antigravity", "pinned": False}

        # 1) fast_actions executes open_app + scroll without waking Brain 2
        self.mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "run_token": 3001}
        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value=fake_eng), \
             mock.patch.object(self.mgr, "_query_helper_preflight", return_value={"frontmost_pid": 7426, "windows": []}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value={
                 "route": "fast_actions",
                 "summary": "已打开 Google Chrome",
                 "confirm_reason": "",
                 "actions": [{"op": "open_app", "app": "Google Chrome"}],
             }), \
             mock.patch("workbench.remote_screen.subprocess.run", return_value=subprocess.CompletedProcess(["open"], 0, "", "")) as m_open, \
             mock.patch("workbench.agents.run_agent") as m_brain2:
            self.mgr._run_pilot_worker(sid, "打开浏览器", 3001, "", confirmed=False, preferred_engine="", line_id="personal")
            m_open.assert_called_once_with(["open", "-a", "Google Chrome"], capture_output=True, text=True, timeout=5, check=False)
            m_brain2.assert_not_called()
            self.assertEqual(self.mgr.get_pilot_status(sid)["pilot"]["status"], "done")

        # 2) interrupt_stop stops cleanly without waking Brain 2
        self.mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "run_token": 3002}
        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value=fake_eng), \
             mock.patch.object(self.mgr, "_query_helper_preflight", return_value={"frontmost_pid": 7426, "windows": []}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value={
                 "route": "interrupt_stop",
                 "summary": "已中止当前操作",
                 "confirm_reason": "",
                 "actions": [],
             }), \
             mock.patch("workbench.agents.run_agent") as m_brain2:
            self.mgr._run_pilot_worker(sid, "停下", 3002, "", confirmed=False, barge_in=True, preferred_engine="", line_id="personal")
            m_brain2.assert_not_called()
            self.assertEqual(self.mgr.get_pilot_status(sid)["pilot"]["status"], "stopped")

        # 3) confirm_required sets confirmation prompt without waking Brain 2
        self.mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "run_token": 3003}
        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value=fake_eng), \
             mock.patch.object(self.mgr, "_query_helper_preflight", return_value={"frontmost_pid": 7426, "windows": []}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value={
                 "route": "confirm_required",
                 "summary": "",
                 "confirm_reason": "将删除文件，请确认",
                 "actions": [],
             }), \
             mock.patch("workbench.agents.run_agent") as m_brain2:
            self.mgr._run_pilot_worker(sid, "删掉临时目录", 3003, "", confirmed=False, preferred_engine="", line_id="personal")
            m_brain2.assert_not_called()
            self.assertEqual(self.mgr.get_pilot_status(sid)["pilot"]["status"], "confirm_required")

        # 4) blocked destructive hotkey (cmd+q) is rejected when unconfirmed
        ok_q, _ = self.mgr._execute_fast_actions(
            sid,
            [{"op": "hotkey", "modifiers": ["cmd"], "key": "q"}],
            windows=[],
            confirmed=False,
        )
        self.assertFalse(ok_q)

        # 5) invalid JSON / full_agent falls back to Brain 2
        self.assertIsNone(remote_screen._extract_json_object("not json at all"))
        self.assertEqual(
            remote_screen._extract_json_object('```json\n{"route":"fast_actions","actions":[]}\n```')["route"],
            "fast_actions",
        )
        self.mgr._pilots[sid] = {"active": True, "status": "running", "summary": "", "run_token": 3004}
        with mock.patch.object(remote_screen, "resolve_pilot_engine", return_value=fake_eng), \
             mock.patch.object(self.mgr, "_query_helper_preflight", return_value={"frontmost_pid": 7426, "windows": []}), \
             mock.patch.object(remote_screen, "_run_pilot_fast_router", return_value={"route": "full_agent", "summary": "", "confirm_reason": "", "actions": []}), \
             mock.patch("workbench.agents.run_agent", return_value={"output": "已完成多步操作"}) as m_brain2:
            self.mgr._run_pilot_worker(sid, "帮我对比两个网页", 3004, "", confirmed=False, preferred_engine="", line_id="personal")
            m_brain2.assert_called_once()
            self.assertEqual(self.mgr.get_pilot_status(sid)["pilot"]["status"], "done")
        self.mgr.stop_session(sid)

    def test_h264_gop_ring_keyframe_and_bitrate_control(self) -> None:
        import io
        import tempfile
        import threading
        import urllib.request
        from workbench import server as srv_mod
        from workbench.store import Store, digest, now

        def mk_v264(seq: int, is_key: bool, body: bytes = b"nalu") -> bytes:
            flags = 0x03 if is_key else 0x00
            return b"V264" + bytes([flags, (seq >> 16) & 0xFF, (seq >> 8) & 0xFF, seq & 0xFF]) + body

        sess = self.mgr.start_session(mode="desktop", codec="h264", quality="auto", auto_stream=False)
        sid = sess["session_id"]
        self.assertEqual(sess["codec"], "h264")
        fake_stdin = io.BytesIO()

        class FakeProc:
            def __init__(self, st):
                self.stdin = st
                self.stdout = None
                self.stderr = None

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

        # Seed a GOP ring: keyframe #1 + P-frame #2 + P-frame #3
        p1 = mk_v264(1, True, b"idr-1")
        p2 = mk_v264(2, False, b"p-2")
        p3 = mk_v264(3, False, b"p-3")
        with self.mgr._cond:
            s = self.mgr._sessions[sid]
            s["_stream_proc"] = FakeProc(fake_stdin)
            s["last_frame_mime"] = "video/h264"
            s["last_frame_bytes"] = p3
            s["last_keyframe_bytes"] = p1
            s["last_keyframe_seq"] = 1
            s["frame_seq"] = 3
            s["_h264_ring"].extend([(1, p1, True), (2, p2, False), (3, p3, False)])

        # Initial stream frame MUST return IDR keyframe (never orphan P-frame)
        k_seq, k_bytes, k_mime = self.mgr.get_initial_stream_frame(sid)
        self.assertEqual(k_seq, 1)
        self.assertEqual(k_bytes, p1)
        self.assertEqual(k_mime, "video/h264")

        # Subsequent P-frames arrive in order
        end_seq, p_frames, p_mime = self.mgr.wait_next_stream_frames(sid, after_seq=1, timeout=0.2)
        self.assertEqual(end_seq, 3)
        self.assertEqual(p_frames, [p2, p3])
        self.assertEqual(p_mime, "video/h264")

        # Gap after keyframe reset delivers new GOP starting at keyframe
        p10 = mk_v264(10, True, b"idr-10")
        p11 = mk_v264(11, False, b"p-11")
        with self.mgr._cond:
            s = self.mgr._sessions[sid]
            s["_h264_ring"].clear()
            s["_h264_ring"].extend([(10, p10, True), (11, p11, False)])
            s["last_keyframe_bytes"] = p10
            s["last_keyframe_seq"] = 10
            s["frame_seq"] = 11
        g_seq, g_frames, _ = self.mgr.wait_next_stream_frames(sid, after_seq=3, timeout=0.2)
        self.assertEqual(g_seq, 11)
        self.assertEqual(g_frames, [p10, p11])

        # Stdin control commands: K\n and B <kbps>\n
        self.assertTrue(self.mgr.request_keyframe(sid, min_interval=0.0))
        self.assertTrue(self.mgr.set_stream_bitrate(sid, 1200))
        self.assertEqual(fake_stdin.getvalue(), b"K\nB 1200\n")
        self.mgr.stop_session(sid)

        # HTTP POST /api/live-stage/keyframe returns 200 ok
        with tempfile.TemporaryDirectory() as td:
            st = Store(Path(td))
            token = "tok-h264-keyframe-test-123456"
            with st.tx() as db:
                db.execute(
                    "INSERT INTO sessions(id, token, name, until) VALUES(?,?,?,?)",
                    ("s1", digest(token), "手机测试", now() + 3600),
                )
            httpd = srv_mod.ThreadingHTTPServer(("127.0.0.1", 0), srv_mod.handler(st, secure=False, local_desktop=False))
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                hdrs = {"Cookie": f"apliot={token}", "Content-Type": "application/json"}
                req = urllib.request.Request(
                    f"{base}/api/live-stage/start",
                    data=json.dumps({"mode": "desktop", "codec": "h264", "keep_awake": False}).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=20) as r:
                    body = json.loads(r.read().decode())
                    self.assertEqual(body["session"]["codec"], "h264")
                    hs_sid = body["session"]["session_id"]
                req_k = urllib.request.Request(
                    f"{base}/api/live-stage/keyframe",
                    data=json.dumps({"session_id": hs_sid, "bitrate_kbps": 900}).encode(),
                    headers=hdrs,
                    method="POST",
                )
                with urllib.request.urlopen(req_k, timeout=5) as r:
                    self.assertEqual(r.status, 200)
                    self.assertTrue(json.loads(r.read().decode())["ok"])
                remote_screen.MANAGER.stop_session(hs_sid)
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_relay_h264_mailbox_and_control_priority(self) -> None:
        import struct
        overflow_hits: list[int] = []

        def wrap_v264(seq: int, is_key: bool) -> bytes:
            pkt = b"V264" + bytes([0x03 if is_key else 0x00, (seq >> 16) & 0xFF, (seq >> 8) & 0xFF, seq & 0xFF]) + b"data"
            return struct.pack(">I", len(pkt)) + pkt

        mb = relay_client._H264FrameMailbox(max_frames=4, on_overflow=lambda: overflow_hits.append(1))
        k1 = wrap_v264(1, True)
        p2 = wrap_v264(2, False)
        p3 = wrap_v264(3, False)
        p4 = wrap_v264(4, False)
        p5 = wrap_v264(5, False)
        p6 = wrap_v264(6, False)
        k7 = wrap_v264(7, True)

        # Preserves ordered P-frames within GOP
        mb.put(k1)
        mb.put(p2)
        mb.put(p3)
        self.assertEqual(mb.get(timeout=0.05), k1)
        self.assertEqual(mb.get(timeout=0.05), p2)
        self.assertEqual(mb.get(timeout=0.05), p3)

        # Overflow drops orphan P-frames and triggers keyframe callback
        for p in (k1, p2, p3, p4, p5):
            mb.put(p)
        self.assertEqual(overflow_hits, [1])
        # Further orphan P-frame is dropped until new keyframe arrives
        mb.put(p6)
        self.assertIsNone(mb.get(timeout=0.02))
        # New IDR keyframe unlocks mailbox cleanly
        mb.put(k7)
        self.assertEqual(mb.get(timeout=0.05), k7)

        # JPEG frames still behave as 1-slot Latest-Frame-Wins
        j1 = struct.pack(">I", 6) + b"\xff\xd8\xff\xe011"
        j2 = struct.pack(">I", 6) + b"\xff\xd8\xff\xe022"
        mb.put(j1)
        mb.put(j2)
        self.assertEqual(mb.get(timeout=0.05), j2)
        mb.close()

        # Verify _StdlibWSClient exposes control-priority waiter counter
        ws = relay_client._StdlibWSClient("wss://example.com/_relay/connect")
        self.assertEqual(ws._ctrl_waiters, 0)
        self.assertTrue(hasattr(ws, "_send_cond"))

    def test_hot_switch_sends_stdin_command_and_single_stream_guard(self) -> None:
        import io
        fake_stdin = io.BytesIO()

        class FakeProc:
            def __init__(self, st):
                self.stdin = st
                self.stdout = None
                self.stderr = None

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

        s1 = self.mgr.start_session(mode="desktop", codec="h264", quality="auto", fps=20, auto_stream=False)
        sid1 = s1["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid1]["_stream_proc"] = FakeProc(fake_stdin)
            self.mgr._sessions[sid1]["_helper_bin"] = "/bin/echo"

        # Hot-switch desktop -> window -> desktop writes "S ..." WITHOUT respawning subprocess.Popen
        with mock.patch.object(self.mgr, "_focus_session_window_sync"), \
             mock.patch("workbench.remote_screen.subprocess.Popen") as m_popen:
            self.mgr.switch_session(sid1, mode="window", window_id="949", window_title="WeChat · Weixin", auto_stream=True)
            self.mgr.switch_session(sid1, mode="desktop", window_id="", window_title="", auto_stream=True)
            m_popen.assert_not_called()

        written = fake_stdin.getvalue().decode("ascii")
        self.assertIn("S window 0 949 1440 20.0 2200 0.6\n", written)
        self.assertIn("S desktop 0 0 1440 20.0 2200 0.6\n", written)

        # Stream client refcount tracking
        self.mgr.register_stream_client(sid1)
        self.mgr.register_stream_client(sid1)
        self.assertEqual(self.mgr._sessions[sid1]["_stream_clients"], 2)
        self.mgr.unregister_stream_client(sid1, idle_grace_sec=10.0)
        self.assertEqual(self.mgr._sessions[sid1]["_stream_clients"], 1)

        # replace_session_id atomically removes the old session
        s2 = self.mgr.start_session(mode="desktop", codec="h264", replace_session_id=sid1, auto_stream=False)
        sid2 = s2["session_id"]
        ids = [x["session_id"] for x in self.mgr.list_sessions()]
        self.assertNotIn(sid1, ids)
        self.assertIn(sid2, ids)
        self.mgr.stop_session(sid2)

    def test_screen_rate_controller_aimd_and_policy(self) -> None:
        from workbench.store import Problem

        rc = remote_screen.ScreenRateController(2200, 20, min_bitrate_kbps=280, min_fps=4)
        self.assertEqual(rc.snapshot()["state"], "steady")
        # Single slow send does not trigger step-down yet
        self.assertIsNone(rc.record_send(210.0, now=1.0))
        # Second slow send triggers multiplicative step-down
        adj1 = rc.record_send(220.0, now=2.0)
        self.assertIsNotNone(adj1)
        assert adj1 is not None
        self.assertEqual(adj1["reason"], "congestion")
        self.assertLess(adj1["bitrate_kbps"], 2200)
        self.assertLess(adj1["fps"], 20)
        self.assertEqual(rc.snapshot()["state"], "throttled")

        # Overflow forces IDR and increments dropped_frames
        adj_ov = rc.record_send(500.0, overflow=True, now=3.0)
        self.assertIsNotNone(adj_ov)
        assert adj_ov is not None
        self.assertTrue(adj_ov["force_idr"])
        self.assertEqual(adj_ov["reason"], "overflow")
        self.assertGreaterEqual(rc.snapshot()["dropped_frames"], 1)

        # Floor clamping
        for i in range(10):
            rc.record_send(500.0, overflow=True, now=4.0 + i)
        self.assertGreaterEqual(rc.snapshot()["bitrate_kbps"], 280)
        self.assertGreaterEqual(rc.snapshot()["fps"], 4)

        # Smooth deliveries step bitrate/fps back up
        rec_adj = None
        for i in range(20):
            r = rc.record_send(25.0, now=20.0 + i * 0.2)
            if r is not None:
                rec_adj = r
        self.assertIsNotNone(rec_adj)
        assert rec_adj is not None
        self.assertEqual(rec_adj["reason"], "recovery")

        # Privacy policy enforcement & local_yield passthrough (default off to avoid false blocks)
        s = self.mgr.start_session(mode="desktop", codec="h264", fps=20, auto_stream=False)
        sid = s["session_id"]
        captured_payloads: list[dict] = []
        self.mgr.forward_input(sid, {"kind": "click", "x": 0.5, "y": 0.5}, driver_fn=lambda k, p: (captured_payloads.append(p) or {"ok": True}))
        self.assertFalse(captured_payloads[-1]["local_yield_enabled"])
        self.mgr.set_policy(local_yield=True)
        self.mgr.forward_input(sid, {"kind": "click", "x": 0.5, "y": 0.5}, driver_fn=lambda k, p: (captured_payloads.append(p) or {"ok": True}))
        self.assertTrue(captured_payloads[-1]["local_yield_enabled"])

        # allow_control=False blocks input and pilot while keeping stream alive
        self.mgr.set_policy(allow_control=False, local_yield=False)
        inp_res = self.mgr.forward_input(sid, {"kind": "click", "x": 0.5, "y": 0.5}, driver_fn=lambda k, p: {"ok": True})
        self.assertFalse(inp_res["ok"])
        self.assertEqual(inp_res["error"], "remote_control_paused")
        pil_res = self.mgr.run_pilot_command(sid, "打开微信", hid_idle_ms=5000, secure_input=False)
        self.assertFalse(pil_res["ok"])
        self.assertEqual(pil_res["status"], "paused_policy")
        st = self.mgr.get_pilot_status(sid)
        self.assertFalse(st["policy"]["allow_control"])
        self.assertIn("rate", st)
        self.assertEqual(self.mgr.get_active_summary()["active_count"], 1)

        # allow_view=False terminates active sessions and rejects new ones
        self.mgr.set_policy(allow_view=False)
        self.assertEqual(self.mgr.get_active_summary()["active_count"], 0)
        with self.assertRaises(Problem) as ctx:
            self.mgr.start_session(mode="desktop", auto_stream=False)
        self.assertEqual(ctx.exception.status, 403)
        self.mgr.set_policy(allow_view=True, allow_control=True, local_yield=False)

    def test_set_stream_fps_writes_F_command(self) -> None:
        import io

        buf = io.BytesIO()

        class FakeProc:
            def __init__(self, stdin_buf):
                self.stdin = stdin_buf
                self.stdout = None
                self.stderr = None

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

        s = self.mgr.start_session(mode="desktop", codec="h264", fps=20, auto_stream=False)
        sid = s["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid]["_stream_proc"] = FakeProc(buf)
        self.assertTrue(self.mgr.set_stream_fps(sid, 12))
        self.assertEqual(buf.getvalue().decode("ascii"), "F 12\n")
        self.mgr.stop_session(sid)

    def test_v264_seq_lag_tracking_and_aimd_step_down(self) -> None:
        rc = remote_screen.ScreenRateController(2200, 20, min_bitrate_kbps=280, min_fps=4)
        # Small lag allows recovery; lag >= 10 steps down; lag >= 20 forces IDR
        self.assertIsNone(rc.record_client_telemetry(rtt_ms=80, dropped=0, lag_frames=2, now=1.0))
        adj_lag = rc.record_client_telemetry(rtt_ms=80, dropped=0, lag_frames=12, now=2.5)
        self.assertIsNotNone(adj_lag)
        assert adj_lag is not None
        self.assertEqual(adj_lag["reason"], "client_lag")
        self.assertFalse(adj_lag["force_idr"])
        self.assertEqual(rc.snapshot()["last_lag_frames"], 12)

        adj_idr = rc.record_client_telemetry(rtt_ms=80, dropped=0, lag_frames=24, now=4.0)
        self.assertIsNotNone(adj_idr)
        assert adj_idr is not None
        self.assertTrue(adj_idr["force_idr"])
        self.assertEqual(adj_idr["reason"], "client_lag")

        # Wraparound 24-bit modular lag computation on RemoteScreenManager
        s = self.mgr.start_session(mode="desktop", codec="h264", fps=20, auto_stream=False)
        sid = s["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid]["last_v264_seq"] = 5
        self.mgr.report_client_telemetry(sid, rtt_ms=90, dropped=0, client_v264_seq=0xFFFFF5)
        st = self.mgr.get_pilot_status(sid)
        self.assertEqual(st["server_v264_seq"], 5)
        self.assertEqual(st["lag_frames"], 16)
        self.mgr.stop_session(sid)

    def test_pilot_local_yield_default_off_avoids_false_hid_pause(self) -> None:
        from unittest.mock import patch

        s = self.mgr.start_session(mode="desktop", codec="h264", fps=20, auto_stream=False)
        sid = s["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid]["_helper_bin"] = __file__
            self.mgr._sessions[sid]["_last_synthetic_ts"] = 0.0
        try:
            self.assertFalse(self.mgr.get_policy()["local_yield"])
            with patch.object(self.mgr, "_query_helper_guard", return_value=(80, False)):
                # Default local_yield=False: live guard returning recent HID event must NOT pause Pilot
                r_default = self.mgr.run_pilot_command(sid, "打开浏览器", hid_idle_ms=None, async_execute=False)
                self.assertNotEqual(r_default.get("status"), "paused_user_active")
                self.assertTrue(r_default.get("ok"))

                # Explicit caller/test hid_idle_ms guard still enforces paused_user_active
                r_explicit = self.mgr.run_pilot_command(sid, "打开浏览器", secure_input=False, hid_idle_ms=400, async_execute=False)
                self.assertFalse(r_explicit.get("ok"))
                self.assertEqual(r_explicit.get("status"), "paused_user_active")

                # Opt-in local_yield=True restores HID idle yield on stale synthetic ts
                self.mgr.set_policy(local_yield=True)
                r_yield = self.mgr.run_pilot_command(sid, "打开浏览器", hid_idle_ms=None, async_execute=False)
                self.assertFalse(r_yield.get("ok"))
                self.assertEqual(r_yield.get("status"), "paused_user_active")
        finally:
            self.mgr.set_policy(allow_view=True, allow_control=True, local_yield=False)
            self.mgr.stop_session(sid)

    def test_pilot_physical_esc_emergency_stop(self) -> None:
        from unittest.mock import patch

        s = self.mgr.start_session(mode="desktop", codec="h264", fps=20, auto_stream=False)
        sid = s["session_id"]
        run_token = 9001
        with self.mgr._lock:
            self.mgr._sessions[sid]["_helper_bin"] = __file__
            self.mgr._pilots[sid] = {
                "active": True,
                "status": "running",
                "summary": "running",
                "instruction": "打开浏览器",
                "run_token": run_token,
            }
        hid_seq = [
            {"hid_idle_ms": 5000, "physical_idle_ms": 5000, "tap_active": True, "physical_esc_ts": 0.0, "physical_esc_count": 1, "secure_input": False},
            {"hid_idle_ms": 50, "physical_idle_ms": 50, "tap_active": True, "physical_esc_ts": 10.0, "physical_esc_count": 2, "secure_input": False},
        ]
        try:
            self.assertFalse(self.mgr.get_policy()["local_yield"])
            with (
                patch.object(self.mgr, "_query_session_hid_state", side_effect=hid_seq),
                patch.object(self.mgr, "_query_helper_preflight", return_value={"windows": []}),
                patch.object(remote_screen, "resolve_pilot_engine", return_value={"ready": True, "id": "mock", "label": "Mock", "kind": "model", "provider_cfg": {}}),
                patch.object(remote_screen, "_run_pilot_fast_router", return_value=None),
                patch("workbench.cua.run_provider_computer_use", side_effect=lambda *args, **kwargs: (self.assertFalse(args[3]()), {"error": "cancelled"})[1]),
            ):
                self.mgr._run_pilot_worker(sid, "打开浏览器", run_token, "")
            st = self.mgr.get_pilot_status(sid)["pilot"]
            self.assertFalse(st["active"])
            self.assertEqual(st["status"], "stopped_physical_esc")
            self.assertIn("Esc", st["summary"])
        finally:
            self.mgr.stop_session(sid)

    def test_pilot_physical_tap_distinguishes_synthetic_from_real_input(self) -> None:
        from unittest.mock import patch

        s = self.mgr.start_session(mode="desktop", codec="h264", fps=20, auto_stream=False)
        sid = s["session_id"]
        with self.mgr._lock:
            self.mgr._sessions[sid]["_helper_bin"] = __file__
            self.mgr._sessions[sid]["_last_synthetic_ts"] = 0.0
        try:
            self.mgr.set_policy(local_yield=True)
            # Synthetic event lowered global hid_idle_ms to 40ms, but tap says physical_idle_ms is huge -> must NOT pause
            with patch.object(
                self.mgr,
                "_query_session_hid_state",
                return_value={
                    "hid_idle_ms": 40,
                    "physical_idle_ms": 999999,
                    "tap_active": True,
                    "physical_esc_ts": 0.0,
                    "physical_esc_count": 0,
                    "secure_input": False,
                },
            ):
                r_syn = self.mgr.run_pilot_command(sid, "打开浏览器", hid_idle_ms=None, async_execute=False)
                self.assertTrue(r_syn.get("ok"))
                self.assertNotEqual(r_syn.get("status"), "paused_user_active")

            # Real physical HID event lowered physical_idle_ms to 100ms -> MUST pause
            with patch.object(
                self.mgr,
                "_query_session_hid_state",
                return_value={
                    "hid_idle_ms": 100,
                    "physical_idle_ms": 100,
                    "tap_active": True,
                    "physical_esc_ts": 0.0,
                    "physical_esc_count": 0,
                    "secure_input": False,
                },
            ):
                r_phys = self.mgr.run_pilot_command(sid, "打开浏览器", hid_idle_ms=None, async_execute=False)
                self.assertFalse(r_phys.get("ok"))
                self.assertEqual(r_phys.get("status"), "paused_user_active")
        finally:
            self.mgr.set_policy(allow_view=True, allow_control=True, local_yield=False)
            self.mgr.stop_session(sid)

    def test_swift_helper_tier1_hid_markers_present(self) -> None:
        from pathlib import Path

        src = Path(remote_screen._HELPER_SRC).read_text(encoding="utf-8")
        for token in (
            "VEECO_SYNTHETIC_EVENT_TAG",
            "postSyntheticEvent",
            "PhysicalHidMonitor",
            "eventSourceUnixProcessID",
            "releaseAllModifiersAndButtons",
            "hid_status",
        ):
            self.assertIn(token, src)


if __name__ == "__main__":
    unittest.main()
