import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import agents, browser_pool
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


class BrowserPoolTests(unittest.TestCase):
    def test_slot_registry_fast_summary_and_agent_authorization(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(
                os.environ,
                {"APLIOT_BROWSER_POOL_DIR": tmp, "APLIOT_EXEC_MODE": "full"},
                clear=False,
            ):
                s1 = browser_pool.slot_spec("codex", create_custom=False)
                self.assertEqual(s1["port"], 9302)
                self.assertEqual(s1["cdp_url"], "http://127.0.0.1:9302")

                c1 = browser_pool.slot_spec("crm-qa", create_custom=True)
                self.assertEqual(c1["port"], 9305)
                c2 = browser_pool.slot_spec("crm-qa", create_custom=False)
                self.assertEqual(c2["port"], 9305)

                with self.assertRaises(ValueError):
                    browser_pool.slot_spec("../bad", create_custom=True)

                summary = browser_pool.fast_slots_summary()
                self.assertGreaterEqual(len(summary["slots"]), 5)

                with patch.object(agents, "available", return_value={"codex", "antigravity", "local"}):
                    caps = agents.computer_use_capabilities()
                    self.assertTrue(caps["enabled"])
                    self.assertEqual(caps["engines"]["codex"]["browser_slot"], "codex")
                    self.assertEqual(caps["engines"]["antigravity"]["cdp_url"], "http://127.0.0.1:9301")
                    self.assertIn("browser_pool", caps)

                prompt = agents._build_prompt(
                    {
                        "runner": "codex",
                        "title": "测试",
                        "body": "打开管理后台",
                        "criteria": "完成查看",
                        "phase": "交付草稿",
                        "previous": [],
                        "materials": [],
                        "notes": [],
                        "shared": [],
                    },
                    True,
                    False,
                    [],
                    computer_use=True,
                )
                self.assertIn("浏览器强隔离规则", prompt)
                self.assertNotIn("本机电脑操作模式（Computer-Use）", prompt)
                self.assertIn("apliot-browser ensure codex", prompt)
                self.assertIn("http://127.0.0.1:9302", prompt)

                cu_prompt = agents._build_prompt(
                    {
                        "runner": "codex",
                        "title": "桌面测试",
                        "body": "检查桌面 Finder 窗口",
                        "criteria": "完成查看",
                        "phase": "交付草稿",
                        "exec_mode": "computer_use",
                        "previous": [],
                        "materials": [],
                        "notes": [],
                        "shared": [],
                    },
                    True,
                    False,
                    [],
                    computer_use=True,
                )
                self.assertIn("本机电脑操作模式（Computer-Use）", cu_prompt)

    def test_full_mode_agent_receives_computer_use_and_browser_slot_env(self) -> None:
        captured = {}

        def fake_popen(args, stdin=None, stdout=None, stderr=None, cwd=None, env=None, start_new_session=None):
            captured["env"] = dict(env or {})
            stdin.seek(0)
            captured["prompt"] = stdin.read().decode("utf-8", "replace")
            out_idx = args.index("-o") + 1
            Path(args[out_idx]).write_text("**核心结论**：已处理", encoding="utf-8")

            class _Proc:
                returncode = 0
                def poll(self):
                    return 0
            return _Proc()

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            with store.tx() as db:
                tid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "自动推进携带电脑授权",
                        "body": "打开后台查一下状态",
                        "flow": "brief",
                        "agent": "codex",
                        "reviewer": "codex",
                    },
                )
                confirm(db, [{"id": tid, "version": 1}])
                from workbench.store import claim
                job = claim(db, {"codex", "local"})

            with patch.dict(
                os.environ,
                {"APLIOT_EXEC_MODE": "full", "DEEPSEEK_API_KEY": ""},
                clear=False,
            ), patch("workbench.agents.subprocess.Popen", side_effect=fake_popen):
                res = agents.run_agent(job, lambda: True)
            self.assertEqual(res["output"], "**核心结论**：已处理")
            self.assertEqual(captured["env"].get("APLIOT_BROWSER_SLOT"), "shared")
            self.assertTrue(str(captured["env"].get("APLIOT_BROWSER_CDP_URL") or "").startswith("http://127.0.0.1:93"))
            self.assertIn("本机电脑操作模式（Computer-Use）", captured["prompt"])
            self.assertIn("浏览器强隔离规则", captured["prompt"])

    def test_browser_pool_http_routes_require_session_and_dispatch(self) -> None:
        from email.message import Message
        import io

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "pool-tok-123"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-pool", "本机桌面"),
                )
            cls = handler(store, local_desktop=True)

            def invoke(path, payload=None, cookie=""):
                h = object.__new__(cls)
                h.path = path
                h.headers = Message()
                if cookie:
                    h.headers["Cookie"] = cookie
                if payload is not None:
                    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    h.headers["Content-Type"] = "application/json"
                    h.headers["Content-Length"] = str(len(raw))
                    h.rfile = io.BytesIO(raw)
                captured = {}
                h.send_response = lambda code: captured.__setitem__("code", code)
                h.send_header = lambda k, v: None
                h.end_headers = lambda: None
                h.wfile = io.BytesIO()
                h.safe(payload is not None)
                return captured["code"], json.loads(h.wfile.getvalue().decode("utf-8"))

            code_unauth, _ = invoke("/api/browser/slots")
            self.assertEqual(code_unauth, 401)

            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False):
                code_ok, data_ok = invoke("/api/browser/slots", cookie=f"apliot={raw_tok}")
                self.assertEqual(code_ok, 200)
                self.assertEqual([s["slot"] for s in data_ok["slots"][:4]], ["antigravity", "codex", "deepseek", "shared"])

                fake_slot = {"slot": "codex", "port": 9302, "running": True, "mode": "headless"}
                with patch("workbench.browser_pool.ensure_slot", return_value=fake_slot) as m_en, \
                     patch("workbench.browser_pool.list_slots", return_value=[fake_slot]):
                    c_act, d_act = invoke(
                        "/api/browser/action",
                        {"slot": "codex", "action": "start"},
                        cookie=f"apliot={raw_tok}",
                    )
                self.assertEqual(c_act, 200)
                self.assertTrue(m_en.called)
                self.assertEqual(d_act["slot"]["slot"], "codex")

    def test_live_activity_pread_and_task_api(self) -> None:
        from email.message import Message
        import io
        from workbench.server import snapshot

        with tempfile.TemporaryFile() as tf:
            tf.write(b"OpenAI Codex v0.1\nworkdir: /tmp\n\x1b[32mRunning pytest -q\x1b[0m\n")
            tf.flush()
            pos_before = tf.tell()
            lines = agents._peek_fd_lines(tf)
            self.assertEqual(tf.tell(), pos_before)
            self.assertEqual(lines, ["Running pytest -q"])

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "live-tok-456"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-live", "本机桌面"),
                )
                tid = create_candidate(
                    db,
                    {"line": "personal", "title": "实时进度测试", "body": "查看进度", "flow": "brief", "agent": "codex", "reviewer": "codex"},
                )
                confirm(db, [{"id": tid, "version": 1}])
                db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))

            agents.clear_live_activity(tid)
            try:
                agents.set_live_activity(tid, phase="交付草稿", runner="codex", current="Running pytest -q", append_line="Running pytest -q")
                brief1, seq1 = agents.live_activity_brief(tid)
                self.assertEqual(brief1, "Running pytest -q")
                self.assertEqual(seq1, 1)

                # Same line should not bump seq
                agents.set_live_activity(tid, phase="交付草稿", runner="codex", current="Running pytest -q")
                _, seq2 = agents.live_activity_brief(tid)
                self.assertEqual(seq2, 1)

                agents.set_live_activity(tid, phase="交付草稿", runner="codex", current="Inspecting browser DOM", append_line="Inspecting browser DOM")
                act = agents.get_live_activity(tid)
                self.assertIsNotNone(act)
                self.assertEqual(act["seq"], 2)
                self.assertEqual(act["lines"], ["Running pytest -q", "Inspecting browser DOM"])

                with store.tx() as db:
                    snap = snapshot(db)
                    row = next(x for x in snap["tasks"] if x["id"] == tid)
                    self.assertEqual(row["live_summary"], "Inspecting browser DOM")
                    self.assertEqual(row["live_seq"], 2)

                cls = handler(store, local_desktop=True)
                h = object.__new__(cls)
                h.path = f"/api/task/{tid}"
                h.headers = Message()
                h.headers["Cookie"] = f"apliot={raw_tok}"
                cap = {}
                h.send_response = lambda code: cap.__setitem__("code", code)
                h.send_header = lambda k, v: None
                h.end_headers = lambda: None
                h.wfile = io.BytesIO()
                h.safe(False)
                self.assertEqual(cap["code"], 200)
                detail = json.loads(h.wfile.getvalue().decode("utf-8"))
                self.assertEqual(detail["live_activity"]["current"], "Inspecting browser DOM")
                self.assertEqual(detail["live_activity"]["seq"], 2)
            finally:
                agents.clear_live_activity(tid)

    def test_dispatch_input_ratio_scaling_atomic_click_and_new_tab_follow(self) -> None:
        calls = []

        class _FakeRelay:
            port = 9301
            _frame_w = 1280
            _frame_h = 733

            def call(self, method, params=None, **kwargs):
                calls.append((method, dict(params or {})))
                return {}

            def capture_frame(self):
                return b"jpg", 1280, 733

        tab_seq = [
            [{"id": "t1", "title": "百度", "url": "https://www.baidu.com/"}],
            [
                {"id": "t1", "title": "百度", "url": "https://www.baidu.com/"},
                {"id": "t2", "title": "热搜详情", "url": "https://www.baidu.com/s?wd=test"},
            ],
        ]
        tab_calls = {"i": 0}

        def fake_tabs(port, timeout=0.8):
            idx = min(tab_calls["i"], len(tab_seq) - 1)
            tab_calls["i"] += 1
            return tab_seq[idx]

        activated = []

        def fake_activate(slot_name, tid):
            activated.append((slot_name, tid))
            return {"slot": slot_name, "active_tab_id": tid, "tabs": tab_seq[1]}

        fake_relay = _FakeRelay()
        with patch("workbench.browser_pool._get_relay", return_value=fake_relay), \
             patch("workbench.browser_pool._cdp_tabs", side_effect=fake_tabs), \
             patch("workbench.browser_pool.activate_tab", side_effect=fake_activate), \
             patch("workbench.browser_pool.time.sleep", return_value=None):
            res = browser_pool.dispatch_input(
                "antigravity",
                {"type": "click", "rx": 0.5, "ry": 0.5, "x": 100, "y": 100, "button": "left"},
            )
        self.assertEqual(res["x"], 640.0)
        self.assertEqual(res["y"], 366.5)
        self.assertEqual(res["switched_tab"], "t2")
        self.assertEqual(activated, [("antigravity", "t2")])
        self.assertEqual(
            [c[1]["type"] for c in calls],
            ["mouseMoved", "mousePressed", "mouseReleased"],
        )
        self.assertEqual(calls[0][1]["buttons"], 0)
        self.assertEqual(calls[1][1]["buttons"], 1)
        self.assertEqual(calls[2][1]["buttons"], 0)

    def test_capture_preview_frame_passive_returns_none_when_stopped_and_caches_when_running(self) -> None:
        with patch("workbench.browser_pool.get_slot_status", return_value={"slot": "antigravity", "running": False}), \
             patch("workbench.browser_pool._get_relay") as relay_mock:
            self.assertIsNone(browser_pool.capture_preview_frame("antigravity", max_age=2.0))
            relay_mock.assert_not_called()

        import threading, base64, time as _t

        calls = []

        class _FakeRelay:
            def __init__(self):
                self._lock = threading.RLock()
                self._frame_seq = 0
                self._frame_bytes = b""
                self._frame_w = 1280
                self._frame_h = 820
                self._last_frame_at = 0.0

            def call(self, method, params=None, **kwargs):
                calls.append((method, dict(params or {})))
                return {"data": base64.b64encode(b"\xff\xd8PREVIEW").decode("ascii")}

        relay = _FakeRelay()
        with patch("workbench.browser_pool.get_slot_status", return_value={"slot": "antigravity", "running": True}), \
             patch("workbench.browser_pool._get_relay", return_value=relay):
            first = browser_pool.capture_preview_frame("antigravity", max_age=2.0)
            second = browser_pool.capture_preview_frame("antigravity", max_age=2.0)
            self.assertEqual(first, (b"\xff\xd8PREVIEW", 1280, 820))
            self.assertEqual(second, (b"\xff\xd8PREVIEW", 1280, 820))
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][1].get("quality"), 45)
            # Expire cache manually and confirm refresh
            relay._last_frame_at = _t.monotonic() - 5.0
            third = browser_pool.capture_preview_frame("antigravity", max_age=2.0)
            self.assertEqual(third, (b"\xff\xd8PREVIEW", 1280, 820))
            self.assertEqual(len(calls), 2)

    def test_agent_prompt_enforces_isolated_browser_slot_over_personal_chrome(self) -> None:
        from workbench import agents

        job = {
            "id": "t-iso",
            "title": "浏览器隔离测试",
            "body": "打开示例站点抓取标题",
            "criteria": "返回页面标题",
            "phase": "交付草稿",
            "previous": [],
            "materials": [],
            "notes": [],
            "shared": [],
            "line": "personal",
            "flow": "brief",
            "runner": "antigravity",
            "stage": 0,
            "stage_label": "交付草稿",
            "stages": ["交付草稿", "核验"],
        }
        for cu in (False, True):
            prompt = agents._build_prompt(job, full_local=True, last=False, prompt_atts=[], computer_use=cu)
            self.assertIn("apliot-browser ensure antigravity", prompt)
            self.assertIn("http://127.0.0.1:9301", prompt)
            self.assertIn("isolated_named", prompt)
            self.assertIn("chrome-devtools", prompt)
            self.assertIn("existing_profile", prompt)

    def test_switch_mode_preserves_active_http_url(self) -> None:
        from workbench import browser_pool

        captured: list[dict] = []

        def fake_get_status(slot_name: str) -> dict:
            return {
                "slot": "antigravity",
                "running": True,
                "mode": "headless",
                "active_tab_id": "t2",
                "tabs": [
                    {"id": "t1", "url": "https://example.com"},
                    {"id": "t2", "url": "https://www.google.com/sorry/index?continue=https://www.google.com/search?q=test"},
                ],
            }

        def fake_ensure(slot_name: str, *, mode: str = "headless", timeout: float = 8.0, initial_url: str = "about:blank") -> dict:
            captured.append({"slot": slot_name, "mode": mode, "initial_url": initial_url})
            return {"slot": slot_name, "running": True, "mode": mode}

        with patch.object(browser_pool, "get_slot_status", side_effect=fake_get_status), patch.object(
            browser_pool, "stop_slot", return_value={}
        ) as stop_mock, patch.object(browser_pool, "ensure_slot", side_effect=fake_ensure):
            res = browser_pool.switch_mode("antigravity", "visible")
        self.assertEqual(res["mode"], "visible")
        stop_mock.assert_called_once_with("antigravity")
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["mode"], "visible")
        self.assertTrue(captured[0]["initial_url"].startswith("https://www.google.com/sorry/index"))

        # Also check ensure_slot omits --headless=new and passes active URL directly
        spawned_args: list[list[str]] = []

        class _FakeProc:
            pid = 99999
            returncode = None
            def poll(self): return None

        with tempfile.TemporaryDirectory() as tmp:
            def fake_popen(args, **_kw):
                spawned_args.append(list(args))
                return _FakeProc()

            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False), patch.object(
                browser_pool, "chrome_bin", return_value="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            ), patch.object(browser_pool, "_port_open", return_value=False), patch.object(
                browser_pool, "_cdp_version", side_effect=[{"Browser": "Chrome/130"}],
            ), patch.object(browser_pool, "_cdp_tabs", return_value=[{"id": "t1", "url": "https://example.com", "ws_url": "ws://127.0.0.1:9301/1"}]), patch.object(
                browser_pool, "get_slot_status", return_value={"slot": "antigravity", "running": True, "mode": "visible"}
            ), patch.object(browser_pool.subprocess, "Popen", side_effect=fake_popen):
                browser_pool.ensure_slot("antigravity", mode="visible", initial_url="https://example.com/login")
        self.assertEqual(len(spawned_args), 1)
        self.assertNotIn("--headless=new", spawned_args[0])
        self.assertFalse(any(a.startswith("--force-device-scale-factor=") for a in spawned_args[0]))
        self.assertEqual(spawned_args[0][-1], "https://example.com/login")

        headless_args: list[list[str]] = []
        with tempfile.TemporaryDirectory() as tmp:
            def fake_popen_hl(args, **_kw):
                headless_args.append(list(args))
                return _FakeProc()

            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False), patch.object(
                browser_pool, "chrome_bin", return_value="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
            ), patch.object(browser_pool, "_port_open", return_value=False), patch.object(
                browser_pool, "_cdp_version", side_effect=[{"Browser": "Chrome/130"}],
            ), patch.object(browser_pool, "_cdp_tabs", return_value=[{"id": "t1", "url": "about:blank", "ws_url": "ws://127.0.0.1:9301/1"}]), patch.object(
                browser_pool, "get_slot_status", return_value={"slot": "antigravity", "running": True, "mode": "headless"}
            ), patch.object(browser_pool.subprocess, "Popen", side_effect=fake_popen_hl):
                browser_pool.ensure_slot("antigravity", mode="headless")
        self.assertEqual(len(headless_args), 1)
        self.assertIn("--headless=new", headless_args[0])
        self.assertIn("--disable-gpu", headless_args[0])
        self.assertIn("--mute-audio", headless_args[0])
        self.assertIn("--force-device-scale-factor=1", headless_args[0])

    def test_normalize_url_and_resize_viewport_and_server_actions(self) -> None:
        self.assertEqual(browser_pool._normalize_url("localhost:8765"), "http://localhost:8765")
        self.assertEqual(browser_pool._normalize_url("127.0.0.1:3000/a"), "http://127.0.0.1:3000/a")
        self.assertEqual(browser_pool._normalize_url("example.com/path"), "https://example.com/path")
        self.assertEqual(browser_pool._normalize_url("about:blank"), "about:blank")

        with patch("workbench.browser_pool.get_slot_status", return_value={"slot": "codex", "running": False}), \
             patch("workbench.browser_pool._get_relay") as relay_mock:
            st = browser_pool.resize_viewport("codex", 500, 720, 2.0)
            self.assertFalse(st["running"])
            relay_mock.assert_not_called()

        with tempfile.TemporaryDirectory() as tmp:
            state_p = Path(tmp) / "codex.json"
            state_p.write_text(json.dumps({"mode": "headless"}), encoding="utf-8")
            with patch.object(browser_pool, "_ws_mod", object()):
                relay = browser_pool.CdpSlotSession("codex", 9302, str(state_p))
            cdp_calls = []
            relay._connect_target = lambda target_id=None: "t1"
            relay.call = lambda method, params=None, **kw: cdp_calls.append((method, dict(params or {}))) or {}
            relay.capture_frame = lambda target_id=None: (b"jpg", 360, 1440)
            relay._viewers = 1
            relay._screencasting = True
            with patch("workbench.browser_pool.get_slot_status", return_value={"slot": "codex", "running": True}), \
                 patch("workbench.browser_pool._get_relay", return_value=relay):
                res = browser_pool.resize_viewport("codex", 200, 2000, 3.0)
            self.assertTrue(res["running"])
            override = next(p for m, p in cdp_calls if m == "Emulation.setDeviceMetricsOverride")
            self.assertEqual(override["width"], 360)
            self.assertEqual(override["height"], 1440)
            self.assertEqual(override["deviceScaleFactor"], 2.0)
            start_sc = next(p for m, p in cdp_calls if m == "Page.startScreencast")
            self.assertEqual(start_sc["maxWidth"], 720)
            self.assertEqual(start_sc["maxHeight"], 2880)

        from email.message import Message
        import io
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "resize-tok-789"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-resize", "本机桌面"),
                )
            cls = handler(store, local_desktop=True)

            def invoke(path, payload):
                h = object.__new__(cls)
                h.path = path
                h.headers = Message()
                h.headers["Cookie"] = f"apliot={raw_tok}"
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
                cap = {}
                h.send_response = lambda code: cap.__setitem__("code", code)
                h.send_header = lambda k, v: None
                h.end_headers = lambda: None
                h.wfile = io.BytesIO()
                h.safe(True)
                return cap["code"], json.loads(h.wfile.getvalue().decode("utf-8"))

            fake_slot = {"slot": "antigravity", "port": 9301, "running": True, "mode": "headless"}
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False), \
                 patch("workbench.browser_pool.ensure_slot", return_value=fake_slot) as m_ensure, \
                 patch("workbench.browser_pool.resize_viewport", return_value=fake_slot) as m_resize, \
                 patch("workbench.browser_pool.list_slots", return_value=[fake_slot]):
                c_start, _ = invoke("/api/browser/action", {
                    "slot": "antigravity", "action": "start", "url": "localhost:8765", "width": 520, "height": 740, "dpr": 2,
                })
                self.assertEqual(c_start, 200)
                m_ensure.assert_called_once_with("antigravity", mode="headless", initial_url="http://localhost:8765")
                m_resize.assert_called_once_with("antigravity", 520, 740, 2.0)

            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False), \
                 patch("workbench.browser_pool.resize_viewport", return_value=fake_slot) as m_resize2, \
                 patch("workbench.browser_pool.list_slots", return_value=[fake_slot]):
                c_res, _ = invoke("/api/browser/action", {
                    "slot": "antigravity", "action": "resize", "width": 560, "height": 800, "dpr": 1.5,
                })
                self.assertEqual(c_res, 200)
                m_resize2.assert_called_once_with("antigravity", 560, 800, 1.5)

    def test_get_slot_status_does_not_probe_other_slots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False), \
                 patch("workbench.browser_pool.list_slots", side_effect=AssertionError("should not scan all slots")), \
                 patch("workbench.browser_pool._port_open", return_value=False):
                st = browser_pool.get_slot_status("codex")
        self.assertEqual(st["slot"], "codex")
        self.assertEqual(st["port"], 9302)
        self.assertFalse(st["running"])

    def test_reader_loop_normalizes_2x_screencast_metadata_to_css_pixels(self) -> None:
        import base64

        with tempfile.TemporaryDirectory() as tmp:
            state_p = Path(tmp) / "codex.json"
            state_p.write_text(json.dumps({"mode": "headless"}), encoding="utf-8")
            with patch.object(browser_pool, "_ws_mod", object()):
                relay = browser_pool.CdpSlotSession("codex", 9302, str(state_p))
            relay._target_w = 520
            relay._target_h = 740
            relay._target_dpr = 2.0

            payload = base64.b64encode(b"\xff\xd8FRAME").decode("ascii")
            msgs = iter([
                json.dumps({
                    "method": "Page.screencastFrame",
                    "params": {
                        "sessionId": 7,
                        "data": payload,
                        "metadata": {"deviceWidth": 1040, "deviceHeight": 1480},
                    },
                }),
                "",
            ])

            class _FakeWs:
                def recv(self):
                    return next(msgs, "")

                def send(self, _raw):
                    pass

                def close(self):
                    pass

            fake_ws = _FakeWs()
            relay._ws = fake_ws
            relay._reader_loop(fake_ws)
            self.assertEqual(relay._frame_w, 520)
            self.assertEqual(relay._frame_h, 740)
            self.assertEqual(relay._frame_seq, 1)

    def test_stream_route_bootstraps_viewport_and_flushes_latest_frame(self) -> None:
        from contextlib import contextmanager
        from email.message import Message
        import io

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "stream-tok-321"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-stream", "本机桌面"),
                )
            cls = handler(store, local_desktop=True)

            ensure_calls = []
            wait_calls = {"n": 0}

            class _FakeRelay:
                def ensure_viewport(self, w, h, dpr=1.0):
                    ensure_calls.append((w, h, dpr))

                def capture_frame(self):
                    return b"\xff\xd8INIT", 520, 740

                def current_seq(self):
                    return 1

                def wait_frame(self, after_seq, timeout=1.0):
                    wait_calls["n"] += 1
                    if wait_calls["n"] == 1:
                        return 2, b"\xff\xd8NEXT", 520, 740
                    if wait_calls["n"] == 2:
                        return 2, b"\xff\xd8NEXT", 520, 740
                    raise BrokenPipeError("client disconnected")

            @contextmanager
            def _fake_live_viewer(slot):
                yield _FakeRelay()

            h = object.__new__(cls)
            h.path = "/api/browser/stream/codex?w=520&h=740&dpr=2&t=123"
            h.headers = Message()
            h.headers["Cookie"] = f"apliot={raw_tok}"
            cap = {}
            h.send_response = lambda code: cap.__setitem__("code", code)
            h.send_header = lambda k, v: None
            h.end_headers = lambda: None
            h.wfile = io.BytesIO()

            with patch("workbench.browser_pool.live_viewer", side_effect=_fake_live_viewer):
                h.safe(False)

            self.assertEqual(cap["code"], 200)
            self.assertEqual(ensure_calls, [(520, 740, 2.0)])
            body = h.wfile.getvalue()
            self.assertIn(b"\xff\xd8INIT", body)
            # Flushed once after timeout so WebKit/Chromium renders the final frame immediately
            self.assertEqual(body.count(b"\xff\xd8NEXT"), 2)

    def test_reader_loop_auto_heals_drifted_headless_viewport(self) -> None:
        import base64
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            state_p = Path(tmp) / "antigravity.json"
            state_p.write_text(json.dumps({"mode": "headless", "viewport_w": 520, "viewport_h": 740}), encoding="utf-8")
            with patch.object(browser_pool, "_ws_mod", object()):
                relay = browser_pool.CdpSlotSession("antigravity", 9301, str(state_p))
            self.assertEqual((relay._target_w, relay._target_h), (520, 740))

            heal_calls = []
            ev = threading.Event()

            def _fake_heal(w, h, dpr):
                heal_calls.append((w, h, dpr))
                relay._auto_healing = False
                ev.set()

            payload = base64.b64encode(b"\xff\xd8FRAME").decode("ascii")
            msgs_no_viewer = iter([
                json.dumps({"method": "Page.screencastFrame", "params": {"sessionId": 1, "data": payload, "metadata": {"deviceWidth": 800, "deviceHeight": 600}}}),
                "",
            ])

            class _FakeWs:
                def __init__(self, it):
                    self._it = it

                def recv(self):
                    return next(self._it, "")

                def send(self, _raw):
                    pass

                def close(self):
                    pass

            relay._viewers = 0
            relay._ws = _FakeWs(msgs_no_viewer)
            with patch.object(relay, "_auto_heal_viewport", side_effect=_fake_heal):
                relay._reader_loop(relay._ws)
            self.assertEqual(heal_calls, [])

            msgs_with_viewer = iter([
                json.dumps({"method": "Page.screencastFrame", "params": {"sessionId": 2, "data": payload, "metadata": {"deviceWidth": 800, "deviceHeight": 600}}}),
                "",
            ])
            relay._viewers = 1
            relay._last_auto_heal_at = 0.0
            relay._auto_healing = False
            relay._ws = _FakeWs(msgs_with_viewer)
            with patch.object(relay, "_auto_heal_viewport", side_effect=_fake_heal):
                relay._reader_loop(relay._ws)
                ev.wait(2.0)
            self.assertEqual(heal_calls, [(520, 740, 1.0)])

    def test_is_challenge_url_and_slot_active_url(self) -> None:
        self.assertTrue(browser_pool.is_challenge_url(""))
        self.assertTrue(browser_pool.is_challenge_url("about:blank"))
        self.assertTrue(browser_pool.is_challenge_url("https://www.google.com/sorry/index?continue=https://www.google.com/search?q=a"))
        self.assertTrue(browser_pool.is_challenge_url("https://accounts.google.com/v3/signin/identifier"))
        self.assertFalse(browser_pool.is_challenge_url("https://www.google.com/search?q=video+translator"))
        self.assertFalse(browser_pool.is_challenge_url("https://www.google.com/search?q=captcha+solver"))

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False):
                sp = browser_pool.slot_spec("antigravity", create_custom=False)
                Path(sp["state_file"]).parent.mkdir(parents=True, exist_ok=True)
                Path(sp["state_file"]).write_text(json.dumps({"active_tab_id": "t-2"}), encoding="utf-8")
                with patch("workbench.browser_pool._cdp_tabs", return_value=[
                    {"id": "t-1", "url": "https://example.com"},
                    {"id": "t-2", "url": "https://www.google.com/search?q=video+translator"},
                ]):
                    self.assertEqual(browser_pool.get_slot_active_url("antigravity"), "https://www.google.com/search?q=video+translator")

    def test_ws_proto_handshake_framing_and_org_line_slots(self) -> None:
        import struct
        from workbench import agents, ws_proto
        from workbench.store import confirm, create_candidate

        # 1. RFC 6455 key derivation + masking roundtrip
        self.assertEqual(
            ws_proto.compute_accept_key("dGhlIHNhbXBsZSBub25jZQ=="),
            "s3pPLMBiTxaQ9kYGzzhZRbK+xOo=",
        )
        raw = b"hello veeco browser ws"
        mask = b"\x37\xfa\x21\x3d"
        masked = ws_proto.decode_masked_payload(raw, mask)
        self.assertNotEqual(masked, raw)
        self.assertEqual(ws_proto.decode_masked_payload(masked, mask), raw)
        frame = ws_proto.encode_server_frame(ws_proto.OP_BINARY, b"\x01\x02\x03")
        self.assertEqual(frame, b"\x82\x03\x01\x02\x03")

        # 2. Org-line slot isolation + store.claim attaches browser_slot + agents._build_prompt honors it
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False):
                sp = browser_pool.slot_for_line("growth-cn", "增长业务线", create=True)
                self.assertEqual(sp["slot"], "line_growth-cn")
                self.assertEqual(sp["label"], "增长业务线 浏览器")
                self.assertGreaterEqual(sp["port"], 9305)
                s = Store(Path(tmp))
                with s.tx() as db:
                    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('browser:slot_scope', 'line')")
                    cid = create_candidate(db, {"line": "personal", "title": "打开网页抓取", "body": "访问 https://example.com", "flow": "brief", "agent": "codex", "reviewer": "claude"})
                    confirm(db, [{"id": cid, "version": 1}])
                    from workbench.store import claim
                    job = claim(db, ["codex", "claude"])
                self.assertIsNotNone(job)
                self.assertEqual(job["browser_slot"], "line_personal")
                prompt = agents._build_prompt(job, full_local=True, last=False, prompt_atts=[], computer_use=False)
                self.assertIn("apliot-browser ensure line_personal", prompt)

    def test_dispatch_input_fast_quality_mode_and_live_ws_endpoint(self) -> None:
        from contextlib import contextmanager
        from http.server import ThreadingHTTPServer
        import socket
        import struct
        import threading
        import time
        from workbench import ws_proto

        sent_cdp: list[tuple[str, dict]] = []

        class _FakeRelay:
            def __init__(self):
                self.port = 9305
                self._ws = object()
                self._frame_w = 1000
                self._frame_h = 800
                self._last_used = 0.0
                self._quality_mode = "smooth"
                self._seq = 1

            def _send_nowait(self, method, params=None, *, ws=None):
                sent_cdp.append((method, params or {}))

            def set_quality_mode(self, mode):
                self._quality_mode = "hd" if mode == "hd" else "smooth"
                return self._quality_mode

            def ensure_viewport(self, w, h, dpr=1.0):
                self._frame_w, self._frame_h = w, h

            def set_viewport(self, w, h, dpr=1.0):
                self._frame_w, self._frame_h = w, h

            def capture_frame(self):
                return b"\xff\xd8WSINIT", self._frame_w, self._frame_h

            def current_seq(self):
                return self._seq

            def wait_frame(self, after_seq, timeout=0.5):
                time.sleep(0.05)
                return self._seq, b"", self._frame_w, self._frame_h

        fake_relay = _FakeRelay()

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "ws-tok-999"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-ws", "本机桌面"),
                )
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.shutdown)
            self.addCleanup(srv.server_close)

            @contextmanager
            def _fake_viewer(slot):
                yield fake_relay

            with patch.object(browser_pool, "live_viewer", side_effect=_fake_viewer), \
                 patch.object(browser_pool, "_get_existing_relay", return_value=fake_relay), \
                 patch.object(browser_pool, "get_slot_status", return_value={"slot": "line_personal", "running": True, "mode": "headless", "tabs": []}):
                sock = socket.create_connection(("127.0.0.1", srv.server_port), timeout=4.0)
                self.addCleanup(sock.close)
                sec_key = "dGhlIHNhbXBsZSBub25jZQ=="
                req = (
                    "GET /api/browser/ws/line_personal?w=900&h=600&dpr=1.5&q=smooth HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{srv.server_port}\r\n"
                    "Upgrade: websocket\r\n"
                    "Connection: Upgrade\r\n"
                    f"Sec-WebSocket-Key: {sec_key}\r\n"
                    "Sec-WebSocket-Version: 13\r\n"
                    f"Cookie: apliot={raw_tok}\r\n\r\n"
                ).encode("ascii")
                sock.sendall(req)
                buf = b""
                while b"\r\n\r\n" not in buf:
                    buf += sock.recv(4096)
                hdr_raw, rest = buf.split(b"\r\n\r\n", 1)
                self.assertIn(b"101 Switching Protocols", hdr_raw)
                self.assertIn(ws_proto.compute_accept_key(sec_key).encode("ascii"), hdr_raw)

                # Read initial binary JPEG frame with 8-byte header
                while len(rest) < 2:
                    rest += sock.recv(4096)
                op = rest[0] & 0x0F
                plen = rest[1] & 0x7F
                while len(rest) < 2 + plen:
                    rest += sock.recv(4096)
                payload = rest[2:2 + plen]
                self.assertEqual(op, ws_proto.OP_BINARY)
                seq_v, fw_v, fh_v = struct.unpack("!IHH", payload[:8])
                self.assertEqual((seq_v, fw_v, fh_v), (1, 900, 600))
                self.assertEqual(payload[8:], b"\xff\xd8WSINIT")

                # Send masked JSON input frame (click + text) and verify fast CDP dispatch
                def _send_client_text(obj):
                    data = json.dumps(obj).encode("utf-8")
                    mk = b"\x11\x22\x33\x44"
                    masked = ws_proto.decode_masked_payload(data, mk)
                    if len(data) < 126:
                        hdr = struct.pack("!BB", 0x81, 0x80 | len(data))
                    else:
                        hdr = struct.pack("!BBH", 0x81, 0x80 | 126, len(data))
                    sock.sendall(hdr + mk + masked)

                _send_client_text({"type": "input", "payload": {"type": "click", "rx": 0.5, "ry": 0.25}})
                _send_client_text({"type": "input", "payload": {"type": "text", "text": "hello"}})
                _send_client_text({"type": "quality", "mode": "hd"})
                time.sleep(0.15)
                methods = [m for m, _ in sent_cdp]
                self.assertIn("Input.dispatchMouseEvent", methods)
                self.assertIn("Input.insertText", methods)
                self.assertEqual(fake_relay._quality_mode, "hd")

    def test_shared_profile_tab_groups_oneday_leases_and_zero_restart_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False):
                # 1. Tab groups & OneDay-style generation lease lifecycle
                g_agy = browser_pool.assign_tab_group("shared", "tab-a1", "AGY", agent="antigravity", line="personal")
                g_cdx = browser_pool.assign_tab_group("shared", "tab-c1", "Codex", agent="codex", line="personal")
                self.assertEqual(g_agy["color"], "blue")
                self.assertEqual(g_cdx["color"], "green")

                l1 = browser_pool.acquire_tab_lease("shared", "tab-a1", "task-1:agy", ttl=60, group_id=g_agy["group_id"])
                self.assertEqual(l1["generation"], 1)
                self.assertTrue(browser_pool.has_active_leases("shared"))

                # Conflicting owner rejected
                with self.assertRaises(browser_pool.LeaseConflictError):
                    browser_pool.acquire_tab_lease("shared", "tab-a1", "task-2:codex", ttl=60)

                # Valid heartbeat succeeds; stale generation rejected
                hb = browser_pool.heartbeat_tab_lease("shared", "tab-a1", "task-1:agy", l1["generation"], ttl=60)
                self.assertTrue(hb["active"])
                with self.assertRaises(browser_pool.LeaseConflictError):
                    browser_pool.heartbeat_tab_lease("shared", "tab-a1", "task-1:agy", 999, ttl=60)

                # Challenge pause halts heartbeat until human resumes
                browser_pool.mark_tab_challenge("shared", "tab-a1", reason="recaptcha", url="https://www.google.com/sorry/index")
                with self.assertRaises(browser_pool.LeaseConflictError):
                    browser_pool.heartbeat_tab_lease("shared", "tab-a1", "task-1:agy", l1["generation"], ttl=60)
                resumed = browser_pool.resume_tab_after_takeover("shared", "tab-a1")
                self.assertTrue(resumed["resumed"])
                browser_pool.heartbeat_tab_lease("shared", "tab-a1", "task-1:agy", l1["generation"], ttl=60)

                rel = browser_pool.release_tab_lease("shared", "tab-a1", owner="task-1:agy", generation=l1["generation"])
                self.assertTrue(rel["released"])
                self.assertFalse(browser_pool.has_active_leases("shared"))

                # 2. store.claim with browser:slot_scope = 'shared' shares single Chrome + attaches APLIOT_BROWSER_TAB_GROUP
                s = Store(Path(tmp))
                with s.tx() as db:
                    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('browser:slot_scope', 'shared')")
                    cid = create_candidate(db, {"line": "personal", "title": "共享浏览器任务", "body": "打开 https://example.com", "flow": "brief", "agent": "codex", "reviewer": "claude"})
                    confirm(db, [{"id": cid, "version": 1}])
                    from workbench.store import claim
                    job = claim(db, ["codex", "claude"])
                self.assertEqual(job["browser_slot"], "shared")
                prompt = agents._build_prompt(job, full_local=True, last=False, prompt_atts=[], computer_use=False)
                self.assertIn("apliot-browser ensure shared", prompt)
                self.assertIn("group-open shared", prompt)

                # 3. Zero-restart switch_mode between headed_bg and visible (no stop_slot call!)
                spec = browser_pool.slot_spec("shared", create_custom=False)
                browser_pool._write_state_file(spec["state_file"], {"slot": "shared", "port": spec["port"], "pid": 43210, "mode": "headed_bg", "xvfb": False})
                with patch.object(browser_pool, "get_slot_status", side_effect=[
                    {"slot": "shared", "port": spec["port"], "running": True, "mode": "headed_bg", "tabs": []},
                    {"slot": "shared", "port": spec["port"], "running": True, "mode": "visible", "tabs": []},
                ]), patch.object(browser_pool, "_set_window_park_state", return_value=True) as m_park, \
                    patch.object(browser_pool, "_macos_set_hidden", return_value=True) as m_hide, \
                    patch.object(browser_pool, "_macos_activate_pid") as m_act, \
                    patch.object(browser_pool, "stop_slot") as m_stop:
                    out = browser_pool.switch_mode("shared", "visible")
                self.assertEqual(out["mode"], "visible")
                m_park.assert_called_once()
                self.assertFalse(m_park.call_args.kwargs["park"])
                m_act.assert_called_once()
                m_stop.assert_not_called()
                if browser_pool.sys.platform == "darwin":
                    m_hide.assert_called_once_with(43210, False)

                # Zero-restart hide back into headed_bg on macOS
                with patch.object(browser_pool, "get_slot_status", side_effect=[
                    {"slot": "shared", "port": spec["port"], "running": True, "mode": "visible", "tabs": []},
                    {"slot": "shared", "port": spec["port"], "running": True, "mode": "headed_bg", "tabs": []},
                ]), patch.object(browser_pool, "_macos_set_hidden", return_value=True) as m_hide2, \
                    patch.object(browser_pool, "_set_window_park_state", return_value=True), \
                    patch.object(browser_pool, "stop_slot") as m_stop2:
                    out2 = browser_pool.switch_mode("shared", "headed_bg")
                self.assertEqual(out2["mode"], "headed_bg")
                m_stop2.assert_not_called()
                if browser_pool.sys.platform == "darwin":
                    m_hide2.assert_called_once_with(43210, True)

    def test_ext_bridge_pair_ws_and_bidirectional_rpc(self) -> None:
        from http.server import ThreadingHTTPServer
        import socket
        import struct
        import threading
        import time
        import urllib.request
        from workbench import ext_bridge, ws_proto

        ext_bridge.reset_for_tests()
        self.addCleanup(ext_bridge.reset_for_tests)

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "ext-sess-tok"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-ext", "本机桌面"),
                )
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.shutdown)
            self.addCleanup(srv.server_close)

            # 1. Extension pairs over localhost HTTP
            pair_req = urllib.request.Request(
                f"http://127.0.0.1:{srv.server_port}/api/browser/ext/pair",
                data=json.dumps({"client_id": "chrome-daily", "browser": "Chrome"}).encode("utf-8"),
                headers={"Content-Type": "application/json", "Origin": "chrome-extension://abcdefghijklmnop"},
                method="POST",
            )
            with urllib.request.urlopen(pair_req, timeout=3.0) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get("Access-Control-Allow-Origin"), "chrome-extension://abcdefghijklmnop")
                pair_data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(pair_data.get("token"))

            # 2. Extension connects to /api/browser/ext/ws and publishes managed Veeco tab group
            sock = socket.create_connection(("127.0.0.1", srv.server_port), timeout=4.0)
            self.addCleanup(sock.close)
            sec_key = "dGhlIHNhbXBsZSBub25jZQ=="
            ws_req = (
                f"GET /api/browser/ext/ws?token={pair_data['token']}&client=chrome-daily&browser=Chrome HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{srv.server_port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {sec_key}\r\n"
                "Sec-WebSocket-Version: 13\r\n\r\n"
            ).encode("ascii")
            sock.sendall(ws_req)
            buf = b""
            while b"\r\n\r\n" not in buf:
                buf += sock.recv(4096)
            self.assertIn(b"101 Switching Protocols", buf)

            def _send_masked(obj):
                raw = json.dumps(obj).encode("utf-8")
                mk = b"\x01\x02\x03\x04"
                masked = ws_proto.decode_masked_payload(raw, mk)
                if len(raw) < 126:
                    hdr = struct.pack("!BB", 0x81, 0x80 | len(raw))
                else:
                    hdr = struct.pack("!BBH", 0x81, 0x80 | 126, len(raw))
                sock.sendall(hdr + mk + masked)

            _send_masked({
                "type": "hello",
                "state": {
                    "browser": "Chrome",
                    "groups": [{"group_id": "10", "name": "Veeco · 个人", "color": "yellow", "tab_count": 1}],
                    "tabs": [{"id": "101", "group_id": "10", "group_name": "Veeco · 个人", "group_color": "yellow", "title": "Google", "url": "https://www.google.com"}],
                },
            })
            time.sleep(0.1)

            st_req = urllib.request.Request(
                f"http://127.0.0.1:{srv.server_port}/api/browser/ext/status",
                headers={"Cookie": f"apliot={raw_tok}"},
            )
            with urllib.request.urlopen(st_req, timeout=3.0) as resp:
                st_data = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(st_data["connected"])
            self.assertEqual(len(st_data["tabs"]), 1)
            self.assertEqual(st_data["tabs"][0]["group_name"], "Veeco · 个人")

            # 3. Server dispatches RPC to extension and extension answers
            rpc_holder: dict = {}

            def _run_action():
                act_req = urllib.request.Request(
                    f"http://127.0.0.1:{srv.server_port}/api/browser/ext/action",
                    data=json.dumps({"action": "focus_tab", "params": {"tab_id": "101"}}).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": f"apliot={raw_tok}"},
                    method="POST",
                )
                with urllib.request.urlopen(act_req, timeout=4.0) as resp:
                    rpc_holder["resp"] = json.loads(resp.read().decode("utf-8"))

            act_t = threading.Thread(target=_run_action, daemon=True)
            act_t.start()

            # Read server frames until we see type=rpc
            rest = buf.split(b"\r\n\r\n", 1)[1]
            rpc_msg = None
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                while len(rest) < 2:
                    rest += sock.recv(4096)
                plen = rest[1] & 0x7F
                hdr_len = 2
                if plen == 126:
                    while len(rest) < 4:
                        rest += sock.recv(4096)
                    plen = struct.unpack("!H", rest[2:4])[0]
                    hdr_len = 4
                while len(rest) < hdr_len + plen:
                    rest += sock.recv(4096)
                body = rest[hdr_len:hdr_len + plen]
                rest = rest[hdr_len + plen:]
                parsed = json.loads(body.decode("utf-8"))
                if parsed.get("type") == "rpc":
                    rpc_msg = parsed
                    break
            self.assertIsNotNone(rpc_msg)
            self.assertEqual(rpc_msg["action"], "focus_tab")
            _send_masked({"type": "rpc_result", "req_id": rpc_msg["req_id"], "ok": True, "result": {"focused": True, "tab_id": "101"}})
            act_t.join(timeout=3.0)
            self.assertTrue(rpc_holder.get("resp", {}).get("ok"))
            self.assertTrue(rpc_holder["resp"]["result"]["focused"])

    def test_electron_shell_cdp_filter_and_group_open_control_routing(self) -> None:
        raw_targets = [
            {"id": "ui-1", "type": "page", "title": "Veeco", "url": "http://127.0.0.1:8765/?veeco_shell=1", "webSocketDebuggerUrl": "ws://127.0.0.1:9304/devtools/page/ui-1"},
            {"id": "notch-1", "type": "page", "title": "Veeco Notch Pet", "url": "file:///app/notch.html", "webSocketDebuggerUrl": "ws://127.0.0.1:9304/devtools/page/notch-1"},
            {"id": "web-1", "type": "page", "title": "GitHub", "url": "https://github.com/", "webSocketDebuggerUrl": "ws://127.0.0.1:9304/devtools/page/web-1"},
        ]
        with patch.object(browser_pool, "_http_json", return_value=raw_targets):
            filtered = browser_pool._cdp_tabs(9304)
        self.assertEqual([t["id"] for t in filtered], ["web-1"])

        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False):
                fake_st = {"slot": "shared", "port": 9304, "running": True, "mode": "embedded_electron", "tabs": []}
                with patch.object(browser_pool, "get_slot_status", return_value=fake_st), \
                     patch.object(browser_pool, "_electron_control_call", return_value={"ok": True, "id": "etab-9", "target_id": "web-1"}) as m_ctrl:
                    res = browser_pool.open_group_tab("shared", "Codex", "https://github.com", color="green", agent="codex", owner="t:codex", activate=True)
                self.assertEqual(res["electron_tab_id"], "etab-9")
                self.assertEqual(res["target_id"], "web-1")
                self.assertEqual(res["group"]["color"], "green")
                self.assertEqual(res["lease"]["generation"], 1)
                m_ctrl.assert_called_once()

    def test_store_isolated_pool_root_and_orphan_line_prune(self) -> None:
        from workbench.server import mutate
        from workbench.store import Store, claim, confirm, create_candidate

        with tempfile.TemporaryDirectory() as tmp:
            fake_global = Path(tmp) / "fake-global-pool"
            isolated_store_dir = Path(tmp) / "isolated-store"
            env_overrides = {k: v for k, v in os.environ.items() if k != "APLIOT_BROWSER_POOL_DIR"}
            with patch.dict(os.environ, env_overrides, clear=True), \
                 patch.object(browser_pool, "pool_root", return_value=fake_global):
                st = Store(isolated_store_dir)
                with st.tx() as db:
                    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('browser:slot_scope', 'line')")
                    lid = mutate(db, "/api/line", {"name": "TempLine", "git_mode": "readonly"})["id"]
                    cid = create_candidate(db, {
                        "line": lid, "title": "隔离池测试", "body": "检查槽位目录",
                        "flow": "brief", "agent": "codex", "reviewer": "codex",
                    })
                    confirm(db, [{"id": cid, "version": 1}])
                    job = claim(db, {"codex"})
                self.assertIsNotNone(job)
                expected_bp = (isolated_store_dir / "browser-pool").resolve()
                self.assertEqual(Path(job["browser_pool_root"]).resolve(), expected_bp)
                self.assertFalse((fake_global / "registry.json").exists())
                self.assertTrue((expected_bp / "registry.json").is_file())

                # Manual non-line slot + orphan line slot + live line slot
                browser_pool.slot_spec("crm-qa", create_custom=True, root=expected_bp)
                browser_pool.slot_for_line("deleted-line-id", "已删业务线", create=True, root=expected_bp)
                with patch.object(browser_pool, "_port_open", return_value=False):
                    removed = browser_pool.prune_orphan_line_slots(["personal", lid], root=expected_bp)
                self.assertEqual(removed, ["line_deleted-line-id"])
                reg_after = browser_pool._load_registry(expected_bp)
                self.assertIn("crm-qa", reg_after)
                self.assertIn(browser_pool.line_slot_name(lid), reg_after)
                self.assertNotIn("line_deleted-line-id", reg_after)

    def test_embedded_electron_skips_device_metrics_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            st_file = Path(tmp) / "shared.json"
            st_file.write_text(
                json.dumps({"slot": "shared", "port": 9304, "mode": "embedded_electron"}),
                encoding="utf-8",
            )
            with patch.object(browser_pool, "_ws_mod", object()):
                sess = browser_pool.CdpSlotSession("shared", 9304, str(st_file))
            calls = []
            sess.call = lambda method, params=None, **kw: calls.append((method, params)) or {}
            sess._connect_target = lambda *a, **kw: "t1"
            sess.set_viewport(755, 652, 2.0)
            sess.ensure_viewport(755, 652, 2.0)
            sess._apply_headless_viewport(755, 652, 2.0)
            self.assertEqual(calls, [])

    def test_browser_port_offset_isolates_worktree_cdp_ports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bp_root = Path(tmp) / "wt-pool"
            with patch.dict(os.environ, {"APLIOT_BROWSER_PORT_OFFSET": "100"}, clear=False):
                s_codex = browser_pool.slot_spec("codex", create_custom=False, root=bp_root)
                self.assertEqual(s_codex["port"], 9402)
                self.assertEqual(s_codex["cdp_url"], "http://127.0.0.1:9402")

                s_custom = browser_pool.slot_spec("wt-qa", create_custom=True, root=bp_root)
                self.assertEqual(s_custom["port"], 9405)
                # Reading an already-registered custom slot must not double-apply offset
                s_custom_again = browser_pool.slot_spec("wt-qa", create_custom=False, root=bp_root)
                self.assertEqual(s_custom_again["port"], 9405)

            # Invalid or out-of-range offsets safely fall back to 0 (no regression)
            for bad_val in ("", "abc", "-10", "99999"):
                with patch.dict(os.environ, {"APLIOT_BROWSER_PORT_OFFSET": bad_val}, clear=False):
                    s_def = browser_pool.slot_spec("shared", create_custom=False, root=bp_root)
                    self.assertEqual(s_def["port"], 9304)

    def test_default_headless_bg_mode_shared_scope_prefs_and_snapshot_takeover(self) -> None:
        from email.message import Message
        import io
        from workbench.server import get_ui_prefs, set_ui_prefs, snapshot
        from workbench.store import claim, finish

        env_clean = {k: v for k, v in os.environ.items() if k != "APLIOT_BROWSER_BG_MODE"}
        with patch.dict(os.environ, env_clean, clear=True):
            self.assertEqual(browser_pool.default_bg_mode(), "headless")
        with patch.dict(os.environ, {"APLIOT_BROWSER_BG_MODE": "headed_bg"}, clear=False):
            self.assertEqual(browser_pool.default_bg_mode(), "headed_bg")

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            raw_tok = "scope-tok-1"
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest(raw_tok), now() + 3600, "s-scope", "本机桌面"),
                )
                self.assertEqual(get_ui_prefs(db)["browser_slot_scope"], "shared")
                cid1 = create_candidate(db, {"line": "personal", "title": "默认共享调研", "body": "访问 https://example.com", "flow": "brief", "agent": "codex", "reviewer": "codex"})
                confirm(db, [{"id": cid1, "version": 1}])
                job1 = claim(db, {"codex"})
                self.assertEqual(job1["browser_slot"], "shared")
                with patch("workbench.browser_pool.get_slot_active_url", return_value="https://www.google.com/sorry/index"):
                    finish(db, job1, {"output": "访问触发 Google reCAPTCHA 人机验证（/sorry/index），已立即停止，请在 Veeco 完成验证。"})

                cid2 = create_candidate(db, {"line": "personal", "title": "普通格式阻断", "body": "梳理浏览器方案", "flow": "brief", "agent": "codex", "reviewer": "codex"})
                confirm(db, [{"id": cid2, "version": 1}])
                db.execute("UPDATE tasks SET status='blocked', reason='验收结果格式错误，保留上一阶段产物' WHERE id=?", (cid2,))

                snap = snapshot(db, store_root=Path(tmp))
                self.assertEqual(snap["browser_pool"]["slot_scope"], "shared")
                t1 = next(t for t in snap["tasks"] if t["id"] == cid1)
                t2 = next(t for t in snap["tasks"] if t["id"] == cid2)
                self.assertIsNotNone(t1["takeover"])
                self.assertEqual(t1["takeover"]["slot"], "shared")
                self.assertEqual(t1["takeover"]["blocked_url"], "https://www.google.com/sorry/index")
                self.assertIsNone(t2["takeover"])

                # Switch scope to 'line' via prefs API helper
                updated = set_ui_prefs(db, {"browser_slot_scope": "line"})
                self.assertEqual(updated["browser_slot_scope"], "line")
                cid3 = create_candidate(db, {"line": "personal", "title": "项目隔离调研", "body": "访问 https://example.com", "flow": "brief", "agent": "codex", "reviewer": "codex"})
                confirm(db, [{"id": cid3, "version": 1}])
                job3 = claim(db, {"codex"})
                self.assertEqual(job3["browser_slot"], "line_personal")

            cls = handler(store, local_desktop=True)
            h = object.__new__(cls)
            h.path = "/api/browser/slots"
            h.headers = Message()
            h.headers["Cookie"] = f"apliot={raw_tok}"
            cap = {}
            h.send_response = lambda code: cap.__setitem__("code", code)
            h.send_header = lambda k, v: None
            h.end_headers = lambda: None
            h.wfile = io.BytesIO()
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": tmp}, clear=False):
                h.safe(False)
            self.assertEqual(cap["code"], 200)
            payload = json.loads(h.wfile.getvalue().decode("utf-8"))
            self.assertEqual(payload["slot_scope"], "line")

    def test_electron_main_js_hidden_tab_bounds_and_no_bg_throttling(self) -> None:
        main_js = (Path(__file__).resolve().parent.parent / "desktop" / "electron" / "main.js").read_text(encoding="utf-8")
        # Active / agent-touched embedded tabs start unthrottled (!startHot -> false) and dynamically
        # re-sync via setBackgroundThrottling so idle hidden tabs do not burn CPU indefinitely.
        self.assertIn("backgroundThrottling: !startHot", main_js)
        self.assertIn("syncEmbeddedTabThrottling()", main_js)
        self.assertIn("setBackgroundThrottling(shouldThrottle)", main_js)
        self.assertIn("reclaimIdleEmbeddedTabs", main_js)
        self.assertIn("DEFAULT_HIDDEN_TAB_BOUNDS", main_js)
        self.assertIn("resolveInitialEmbeddedBounds()", main_js)

    def test_frontend_takeover_detection_and_right_panel_default_slot(self) -> None:
        import shutil
        import subprocess

        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node not installed")
        repo_root = Path(__file__).resolve().parent.parent
        script = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');

const officeSrc = fs.readFileSync(path.join(process.argv[1], 'static/office.js'), 'utf8');
const liveSrc = fs.readFileSync(path.join(process.argv[1], 'static/browser_live.js'), 'utf8');

function extractFn(src, name) {
  const idx = src.indexOf(`function ${name}(`);
  if (idx < 0) throw new Error('Missing function ' + name);
  let depth = 0, started = false;
  for (let i = idx; i < src.length; i++) {
    const ch = src[i];
    if (ch === '{') { depth++; started = true; }
    else if (ch === '}') {
      depth--;
      if (started && depth === 0) return src.slice(idx, i + 1);
    }
  }
  throw new Error('Unterminated function ' + name);
}

const ctx = {
  data: {
    lines: [{ id: '70edacb010c5205a47ab99a3', name: 'apliot' }],
    browser_pool: {
      slot_scope: 'shared',
      slots: [
        { slot: 'shared', port: 9304, running: true, mode: 'embedded_electron', tabs_count: 0, tabs: [] },
        { slot: 'line_70edacb010c5205a47ab99a3', port: 9306, label: 'apliot 浏览器', running: true, mode: 'headless', tabs_count: 1, tabs: [{ id: 't1', url: 'https://example.com' }] },
      ],
    },
  },
  _apLiveMeta: { slot_scope: 'shared', shared_slot: 'shared', slots: [], line_slots: {} },
  _apLiveTaskCtx: null,
  line: '70edacb010c5205a47ab99a3',
  resolveActiveProjectLine: () => ctx.line,
};
const bundle = [
  'const _AP_LIVE_SLOT_NAMES = { antigravity: "Antigravity", codex: "Codex", deepseek: "DeepSeek", claude: "Claude Code", shared: "Veeco 共享真浏览器" };',
  extractFn(liveSrc, 'liveSlotDisplayName'),
  extractFn(liveSrc, 'resolveLineSlotId'),
  extractFn(liveSrc, '_currentBrowserSlotScope'),
  extractFn(liveSrc, '_slotHasNonBlankTab'),
  extractFn(liveSrc, 'resolveDefaultBrowserSlot'),
  extractFn(officeSrc, '_formatTakeoverSlotLabel'),
  extractFn(officeSrc, 'detectBrowserTakeover'),
].join('\n');
vm.runInNewContext(bundle, ctx);

// 1. False-positive regression: non-takeover blocked task discussing chrome/headless/realtime takeover must return null
const falsePos = ctx.detectBrowserTakeover(
  {
    status: 'blocked',
    reason: '验收结果格式错误，保留上一阶段产物',
    agent: 'antigravity',
    line: '70edacb010c5205a47ab99a3',
    steps: [{ output: '调研 chrome headless apliot-browser visible 实时接管方案' }],
  },
  '验收结果格式错误，保留上一阶段产物',
  'antigravity'
);
if (falsePos !== null) throw new Error('Expected null for format error, got ' + JSON.stringify(falsePos));

// 2. Structured backend takeover metadata with line_* slot must be honored directly
const structured = ctx.detectBrowserTakeover(
  {
    status: 'blocked',
    reason: 'blocked',
    line: '70edacb010c5205a47ab99a3',
    takeover: { slot: 'line_70edacb010c5205a47ab99a3', blocked_url: 'https://www.google.com/sorry/index' },
  },
  'blocked',
  'antigravity'
);
if (!structured || structured.slot !== 'line_70edacb010c5205a47ab99a3') {
  throw new Error('Expected structured line slot, got ' + JSON.stringify(structured));
}

// 3. Fallback text with gate+halt mentioning line_* parses line_* (not antigravity)
const parsedLine = ctx.detectBrowserTakeover(
  {
    status: 'blocked',
    reason: '在 line_70edacb010c5205a47ab99a3 触发 reCAPTCHA 人机验证，已立即停止，请完成验证。',
    agent: 'antigravity',
    line: '70edacb010c5205a47ab99a3',
  },
  '',
  'antigravity'
);
if (!parsedLine || parsedLine.slot !== 'line_70edacb010c5205a47ab99a3') {
  throw new Error('Expected parsed line slot, got ' + JSON.stringify(parsedLine));
}

// 4. Right-panel default slot focus: when shared has 0 tabs but active project line slot has real tabs, focus line slot; when shared has real tabs, focus shared
const pickedLine = ctx.resolveDefaultBrowserSlot();
if (pickedLine !== 'line_70edacb010c5205a47ab99a3') {
  throw new Error('Expected active project line slot focus, got ' + pickedLine);
}
ctx.data.browser_pool.slots[0].tabs = [{ id: 's1', url: 'https://github.com' }];
ctx.data.browser_pool.slots[0].tabs_count = 1;
const pickedShared = ctx.resolveDefaultBrowserSlot();
if (pickedShared !== 'shared') {
  throw new Error('Expected shared focus when shared has active tabs, got ' + pickedShared);
}
console.log('JS_BROWSER_ASSERTIONS_OK');
"""
        proc = subprocess.run([node_bin, "-e", script, str(repo_root)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Node assertion failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        self.assertIn("JS_BROWSER_ASSERTIONS_OK", proc.stdout)

    def test_tab_group_preserves_full_line_and_infers_project_line_on_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            full_line = "73ab2236585a577df86e04e8"
            gname = f"antigravity:{full_line}"
            rec = browser_pool.assign_tab_group("shared", "T-VMEG-1", gname, agent="antigravity", root=root)
            self.assertEqual(rec["name"], gname)
            self.assertEqual(rec["line"], full_line)
            self.assertEqual(browser_pool._infer_line_from_group("codex:personal"), "personal")
            self.assertEqual(browser_pool._infer_line_from_group("antigravity:73ab2236585a577df86e"), "73ab2236585a577df86e")
            self.assertEqual(browser_pool._infer_line_from_group("antigravity:apple-enroll", "70edacb010c5205a47ab99a3"), "70edacb010c5205a47ab99a3")

            spec = browser_pool.slot_spec("shared", root=root)
            fake_tabs = [
                {"id": "T-VMEG-1", "title": "VMEG | Live Translation", "url": "http://localhost:3000/tools/live-translator/", "ws_url": "ws://127.0.0.1:9304/devtools/page/T-VMEG-1"},
            ]
            with patch.dict(os.environ, {"APLIOT_BROWSER_POOL_DIR": str(root)}, clear=False), \
                 patch.object(browser_pool, "_port_open", return_value=True), \
                 patch.object(browser_pool, "_cdp_version", return_value={"Browser": "Chrome/134"}), \
                 patch.object(browser_pool, "_cdp_tabs", return_value=fake_tabs):
                st = browser_pool._slot_status_for_spec(spec)
            self.assertEqual(len(st["tabs"]), 1)
            self.assertEqual(st["tabs"][0]["line"], full_line)
            self.assertEqual(st["tabs"][0]["group_name"], gname)
