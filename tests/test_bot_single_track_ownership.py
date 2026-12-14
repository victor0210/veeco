"""End-to-end unit & HTTP verification for Per-Bot Single-Track Ownership (`owner_bot_id`).

Covers:
1. Master (`Vixi`) task on a sub-bot's bound project (`vmeg-tkp`) NEVER lights up `Tiki` (`status`, `matter_stats`, hover `summary_panel`, or `build_workspace(owner_bot=tiki)`).
2. Sub-bot (`Tiki`) task NEVER lights up idle `Vixi` (`list_members`, `snapshot_summary`, `snapshot`, `mobile_snapshot`).
3. Pure chat in a sub-bot preserves `status='idle'` (`P1-1`) while `ctx_mode='rw'` `P1` `bot_shared_memories` remain shared.
4. Single-track reply routing (`notify_bot_thread_task_attention`) across `⌘N` rotated sessions, Goal milestones, and non-Bot Workbench tasks.
5. Historical backfill (`candidates.external='agent-...'`) ignores passive `kind='task'` status cards and recovers orphaned tasks to `master` when a sub-bot is deleted.
6. Cross-Bot `collab.decide_silent_routing` (`POST /api/candidate/run`) never silently merges or nests a sub-bot task into Master's task (`P0-2`).
7. `session_scope` line-scoped colleague security (`POST /api/bot/thread/record-task`, `?owner_bot=master` 403, `owner_bot_name` scrubbing, `P0-3`).
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from workbench import (
    agent_core,
    bot_group,
    bot_hub,
    goals_plans,
    harness,
    providers,
    secretary_prep,
    secretary_pulse,
    secretary_store as ss,
    session_scope,
)
from workbench.server import handler, mobile_snapshot, snapshot
from workbench.store import Store, confirm, create_candidate, digest, fork_task, now, pack, uid


class BotSingleTrackOwnershipTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.store = Store(Path(self._tmp.name))
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('vmeg-tkp', 'vmeg-tkp', 1)")
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('veeco', 'veeco', 1)")
            providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_master_task_on_bound_line_never_lights_up_line_bound_subbot(self) -> None:
        with self.store.tx() as db:
            master = bot_group.ensure_master_member(db, store_root=self.store.root)
            master_th = bot_group.ensure_member_thread(db, "master", store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw", "role": "全部工作线单线专项助手"},
                store_root=self.store.root,
            )

            # Simulate user initiating a `vmeg-tkp` task inside Master Bot (`Vixi`) via `Draft.persist`
            u_mid = uid()
            ts = now()
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (u_mid, master_th["id"], "user", "tkp里面老寄样入口和爬虫都停了吧", "", "", "[]", "[]", ts),
            )
            draft = harness.Draft(
                data={
                    "line": "vmeg-tkp",
                    "title": "在 vmeg-tkp 项目中停用/下线老寄样入口、相关爬虫及审批流程",
                    "body": "停用老寄样入口、爬虫及浏览器审批流",
                    "flow": "build",
                    "agent": "codex",
                    "attachments": [],
                    "model_params": {},
                },
                source_message=u_mid,
                route={"line": "vmeg-tkp", "line_name": "vmeg-tkp", "level": "high"},
            )
            reply_txt, cards = draft.persist(db, master_th["id"], u_mid)
            self.assertEqual(len(cards), 1)
            cid = cards[0]["id"]
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), master_th["id"], "assistant", reply_txt, "codex", "", "[]", pack(cards), ts + 1),
            )
            confirm(db, [{"id": cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid,))
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)

            members = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            self.assertEqual(members[master["id"]]["status"], "running")
            self.assertEqual(members[master["id"]]["matter_stats"]["tracking"], 1)

            tiki_m = members[tiki["id"]]
            self.assertEqual(tiki_m["status"], "idle")
            self.assertEqual(tiki_m["status_label"], "就绪")
            self.assertEqual(tiki_m["matter_stats"], {"todo": 0, "urgent": 0, "tracking": 0, "blocked": 0})
            self.assertEqual(tiki_m["owned_task_ids"], [])
            self.assertEqual(tiki_m["owned_matter_ids"], [])
            self.assertFalse(
                any("老寄样入口" in h["text"] for h in tiki_m["summary_panel"]["highlights"]),
                f"Master's vmeg-tkp task leaked into Tiki hover highlights: {tiki_m['summary_panel']}",
            )

            ws_master = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", owner_bot="master", sync=False)
            ws_tiki = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", owner_bot=tiki["id"], sync=False)
            self.assertEqual(ws_master["counts"]["tracking"], 1)
            self.assertEqual(ws_tiki["counts"]["tracking"], 0)
            self.assertEqual(ws_tiki["matters"], [])

    def test_subbot_task_never_lights_up_idle_master_or_first_paint_snapshot(self) -> None:
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw", "role": "负责 TKP 寄样"},
                store_root=self.store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)
            cid = create_candidate(
                db,
                {
                    "line": "vmeg-tkp",
                    "title": "将所有区域的寄样功能切换到最新版本",
                    "body": "全量切换新版寄样",
                    "flow": "build",
                    "agent": "codex",
                    "owner_bot_id": tiki["id"],
                },
            )
            confirm(db, [{"id": cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid,))
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=tiki_th["id"],
                bot_id=tiki["id"],
                user_text="把所有区的寄样都切到最新版本",
                target_line="vmeg-tkp",
                candidate_id=cid,
                task_id=cid,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)

            members = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            self.assertEqual(members[tiki["id"]]["status"], "running")
            self.assertEqual(members[tiki["id"]]["matter_stats"]["tracking"], 1)
            self.assertEqual(members["master"]["status"], "done")
            self.assertEqual(members["master"]["status_label"], "主 Bot 在线")
            self.assertEqual(members["master"]["matter_stats"]["tracking"], 0)

            # `/api/state` first-paint `snapshot_summary`, `snapshot`, and `mobile_snapshot` must all match
            snap_sum = bot_hub.snapshot_summary(db)
            sum_members = {m["id"]: m for m in snap_sum["members"]}
            self.assertEqual(sum_members["master"]["status"], "done")
            self.assertEqual(sum_members[tiki["id"]]["status"], "running")

            desk_snap = snapshot(db, self.store.root)
            mob_snap = mobile_snapshot(db, self.store.root, lite=True)
            self.assertEqual(desk_snap["tasks"][0]["effective_owner_bot_id"], tiki["id"])
            self.assertEqual(desk_snap["tasks"][0]["owner_bot_name"], "Tiki")
            self.assertEqual(mob_snap["tasks"][0]["effective_owner_bot_id"], tiki["id"])

    def test_pure_chat_in_subbot_preserves_idle_status_and_shares_p1_memory(self) -> None:
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw", "role": "负责 TKP 寄样"},
                store_root=self.store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)
            synced = bot_group.record_turn_context_sync(
                db,
                thread_id=tiki_th["id"],
                user_text="Campaign API 在达人未申请寄样时能拉到合作商家店铺名吗？",
                reply_text="可以通过 partner.tap_campaign.read 分页拉取已通过活动的商品并获取 shop_name，但不含商家联系人邮箱。",
                turn_id=uid(),
            )
            self.assertIsNotNone(synced)
            self.assertIsNotNone(synced["shared_memory"])

            members = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            # Pure Q&A with 0 tasks MUST keep Tiki in 'idle' (never stuck in 'running'!)
            self.assertEqual(members[tiki["id"]]["status"], "idle")
            self.assertEqual(members[tiki["id"]]["status_label"], "就绪")

            # Meanwhile P1 shared memory remains visible to Master (`Vixi`)
            shared = bot_group.list_shared_memories(db, limit=10)
            self.assertTrue(any("shop_name" in m["summary"] or "Campaign" in m["summary"] for m in shared))

    def test_reply_routing_single_track_across_new_session_and_goal_milestones(self) -> None:
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            master_th = bot_group.ensure_member_thread(db, "master", store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            tiki_th_1 = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)

            # 1. Task launched in Tiki's session 1, then user presses ⌘N (session 2) before task asks a question
            cid = create_candidate(
                db,
                {"line": "vmeg-tkp", "title": "切全区新寄样配置", "body": "切全区新寄样", "flow": "build", "agent": "codex", "owner_bot_id": tiki["id"]},
            )
            confirm(db, [{"id": cid, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=tiki_th_1["id"],
                bot_id=tiki["id"],
                user_text="切全区新寄样配置",
                target_line="vmeg-tkp",
                candidate_id=cid,
                task_id=cid,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            tiki_th_2 = bot_group.new_member_thread(db, tiki["id"], store_root=self.store.root)
            self.assertNotEqual(tiki_th_1["id"], tiki_th_2["id"])

            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (cid,))
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (f"task_question:{cid}", pack({"question": "希望采用灰度切换还是全量切换？"})),
            )
            posted = bot_hub.notify_bot_thread_task_attention(db, cid)
            self.assertTrue(posted)

            master_msgs = [m["content"] for m in bot_group.ensure_member_thread(db, "master")["messages"]]
            tiki_1_msgs = [r["content"] for r in db.execute("SELECT content FROM agent_messages WHERE thread=?", (tiki_th_1["id"],)).fetchall()]
            tiki_2_msgs = [r["content"] for r in db.execute("SELECT content FROM agent_messages WHERE thread=?", (tiki_th_2["id"],)).fetchall()]
            self.assertFalse(any("灰度切换" in c for c in master_msgs))
            self.assertFalse(any("灰度切换" in c for c in tiki_1_msgs))
            self.assertTrue(any("灰度切换" in c for c in tiki_2_msgs))

            # 2. Goal launched inside Tiki spawns milestone task -> milestone inherits Tiki ownership & routes attention to Tiki
            gl_res = goals_plans.launch_goal(
                db,
                {
                    "line": "vmeg-tkp",
                    "title": "寄样全链路重构专项",
                    "summary": "分两阶段重构寄样",
                    "owner_bot_id": tiki["id"],
                    "milestones": [{"title": "阶段一：清理旧爬虫配置", "flow": "quick", "enabled": True}],
                },
            )
            ms_tid = gl_res["first_task_id"]
            self.assertTrue(ms_tid)
            own_map = bot_group.collect_bot_source_ownership(db)
            self.assertEqual(own_map["effective_goal_owners"].get(gl_res["id"]), tiki["id"])
            self.assertEqual(own_map["effective_task_owners"].get(ms_tid), tiki["id"])

            # Background milestone done (no orig chat card) must NOT spam Tiki chat
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (ms_tid,))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,created) VALUES(?,?,?)", (ms_tid, "已完成旧爬虫配置盘点。", now()))
            self.assertFalse(bot_hub.notify_bot_thread_task_attention(db, ms_tid))

            # Milestone hitting agent_question MUST notify Tiki's active thread (not Vixi!)
            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (ms_tid,))
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (f"task_question:{ms_tid}", pack({"question": "是否同步删除测试环境旧任务？"})),
            )
            self.assertTrue(bot_hub.notify_bot_thread_task_attention(db, ms_tid))
            tiki_2_after = [r["content"] for r in db.execute("SELECT content FROM agent_messages WHERE thread=?", (tiki_th_2["id"],)).fetchall()]
            master_after = [r["content"] for r in db.execute("SELECT content FROM agent_messages WHERE thread=?", (master_th["id"],)).fetchall()]
            self.assertTrue(any("测试环境旧任务" in c for c in tiki_2_after))
            self.assertFalse(any("测试环境旧任务" in c for c in master_after))

            # 3. Classic non-Bot Workbench task (`raw_owner == ''`) must NOT post into any Bot chat
            wb_cid = create_candidate(
                db,
                {"line": "veeco", "title": "工作台独立构建任务", "body": "非 Bot 发起", "flow": "build", "agent": "codex"},
            )
            confirm(db, [{"id": wb_cid, "version": 1}])
            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (wb_cid,))
            self.assertFalse(bot_hub.notify_bot_thread_task_attention(db, wb_cid))

    def test_historical_backfill_ignores_passive_status_cards_and_recovers_deleted_subbot(self) -> None:
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            master_th = bot_group.ensure_member_thread(db, "master", store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)

            # Historical task created via `external='agent-<msg_id>'` in Vixi (with legacy `kind="task"` card, no meta key)
            u_vixi = uid()
            ts = now()
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (u_vixi, master_th["id"], "user", "历史主Bot任务", "", "", "[]", "[]", ts),
            )
            hist_master_cid = create_candidate(
                db,
                {"line": "vmeg-tkp", "title": "历史主Bot发起的TKP任务", "body": "详情", "flow": "build", "agent": "codex"},
                source="Agent 起草",
                external="agent-" + u_vixi,
            )
            db.execute("DELETE FROM meta WHERE key=?", ("bot:task_owner:" + hist_master_cid,))
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), master_th["id"], "assistant", "已启动", "codex", "", "[]", pack([{"kind": "task", "id": hist_master_cid}]), ts + 1),
            )
            # Even if Tiki later displayed a passive status-query card `{"kind": "task", "id": hist_master_cid}`, Tiki MUST NOT steal ownership!
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), tiki_th["id"], "assistant", "查询结果", "local-deterministic", "", "[]", pack([{"kind": "task", "id": hist_master_cid}]), ts + 2),
            )
            own1 = bot_group.collect_bot_source_ownership(db)
            self.assertEqual(own1["effective_task_owners"].get(hist_master_cid), "master")

            # Now Tiki starts its own active task, and user deletes Tiki -> task gracefully falls back to `master`
            tiki_cid = create_candidate(
                db,
                {"line": "vmeg-tkp", "title": "Tiki 正在跑的专项任务", "body": "详情", "flow": "build", "agent": "codex", "owner_bot_id": tiki["id"]},
            )
            confirm(db, [{"id": tiki_cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (tiki_cid,))
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)

            own_before_del = bot_group.collect_bot_source_ownership(db)
            self.assertEqual(own_before_del["effective_task_owners"].get(tiki_cid), tiki["id"])

            bot_group.delete_member(db, tiki["id"])
            own_after_del = bot_group.collect_bot_source_ownership(db)
            self.assertEqual(own_after_del["raw_task_owners"].get(tiki_cid), tiki["id"])
            self.assertEqual(own_after_del["effective_task_owners"].get(tiki_cid), "master")
            members_after = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            self.assertEqual(members_after["master"]["status"], "running")


class BotSingleTrackHttpAndSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self._env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"})
        self._cli_patch = patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        )
        self._env.start()
        self._cli_patch.start()
        self.store = Store(Path(self._tmp.name))
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('vmeg-tkp', 'vmeg-tkp', 1)")
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('veeco', 'veeco', 1)")
            providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("owner-code"), now() + 3600))
            bot_group.ensure_master_member(db, store_root=self.store.root)
            bot_group.update_member(db, "master", {"name": "PrivateHostVixi"}, store_root=self.store.root)
            self.tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            self.veeco_bot = bot_group.create_member(
                db,
                {"name": "VeecoDev", "line": "veeco", "ctx_mode": "rw"},
                store_root=self.store.root,
            )

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store))
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.host_cookie = self._pair("owner-code", "host-mac")
        st_p, pair_info = self._req(
            "POST",
            "/api/device/pair",
            {"access_scope": "lines", "allowed_lines": ["vmeg-tkp"]},
            cookie=self.host_cookie,
        )
        self.assertEqual(st_p, 200)
        self.scoped_cookie = self._pair(pair_info["code"], "colleague-web")

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._cli_patch.stop()
        self._env.stop()
        self._tmp.cleanup()

    def _pair(self, code: str, device: str) -> str:
        req = Request(
            f"http://127.0.0.1:{self.port}/api/pair",
            data=json.dumps({"code": code, "device": device}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=10) as resp:
            return (resp.headers.get("Set-Cookie") or "").split(";", 1)[0]

    def _req(self, method: str, path: str, body: dict | None = None, *, cookie: str = "") -> tuple[int, dict]:
        headers = {"Cookie": cookie or self.host_cookie}
        raw = None
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = Request(f"http://127.0.0.1:{self.port}{path}", data=raw, headers=headers, method=method)
        try:
            with urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
        except HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8") or "{}")

    def test_cross_bot_silent_routing_never_merges_or_nests_across_bots(self) -> None:
        # 1. Host dispatches an in-flight build task on `vmeg-tkp` inside Master (`Vixi`)
        st1, t_master = self._req(
            "POST",
            "/api/candidate/run",
            {
                "line": "vmeg-tkp",
                "title": "修改 workbench/sample_shipping.py 停用老寄样爬虫与审批入口",
                "body": "在 workbench/sample_shipping.py 中下线老寄样爬虫与审批入口逻辑",
                "flow": "build",
                "agent": "codex",
                "collab_strategy": "auto",
                "owner_bot_id": "master",
                "request_id": uid(),
            },
        )
        self.assertEqual(st1, 200)
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (t_master["id"],))

        # 2. User switches to `Tiki` and dispatches an overlapping task touching the same file on `vmeg-tkp`
        st2, t_tiki = self._req(
            "POST",
            "/api/candidate/run",
            {
                "line": "vmeg-tkp",
                "title": "修改 workbench/sample_shipping.py 补齐新寄样状态埋点与审批清理",
                "body": "在 workbench/sample_shipping.py 中补齐新寄样状态埋点与审批清理逻辑",
                "flow": "build",
                "agent": "codex",
                "collab_strategy": "auto",
                "owner_bot_id": self.tiki["id"],
                "request_id": uid(),
            },
        )
        self.assertEqual(st2, 200)
        self.assertFalse(t_tiki.get("auto_merged"), f"Cross-Bot task was silently merged into master task: {t_tiki}")
        self.assertNotEqual(t_tiki["id"], t_master["id"])

        # Both tasks MUST exist as independent matters owned separately by `master` and `Tiki`
        st_m, ws_master = self._req("GET", "/api/bot/v4/workspace?tab=all&owner_bot=master")
        st_t, ws_tiki = self._req("GET", f"/api/bot/v4/workspace?tab=all&owner_bot={self.tiki['id']}")
        self.assertEqual(st_m, 200)
        self.assertEqual(st_t, 200)
        self.assertEqual(len(ws_master["matters"]), 1)
        self.assertEqual(len(ws_tiki["matters"]), 1)
        self.assertNotEqual(ws_master["matters"][0]["id"], ws_tiki["matters"][0]["id"])

    def test_line_scoped_colleague_security_on_record_task_and_owner_bot(self) -> None:
        # 1. Line-scoped colleague (`vmeg-tkp`) cannot query `?owner_bot=master` or unauthorized `veeco` bot
        st_forbid_m, _ = self._req("GET", "/api/bot/v4/workspace?owner_bot=master", cookie=self.scoped_cookie)
        self.assertEqual(st_forbid_m, 403)
        st_forbid_v, _ = self._req(
            "GET",
            f"/api/bot/v4/workspace?owner_bot={self.veeco_bot['id']}",
            cookie=self.scoped_cookie,
        )
        self.assertEqual(st_forbid_v, 403)

        # 2. Line-scoped colleague cannot spoof `owner_bot_id='master'` on `/api/candidate/run`
        st_spoof, _ = self._req(
            "POST",
            "/api/candidate/run",
            {
                "line": "vmeg-tkp",
                "title": "越权伪造主Bot任务",
                "body": "测试",
                "flow": "quick",
                "agent": "codex",
                "owner_bot_id": "master",
                "request_id": uid(),
            },
            cookie=self.scoped_cookie,
        )
        self.assertEqual(st_spoof, 403)

        # 3. Line-scoped colleague CAN create & record a task inside authorized sub-bot `Tiki`!
        st_th, th_res = self._req("GET", f"/api/bot/group/members/{self.tiki['id']}/thread", cookie=self.scoped_cookie)
        self.assertEqual(st_th, 200)
        tiki_tid = th_res["thread"]["id"]

        st_ok, sub_ok = self._req(
            "POST",
            "/api/candidate/run",
            {
                "line": "vmeg-tkp",
                "title": "授权分身正常派单",
                "body": "测试授权子Bot派单",
                "flow": "quick",
                "agent": "codex",
                "owner_bot_id": self.tiki["id"],
                "request_id": uid(),
            },
            cookie=self.scoped_cookie,
        )
        self.assertEqual(st_ok, 200)
        st_rec, rec_ok = self._req(
            "POST",
            "/api/bot/thread/record-task",
            {
                "thread_id": tiki_tid,
                "bot_id": self.tiki["id"],
                "user_text": "授权分身正常派单",
                "line": "vmeg-tkp",
                "candidate_id": sub_ok["id"],
                "task_id": sub_ok["id"],
                "confirmed": True,
                "preserve_active_thread": True,
            },
            cookie=self.scoped_cookie,
        )
        self.assertEqual(st_rec, 200)

        # 4. Host creates a `vmeg-tkp` task in `master`: colleague sees the `vmeg-tkp` task in line workspace,
        #    but `owner_bot_name` MUST NOT leak host's private master Bot nickname (`PrivateHostVixi`)!
        self._req(
            "POST",
            "/api/candidate/run",
            {
                "line": "vmeg-tkp",
                "title": "宿主主Bot在TKP发起的任务",
                "body": "检查昵称脱敏",
                "flow": "quick",
                "agent": "codex",
                "owner_bot_id": "master",
                "request_id": uid(),
            },
            cookie=self.host_cookie,
        )
        st_ws, scoped_ws = self._req("GET", "/api/bot/v4/workspace?tab=all", cookie=self.scoped_cookie)
        self.assertEqual(st_ws, 200)
        self.assertNotIn("PrivateHostVixi", json.dumps(scoped_ws, ensure_ascii=False))
        st_state, scoped_state = self._req("GET", "/api/state", cookie=self.scoped_cookie)
        self.assertEqual(st_state, 200)
        self.assertNotIn("PrivateHostVixi", json.dumps(scoped_state, ensure_ascii=False))

    def test_compact_draft_title_extracts_clean_lead_and_balances_quotes(self):
        from workbench import harness

        long_multi = (
            "在 vmeg-tkp（OneDay Platform）中完成以下 4 项修改与优化："
            "1. 删除「寄样列表」页标题下方的描述文案「基于官方活动 Open API 自动发现与回读，商家同意后进入待后台审批清单手动同步」；"
            "2. 扩展「商家管理」群组绑定店铺搜索数据源"
        )
        t1 = harness._compact_draft_title(long_multi)
        self.assertEqual(t1, "在 vmeg-tkp（OneDay Platform）中完成以下 4 项修改与优化")

        long_quoted = (
            "排查「达人合作管理列表页加载超时并触发错误提示「操作未成功，请稍后重试，同时顺便优化导出文件命名逻辑使其包含对应商务人员姓名和日期后缀"
        )
        t2 = harness._compact_draft_title(long_quoted, max_len=52)
        self.assertLessEqual(len(t2), 100)
        self.assertTrue(t2.endswith("…"))
        self.assertEqual(t2.count("「"), t2.count("」"))

    def test_passive_task_status_card_never_hijacks_attention_routing(self) -> None:
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            master_th = bot_group.ensure_member_thread(db, "master", store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)

            cid = create_candidate(
                db,
                {"line": "vmeg-tkp", "title": "主Bot任务", "body": "内容", "flow": "quick", "agent": "codex", "owner_bot_id": "master"},
            )
            confirm(db, [{"id": cid, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=master_th["id"],
                bot_id="master",
                user_text="主Bot发起",
                target_line="vmeg-tkp",
                candidate_id=cid,
                task_id=cid,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            # Simulate passive read-only status-query card (`kind='task'`) displayed inside Tiki's thread
            # and confirm `_find_bot_thread_and_msg_for_task` matches ONLY master's `bot_task` card, never Tiki's `kind='task'`
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), tiki_th["id"], "assistant", "状态查询", "local-deterministic", "", "[]", pack([{"kind": "task", "id": cid}]), now() + 5),
            )
            found_th, _found_mid, _found_rid = bot_hub._find_bot_thread_and_msg_for_task(db, cid)
            self.assertEqual(found_th, master_th["id"])

            db.execute("UPDATE tasks SET status='waiting', reason='agent_question' WHERE id=?", (cid,))
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                (f"task_question:{cid}", pack({"question": "请确认主Bot问题"})),
            )
            self.assertTrue(bot_hub.notify_bot_thread_task_attention(db, cid))
            master_msgs = [r["content"] for r in db.execute("SELECT content FROM agent_messages WHERE thread=?", (master_th["id"],)).fetchall()]
            tiki_msgs = [r["content"] for r in db.execute("SELECT content FROM agent_messages WHERE thread=?", (tiki_th["id"],)).fetchall()]
            self.assertTrue(any("请确认主Bot问题" in c for c in master_msgs))
            self.assertFalse(any("请确认主Bot问题" in c for c in tiki_msgs))

    def test_legacy_subbot_fork_task_inherits_owner_bot_id(self) -> None:
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)
            u_mid = uid()
            ts = now()
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (u_mid, tiki_th["id"], "user", "历史Tiki子任务", "", "", "[]", "[]", ts),
            )
            orig_cid = create_candidate(
                db,
                {"line": "vmeg-tkp", "title": "旧版未写owner字段的Tiki任务", "body": "详情", "flow": "build", "agent": "codex"},
                source="Agent 起草",
                external="agent-" + u_mid,
            )
            confirm(db, [{"id": orig_cid, "version": 1}])
            # Simulate pre-upgrade row where no explicit `bot:task_owner:` meta existed
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (orig_cid,))
            db.execute("DELETE FROM meta WHERE key=?", ("bot:task_owner:" + orig_cid,))

            fork_res = fork_task(db, orig_cid, 1)
            forked_id = str(fork_res.get("id") or "")
            self.assertTrue(forked_id)
            own_meta = db.execute("SELECT value FROM meta WHERE key=?", ("bot:task_owner:" + forked_id,)).fetchone()
            self.assertEqual(str((own_meta["value"] if own_meta else "") or ""), tiki["id"])
            own_fork = bot_group.collect_bot_source_ownership(db)
            self.assertEqual(own_fork["effective_task_owners"].get(forked_id), tiki["id"])


    def test_scoped_colleague_zero_cross_line_memory_and_master_name_leak(self) -> None:
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('personal', '个人事务', 1)")
            bot_group.ensure_master_member(db, store_root=self.store.root)
            bot_group.update_member(db, "master", {"name": "VixiSecret"}, store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "vmeg-tkp", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=self.store.root)

            bot_group.add_shared_memory(
                db, bot_id="master", line="", summary="全局秘密记忆 ONLY_MASTER_GLOBAL", kind="manual_pin", pinned=True
            )
            bot_group.add_shared_memory(
                db, bot_id="master", line="personal", summary="个人秘密记忆 ONLY_PERSONAL_SECRET", kind="manual_pin", pinned=True
            )
            bot_group.add_shared_memory(
                db, bot_id=tiki["id"], line="vmeg-tkp", summary="授权工作线记忆 ALLOWED_TKP_SHARED", kind="manual_pin", pinned=True
            )
            cid = create_candidate(
                db,
                {"line": "vmeg-tkp", "title": "主Bot归属TKP事项", "body": "详情", "flow": "quick", "agent": "codex", "owner_bot_id": "master"},
            )
            confirm(db, [{"id": cid, "version": 1}])
            secretary_prep.sync_matters_from_sources(db, store_root=self.store.root)
            mat = db.execute("SELECT * FROM bot_matters WHERE line='vmeg-tkp' ORDER BY updated_at DESC LIMIT 1").fetchone()

            sinfo_scoped = {"access_scope": "lines", "allowed_lines": ["vmeg-tkp"]}
            grp_raw = bot_group.build_group_payload(db, store_root=self.store.root)
            ws_raw = secretary_prep.build_workspace(db, store_root=self.store.root, tab="all", sync=False)
            ov_raw = bot_hub.overview(db, store_root=self.store.root)
            matter_raw = {"matter": {**dict(mat), "owner_bot_id": "master", "effective_owner_bot_id": "master", "owner_bot_name": "VixiSecret"}}
            goal_raw = {"goal": {"id": "g1", "line": "vmeg-tkp", "owner_bot_id": "master", "effective_owner_bot_id": "master", "owner_bot_name": "VixiSecret"}}

            for raw_payload in (grp_raw, ws_raw, {"overview": ov_raw}, matter_raw, goal_raw):
                scrubbed = session_scope.sanitize_reply_for_session(raw_payload, sinfo_scoped)
                dumped = json.dumps(scrubbed, ensure_ascii=False)
                self.assertNotIn("VixiSecret", dumped)
                self.assertNotIn("ONLY_MASTER_GLOBAL", dumped)
                self.assertNotIn("ONLY_PERSONAL_SECRET", dumped)

            grp_scrubbed = session_scope.sanitize_reply_for_session(grp_raw, sinfo_scoped)
            self.assertTrue(any("ALLOWED_TKP_SHARED" in str(m.get("summary") or "") for m in grp_scrubbed["shared_memories"]))

            prompt_txt = bot_hub.build_bot_prompt_summary(
                db, self.store.root, line="vmeg-tkp", thread_id=tiki_th["id"], allowed_lines=["vmeg-tkp"]
            )
            self.assertNotIn("VixiSecret", prompt_txt)
            self.assertNotIn("ONLY_MASTER_GLOBAL", prompt_txt)
            self.assertNotIn("ONLY_PERSONAL_SECRET", prompt_txt)
            self.assertIn("ALLOWED_TKP_SHARED", prompt_txt)

            wr_txt, _ = agent_core._workspace_reply(
                db,
                self.store.root,
                secretary_pulse.WorkspaceRequest(slots=("group",), line="vmeg-tkp"),
                thread_id=tiki_th["id"],
                message_id=uid(),
                line="vmeg-tkp",
                text="各 bot 进度如何",
                has_context=False,
                allowed_lines=["vmeg-tkp"],
            )
            self.assertNotIn("VixiSecret", wr_txt)
            self.assertIn("Tiki", wr_txt)


if __name__ == "__main__":
    unittest.main()
