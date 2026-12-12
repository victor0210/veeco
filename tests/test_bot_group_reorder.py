"""Unit & HTTP integration tests for Veeco Bot Group drag-and-drop custom ordering."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from workbench import bot_group, providers
from workbench.server import clear_state_snapshot_cache, handler
from workbench.store import Problem, Store, digest, now


class BotGroupReorderTests(unittest.TestCase):
    def setUp(self):
        clear_state_snapshot_cache()
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('ops','运维线')")
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('prod','产品线')")
            bot_group.ensure_master_member(db, store_root=self.store.root)
            self.b1 = bot_group.create_member(
                db,
                {"name": "Bot One", "shape": "closeup-cloud", "color": "blue", "line": "ops"},
                store_root=self.store.root,
            )
            self.b2 = bot_group.create_member(
                db,
                {"name": "Bot Two", "shape": "closeup-redpanda", "color": "amber", "line": "prod"},
                store_root=self.store.root,
            )
            self.b3 = bot_group.create_member(
                db,
                {"name": "Bot Three", "shape": "closeup-otter", "color": "mint", "line": ""},
                store_root=self.store.root,
            )

    def tearDown(self):
        clear_state_snapshot_cache()
        self.tmp.cleanup()

    def test_reorder_keeps_master_pinned_and_syncs_all_views(self):
        with self.store.tx() as db:
            # Initial order: master, b3 (newest), b2, b1
            initial_ids = [m["id"] for m in bot_group.list_members(db, store_root=self.store.root)]
            self.assertEqual(initial_ids, ["master", self.b3["id"], self.b2["id"], self.b1["id"]])

            # Reorder sub-bots to b1, b3, b2 (even if 'master' is passed at the end or duplicated)
            updated = bot_group.reorder_members(
                db,
                {"member_ids": [self.b1["id"], self.b3["id"], self.b1["id"], "master", self.b2["id"]]},
                store_root=self.store.root,
            )
            expected = ["master", self.b1["id"], self.b3["id"], self.b2["id"]]
            self.assertEqual([m["id"] for m in updated], expected)
            self.assertEqual([m["sort_order"] for m in updated], [0, 1, 2, 3])

            # Fast /api/state roster summary reflects exact same order
            roster = bot_group.list_roster_summary(db)
            self.assertEqual([m["id"] for m in roster], expected)
            self.assertEqual([m["sort_order"] for m in roster], [0, 1, 2, 3])

            # Partial list puts specified IDs first and preserves relative order of remaining sub-bots
            partial = bot_group.reorder_members(db, [self.b2["id"]], store_root=self.store.root)
            self.assertEqual(
                [m["id"] for m in partial],
                ["master", self.b2["id"], self.b1["id"], self.b3["id"]],
            )

            # Creating a new sub-bot places it directly under master while preserving custom order of existing bots
            b4 = bot_group.create_member(
                db,
                {"name": "Bot Four", "shape": "cloud", "color": "teal"},
                store_root=self.store.root,
            )
            after_create = [m["id"] for m in bot_group.list_members(db, store_root=self.store.root)]
            self.assertEqual(
                after_create,
                ["master", b4["id"], self.b2["id"], self.b1["id"], self.b3["id"]],
            )

    def test_reorder_validation_errors(self):
        with self.store.tx() as db:
            with self.assertRaises(Problem) as ctx_bad_payload:
                bot_group.reorder_members(db, {" wrong_key": []}, store_root=self.store.root)
            self.assertEqual(ctx_bad_payload.exception.status, 400)

            with self.assertRaises(Problem) as ctx_bad_item:
                bot_group.reorder_members(db, {"member_ids": [{"id": self.b1["id"]}]}, store_root=self.store.root)
            self.assertEqual(ctx_bad_item.exception.status, 400)

            with self.assertRaises(Problem) as ctx_unknown:
                bot_group.reorder_members(db, {"member_ids": ["bot_nonexistent"]}, store_root=self.store.root)
            self.assertEqual(ctx_unknown.exception.status, 404)

            # Archived bot cannot be reordered as active
            bot_group.delete_member(db, self.b2["id"])
            with self.assertRaises(Problem) as ctx_archived:
                bot_group.reorder_members(db, {"member_ids": [self.b2["id"], self.b1["id"]]}, store_root=self.store.root)
            self.assertEqual(ctx_archived.exception.status, 404)

    def test_http_reorder_endpoint_and_workspace_etag_invalidation(self):
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("reorder-pair"), now() + 3600))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            pair_req = urllib.request.Request(
                f"{base}/api/pair",
                data=json.dumps({"code": "reorder-pair", "device": "ut-reorder"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with opener.open(pair_req, timeout=10) as resp:
                cookie = (resp.headers.get("Set-Cookie") or "").split(";", 1)[0]

            def _req(path: str, payload: dict | None = None, extra_headers: dict | None = None):
                hdrs = {"Cookie": cookie}
                data_bytes = None
                method = "GET"
                if payload is not None:
                    hdrs["Content-Type"] = "application/json"
                    data_bytes = json.dumps(payload).encode("utf-8")
                    method = "POST"
                if extra_headers:
                    hdrs.update(extra_headers)
                r = urllib.request.Request(f"{base}{path}", data=data_bytes, headers=hdrs, method=method)
                with opener.open(r, timeout=10) as res:
                    return res.status, dict(res.headers), json.loads(res.read().decode("utf-8"))

            status1, hdrs1, ws1 = _req("/api/bot/v4/workspace?tab=all")
            self.assertEqual(status1, 200)
            etag1 = hdrs1.get("ETag") or ""
            self.assertEqual(
                [m["id"] for m in ws1["bot_group"]["members"]],
                ["master", self.b3["id"], self.b2["id"], self.b1["id"]],
            )

            target_sub_order = [self.b1["id"], self.b2["id"], self.b3["id"]]
            status_ro, _, ro_body = _req("/api/bot/group/reorder", {"member_ids": target_sub_order})
            self.assertEqual(status_ro, 200)
            self.assertTrue(ro_body.get("ok"))
            expected_all = ["master", *target_sub_order]
            self.assertEqual([m["id"] for m in ro_body["bot_group"]["members"]], expected_all)

            # Subsequent /api/bot/v4/workspace with old If-None-Match MUST NOT return stale 304
            status2, hdrs2, ws2 = _req(
                "/api/bot/v4/workspace?tab=all",
                extra_headers={"If-None-Match": etag1} if etag1 else None,
            )
            self.assertEqual(status2, 200)
            if etag1:
                self.assertNotEqual(hdrs2.get("ETag"), etag1)
            self.assertEqual([m["id"] for m in ws2["bot_group"]["members"]], expected_all)

            # /api/state fast roster summary also matches
            _, _, st_body = _req("/api/state")
            self.assertEqual([m["id"] for m in st_body["bot"]["members"]], expected_all)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
