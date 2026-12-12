from __future__ import annotations

import http.cookiejar
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib import request

from workbench import secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Problem, Store, confirm, create_candidate, digest, now, pin_map, set_pinned


class BotTaskPinTests(unittest.TestCase):
    def test_matter_task_candidate_bidirectional_pin_sync(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                cid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "持续关注：优化任务列表置顶交互",
                        "body": "在右侧任务栏支持置顶",
                        "flow": "build",
                        "agent": "codex",
                    },
                )
                secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                cand_matter = secretary_store.find_matter_by_link(db, "candidate", cid)
                self.assertIsNotNone(cand_matter)
                mid = str(cand_matter["id"])

                # 1) Pinning the candidate-backed matter syncs pin:candidate:<cid>
                res_pin = set_pinned(db, "matter", mid, True)
                self.assertTrue(res_pin["ok"])
                self.assertTrue(res_pin["pinned"])
                self.assertGreater(res_pin["pinned_at"], 0)
                pins = pin_map(db)
                self.assertEqual(pins.get(("matter", mid)), res_pin["pinned_at"])
                self.assertEqual(pins.get(("candidate", cid)), res_pin["pinned_at"])

                # 2) Confirming the candidate migrates pin:candidate:<cid> -> pin:task:<cid> and keeps matter pinned
                confirm(db, [{"id": cid, "version": 1}])
                secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                task_matter = secretary_store.find_matter_by_link(db, "task", cid)
                self.assertIsNotNone(task_matter)
                t_mid = str(task_matter["id"])
                ws = secretary_prep.build_workspace(db, store_root=store.root, tab="all")
                self.assertEqual(ws["counts"]["pinned"], 1)
                active_hit = next((m for m in ws["matters"] if m["id"] == t_mid), None)
                self.assertIsNotNone(active_hit)
                self.assertGreater(int(active_hit["pinned_at"] or 0), 0)

                det = secretary_prep.get_matter_detail(db, t_mid, store_root=store.root)
                self.assertGreater(int(det["matter"]["pinned_at"] or 0), 0)

                # 3) Unpinning via task:<cid> clears both pin:task:<cid> and pin:matter:<mid>
                res_unpin = set_pinned(db, "task", cid, False)
                self.assertFalse(res_unpin["pinned"])
                self.assertEqual(res_unpin["pinned_at"], 0)
                pins_after = pin_map(db)
                self.assertNotIn(("task", cid), pins_after)
                self.assertNotIn(("candidate", cid), pins_after)
                self.assertNotIn(("matter", t_mid), pins_after)

                ws_after = secretary_prep.build_workspace(db, store_root=store.root, tab="all")
                self.assertEqual(ws_after["counts"]["pinned"], 0)

                # 4) Pinning via task:<cid> syncs pin:matter:<mid>, and unpinning via matter clears pin:task:<cid>
                res_repin = set_pinned(db, "task", cid, True)
                self.assertTrue(res_repin["pinned"])
                pins_repin = pin_map(db)
                self.assertGreater(pins_repin.get(("task", cid), 0), 0)
                self.assertGreater(pins_repin.get(("matter", t_mid), 0), 0)

                set_pinned(db, "matter", t_mid, False)
                self.assertEqual(pin_map(db), {})

    def test_pinned_archived_matter_retained_beyond_120_limit(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            base_ts = now() - 86400
            with store.tx() as db:
                old_tid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "重点长期复盘：核心链路延迟基线",
                        "body": "归档后仍需置顶持续关注",
                        "flow": "quick",
                        "agent": "codex",
                    },
                )
                confirm(db, [{"id": old_tid, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (base_ts, old_tid))
                db.execute(
                    "INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)",
                    (old_tid, "核心链路 p95 稳定在 42ms。", "", base_ts),
                )
                secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                old_mat = secretary_store.find_matter_by_link(db, "task", old_tid)
                self.assertIsNotNone(old_mat)
                old_mid = str(old_mat["id"])
                secretary_prep.auto_verify_matter(db, old_mid, expected_revision=old_mat["revision"])
                db.execute(
                    "UPDATE bot_matters SET bucket='archived', sub_bucket='done', updated_at=? WHERE id=?",
                    (base_ts, old_mid),
                )

                # Insert 128 newer archived matters so old_mid falls past the default limit=120
                for idx in range(128):
                    ts_i = base_ts + 100 + idx
                    m_i = secretary_store.upsert_matter(
                        db,
                        source_fingerprint=f"manual:arch-bulk-{idx:03d}",
                        line="personal",
                        title=f"常规历史已完成事项 {idx:03d}",
                        bucket="archived",
                        sub_bucket="done",
                        digest_md="已完成",
                    )
                    db.execute("UPDATE bot_matters SET updated_at=? WHERE id=?", (ts_i, m_i["id"]))

                ws_unpinned = secretary_prep.build_workspace(
                    db, store_root=store.root, tab="all"
                )
                unpinned_ids = {m["id"] for m in ws_unpinned["archived_matters"]}
                self.assertNotIn(old_mid, unpinned_ids)

                # Once pinned, old_mid is always hydrated and sorted to the front of archived_matters
                set_pinned(db, "matter", old_mid, True)
                ws_pinned = secretary_prep.build_workspace(
                    db, store_root=store.root, tab="all"
                )
                self.assertEqual(ws_pinned["counts"]["pinned"], 1)
                self.assertTrue(ws_pinned["archived_matters"])
                self.assertEqual(ws_pinned["archived_matters"][0]["id"], old_mid)
                self.assertGreater(int(ws_pinned["archived_matters"][0]["pinned_at"] or 0), 0)

    def test_invalid_matter_pin_raises_404(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                with self.assertRaises(Problem) as ctx:
                    set_pinned(db, "matter", "non-existent-matter-id", True)
                self.assertEqual(ctx.exception.status, 404)

    def test_http_api_pin_endpoint_supports_matter_kind(self) -> None:
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ,
            {
                "APLIOT_DISABLE_LAN": "1",
                "APLIOT_DISABLE_RELAY": "1",
                "APLIOT_DISABLE_REMOTE_ACCESS": "1",
                "APLIOT_DISABLE_UPDATE_CHECK": "1",
            },
        ):
            store = Store(folder)
            with store.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("pin-token"), now() + 900))
                tid = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "API 置顶联动测试任务",
                        "body": "测试 /api/pin kind=matter",
                        "flow": "build",
                        "agent": "codex",
                    },
                )
                confirm(db, [{"id": tid, "version": 1}])
                secretary_prep.sync_matters_from_sources(db, store_root=store.root)
                mat = secretary_store.find_matter_by_link(db, "task", tid)
                self.assertIsNotNone(mat)
                mid = str(mat["id"])

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                jar = http.cookiejar.CookieJar()
                opener = request.build_opener(request.HTTPCookieProcessor(jar))
                pair_req = request.Request(
                    f"http://127.0.0.1:{port}/api/pair",
                    data=json.dumps({"code": "pin-token", "device": "unit-pin"}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with opener.open(pair_req, timeout=5) as pair_resp:
                    self.assertEqual(pair_resp.status, 200)

                req = request.Request(
                    f"http://127.0.0.1:{port}/api/pin",
                    data=json.dumps({"kind": "matter", "id": mid, "pinned": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with opener.open(req, timeout=5) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["kind"], "matter")
                self.assertEqual(payload["id"], mid)
                self.assertTrue(payload["pinned"])
                self.assertGreater(payload["pinned_at"], 0)

                state_req = request.Request(f"http://127.0.0.1:{port}/api/state", method="GET")
                with opener.open(state_req, timeout=5) as s_resp:
                    st_payload = json.loads(s_resp.read().decode("utf-8"))
                t_state = next((x for x in st_payload["tasks"] if x["id"] == tid), None)
                self.assertIsNotNone(t_state)
                self.assertEqual(t_state["pinned_at"], payload["pinned_at"])
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
