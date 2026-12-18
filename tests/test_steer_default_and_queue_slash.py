"""Comprehensive tests for default immediate steer, explicit /queue, and task card feedback."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from urllib import error, request

from workbench import (
    agent_core,
    agents,
    bot_group,
    bot_hub,
    line_routing,
    secretary_graph,
    server as srv,
    session_scope,
    store as st_mod,
    task_queue,
    task_sessions,
    task_todolist,
    turn_grant,
    uploads,
)


class SteerDefaultAndQueueSlashTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.store = st_mod.Store(self.tmp)
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('demo','Demo')")
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('other','Other')")

    def _new_task(self, db, *, line="demo", title="实现导出", body="先做一版", flow="build", agent="codex", phases=None):
        tid = st_mod.create_candidate(db, {
            "line": line, "title": title, "body": body, "flow": flow, "agent": agent, "reviewer": agent,
        })
        bot_group.stamp_task_owner_bot(db, tid, "master")
        st_mod.confirm(db, [{"id": tid, "version": 1}])
        if phases:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_phases:" + tid, st_mod.pack(phases)))
        return tid

    def test_multistage_preserves_completed_steps_and_review_walks_back(self) -> None:
        with self.store.tx() as db:
            tid = self._new_task(db, phases=["调研", "设计", "研发", "验收"])
            db.executemany(
                "INSERT INTO steps(task,stage,output,agent,created) VALUES(?,?,?,?,?)",
                [
                    (tid, 0, "调研完成", "codex", st_mod.now()),
                    (tid, 1, "设计完成", "codex", st_mod.now()),
                ],
            )
            db.execute("UPDATE tasks SET status='running', stage=2, lease='L2' WHERE id=?", (tid,))
            rev = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]
            res = st_mod.task_action(db, tid, "material", {"revision": rev, "body": "加上 CSV 转义"})
            self.assertTrue(res["interrupted"])
            self.assertEqual(res["stage"], 2)
            self.assertEqual(res["cancel_leases"], {tid: "L2"})
            t = st_mod.one(db, "SELECT status, stage, lease FROM tasks WHERE id=?", (tid,))
            self.assertEqual((t["status"], t["stage"], t["lease"]), ("queued", 2, ""))
            kept_stages = [r["stage"] for r in st_mod.rows(db, "SELECT stage FROM steps WHERE task=? ORDER BY stage", (tid,))]
            self.assertEqual(kept_stages, [0, 1])

            # Review stage (stage=3) walks back to previous non-review stage (stage=2)
            db.execute("INSERT INTO steps(task,stage,output,agent,created) VALUES(?,?,?,?,?)",
                       (tid, 2, "研发完成", "codex", st_mod.now()))
            db.execute("UPDATE tasks SET status='running', stage=3, lease='L3' WHERE id=?", (tid,))
            rev2 = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]
            res2 = st_mod.task_action(db, tid, "material", {"revision": rev2, "body": "按钮对齐再调一下"})
            self.assertEqual(res2["stage"], 2)
            kept2 = [r["stage"] for r in st_mod.rows(db, "SELECT stage FROM steps WHERE task=? ORDER BY stage", (tid,))]
            self.assertEqual(kept2, [0, 1])

    def test_single_stage_review_steer_detects_mid_exec(self) -> None:
        with self.store.tx() as db:
            tid = self._new_task(db, phases=["独立验收"])
            st_mod.event(db, tid, "material", "重点查一下空值")
            task_queue.set_steer_feedback(db, tid, state="injected", text="重点查一下空值")
            reason = task_sessions._detect_resume_reason(
                db, tid, lane="review", since_event_id=0,
                current_round=1, last_round=1, current_stage=0, last_stage=0,
            )
            # since_event_id=0 yields empty recent, test with watermark=1
            first_eid = db.execute("SELECT MIN(id) FROM events WHERE task=?", (tid,)).fetchone()[0]
            reason2 = task_sessions._detect_resume_reason(
                db, tid, lane="review", since_event_id=first_eid - 1 if first_eid > 1 else 1,
                current_round=1, last_round=1, current_stage=0, last_stage=0,
            )
            self.assertEqual(reason2, "mid_exec")
            self.assertEqual(reason, "review_recheck")

    def test_queued_task_default_appends_material_and_slash_queue_enqueues(self) -> None:
        with self.store.tx() as db:
            tid = self._new_task(db, agent="local")
            res = st_mod.steer_task(db, tid, "先看日志", source="bot_chat")
            self.assertTrue(res.get("appended"))
            self.assertFalse(res.get("interrupted"))
            self.assertFalse(task_queue.list_queue(db, tid))
            fb = task_queue.get_steer_feedback(db, tid)
            self.assertEqual(fb["state"], "appended")

            # Explicit enqueue adds to task_queue
            items = task_queue.enqueue_message(db, tid, "下一轮再做导出")
            self.assertEqual(len(items), 1)

            # Claim sees material and flips steer_feedback to injected
            job = st_mod.claim(db, {"local"})
            self.assertIsNotNone(job)
            self.assertTrue(any("先看日志" in m["body"] for m in job["materials"]))
            self.assertEqual(task_queue.get_steer_feedback(db, tid)["state"], "injected")

    def test_publishing_and_turn_grant_guard_before_writing_events(self) -> None:
        with self.store.tx() as db:
            tid_pub = self._new_task(db)
            db.execute("UPDATE tasks SET status='publishing' WHERE id=?", (tid_pub,))
            ev_before = db.execute("SELECT count(*) FROM events WHERE task=?", (tid_pub,)).fetchone()[0]
            rev_pub = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid_pub,))["revision"]
            with self.assertRaises(st_mod.Problem) as ctx_pub:
                st_mod.task_action(db, tid_pub, "material", {"revision": rev_pub, "body": "改一下"})
            self.assertEqual(ctx_pub.exception.status, 409)
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE task=?", (tid_pub,)).fetchone()[0], ev_before)
            # /queue still allowed for publishing
            self.assertEqual(len(task_queue.enqueue_message(db, tid_pub, "发布完再补")), 1)

            # turn_grant blocks BOTH steer and /queue without mutating events or deleting grant
            tid_tg = self._new_task(db)
            db.execute("UPDATE tasks SET status='running', lease='LTG' WHERE id=?", (tid_tg,))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (turn_grant.KEY + tid_tg, "{}"))
            ev_tg_before = db.execute("SELECT count(*) FROM events WHERE task=?", (tid_tg,)).fetchone()[0]
            rev_tg = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid_tg,))["revision"]
            with self.assertRaises(st_mod.Problem) as ctx_tg:
                st_mod.task_action(db, tid_tg, "material", {"revision": rev_tg, "body": "就这样"})
            self.assertEqual(ctx_tg.exception.status, 409)
            with self.assertRaises(st_mod.Problem) as ctx_tg_q:
                task_queue.enqueue_message(db, tid_tg, "排个队")
            self.assertEqual(ctx_tg_q.exception.status, 409)
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE task=?", (tid_tg,)).fetchone()[0], ev_tg_before)
            self.assertIsNotNone(db.execute("SELECT 1 FROM meta WHERE key=?", (turn_grant.KEY + tid_tg,)).fetchone())
            self.assertEqual(st_mod.one(db, "SELECT lease FROM tasks WHERE id=?", (tid_tg,))["lease"], "LTG")

    def test_remote_enqueue_allowed(self) -> None:
        with self.store.tx() as db:
            tid = self._new_task(db)
            db.execute("UPDATE tasks SET status='remote' WHERE id=?", (tid,))
            items = task_queue.enqueue_message(db, tid, "远端结束后补测")
            self.assertEqual(len(items), 1)

    def test_lease_guarded_cancel_does_not_kill_new_lease(self) -> None:
        tid = "task-lease-race"
        agents.register_active_lease(tid, "lease-new")
        try:
            with patch.object(agents.acp_client, "cancel_task", return_value=True) as m_acp, \
                 patch.object(agents.claude_client, "cancel_task", return_value=True) as m_cl, \
                 patch.object(agents.codex_client, "cancel_task", return_value=True) as m_cdx:
                self.assertFalse(agents.cancel_task_process(tid, expected_lease="lease-old"))
                m_acp.assert_not_called()
                m_cl.assert_not_called()
                m_cdx.assert_not_called()

                self.assertTrue(agents.cancel_task_process(tid, expected_lease="lease-new"))
                m_acp.assert_called_once_with(tid)
        finally:
            agents.unregister_active_lease(tid, "lease-new")

    def test_steer_feedback_cleared_on_finish_early_returns_and_stop(self) -> None:
        with self.store.tx() as db:
            tid = self._new_task(db, flow="quick", agent="local")
            task_queue.set_steer_feedback(db, tid, state="restarting", text="改一下")
            job = st_mod.claim(db, {"local"})
            self.assertEqual(task_queue.get_steer_feedback(db, tid)["state"], "injected")
            # Error finish clears steer_feedback
            st_mod.finish(db, job, error="boom")
            self.assertIsNone(task_queue.get_steer_feedback(db, tid))

            # sqlite_busy finish retains steer_feedback
            tid2 = self._new_task(db, flow="quick", agent="local")
            task_queue.set_steer_feedback(db, tid2, state="restarting", text="保留")
            job2 = st_mod.claim(db, {"local"})
            st_mod.finish(db, job2, error="database is locked")
            self.assertIsNotNone(task_queue.get_steer_feedback(db, tid2))

            # stop_line_tasks clears steer_feedback
            st_mod.stop_line_tasks(db, "demo")
            self.assertIsNone(task_queue.get_steer_feedback(db, tid2))

            # finalize_preserved_draft clears steer_feedback
            tid3 = self._new_task(db, flow="brief", agent="local")
            db.execute("INSERT INTO steps(task,stage,output,agent,created) VALUES(?,?,?,?,?)",
                       (tid3, 0, "初稿完成", "local", st_mod.now()))
            task_queue.set_steer_feedback(db, tid3, state="injected", text="收口")
            st_mod.finalize_preserved_draft(db, tid3, accept_note="ok")
            self.assertIsNone(task_queue.get_steer_feedback(db, tid3))

    def test_http_queue_steer_atomic_and_wakes_workers_and_hides_cancel_leases(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + st_mod.digest("tok"), st_mod.now() + 900))
            tid = self._new_task(db, agent="codex")
            db.execute("UPDATE tasks SET status='running', lease='L-QS' WHERE id=?", (tid,))
            items = task_queue.enqueue_message(db, tid, "插队执行这条")
            msg_id = items[0]["id"]
            task_queue.record_merged_item(db, tid, title="插队执行这条", body="插队执行这条", queue_item_id=msg_id)
            rev = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]

            # Paused task cannot be queue-steered and keeps queued item
            tid_paused = self._new_task(db, agent="codex")
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid_paused,))
            p_items = task_queue.enqueue_message(db, tid_paused, "暂停后不该删")
            p_msg_id = p_items[0]["id"]
            db.execute("UPDATE tasks SET status='paused' WHERE id=?", (tid_paused,))

        with patch.dict(os.environ, {
            "APLIOT_DISABLE_LAN": "1",
            "APLIOT_DISABLE_RELAY": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        }):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.handler(self.store))
            th = threading.Thread(target=httpd.serve_forever, daemon=True)
            th.start()
            base = f"http://127.0.0.1:{httpd.server_port}"
            try:
                req_pair = request.Request(base + "/api/pair", data=json.dumps({"code": "tok"}).encode(),
                                           headers={"Content-Type": "application/json"}, method="POST")
                with request.urlopen(req_pair) as r:
                    cookie = r.headers.get("Set-Cookie", "").split(";", 1)[0]

                def post(path, body):
                    req = request.Request(base + path, data=json.dumps(body).encode(),
                                          headers={"Content-Type": "application/json", "Cookie": cookie}, method="POST")
                    with request.urlopen(req) as r:
                        return json.loads(r.read().decode())

                # Paused -> 409 and queue item retained
                with self.assertRaises(error.HTTPError) as he:
                    post("/api/task/queue/steer", {"id": tid_paused, "msg_id": p_msg_id})
                self.assertEqual(he.exception.code, 409)
                with self.store.read() as db:
                    self.assertEqual(len(task_queue.list_queue(db, tid_paused)), 1)

                # Running -> 200, cancel_and_reset_interrupted & wake_workers called, cancel_leases stripped, merged item -> running
                with patch.object(srv, "cancel_and_reset_interrupted") as m_can, \
                     patch.object(srv, "wake_workers") as m_wake:
                    res = post("/api/task/queue/steer", {"id": tid, "msg_id": msg_id, "revision": rev})
                self.assertTrue(res["interrupted"])
                self.assertEqual(res["queued_messages"], [])
                self.assertNotIn("cancel_leases", res)
                self.assertEqual(res["steer_feedback"]["state"], "restarting")
                m_can.assert_called_once()
                self.assertEqual(m_can.call_args.args[0], [{"tid": tid, "lease": "L-QS"}])
                m_wake.assert_called_once()
                with self.store.read() as db:
                    merged = task_queue.list_merged_items(db, tid)
                    self.assertEqual(merged[0]["status"], "running")

                # Duplicate call -> 404
                with self.assertRaises(error.HTTPError) as he2:
                    post("/api/task/queue/steer", {"id": tid, "msg_id": msg_id})
                self.assertEqual(he2.exception.code, 404)

                # Cross-line scope check -> 403
                with self.store.read() as db:
                    with self.assertRaises(st_mod.Problem) as he3:
                        session_scope.enforce_scoped_endpoint_access(
                            db, "/api/task/queue/steer", "POST", {"id": tid, "msg_id": "x"},
                            {"access_scope": "lines", "allowed_lines": ["other"], "allow_exec": True},
                        )
                    self.assertEqual(he3.exception.status, 403)
                    snap = srv.snapshot(db, self.store.root)
                    t_snap = next(x for x in snap["tasks"] if x["id"] == tid)
                    self.assertEqual(t_snap["steer_feedback"]["state"], "restarting")
                    msnap = srv.mobile_snapshot(db, self.store.root, lite=True)
                    t_msnap = next(x for x in msnap["tasks"] if x["id"] == tid)
                    self.assertEqual(t_msnap["steer_feedback"]["state"], "restarting")
                req_det = request.Request(base + "/api/task/" + tid, headers={"Cookie": cookie})
                with request.urlopen(req_det) as r:
                    det = json.loads(r.read().decode())
                self.assertEqual(det["steer_feedback"]["state"], "restarting")
            finally:
                httpd.shutdown()
                httpd.server_close()

    def test_interject_node_steers_queues_and_respects_savepoint(self) -> None:
        with self.store.tx() as db:
            tid = self._new_task(db)
            db.execute("UPDATE tasks SET status='running', lease='LN1' WHERE id=?", (tid,))
            rev = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]
            target = {"id": tid, "line": "demo", "status": "running", "reason": "", "revision": rev,
                      "flow": "build", "label": "研发", "matter": "", "node": ""}
            reply, ctargets, pge = agent_core._interject_node(
                db, target, "加一个空值检查", attachment_ids=[], referenced_task_ids=[], delivery_mode="steer"
            )
            self.assertIn("立即插队", reply)
            self.assertEqual(ctargets, [{"tid": tid, "lease": "LN1"}])
            self.assertIsNone(pge)

            # publishing node + /queue allowed
            db.execute("UPDATE tasks SET status='publishing' WHERE id=?", (tid,))
            rev2 = st_mod.one(db, "SELECT revision FROM tasks WHERE id=?", (tid,))["revision"]
            target_pub = {**target, "status": "publishing", "revision": rev2}
            reply_q, ctargets_q, _ = agent_core._interject_node(
                db, target_pub, "发布后补文档", attachment_ids=[], referenced_task_ids=[], delivery_mode="queue"
            )
            self.assertIn("队列", reply_q)
            self.assertEqual(ctargets_q, [])
            self.assertEqual(len(task_queue.list_queue(db, tid)), 1)

    def test_chat_turn_empty_slash_queue_raises_400(self) -> None:
        with self.store.tx() as db:
            th = bot_hub.ensure_bot_thread(db, store_root=self.tmp)["id"]
        with patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime": "local-deterministic", "default_model": "demo", "has_enabled_agent": True}), \
             patch.object(agent_core.providers, "resolve_active_provider", return_value=None), \
             patch.object(line_routing, "_resolve_routing_engine", return_value=None):
            with self.assertRaises(st_mod.Problem) as ctx:
                agent_core.chat_turn(self.store, th, "/queue   ", page_context="bot",
                                     cli_agent="codex", remember_selection=False, include_state=False)
            self.assertEqual(ctx.exception.status, 400)


if __name__ == "__main__":
    unittest.main()
