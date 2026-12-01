import tempfile
import time
import unittest
from pathlib import Path

from workbench import platform_os, relay_push, remote_screen, ssh_nodes, tab_bridge
from workbench.store import Problem, Store, claim, confirm, create_candidate, finish


class Wave2Wave3ExtensionsNodesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")

    def test_single_tab_grant_verification_and_auto_revoke_on_task_finish(self):
        with self.store.tx() as db:
            tid = create_candidate(db, {
                "line": "personal",
                "title": "单页授权测试",
                "body": "检查页面状态",
                "flow": "quick",
                "agent": "codex",
                "reviewer": "codex",
                "criteria": "",
            })
            confirm(db, [{"id": tid, "version": 1}])
            grant = tab_bridge.create_grant(
                db,
                line_id="personal",
                task_id=tid,
                tab_id="42",
                url="https://app.example.com/dashboard?a=1",
                title="Dashboard",
            )
            self.assertTrue(grant["active"])
            self.assertEqual(grant["origin"], "https://app.example.com")

            # Reject wrong token, wrong tab_id, wrong origin
            with self.assertRaises(Problem):
                tab_bridge.push_tab_snapshot(db, grant["grant_id"], "wrong-token", {"tab_id": "42", "url": "https://app.example.com"})
            with self.assertRaises(Problem):
                tab_bridge.push_tab_snapshot(db, grant["grant_id"], grant["token"], {"tab_id": "99", "url": "https://app.example.com"})
            with self.assertRaises(Problem):
                tab_bridge.push_tab_snapshot(db, grant["grant_id"], grant["token"], {"tab_id": "42", "url": "https://evil.example.org"})

            # Valid snapshot push succeeds
            pushed = tab_bridge.push_tab_snapshot(db, grant["grant_id"], grant["token"], {
                "tab_id": "42",
                "url": "https://app.example.com/settings",
                "title": "Settings",
                "text_excerpt": "Status: OK",
                "dom_nodes": 120,
            })
            self.assertEqual(pushed["last_snapshot"]["text_excerpt"], "Status: OK")

            # Auto-revoked when task completes
            job = claim(db, {"codex"})
            finish(db, job, {"output": "完成"})
            active_grants = tab_bridge.list_grants(db, line="personal", include_revoked=False)
            self.assertEqual(active_grants, [])
            with self.assertRaises(Problem):
                tab_bridge.push_tab_snapshot(db, grant["grant_id"], grant["token"], {"tab_id": "42", "url": "https://app.example.com"})

    def test_remote_screen_idle_expiry_capture_and_stop(self):
        mgr = remote_screen.RemoteScreenManager()
        sess = mgr.start_session(task_id="t1", line_id="personal", mode="window", window_title="Terminal", ttl_seconds=60)
        sid = sess["session_id"]
        png = mgr.capture_frame(sid, capture_fn=lambda title: b"\x89PNG\r\n\x1a\nMOCK" + title.encode())
        self.assertTrue(png.startswith(b"\x89PNG"))
        act = mgr.forward_input(sid, {"kind": "click", "x": 100, "y": 200}, driver_fn=lambda k, a: {"ok": True, "kind": k})
        self.assertTrue(act["ok"])
        stopped = mgr.stop_session(sid)
        self.assertTrue(stopped["stopped"])

        # Idle expiry check
        s2 = mgr.start_session(ttl_seconds=15)
        with mgr._lock:
            mgr._sessions[s2["session_id"]]["expires_at"] = time.time() - 1
        with self.assertRaises(Problem) as ctx:
            mgr.capture_frame(s2["session_id"], capture_fn=lambda _: b"x")
        self.assertEqual(ctx.exception.status, 410)

    def test_platform_os_linux_and_macos_abstractions(self):
        self.assertEqual(platform_os.os_kind("Darwin"), "macos")
        self.assertEqual(platform_os.os_kind("Linux"), "linux")
        unit = platform_os.render_systemd_unit(python_bin="/usr/bin/python3", workdir="/srv/veeco", data_dir="/srv/veeco/.runtime")
        self.assertIn("ExecStart=/usr/bin/python3 /srv/veeco/app.py serve", unit)
        self.assertIn('Environment="APLIOT_DATA_DIR=/srv/veeco/.runtime"', unit)
        caps = platform_os.platform_capabilities()
        self.assertIn(caps["os"], ("macos", "linux", "other"))

    def test_ssh_nodes_validation_and_mocked_execution(self):
        with self.store.tx() as db:
            # Reject shell injection in host, workdir, cmd_template
            with self.assertRaises(Problem):
                ssh_nodes.save_node(db, {"name": "bad", "host": "10.0.0.1;rm -rf /"})
            with self.assertRaises(Problem):
                ssh_nodes.save_node(db, {"name": "bad", "host": "10.0.0.1", "workdir": "~/app && whoami"})
            with self.assertRaises(Problem):
                ssh_nodes.save_node(db, {"name": "bad", "host": "10.0.0.1", "cmd_template": "codex; id"})

            node = ssh_nodes.save_node(db, {
                "name": "gpu-linux",
                "line": "personal",
                "host": "10.0.0.88",
                "user": "ubuntu",
                "port": 2222,
                "workdir": "~/repos/app",
                "cmd_template": "codex exec -",
            })
            tested = ssh_nodes.test_node(db, node["id"], runner_fn=lambda args, inp: (0, "Linux x86_64\n", ""))
            self.assertEqual(tested["last_status"], "ok")
            self.assertEqual(tested["platform"], "Linux x86_64")

            res = ssh_nodes.run_remote_cli(tested, "check status", runner_fn=lambda args, inp: (0, "REMOTE_DONE", ""))
            self.assertEqual(res["output"], "REMOTE_DONE")

            deleted = ssh_nodes.delete_node(db, node["id"])
            self.assertTrue(deleted["deleted"])

    def test_relay_push_ssrf_and_redacted_dispatch(self):
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                relay_push.save_relay_config(db, {"push_webhook_url": "http://public.example.com/hook"})
            with self.assertRaises(Problem):
                relay_push.save_relay_config(db, {"relay_url": "http://169.254.169.254/latest/meta-data"})

            cfg = relay_push.save_relay_config(db, {
                "enabled": True,
                "device_label": "iPhone 16 Pro",
                "push_webhook_url": "https://push.example.com/notify",
                "push_events": ["blocked", "done"],
            })
            self.assertTrue(cfg["enabled"])

            sent_payloads = []
            res = relay_push.dispatch_push(
                db,
                event_kind="blocked",
                title="等待登录接管",
                task_id="t99",
                line_id="personal",
                post_fn=lambda url, body: sent_payloads.append((url, body)) or {"sent": True},
            )
            self.assertTrue(res["sent"])
            self.assertEqual(sent_payloads[0][0], "https://push.example.com/notify")
            self.assertEqual(sent_payloads[0][1]["app"], "Veeco")

            skipped = relay_push.dispatch_push(db, event_kind="takeover", title="filtered", post_fn=lambda u, b: {"sent": True})
            self.assertFalse(skipped["sent"])


if __name__ == "__main__":
    unittest.main()
