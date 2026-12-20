"""Unit tests for native iroh QUIC P2P sidecar manager (`workbench/p2p_tunnel.py`)."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from workbench import p2p_tunnel


class TestP2PTunnelManager(unittest.TestCase):
    def test_graceful_unavailable_when_binary_missing(self) -> None:
        mgr = p2p_tunnel.P2PTunnelManager()
        with tempfile.TemporaryDirectory() as td, \
             mock.patch.object(p2p_tunnel, "ensure_p2p_helper", return_value=""):
            st = mgr.ensure_started(Path(td), target_port=8765)
            self.assertEqual(st["status"], "idle")
            self.assertEqual(st["detail"], "binary_missing")
            info = mgr.get_client_info()
            self.assertFalse(info["enabled"])
            self.assertFalse(info["ready"])
            self.assertEqual(info["auth_token"], "")

    def test_parse_addr_event_and_redact_health(self) -> None:
        mgr = p2p_tunnel.P2PTunnelManager()
        mgr._generation = 7
        mgr._helper_bin = "/bin/echo"
        mgr._auth_token = "supersecret32byteauthtoken123456"

        class DummyProc:
            def poll(self):
                return None

        mgr._proc = DummyProc()  # type: ignore[assignment]
        mgr._parse_event_line(
            json.dumps(
                {
                    "event": "addr",
                    "node_id": "abc123def4567890" * 4,
                    "relay_url": "https://aps1-1.relay.iroh.network/",
                    "direct_addrs": ["192.168.1.14:51234"],
                    "alpn": "veeco/p2p/1",
                }
            ),
            gen=7,
        )
        # Stale generation event must be ignored
        mgr._parse_event_line(json.dumps({"event": "addr", "node_id": "WRONG"}), gen=6)

        info = mgr.get_client_info()
        self.assertTrue(info["enabled"])
        self.assertTrue(info["ready"])
        self.assertEqual(info["node_id"], "abc123def4567890" * 4)
        self.assertEqual(info["auth_token"], "supersecret32byteauthtoken123456")
        self.assertEqual(info["direct_addrs"], ["192.168.1.14:51234"])

        health = mgr.get_health_status()
        self.assertEqual(health["status"], "ok")
        self.assertIn("abc123def456", health["detail"])
        self.assertNotIn("supersecret32byteauthtoken123456", json.dumps(health))

    def test_live_helper_binary_starts_emits_addr_and_stops(self) -> None:
        helper = p2p_tunnel.ensure_p2p_helper(None)
        if not helper:
            self.skipTest("veeco-p2p-helper binary not built")
        mgr = p2p_tunnel.P2PTunnelManager()
        with tempfile.TemporaryDirectory() as td:
            mgr.ensure_started(Path(td), target_port=8765)
            try:
                ready = False
                for _ in range(40):
                    info = mgr.get_client_info()
                    if info.get("ready") and info.get("node_id"):
                        ready = True
                        break
                    time.sleep(0.2)
                self.assertTrue(ready, msg=f"helper did not become ready: {mgr.get_client_info()}")
                info = mgr.get_client_info()
                self.assertEqual(len(info["node_id"]), 64)
                self.assertTrue((Path(td) / "p2p_node.key").is_file())
                self.assertEqual(mgr.get_health_status()["status"], "ok")
                self.assertNotIn(info["auth_token"], json.dumps(mgr.get_health_status()))
            finally:
                mgr.stop()
            self.assertFalse(mgr.get_client_info()["ready"])


if __name__ == "__main__":
    unittest.main()
