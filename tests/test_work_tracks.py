import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from workbench import agent_core, work_tracks
from workbench.server import handler
from workbench.store import (
    Problem,
    Store,
    confirm,
    create_candidate,
    delete_item,
    digest,
    now,
)


def _create_line(db, line_id: str, name: str) -> None:
    db.execute(
        "INSERT OR IGNORE INTO lines(id, name) VALUES(?,?)",
        (line_id, name),
    )


def _create_task(db, line: str, title: str, body: str = "任务说明", delivery_body: str = "") -> str:
    cid = create_candidate(
        db,
        dict(line=line, title=title, body=body, flow="quick", agent="codex", reviewer="codex"),
    )
    confirm(db, [dict(id=cid, version=1)])
    stamp = now()
    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp, cid))
    db.execute(
        "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_user', ?, ?)",
        (cid, body, stamp),
    )
    if delivery_body:
        db.execute(
            "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_assistant', ?, ?)",
            (cid, delivery_body, stamp + 1),
        )
        db.execute(
            "INSERT OR REPLACE INTO deliveries(task, body, created) VALUES(?, ?, ?)",
            (cid, delivery_body, stamp + 1),
        )
    return cid


class WorkTracksTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "data")

    def test_schema_integrity_and_zero_cost_draft_suggestion(self):
        prose = (
            "多人协作规范与 Worktree 隔离机制已就绪。\n\n"
            "### 三、接下来你怎么选？\n\n"
            "1. **直接开独立 Worktree 改造 Veeco 浏览器机制**：落地内置右侧浏览器 + 会话级标签隔离。\n"
            "2. **先收尾本任务的 GitHub Ruleset 配置**：使用 PAT 执行已生成的治理脚本。\n\n"
            "回复 1、2 或先 1 后 2。"
        )
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok"), now() + 30 * 86400, "s1", "Test"))
            _create_line(db, "veeco", "veeco")
            tid = _create_task(
                db,
                "veeco",
                "对了，开发规范上面帮我看看如何可以适配多人协作",
                "帮我看看多人协作规范",
                delivery_body=prose,
            )
            chk = db.execute("PRAGMA integrity_check").fetchone()
            self.assertEqual(chk[0], "ok")

            draft = work_tracks.suggest_track_draft(db, "task", tid, store_root=self.store.root)
            self.assertEqual(draft["recommended_state"], "waiting_me")
            self.assertTrue(draft["progress_summary"])
            self.assertTrue(draft["next_action"])
            self.assertGreaterEqual(len(draft["suggested_items"]), 2)
            titles = " ".join(it["title"] for it in draft["suggested_items"])
            self.assertIn("浏览器机制", titles)
            self.assertIn("GitHub Ruleset", titles)
            self.assertTrue(any(a["kind"] == "turn" for a in draft["suggested_anchors"]))

            # 1-click enable auto-prefills subtasks and stays idempotent on repeat calls
            res1 = work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": tid}, store_root=self.store.root)
            self.assertTrue(res1["created"])
            trk = res1["track"]
            self.assertEqual(trk["state"], "waiting_me")
            self.assertGreaterEqual(trk["subtasks_total"], 2)
            self.assertEqual(trk["subtasks_done"], 0)
            self.assertFalse(trk["has_stale_summary"])

            res2 = work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": tid}, store_root=self.store.root)
            self.assertFalse(res2["created"])
            self.assertEqual(res2["track"]["id"], trk["id"])

            # New assistant turn triggers has_stale_summary without overwriting manual notes
            db.execute(
                "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_assistant', ?, ?)",
                (tid, "新一轮补充说明", now() + 5),
            )
            detail_stale = work_tracks.get_track_detail(db, trk["id"])
            self.assertTrue(detail_stale["has_stale_summary"])

            # Updating next_action refreshes summary_turn_ref & syncs title single source of truth
            upd = work_tracks.update_track(
                db,
                {
                    "track_id": trk["id"],
                    "expected_revision": detail_stale["revision"],
                    "title": "多人协作规范与浏览器隔离收尾",
                    "next_action": "先执行 apply_github_governance.sh",
                    "track_state": "active",
                },
            )
            self.assertFalse(upd["track"]["has_stale_summary"])
            self.assertEqual(upd["track"]["title"], "多人协作规范与浏览器隔离收尾")
            self.assertEqual(upd["track"]["state"], "active")
            self.assertEqual(upd["track"]["revision"], detail_stale["revision"] + 1)

            # Stale expected_revision raises 409 Conflict with latest track payload
            with self.assertRaises(Problem) as ctx:
                work_tracks.update_track(
                    db,
                    {
                        "track_id": trk["id"],
                        "expected_revision": detail_stale["revision"],
                        "track_state": "done",
                    },
                )
            self.assertEqual(ctx.exception.status, 409)
            self.assertTrue(ctx.exception.extra and ctx.exception.extra.get("conflict"))
            self.assertEqual(ctx.exception.extra["track"]["revision"], upd["track"]["revision"])

    def test_subtask_crud_org_isolation_cycle_guard_and_cascade(self):
        with self.store.tx() as db:
            _create_line(db, "line_a", "Line A")
            _create_line(db, "line_b", "Line B")
            parent_t = _create_task(db, "line_a", "父项目：发布体系升级")
            child_a = _create_task(db, "line_a", "子任务：脚本整理")
            grandchild_a = _create_task(db, "line_a", "孙任务：补充文档")
            foreign_b = _create_task(db, "line_b", "跨线私密会话")

            parent_trk = work_tracks.enable_track(
                db,
                {"entity_kind": "task", "entity_id": parent_t, "items": [{"title": "改造脚本"}]},
            )["track"]
            item_id = parent_trk["items"][0]["id"]

            # Cross-line link must be rejected (VEECO-PROD-002)
            with self.assertRaises(Problem) as ctx:
                work_tracks.link_track_item(
                    db,
                    {"track_id": parent_trk["id"], "item_id": item_id, "linked_kind": "task", "linked_id": foreign_b},
                )
            self.assertEqual(ctx.exception.status, 403)

            # Self-link rejected
            with self.assertRaises(Problem) as ctx:
                work_tracks.link_track_item(
                    db,
                    {"track_id": parent_trk["id"], "item_id": item_id, "linked_kind": "task", "linked_id": parent_t},
                )
            self.assertEqual(ctx.exception.status, 400)

            # Same-line link succeeds and binds child's parent_track_id
            linked = work_tracks.link_track_item(
                db,
                {"track_id": parent_trk["id"], "item_id": item_id, "linked_kind": "task", "linked_id": child_a},
            )["track"]
            self.assertEqual(linked["items"][0]["linked"]["id"], child_a)
            child_detail = work_tracks.get_track_detail_for_entity(db, "task", child_a)
            self.assertIsNotNone(child_detail)
            self.assertEqual(child_detail["parent_track_id"], parent_trk["id"])
            self.assertEqual(child_detail["parent"]["entity_id"], parent_t)

            # 2-level depth cap: child track cannot link another child session
            child_item = work_tracks.upsert_track_item(
                db, {"track_id": child_detail["id"], "title": "三级测试"}
            )["item_id"]
            with self.assertRaises(Problem) as ctx:
                work_tracks.link_track_item(
                    db,
                    {"track_id": child_detail["id"], "item_id": child_item, "linked_kind": "task", "linked_id": grandchild_a},
                )
            self.assertEqual(ctx.exception.status, 400)

            # Dropped item excluded from total/done counts
            item2_id = work_tracks.upsert_track_item(
                db, {"track_id": parent_trk["id"], "title": "临时调研", "status": "done"}
            )["item_id"]
            item3_id = work_tracks.upsert_track_item(
                db, {"track_id": parent_trk["id"], "title": "放弃项", "status": "dropped"}
            )["item_id"]
            d_cnt = work_tracks.get_track_detail(db, parent_trk["id"])
            self.assertEqual(d_cnt["subtasks_total"], 2)
            self.assertEqual(d_cnt["subtasks_done"], 1)
            self.assertTrue(item2_id and item3_id)

            # Deleting child task clears parent item's linked_id without deleting parent track
            delete_item(db, "task", child_a)
            after_child_del = work_tracks.get_track_detail(db, parent_trk["id"])
            self.assertEqual(after_child_del["items"][0]["linked_id"], "")
            self.assertIsNone(after_child_del["items"][0]["linked"])

            # Deleting parent task cleans up work_tracks and work_track_items cleanly
            delete_item(db, "task", parent_t)
            self.assertIsNone(work_tracks.get_track_detail_for_entity(db, "task", parent_t))
            rem = db.execute("SELECT count(*) FROM work_track_items WHERE track_id=?", (parent_trk["id"],)).fetchone()[0]
            self.assertEqual(rem, 0)

    def test_split_track_item_candidate_confirm_and_direct_modes(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok"), now() + 30 * 86400, "s1", "Test"))
            _create_line(db, "veeco", "veeco")
            parent_t = _create_task(db, "veeco", "Veeco 长期体验优化")
            trk = work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": parent_t,
                    "progress_summary": "已完成初版设计",
                    "items": [{"title": "改造浏览器会话隔离"}, {"title": "补齐移动端恢复条"}],
                },
            )["track"]
            it1, it2 = trk["items"][0]["id"], trk["items"][1]["id"]

            # Mode 1: candidate -> manual confirm promotes link and attaches parent_track_id
            sp_cand = work_tracks.split_track_item(
                db, {"track_id": trk["id"], "item_id": it1, "mode": "candidate"}
            )
            self.assertEqual(sp_cand["created_kind"], "candidate")
            cid = sp_cand["created_id"]
            self.assertEqual(sp_cand["track"]["items"][0]["linked_kind"], "candidate")

            confirm(db, [dict(id=cid, version=1)])
            after_confirm = work_tracks.get_track_detail(db, trk["id"])
            self.assertEqual(after_confirm["items"][0]["linked_kind"], "task")
            child1 = work_tracks.get_track_detail_for_entity(db, "task", cid)
            self.assertIsNotNone(child1)
            self.assertEqual(child1["parent_track_id"], trk["id"])

            # Mode 2: direct -> immediately confirmed & linked
            sp_dir = work_tracks.split_track_item(
                db,
                {
                    "track_id": trk["id"],
                    "item_id": it2,
                    "mode": "direct",
                    "prompt": "重点验证 390x844 窄屏",
                },
            )
            self.assertEqual(sp_dir["created_kind"], "task")
            child2_id = sp_dir["created_id"]
            child2 = work_tracks.get_track_detail_for_entity(db, "task", child2_id)
            self.assertIsNotNone(child2)
            self.assertEqual(child2["parent_track_id"], trk["id"])
            cand_row = db.execute("SELECT body FROM candidates WHERE id=?", (child2_id,)).fetchone()
            self.assertIn("Veeco 长期体验优化", cand_row["body"])
            self.assertIn("重点验证 390x844 窄屏", cand_row["body"])

    def test_http_endpoints_and_state_snapshots(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok"), now() + 30 * 86400, "s1", "Test"))
            _create_line(db, "veeco", "veeco")
            tid = _create_task(db, "veeco", "主任务 HTTP 测试", delivery_body="已完成初版。\n1. 先跑单测\n2. 再做视觉验收")
            th = agent_core.ensure_thread(db, line="veeco", store_root=self.store.root)
            th_id = th["id"]

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        def _req(path: str, payload: dict | None = None):
            url = f"http://127.0.0.1:{port}{path}"
            if payload is None:
                req = Request(url, headers={"Cookie": "apliot=tok"}, method="GET")
            else:
                req = Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": "apliot=tok"},
                    method="POST",
                )
            try:
                with urlopen(req, timeout=5) as resp:
                    return resp.status, json.loads(resp.read().decode("utf-8"))
            except HTTPError as err:
                return err.code, json.loads(err.read().decode("utf-8"))

        with patch("workbench.server.wake_workers", return_value=None):
            # Suggest draft
            st, data = _req("/api/tracks/suggest", {"entity_kind": "task", "entity_id": tid})
            self.assertEqual(st, 200)
            self.assertIn("draft", data)

            # Enable on task & thread
            st, en = _req("/api/tracks/enable", {"entity_kind": "task", "entity_id": tid})
            self.assertEqual(st, 200)
            track_id = en["track"]["id"]
            st, _ = _req("/api/tracks/enable", {"entity_kind": "thread", "entity_id": th_id, "auto_prefill": False})
            self.assertEqual(st, 200)

            # /api/state & /api/state?scope=mobile include lightweight track summary
            st, snap = _req("/api/state")
            self.assertEqual(st, 200)
            task_entry = next(x for x in snap["tasks"] if x["id"] == tid)
            self.assertEqual(task_entry["track"]["id"], track_id)
            th_entry = next(x for x in snap["agent_threads"] if x["id"] == th_id)
            self.assertIsNotNone(th_entry["track"])

            st, msnap = _req("/api/state?scope=mobile")
            self.assertEqual(st, 200)
            mtask = next(x for x in msnap["tasks"] if x["id"] == tid)
            self.assertEqual(mtask["track"]["id"], track_id)
            mth = next(x for x in msnap["agent_threads"] if x["id"] == th_id)
            self.assertIsNotNone(mth["track"])

            # Detail endpoints include track_detail
            st, td = _req(f"/api/task/{tid}")
            self.assertEqual(st, 200)
            self.assertEqual(td["track_detail"]["id"], track_id)

            st, thd = _req(f"/api/agent/thread/{th_id}")
            self.assertEqual(st, 200)
            self.assertIsNotNone(thd["track_detail"])

            # /api/tracks listing
            st, lst = _req("/api/tracks?line=veeco")
            self.assertEqual(st, 200)
            self.assertEqual(lst["counts"]["open"], 2)

            # Conflict 409 via HTTP
            st, c409 = _req(
                "/api/tracks/update",
                {"track_id": track_id, "expected_revision": 999, "track_state": "done"},
            )
            self.assertEqual(st, 409)
            self.assertTrue(c409.get("conflict"))
            self.assertIn("track", c409)

            # Radar status & sweep endpoints
            st, rstat = _req("/api/tracks/radar/status")
            self.assertEqual(st, 200)
            self.assertTrue(rstat.get("enabled"))
            self.assertGreater(int(rstat.get("since_ts") or 0), 0)

            st, rsweep = _req("/api/tracks/radar/sweep", {})
            self.assertEqual(st, 200)
            self.assertTrue(rsweep.get("ok"))
            self.assertIn("radar", rsweep)

            # Disable track
            st, dis = _req("/api/tracks/disable", {"track_id": track_id})
            self.assertEqual(st, 200)
            self.assertTrue(dis["removed"])

    def test_smart_radar_new_sessions_only_auto_close_hold_and_cancel(self):
        base_ts = now()
        with self.store.tx() as db:
            _create_line(db, "veeco", "veeco")
            # Set explicit cutoff timestamp
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (work_tracks.RADAR_SINCE_META_KEY, str(base_ts)))

            # 1. Historical unfinished task (created < cutoff) MUST NOT be scanned
            hist_tid = _create_task(
                db,
                "veeco",
                "历史遗留讨论（不应被扫）",
                "历史任务",
                delivery_body="接下来你怎么选？\n1. 方案 A\n2. 方案 B\n回复 1 或 2。",
            )
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts - 3600, base_ts - 3500, hist_tid))

            # 2. New trivial 1-shot greeting MUST be ignored
            triv_tid = _create_task(db, "veeco", "你好", "你好", delivery_body="你好，有什么我可以帮你的？")
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 5, base_ts + 6, triv_tid))

            # 3. New completed 1-shot task MUST be ignored
            done_tid = _create_task(
                db,
                "veeco",
                "一次性小修复",
                "帮我修一下这个拼写错误",
                delivery_body="已修复并验证，全部通过。",
            )
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 10, base_ts + 11, done_tid))

            # 4. New unfinished task with pending choices MUST be auto-captured as waiting_me
            open_tid = _create_task(
                db,
                "veeco",
                "新需求：重构支付对账脚本",
                "帮我设计支付对账重构方案",
                delivery_body="已完成现状分析。\n\n### 接下来你怎么选？\n1. **先补齐增量对账表**\n2. **先切离线回放脚本**\n\n回复 1 或 2。",
            )
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 20, base_ts + 21, open_tid))

            # 5. New paused task MUST be auto-captured as waiting_me
            paused_tid = _create_task(db, "veeco", "中断的长任务：批量导出报表", "导出最近 90 天报表")
            db.execute("UPDATE tasks SET status='paused', reason='已手动停止', created=?, updated=? WHERE id=?", (base_ts + 30, base_ts + 31, paused_tid))

            # 6. New multi-turn thread with unfinished next steps MUST be auto-captured
            th = agent_core.create_thread(db, line="veeco", title="灰度发布跟进", store_root=self.store.root)
            th_id = th["id"]
            db.execute("UPDATE agent_threads SET created=?, updated=? WHERE id=?", (base_ts + 40, base_ts + 45, th_id))
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m1", th_id, "user", "帮我整理灰度发布清单", "", "", "[]", "[]", base_ts + 41),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m2", th_id, "assistant", "初版清单已整理：\n- [ ] 检查灰度监控告警\n- [ ] 验证回滚脚本\n下一步请确认灰度比例。", "local", "local", "[]", "[]", base_ts + 42),
            )

        # Run periodic sweep
        res = work_tracks.sweep_new_sessions(self.store, now_ts=base_ts + 60)
        self.assertTrue(res["ok"])
        self.assertEqual(res["created"], 3)

        with self.store.tx() as db:
            # Verify historical & trivial & already-done were NOT added
            self.assertIsNone(work_tracks.get_track_detail_for_entity(db, "task", hist_tid))
            self.assertIsNone(work_tracks.get_track_detail_for_entity(db, "task", triv_tid))
            self.assertIsNone(work_tracks.get_track_detail_for_entity(db, "task", done_tid))

            # Verify open_tid auto-captured as waiting_me with origin='auto'
            t_open = work_tracks.get_track_detail_for_entity(db, "task", open_tid)
            self.assertIsNotNone(t_open)
            self.assertEqual(t_open["origin"], "auto")
            self.assertEqual(t_open["state"], "waiting_me")
            self.assertTrue(t_open["auto_reason"])
            self.assertGreaterEqual(t_open["subtasks_total"], 2)

            # Verify paused_tid auto-captured
            t_paused = work_tracks.get_track_detail_for_entity(db, "task", paused_tid)
            self.assertIsNotNone(t_paused)
            self.assertEqual(t_paused["state"], "waiting_me")

            # Verify thread auto-captured
            t_th = work_tracks.get_track_detail_for_entity(db, "thread", th_id)
            self.assertIsNotNone(t_th)
            self.assertEqual(t_th["origin"], "auto")
            self.assertIn(t_th["state"], ("waiting_me", "active"))

            # User puts open_tid on HOLD with future snooze -> sweep MUST respect HOLD
            work_tracks.update_track(
                db,
                {"track_id": t_open["id"], "track_state": "hold", "snooze_until": base_ts + 1000},
            )
            # User marks paused_tid CANCELLED -> permanent tombstone
            work_tracks.update_track(
                db,
                {"track_id": t_paused["id"], "track_state": "cancelled"},
            )

        # Sweep before snooze expires: hold stays hold, cancelled stays cancelled
        res2 = work_tracks.sweep_new_sessions(self.store, now_ts=base_ts + 500)
        self.assertEqual(res2["woken"], 0)
        with self.store.tx() as db:
            self.assertEqual(work_tracks.get_track_detail(db, t_open["id"])["state"], "hold")
            self.assertEqual(work_tracks.get_track_detail(db, t_paused["id"])["state"], "cancelled")
            # Default unfinished list excludes cancelled
            listed = work_tracks.list_tracks(db, include_done=False)
            listed_ids = {x["id"] for x in listed["tracks"]}
            self.assertNotIn(t_paused["id"], listed_ids)
            self.assertIn(t_open["id"], listed_ids)

        # Sweep AFTER snooze expires -> hold automatically wakes up to waiting_me!
        res3 = work_tracks.sweep_new_sessions(self.store, now_ts=base_ts + 1200)
        self.assertEqual(res3["woken"], 1)
        with self.store.tx() as db:
            woken_trk = work_tracks.get_track_detail(db, t_open["id"])
            self.assertEqual(woken_trk["state"], "waiting_me")
            self.assertEqual(woken_trk["snooze_until"], 0)
            self.assertIn("复查时间", woken_trk["auto_reason"])

            # Now user says "搞定了" in the thread -> auto-sweep closes it to 'done'
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m3", th_id, "user", "搞定了", "", "", "[]", "[]", base_ts + 1250),
            )
            db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (base_ts + 1250, th_id))

        res4 = work_tracks.sweep_new_sessions(self.store, now_ts=base_ts + 1300)
        self.assertGreaterEqual(res4["auto_closed"], 1)
        with self.store.tx() as db:
            closed_th = work_tracks.get_track_detail(db, t_th["id"])
            self.assertEqual(closed_th["state"], "done")
            listed = work_tracks.list_tracks(db, include_done=False)
            self.assertNotIn(t_th["id"], {x["id"] for x in listed["tracks"]})

    def test_suggest_draft_and_radar_parse_json_turn_events(self):
        base_ts = now()
        with self.store.tx() as db:
            _create_line(db, "veeco", "veeco")
            tid = _create_task(db, "veeco", "多轮 JSON 事件测试", "初始需求", delivery_body=None)
            db.execute("UPDATE tasks SET status='running', created=?, updated=? WHERE id=?", (base_ts, base_ts + 5, tid))
            db.execute(
                "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_user', ?, ?)",
                (tid, json.dumps({"round": 1, "prompt": "搞定了"}, ensure_ascii=False), base_ts + 1),
            )
            db.execute(
                "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_assistant', ?, ?)",
                (tid, json.dumps({"round": 1, "text": "已完成第一阶段改造，下一步需要确认灰度开关。"}, ensure_ascii=False), base_ts + 2),
            )
            draft = work_tracks.suggest_track_draft(db, "task", tid, store_root=self.store.root)
            self.assertNotIn('{"round"', draft["progress_summary"])
            self.assertIn("已完成第一阶段改造", draft["progress_summary"])
            # User turn JSON prompt "搞定了" is parsed cleanly for completion cue
            assess = work_tracks.assess_session_for_radar(db, "task", tid, store_root=self.store.root)
            self.assertEqual(assess["decision"], "done")

    def test_self_review_triages_external_wait_avoids_completed_fact_and_auto_continues_low_risk(self):
        from workbench.store import claim, finish

        base_ts = now()
        with self.store.tx() as db:
            _create_line(db, "veeco", "veeco")
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (work_tracks.RADAR_SINCE_META_KEY, str(base_ts - 10)))

            # 1. Screenshot repro: completed production fix + external colleague verify + optional product fork
            ext_prose = (
                "已将该达人历史寄样与履约单元全部归属给马天雪。\n\n"
                "- **审计留痕**：`tk_sample_request_claim_logs` 已新增 11 条 REASSIGN 明细，`audit_logs` 已写入记录。\n\n"
                "### 依据与待验证事项\n"
                "- **数据库核验**：事务提交后只读复查生产库，11/11 均已归属马天雪。\n"
                "- **待验证事项**：请马天雪刷新 OneDay 后台官方寄样列表确认可见，并在 5-10 分钟快照刷新后复核看板。\n"
                "- **可选改进**：若希望后续管理员交接不再产生同类误解，可单开小改优化提示，或在交接弹窗增加「同步转交历史寄样」选项。\n"
            )
            ext_tid = _create_task(db, "veeco", "把这个达人归属给马天雪", "归属给马天雪", delivery_body=ext_prose)
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts, base_ts + 2, ext_tid))

            draft = work_tracks.suggest_track_draft(db, "task", ext_tid, store_root=self.store.root)
            self.assertNotIn("审计留痕", draft["next_action"])
            self.assertEqual(draft["recommended_state"], "waiting_ext")
            assess = work_tracks.assess_session_for_radar(db, "task", ext_tid, store_root=self.store.root)
            self.assertEqual(assess["decision"], "waiting_ext")

            # 2. High-risk / production follow-up MUST require approval (never auto-execute)
            risk_prose = (
                "本地分析完成。\n\n"
                "- **建议补充**：直接迁移生产库表结构并推送到 master 正式发布。\n"
            )
            risk_tid = _create_task(db, "veeco", "高风险补充检查", "检查表结构", delivery_body=risk_prose)
            rv_risk = work_tracks.review_unfinished_followup(db, "task", risk_tid, raw_output=risk_prose)
            self.assertEqual(rv_risk["action"], "waiting_me")
            self.assertFalse(rv_risk["can_auto_continue"])
            self.assertEqual(len(rv_risk["auto_items"]), 0)
            self.assertGreaterEqual(len(rv_risk["approval_items"]), 1)

            # 3. Low-risk reversible strong recommendation -> finish() auto-continues once, then delivers cleanly
            cid = create_candidate(
                db,
                dict(
                    line="veeco",
                    title="修复筛选栏错位",
                    body="请修复筛选栏错位问题",
                    flow="quick",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            job1 = claim(db, ["codex"])
            self.assertIsNotNone(job1)
            self.assertEqual(job1["id"], cid)

            first_output = (
                "已修复筛选栏 CSS 对齐问题。\n\n"
                "- **建议补充**：补齐筛选栏边界回归单测并优化空态提示文案。\n"
            )
            finish(db, job1, {"output": first_output})

            # Task must be automatically re-queued (NOT prematurely stopped as done!)
            t_after_1 = db.execute("SELECT status, stage FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(t_after_1["status"], "queued")
            mat_rows = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='material' ORDER BY id DESC LIMIT 1",
                (cid,),
            ).fetchone()
            self.assertIsNotNone(mat_rows)
            self.assertTrue(str(mat_rows["body"]).startswith(work_tracks.TRACK_AUTO_CONTINUE_PREFIX))

            # Second pass: even if model still mentions a follow-up, loop cap (=1) guarantees clean completion!
            job2 = claim(db, ["codex"])
            self.assertIsNotNone(job2)
            self.assertEqual(job2["id"], cid)
            finish(db, job2, {"output": "已完成筛选栏修复、补齐回归单测并优化空态提示文案，全部测试通过。"})

            t_after_2 = db.execute("SELECT status FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(t_after_2["status"], "done")
            # Auto-review decision is recorded transparently for the final reply strip
            pf_rows = db.execute(
                "SELECT body FROM events WHERE task=? AND kind='preflight_decision'",
                (cid,),
            ).fetchall()
            self.assertEqual(len(pf_rows), 1)
            pf_obj = json.loads(pf_rows[0]["body"])
            self.assertEqual(pf_obj["kind"], "track_auto_review")

            # 4. Manual trigger_track_self_review on an idle track with low-risk recommendation auto-continues it
            idle_prose = (
                "已完成第一版解析。\n\n"
                "- **强烈建议**：补齐异常输入的兜底校验和单元测试。\n"
            )
            idle_tid = _create_task(db, "veeco", "解析器初版", "写一个解析器", delivery_body=idle_prose)
            idle_trk = work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": idle_tid})["track"]
            trig = work_tracks.trigger_track_self_review(db, idle_trk["id"], store_root=self.store.root)
            self.assertTrue(trig["ok"])
            self.assertTrue(trig["continued"])
            self.assertEqual(trig["verdict"], "auto_execute")
            self.assertEqual(db.execute("SELECT status FROM tasks WHERE id=?", (idle_tid,)).fetchone()["status"], "queued")

            # 5. Manual trigger_track_self_review on external-wait track reclassifies cleanly to waiting_ext
            ext_trk = work_tracks.enable_track(
                db, {"entity_kind": "task", "entity_id": ext_tid, "track_state": "active"}
            )["track"]
            trig_ext = work_tracks.trigger_track_self_review(db, ext_trk["id"], store_root=self.store.root)
            self.assertTrue(trig_ext["ok"])
            self.assertFalse(trig_ext["continued"])
            self.assertEqual(trig_ext["track"]["state"], "waiting_ext")

            # 6. Radar triage consistency: explicit question blocks auto_continue & never shows auto-continue badge under waiting_me;
            #    actionable local tasks without a question classify as auto_execute -> active
            ask_prose = (
                "已完成第一阶段灰盒排查，还剩两项待确认：\n"
                "- [ ] 核对线上告警阈值与静音窗口\n"
                "- [ ] 验证一键回滚脚本耗时\n\n"
                "请问优先推进哪一项？"
            )
            ask_tid = _create_task(db, "veeco", "灰度发布与回滚预案核查", "核查灰度发布", delivery_body=ask_prose)
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 10, base_ts + 12, ask_tid))
            rv_ask = work_tracks.review_unfinished_followup(db, "task", ask_tid, raw_output=ask_prose)
            self.assertFalse(rv_ask["can_auto_continue"])
            assess_ask = work_tracks.assess_session_for_radar(db, "task", ask_tid, store_root=self.store.root)
            self.assertEqual(assess_ask["decision"], "waiting_me")
            self.assertNotIn("免审批直接续做", assess_ask["reason"])

            auto_prose = "分析已完成，下一步：\n- [ ] 接入超时指标打点\n- [ ] 补单测验证重试逻辑"
            auto_tid = _create_task(db, "veeco", "补齐支付渠道对账超时告警", "整理告警改造", delivery_body=auto_prose)
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 20, base_ts + 22, auto_tid))
            rv_auto = work_tracks.review_unfinished_followup(db, "task", auto_tid, raw_output=auto_prose)
            self.assertTrue(rv_auto["can_auto_continue"])
            self.assertEqual(len(rv_auto["auto_items"]), 2)
            assess_auto = work_tracks.assess_session_for_radar(db, "task", auto_tid, store_root=self.store.root)
            self.assertEqual(assess_auto["decision"], "active")

            # 7. Round-3 closure guard: long completed delivery with head completion cue, root-cause bullets,
            #    and trailing informational "待确认项：...旧进程尚未热切换" must NOT invent next_action or stay active
            long_filler = "\n".join(
                f"- 详细技术核验节点 {idx}：已校验子进程状态清理与重试队列边界条件。"
                for idx in range(1, 28)
            )
            r3_prose = (
                "已完成根因修复、未竟事项自审补全、存量误判记录纠偏及验证；后台服务已派发无损自动重启脚本。\n\n"
                "### 1. 第 1–2 轮失败与报错根因\n\n"
                "- **切到 Orchestrator (Carbon) 后报 `plan model not specified`**：原 `acp_client.py` 两处缺陷叠加：\n"
                "  1. 命中同一模型且匹配时发送不支持的 `thought_level` 配置。\n"
                "  2. 断连后误判交付。\n\n"
                f"{long_filler}\n\n"
                "### 2. 服务自动重启\n\n"
                "- **服务自动重启（`VEECO-OPS-004`）**：已派发独立后台守护进程（PID `64431`），等待运行中会话落盘归零后自动执行重启；"
                "**待确认项**：本机重启将在运行中会话全部结束 1.5s 后完成，此前正在运行中的 `local.apliot.server` 旧进程尚未热切换。"
            )
            r3_tid = _create_task(db, "veeco", "自审闭环任务", "多轮修复自审闭环", delivery_body=r3_prose)
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 30, base_ts + 35, r3_tid))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r3_tid, "turn_user", "第一轮问题", base_ts + 30))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r3_tid, "turn_user", "继续处理", base_ts + 32))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r3_tid, "turn_assistant", r3_prose, base_ts + 35))
            work_tracks.enable_track(db, {
                "entity_kind": "task",
                "entity_id": r3_tid,
                "track_state": "active",
                "progress_summary": "旧进展",
                "next_action": "旧误抓下一步",
                "auto_prefill": False,
            })
            db.execute("UPDATE work_tracks SET origin='auto', summary_source='distill', summary_turn_ref=0 WHERE entity_id=?", (r3_tid,))
            r3_draft = work_tracks.suggest_track_draft(db, "task", r3_tid, store_root=self.store.root)
            self.assertEqual(r3_draft["next_action"], "")
            r3_assess = work_tracks.assess_session_for_radar(db, "task", r3_tid, store_root=self.store.root)
            self.assertEqual(r3_assess["decision"], "done")
            r3_sync = work_tracks.auto_sync_entity(db, "task", r3_tid, store_root=self.store.root, respect_cutoff=False)
            self.assertEqual(r3_sync["action"], "auto_closed")
            self.assertEqual(r3_sync["state"], "done")
            r3_row = work_tracks.get_track_detail_for_entity(db, "task", r3_tid)
            self.assertEqual(r3_row["next_action"], "")
            self.assertFalse(r3_row["can_ai_self_review"])

            # Round 5 regression: even when summary_turn_ref == latest_turn_ref,
            # auto_sync_entity self-heals stale next_action to "" on close, and negated
            # reassurance phrases ("不需要你确认") do not trigger waiting_me.
            latest_ref = work_tracks._latest_turn_ref(db, "task", r3_tid)
            db.execute(
                "UPDATE work_tracks SET track_state='active', next_action='旧残留', summary_turn_ref=? WHERE entity_id=?",
                (latest_ref, r3_tid),
            )
            r5_sync = work_tracks.auto_sync_entity(db, "task", r3_tid, store_root=self.store.root, respect_cutoff=False)
            self.assertEqual(r5_sync["action"], "auto_closed")
            self.assertEqual(r5_sync["state"], "done")
            r5_row = work_tracks.get_track_detail_for_entity(db, "task", r3_tid)
            self.assertEqual(r5_row["next_action"], "")

            neg_prose = "已完成全部修改，不需要你确认或审批，也无需确认其他步骤。"
            self.assertIsNone(work_tracks._WAITING_ME_CUE_RE.search(neg_prose))
            r5_neg_tid = _create_task(db, "veeco", "修复收尾状态", "修复收尾状态", delivery_body=neg_prose)
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 40, base_ts + 42, r5_neg_tid))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r5_neg_tid, "turn_user", "第一轮问题", base_ts + 40))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r5_neg_tid, "turn_user", "继续检查", base_ts + 41))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r5_neg_tid, "turn_assistant", neg_prose, base_ts + 42))
            r5_neg_assess = work_tracks.assess_session_for_radar(db, "task", r5_neg_tid, store_root=self.store.root)
            self.assertEqual(r5_neg_assess["decision"], "done")

            # Round 6 regression: explanatory heading ("### 1. 接下来怎么生效") with conditional viewing tip
            # ("iPhone 移动端：若要在真机查看…用 Xcode 连线跑一次或执行打包脚本即可；…fixes，已自动生效")
            # must NOT classify as auto_execute, must close to 'done', and must prune stale auto-extracted
            # unlinked 'todo' items while preserving manual subtasks (source_turn_ref=0).
            r6_prose = (
                "已全部完成并闭环。**你现在什么都不用操作**。\n\n"
                "### 1. 接下来怎么生效\n\n"
                "- **桌面端 / Web 工作台**：无需手点任何按钮。后台延迟重启脚本会在 1–2 秒内自动重启并刷新状态。\n"
                "- **iPhone 移动端**：若要在真机查看本轮同步过去的移动界面改动，用 Xcode 连线跑一次或执行打包脚本即可；"
                "不跑真机包时只走当前 Mac 后端调度 fixes，已自动生效。\n"
            )
            r6_tid = _create_task(db, "veeco", "自审误报修复", "继续排查未竟项", delivery_body=r6_prose)
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 50, base_ts + 55, r6_tid))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r6_tid, "turn_user", "第一轮", base_ts + 50))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r6_tid, "turn_user", "第二轮", base_ts + 52))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (r6_tid, "turn_assistant", r6_prose, base_ts + 55))

            r6_review = work_tracks.review_unfinished_followup(db, "task", r6_tid, raw_output=r6_prose)
            self.assertEqual(r6_review["action"], "done")
            self.assertEqual(r6_review["auto_items"], [])
            r6_assess = work_tracks.assess_session_for_radar(db, "task", r6_tid, store_root=self.store.root)
            self.assertEqual(r6_assess["decision"], "done")

            # Seed bogus stale auto-extracted todo item on an origin='auto' track
            r6_trk = work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": r6_tid,
                    "track_state": "active",
                    "next_action": "iPhone 移动端",
                    "auto_prefill": False,
                },
            )["track"]
            db.execute("UPDATE work_tracks SET origin='auto', summary_source='distill' WHERE id=?", (r6_trk["id"],))
            work_tracks.upsert_track_item(
                db,
                {
                    "track_id": r6_trk["id"],
                    "title": "iPhone 移动端",
                    "note": "若要在真机查看…",
                    "source_turn_ref": 3422,
                },
            )
            r6_sync = work_tracks.auto_sync_entity(db, "task", r6_tid, store_root=self.store.root, respect_cutoff=False)
            self.assertEqual(r6_sync["action"], "auto_closed")
            self.assertEqual(r6_sync["state"], "done")
            r6_after = work_tracks.get_track_detail(db, r6_trk["id"])
            self.assertEqual(r6_after["next_action"], "")
            self.assertEqual(r6_after["subtasks_total"], 0)
            self.assertEqual(r6_after["items"], [])

            # Manual track with manual item (source_turn_ref=0) stays preserved when auto_sync_entity runs
            man_tid = _create_task(db, "veeco", "手动跟踪保留子任务", "手动跟踪", delivery_body=r6_prose)
            man_trk = work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": man_tid,
                    "track_state": "active",
                    "auto_prefill": False,
                },
            )["track"]
            work_tracks.upsert_track_item(db, {"track_id": man_trk["id"], "title": "人工保留子任务", "source_turn_ref": 0})
            work_tracks.auto_sync_entity(db, "task", man_tid, store_root=self.store.root, respect_cutoff=False)
            man_after = work_tracks.get_track_detail(db, man_trk["id"])
            self.assertEqual(man_after["subtasks_total"], 1)

            # trigger_track_self_review resolving an origin='auto' track to 'done' prunes stale auto items & clears next_action
            trig_tid = _create_task(db, "veeco", "手动点自审关单清理", "自审清理", delivery_body=r6_prose)
            trig_trk = work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": trig_tid,
                    "track_state": "active",
                    "next_action": "iPhone 移动端",
                    "auto_prefill": False,
                },
            )["track"]
            db.execute("UPDATE work_tracks SET origin='auto', summary_source='distill' WHERE id=?", (trig_trk["id"],))
            work_tracks.upsert_track_item(
                db,
                {"track_id": trig_trk["id"], "title": "iPhone 移动端", "source_turn_ref": 3422},
            )
            trig_res = work_tracks.trigger_track_self_review(db, trig_trk["id"], store_root=self.store.root)
            self.assertEqual(trig_res["verdict"], "done")
            self.assertEqual(trig_res["track"]["state"], "done")
            self.assertEqual(trig_res["track"]["next_action"], "")
            self.assertEqual(trig_res["track"]["subtasks_total"], 0)

    def test_question_answer_resume_and_manual_track_state_sync(self):
        from workbench import goals_plans, task_queue
        from workbench.store import claim, continue_task, finish, task_action

        base_ts = now()
        with self.store.tx() as db:
            db.execute(
                "INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)",
                (digest("tok"), base_ts + 3600, "s1", "Test"),
            )
            _create_line(db, "veeco", "veeco")
            # Cutoff set in the future relative to historical manual tasks below
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (work_tracks.RADAR_SINCE_META_KEY, str(base_ts + 100)))

            # 1. Manual track (origin='manual', summary_source='manual'):
            #    question -> waiting_me -> answer_pending_question() -> immediately active!
            man_cid = create_candidate(
                db,
                dict(
                    line="veeco",
                    title="寄样升级",
                    body="继续排查分区域专属同步账号调度，请核对 7 个区的账号分配。",
                    flow="build",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=man_cid, version=1)])
            job1 = claim(db, ["codex"])
            self.assertIsNotNone(job1)

            man_trk = work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": man_cid,
                    "track_state": "active",
                    "progress_summary": "手动保留的当前进展",
                    "next_action": "手动保留的下一步",
                },
            )["track"]
            self.assertEqual(man_trk["origin"], "manual")
            self.assertEqual(man_trk["state"], "active")

            q_output = '[VEECO_QUESTION]{"question":"检测到 tongbu20 恢复中，你准备怎么继续？","options":[{"label":"立即重启切流","recommended":true},{"label":"暂缓重启"}]}[/VEECO_QUESTION]'
            finish(db, job1, {"output": q_output})

            t_waiting = db.execute("SELECT status, revision FROM tasks WHERE id=?", (man_cid,)).fetchone()
            self.assertEqual(t_waiting["status"], "waiting")
            trk_wait = work_tracks.get_track_detail(db, man_trk["id"])
            self.assertEqual(trk_wait["state"], "waiting_me")
            self.assertEqual(trk_wait["auto_reason"], "含待你确认的问题或方案")

            # Answer pending question directly -> track immediately flips back to active while preserving manual summary
            task_queue.answer_pending_question(db, man_cid, "已结束恢复，立即重启切流并验收 7 区运行", revision=t_waiting["revision"])
            trk_resumed = work_tracks.get_track_detail(db, man_trk["id"])
            self.assertEqual(trk_resumed["state"], "active")
            self.assertEqual(trk_resumed["host_status"], "queued")
            self.assertEqual(trk_resumed["auto_reason"], "任务正在后台推进中")
            self.assertEqual(trk_resumed["progress_summary"], "手动保留的当前进展")
            self.assertEqual(trk_resumed["next_action"], "手动保留的下一步")
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (man_cid,))

            # 2. HTTP POST /api/task/question/answer syncs both /api/state and /api/task/{tid}
            http_cid = create_candidate(
                db,
                dict(
                    line="veeco",
                    title="HTTP 回答同步测试",
                    body="请处理多区同步配置问题",
                    flow="quick",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=http_cid, version=1)])
            job_http = claim(db, ["codex"])
            self.assertIsNotNone(job_http)
            self.assertEqual(job_http["id"], http_cid)
            finish(db, job_http, {"output": q_output})
            http_trk = work_tracks.enable_track(
                db,
                {"entity_kind": "task", "entity_id": http_cid, "track_state": "waiting_me", "auto_prefill": False},
            )["track"]
            db.execute("UPDATE work_tracks SET auto_reason='含待你确认的问题或方案' WHERE id=?", (http_trk["id"],))
            http_rev = db.execute("SELECT revision FROM tasks WHERE id=?", (http_cid,)).fetchone()["revision"]

            # 3. Short-body 1-turn quick task with origin='auto' also transitions waiting_me -> active on answer (no 'ignore' trap)
            short_cid = create_candidate(
                db,
                dict(
                    line="veeco",
                    title="短任务测试",
                    body="检查一下",
                    flow="quick",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=short_cid, version=1)])
            job_short = claim(db, ["codex"])
            self.assertIsNotNone(job_short)
            self.assertEqual(job_short["id"], short_cid)
            finish(db, job_short, {"output": q_output})
            db.execute("UPDATE tasks SET created=?, updated=? WHERE id=?", (base_ts + 200, base_ts + 201, short_cid))
            work_tracks.auto_sync_entity(db, "task", short_cid, store_root=self.store.root)
            short_trk = work_tracks.get_track_detail_for_entity(db, "task", short_cid)
            self.assertIsNotNone(short_trk)
            self.assertEqual(short_trk["origin"], "auto")
            self.assertEqual(short_trk["state"], "waiting_me")
            task_queue.answer_pending_question(db, short_cid, "立即重启切流")
            short_after = work_tracks.get_track_detail_for_entity(db, "task", short_cid)
            self.assertEqual(short_after["state"], "active")
            self.assertEqual(short_after["auto_reason"], "任务正在后台推进中")

            # 4. Sweep reconciles historical open manual track (created < cutoff):
            #    - running/done with auto-set auto_reason heals waiting_me -> active (never auto-closes manual!)
            #    - hand-pinned waiting_me (auto_reason='') on idle done task stays waiting_me
            old_run_tid = _create_task(db, "veeco", "历史手动运行中", "排查历史问题", delivery_body="第一轮输出")
            db.execute("UPDATE tasks SET status='running', created=?, updated=? WHERE id=?", (base_ts - 500, base_ts - 400, old_run_tid))
            old_run_trk = work_tracks.enable_track(
                db, {"entity_kind": "task", "entity_id": old_run_tid, "track_state": "waiting_me", "auto_prefill": False}
            )["track"]
            db.execute("UPDATE work_tracks SET auto_reason='含待你确认的问题或方案' WHERE id=?", (old_run_trk["id"],))

            old_done_auto_tid = _create_task(db, "veeco", "历史手动已完成带旧自动原因", "排查历史问题", delivery_body="已修复并验证，全部通过。")
            db.execute("UPDATE tasks SET status='done', created=?, updated=? WHERE id=?", (base_ts - 500, base_ts - 400, old_done_auto_tid))
            old_done_auto_trk = work_tracks.enable_track(
                db, {"entity_kind": "task", "entity_id": old_done_auto_tid, "track_state": "waiting_me", "auto_prefill": False}
            )["track"]
            db.execute("UPDATE work_tracks SET auto_reason='含待你确认的问题或方案' WHERE id=?", (old_done_auto_trk["id"],))

            hand_pin_tid = _create_task(db, "veeco", "手动置顶待处理", "排查历史问题", delivery_body="已修复并验证，全部通过。")
            db.execute("UPDATE tasks SET status='done', created=?, updated=? WHERE id=?", (base_ts - 500, base_ts - 400, hand_pin_tid))
            hand_pin_trk = work_tracks.enable_track(
                db, {"entity_kind": "task", "entity_id": hand_pin_tid, "track_state": "waiting_me", "auto_prefill": False}
            )["track"]

            # Orphaned task_question:{tid} on a done task must NOT force waiting_me
            orphan_tid = _create_task(db, "veeco", "遗留问题键已完成任务", "完整任务描述超过二十四个字", delivery_body="已修复并验证，全部通过。")
            db.execute("UPDATE tasks SET status='done', created=?, updated=? WHERE id=?", (base_ts + 250, base_ts + 251, orphan_tid))
            task_queue.set_pending_question(db, orphan_tid, {"id": "oq1", "question": "遗留问题？", "options": []})
            orphan_assess = work_tracks.assess_session_for_radar(db, "task", orphan_tid, store_root=self.store.root)
            self.assertEqual(orphan_assess["decision"], "done")

        # Run sweep outside tx
        work_tracks.sweep_new_sessions(self.store, now_ts=base_ts + 300)

        with self.store.tx() as db:
            old_run_after = work_tracks.get_track_detail(db, old_run_trk["id"])
            self.assertEqual(old_run_after["state"], "active")
            self.assertEqual(old_run_after["auto_reason"], "任务正在后台推进中")

            old_done_after = work_tracks.get_track_detail(db, old_done_auto_trk["id"])
            self.assertEqual(old_done_after["state"], "active")
            self.assertEqual(old_done_after["auto_reason"], "")

            hand_pin_after = work_tracks.get_track_detail(db, hand_pin_trk["id"])
            self.assertEqual(hand_pin_after["state"], "waiting_me")
            self.assertEqual(hand_pin_after["auto_reason"], "")

            # 5. update_track() manual state switch clears stale auto_reason
            db.execute("UPDATE work_tracks SET auto_reason='旧自动原因' WHERE id=?", (hand_pin_trk["id"],))
            upd = work_tracks.update_track(db, {"track_id": hand_pin_trk["id"], "track_state": "active"})
            self.assertEqual(upd["track"]["state"], "active")
            self.assertEqual(upd["track"]["auto_reason"], "")

            # 6. task_action('resume') and continue_task() delete stale task_question:{tid} and sync track -> active
            res_cid = create_candidate(
                db,
                dict(line="veeco", title="恢复与追问清理测试", body="请修复恢复状态同步", flow="quick", agent="codex", reviewer="codex"),
            )
            confirm(db, [dict(id=res_cid, version=1)])
            res_trk = work_tracks.enable_track(
                db, {"entity_kind": "task", "entity_id": res_cid, "track_state": "waiting_me", "auto_prefill": False}
            )["track"]
            task_queue.set_pending_question(db, res_cid, {"id": "rq1", "question": "待清理？", "options": []})
            db.execute("UPDATE tasks SET status='paused', reason='已手动停止' WHERE id=?", (res_cid,))
            rev_pause = db.execute("SELECT revision FROM tasks WHERE id=?", (res_cid,)).fetchone()["revision"]
            task_action(db, res_cid, "resume", {"revision": rev_pause})
            self.assertIsNone(task_queue.get_pending_question(db, res_cid))
            self.assertEqual(work_tracks.get_track_detail(db, res_trk["id"])["state"], "active")

            db.execute("UPDATE tasks SET status='done' WHERE id=?", (res_cid,))
            db.execute("UPDATE work_tracks SET track_state='waiting_me', auto_reason='含待你确认的问题或方案' WHERE id=?", (res_trk["id"],))
            task_queue.set_pending_question(db, res_cid, {"id": "rq2", "question": "追问待清理？", "options": []})
            continue_task(db, res_cid, {"prompt": "继续下一轮修改", "agent": "codex", "exec_mode": "full"})
            self.assertIsNone(task_queue.get_pending_question(db, res_cid))
            self.assertEqual(work_tracks.get_track_detail(db, res_trk["id"])["state"], "active")

            # 7. goals_plans: on_plan_stage_finished -> waiting_me; confirm_task_plan(approve) -> active
            plan_cid = create_candidate(
                db,
                dict(line="veeco", title="方案确认同步测试", body="先出方案再执行改造", flow="build", agent="codex", reviewer="codex"),
            )
            confirm(db, [dict(id=plan_cid, version=1)])
            goals_plans.init_task_plan(db, plan_cid, "build", autonomy="auto")
            plan_trk = work_tracks.enable_track(
                db, {"entity_kind": "task", "entity_id": plan_cid, "track_state": "active", "auto_prefill": False}
            )["track"]
            goals_plans.on_plan_stage_finished(db, plan_cid, "方案摘要：分两步改造。\n1. 修改后端\n2. 补齐测试")
            self.assertEqual(work_tracks.get_track_detail(db, plan_trk["id"])["state"], "waiting_me")
            p_rev = goals_plans.get_task_plan(db, plan_cid)["revision"]
            goals_plans.confirm_task_plan(db, {"id": plan_cid, "decision": "approve", "revision": p_rev})
            self.assertEqual(work_tracks.get_track_detail(db, plan_trk["id"])["state"], "active")

        # HTTP verification for /api/task/question/answer
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        def _http_req(path: str, payload: dict | None = None):
            url = f"http://127.0.0.1:{port}{path}"
            req = (
                Request(url, headers={"Cookie": "apliot=tok"}, method="GET")
                if payload is None
                else Request(
                    url,
                    data=json.dumps(payload).encode("utf-8"),
                    headers={"Content-Type": "application/json", "Cookie": "apliot=tok"},
                    method="POST",
                )
            )
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))

        with patch("workbench.server.wake_workers", return_value=None):
            st, _ = _http_req(
                "/api/task/question/answer",
                {"id": http_cid, "answer": "立即重启切流", "revision": http_rev},
            )
            self.assertEqual(st, 200)
            st_s, snap = _http_req("/api/state")
            self.assertEqual(st_s, 200)
            t_snap = next(x for x in snap["tasks"] if x["id"] == http_cid)
            self.assertEqual(t_snap["track"]["state"], "active")
            st_d, td = _http_req(f"/api/task/{http_cid}")
            self.assertEqual(st_d, 200)
            self.assertEqual(td["track_detail"]["state"], "active")

    def test_list_tracks_counts_exclude_archived_open_and_scope_lines(self):
        with self.store.tx() as db:
            _create_line(db, "veeco", "veeco")
            _create_line(db, "beta", "proj-beta")
            t_v1 = _create_task(db, "veeco", "veeco 活跃任务", "待继续")
            t_v2 = _create_task(db, "veeco", "veeco 已归档任务", "待继续但已归档")
            t_b1 = _create_task(db, "beta", "beta 暂缓任务", "等待下周复查")

            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": t_v1, "track_state": "active", "auto_prefill": False})
            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": t_v2, "track_state": "waiting_me", "auto_prefill": False})
            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": t_b1, "track_state": "hold", "auto_prefill": False})

            # Archive t_v2 while its track_state is still open ('waiting_me')
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (f"archive:task:{t_v2}", str(now())))

            all_open = work_tracks.list_tracks(db, include_done=False)
            self.assertEqual(len(all_open["tracks"]), 2)
            self.assertEqual(all_open["counts"]["open"], 2)
            self.assertEqual(all_open["counts"]["actionable"], 1)
            self.assertEqual(all_open["counts"]["paused"], 1)
            self.assertEqual(all_open["counts"]["waiting_me"], 0)

            veeco_open = work_tracks.list_tracks(db, line="veeco", include_done=False)
            self.assertEqual(len(veeco_open["tracks"]), 1)
            self.assertEqual(veeco_open["counts"]["open"], 1)
            self.assertEqual(veeco_open["counts"]["actionable"], 1)

            beta_open = work_tracks.list_tracks(db, line="beta", include_done=False)
            self.assertEqual(len(beta_open["tracks"]), 1)
            self.assertEqual(beta_open["counts"]["open"], 1)
            self.assertEqual(beta_open["counts"]["paused"], 1)

    def test_tracks_summary_map_quantizes_idle_seconds_and_preserves_state_etag(self):
        base_ts = 1_760_000_000
        with self.store.tx() as db:
            db.execute("INSERT INTO sessions(token,until,id,name) VALUES(?,?,?,?)", (digest("tok"), now() + 30 * 86400, "s1", "Test"))
            _create_line(db, "veeco", "veeco")
            t_recent = _create_task(db, "veeco", "近期活跃跟踪", "刚更新")
            t_wait = _create_task(db, "veeco", "等待确认超4小时", "待拍板")
            t_day = _create_task(db, "veeco", "活跃超两天", "跨天未动")

            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": t_recent, "track_state": "active", "auto_prefill": False})
            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": t_wait, "track_state": "waiting_me", "auto_prefill": False})
            work_tracks.enable_track(db, {"entity_kind": "task", "entity_id": t_day, "track_state": "active", "auto_prefill": False})

            db.execute("UPDATE tasks SET updated=? WHERE id=?", (base_ts - 120, t_recent))
            db.execute("UPDATE work_tracks SET updated=? WHERE entity_id=?", (base_ts - 120, t_recent))
            db.execute("UPDATE tasks SET updated=? WHERE id=?", (base_ts - (5 * 3600 + 321), t_wait))
            db.execute("UPDATE work_tracks SET updated=? WHERE entity_id=?", (base_ts - (5 * 3600 + 321), t_wait))
            db.execute("UPDATE tasks SET updated=? WHERE id=?", (base_ts - (2 * 86400 + 789), t_day))
            db.execute("UPDATE work_tracks SET updated=? WHERE entity_id=?", (base_ts - (2 * 86400 + 789), t_day))

        with patch("workbench.work_tracks.now", side_effect=[base_ts, base_ts + 5]):
            with self.store.read() as db:
                s1 = work_tracks.tracks_summary_map(db)
            with self.store.read() as db:
                s2 = work_tracks.tracks_summary_map(db)

        self.assertEqual(s1[("task", t_recent)]["is_forgotten"], False)
        self.assertEqual(s1[("task", t_recent)]["idle_seconds"], 0)
        self.assertEqual(s1[("task", t_wait)]["is_forgotten"], True)
        self.assertEqual(s1[("task", t_wait)]["idle_seconds"], 5 * 3600)
        self.assertEqual(s1[("task", t_day)]["is_forgotten"], True)
        self.assertEqual(s1[("task", t_day)]["idle_seconds"], 2 * 86400)
        self.assertEqual(s1, s2)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        url = f"http://127.0.0.1:{port}/api/state?lite=1"
        with urlopen(Request(url, headers={"Cookie": "apliot=tok"}), timeout=5) as r1:
            self.assertEqual(r1.status, 200)
            etag = r1.headers.get("ETag")
            self.assertTrue(etag)

        req2 = Request(url, headers={"Cookie": "apliot=tok", "If-None-Match": etag})
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req2, timeout=5)
        self.assertEqual(ctx.exception.code, 304)


if __name__ == "__main__":
    unittest.main()
