"""Unit & API integration tests for Veeco Bot Group (multi-bot rail, P0 private & P1 shared context)."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch

from workbench import agent_core, bot_group, bot_hub, secretary_prep
from workbench.server import handler
from workbench.store import Problem, Store, digest, now


class BotGroupCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('line_a','A业务线')")
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('line_b','B业务线')")

    def tearDown(self):
        self.tmp.cleanup()

    def test_master_idempotent_and_protected(self):
        with self.store.tx() as db:
            m1 = bot_group.ensure_master_member(db, store_root=self.store.root)
            m2 = bot_group.ensure_master_member(db, store_root=self.store.root)
            self.assertEqual(m1["id"], "master")
            self.assertEqual(m1["thread_id"], m2["thread_id"])
            self.assertEqual((m1["shape"], m1["color"]), ("closeup-rabbit", "berry"))
            with self.assertRaises(Problem):
                bot_group.delete_member(db, "master")

    def test_master_legacy_avatar_migration_and_style_editing(self):
        self.assertEqual(len(bot_group.CLOSEUP_SHAPES), 20)
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            # Simulate an untouched legacy master row before migration ran
            db.execute("DELETE FROM meta WHERE key=?", (bot_group._MASTER_AVATAR_MIGRATED_META_KEY,))
            db.execute("UPDATE bot_group_members SET shape='flat-ufo', color='mist' WHERE id='master'")
            migrated = bot_group.get_member(db, "master", store_root=self.store.root)
            self.assertEqual((migrated["shape"], migrated["color"]), ("closeup-rabbit", "berry"))

            # Master supports full secondary style editing while keeping cross-line & rw invariants
            edited = bot_group.update_member(
                db,
                "master",
                {
                    "name": "主控兔",
                    "shape": "closeup-redpanda",
                    "color": "#ff5263",
                    "role": "全线统筹",
                    "line": "line_a",
                    "ctx_mode": "ro",
                },
                store_root=self.store.root,
            )
            self.assertEqual(edited["name"], "主控兔")
            self.assertEqual(edited["shape"], "closeup-redpanda")
            self.assertEqual(edited["color"], "#ff5263")
            self.assertEqual(edited["role"], "全线统筹")
            self.assertEqual(edited["line"], "")
            self.assertEqual(edited["ctx_mode"], "rw")

            # Subsequent ensure_master_member must NOT overwrite user-edited style
            again = bot_group.get_member(db, "master", store_root=self.store.root)
            self.assertEqual((again["shape"], again["color"]), ("closeup-redpanda", "#ff5263"))

    def test_member_crud_thread_isolation_and_greeting(self):
        with self.store.tx() as db:
            master = bot_group.ensure_master_member(db, store_root=self.store.root)
            sub = bot_group.create_member(
                db,
                {
                    "name": "客诉专员",
                    "shape": "heart",
                    "color": "pink",
                    "line": "line_a",
                    "ctx_mode": "rw",
                    "role": "专注处理 A 业务线退款与客诉",
                },
                store_root=self.store.root,
            )
            self.assertTrue(sub["id"].startswith("bot_"))
            self.assertEqual(sub["shape"], "heart")
            self.assertEqual(sub["color"], "pink")
            self.assertEqual(sub["line"], "line_a")
            self.assertEqual(sub["ctx_mode"], "rw")
            self.assertNotEqual(sub["thread_id"], master["thread_id"])

            # Greeting message seeded in dedicated thread
            th = bot_group.ensure_member_thread(db, sub["id"], store_root=self.store.root)
            self.assertEqual(th["id"], sub["thread_id"])
            self.assertGreaterEqual(len(th["messages"]), 1)
            self.assertIn("客诉专员", th["messages"][0]["content"])

            # Isolated from normal project sidebar thread list
            visible_threads = agent_core.list_threads(db, line="line_a")
            self.assertFalse(any(t["id"] == sub["thread_id"] for t in visible_threads))

            # Update member
            updated = bot_group.update_member(
                db,
                sub["id"],
                {"name": "客诉专员", "color": "teal", "ctx_mode": "ro"},
                store_root=self.store.root,
            )
            self.assertEqual(updated["name"], "客诉专员")
            self.assertEqual(updated["color"], "teal")
            self.assertEqual(updated["ctx_mode"], "ro")

            # New thread resets member thread cleanly without touching master
            new_th = bot_group.new_member_thread(db, sub["id"], store_root=self.store.root)
            self.assertNotEqual(new_th["id"], sub["thread_id"])
            master_after = bot_group.get_member(db, "master", store_root=self.store.root)
            self.assertEqual(master_after["thread_id"], master["thread_id"])

            # Delete archives sub-bot
            del_res = bot_group.delete_member(db, sub["id"])
            self.assertTrue(del_res["deleted"])
            remaining = bot_group.list_members(db, store_root=self.store.root)
            self.assertEqual([m["id"] for m in remaining], ["master"])

    def test_new_bot_defaults_and_custom_color_validation(self):
        with self.store.tx() as db:
            bot = bot_group.create_member(db, {"name": "配色测试"}, store_root=self.store.root)
            self.assertEqual((bot["shape"], bot["color"], bot["ctx_mode"]), ("flat-rabbit", "mist", "rw"))
            for shape in ("flat-rabbit", "flat-ufo", "flat-persimmon", "sketch-boat", "sketch-bird", "sketch-moon", "jellyfish", *bot_group.CLOSEUP_SHAPES):
                with self.subTest(shape=shape):
                    changed = bot_group.update_member(db, bot["id"], {"shape": shape, "color": "#A7C"})
                    self.assertEqual((changed["shape"], changed["color"]), (shape, "#aa77cc"))
            unchanged = bot_group.update_member(db, bot["id"], {"color": "invalid"})
            self.assertEqual(unchanged["color"], "#aa77cc")

    def test_dual_layer_context_precedence_and_line_isolation(self):
        with self.store.tx() as db:
            bot_a = bot_group.create_member(
                db,
                {"name": "A线发布", "shape": "cloud", "color": "blue", "line": "line_a", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            bot_b = bot_group.create_member(
                db,
                {"name": "B线财务", "shape": "drop", "color": "orange", "line": "line_b", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            bot_group.add_private_context(db, bot_a["id"], "P0 必须先完成灰度回归再发版", update_focus=True)
            bot_group.add_shared_memory(db, bot_id=bot_a["id"], line="line_a", summary="A线灰度环境已通过 98% 用例")
            bot_group.add_shared_memory(db, bot_id=bot_b["id"], line="line_b", summary="B线机密账单数据严禁泄露给A线")
            bot_group.add_shared_memory(db, bot_id="master", line="", summary="全局通知：今晚 20:00 冻结变更")

            prompt_a = bot_group.build_group_prompt_block(db, thread_id=bot_a["thread_id"])
            # P0 must appear before P1
            self.assertIn("【P0 当前 Bot 高优先级独立上下文", prompt_a)
            self.assertIn("【P1 Bot Group 全组共享上下文", prompt_a)
            self.assertLess(
                prompt_a.index("【P0 当前 Bot 高优先级独立上下文"),
                prompt_a.index("【P1 Bot Group 全组共享上下文"),
            )
            self.assertIn("P0 必须先完成灰度回归再发版", prompt_a)
            self.assertIn("A线灰度环境已通过 98% 用例", prompt_a)
            self.assertIn("今晚 20:00 冻结变更", prompt_a)
            # Org-line isolation: line_b memory & peer must NOT leak into line_a prompt
            self.assertNotIn("B线机密账单数据", prompt_a)
            self.assertNotIn("B线财务", prompt_a)

    def test_auto_turn_distill_respects_rw_vs_ro_and_skips_trivial(self):
        with self.store.tx() as db:
            bot_rw = bot_group.create_member(
                db,
                {"name": "研发盯盘", "line": "line_a", "ctx_mode": "rw"},
                store_root=self.store.root,
            )
            bot_ro = bot_group.create_member(
                db,
                {"name": "只读观察", "line": "line_a", "ctx_mode": "ro"},
                store_root=self.store.root,
            )
            # Trivial turn skipped
            trivial = bot_group.record_turn_context_sync(
                db,
                thread_id=bot_rw["thread_id"],
                user_text="你好",
                reply_text="你好，请问有什么可以帮你？",
            )
            self.assertIsNone(trivial)

            # Substantive RW turn writes BOTH P0 private context and P1 shared memory
            sync_rw = bot_group.record_turn_context_sync(
                db,
                thread_id=bot_rw["thread_id"],
                user_text="排查支付回调偶发超时原因",
                reply_text="已定位到网关连接池耗尽，建议将 max_connections 从 20 提升到 60 并加熔断。",
            )
            self.assertIsNotNone(sync_rw)
            self.assertIsNotNone(sync_rw["shared_memory"])
            m_rw = bot_group.get_member(db, bot_rw["id"])
            self.assertEqual(m_rw["focus_title"], "排查支付回调偶发超时原因")
            self.assertTrue(any("网关连接池耗尽" in x["text"] for x in m_rw["private_context"]))
            mems = bot_group.list_shared_memories(db, line="line_a")
            self.assertTrue(any(m["bot_id"] == bot_rw["id"] and "网关连接池耗尽" in m["summary"] for m in mems))

            # Substantive RO turn updates P0 private context ONLY, does NOT write to P1 shared memory
            before_cnt = len(bot_group.list_shared_memories(db, line="line_a"))
            sync_ro = bot_group.record_turn_context_sync(
                db,
                thread_id=bot_ro["thread_id"],
                user_text="整理我的私人备忘清单",
                reply_text="已帮你整理 3 条仅自己可见的私有复盘要点。",
            )
            self.assertIsNotNone(sync_ro)
            self.assertIsNone(sync_ro["shared_memory"])
            after_cnt = len(bot_group.list_shared_memories(db, line="line_a"))
            self.assertEqual(before_cnt, after_cnt)
            m_ro = bot_group.get_member(db, bot_ro["id"])
            self.assertTrue(any("私有复盘要点" in x["text"] for x in m_ro["private_context"]))

    def test_workspace_payload_includes_bot_group(self):
        with self.store.tx() as db:
            bot_group.create_member(db, {"name": "发版小助手", "shape": "star4", "color": "green"}, store_root=self.store.root)
            ws = secretary_prep.build_workspace(db, store_root=self.store.root, sync=False)
            self.assertIn("bot_group", ws)
            names = [m["name"] for m in ws["bot_group"]["members"]]
            self.assertIn("Veeco Bot", names)
            self.assertIn("发版小助手", names)

    def test_legacy_master_copy_migration_preserves_custom_name(self):
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            db.execute(
                """UPDATE bot_group_members
                   SET name='Veeco 秘书',
                       role='总管 · 跨工作线统筹调度',
                       focus_title='全局总控 · 汇总各工作线与子 Bot 最新进度',
                       status_label='总控在线'
                   WHERE id='master'"""
            )
            db.execute(
                """INSERT INTO bot_shared_memories(
                     id, bot_id, bot_name, line, summary, kind, source_thread_id, source_turn_id, pinned, created_at
                   ) VALUES('bsm_leg', 'master', 'Veeco 秘书', '', '？？ → 当前 Veeco 秘书处于本地规则编排模式', 'auto_turn', '', '', 0, 1)"""
            )
            changed = bot_group.migrate_legacy_master_copy(db)
            self.assertTrue(changed)
            master = bot_group.get_member(db, "master", store_root=self.store.root)
            self.assertEqual(master["name"], "Veeco Bot")
            self.assertEqual(master["role"], "跨工作线全局调度")
            self.assertEqual(master["focus_title"], "汇总各工作线与子 Bot 最新进度")
            self.assertEqual(master["status_label"], "主 Bot 在线")
            mems = bot_group.list_shared_memories(db)
            leg = next(m for m in mems if m["id"] == "bsm_leg")
            self.assertEqual(leg["bot_name"], "Veeco Bot")
            self.assertIn("当前 Veeco Bot 处于本地规则编排模式", leg["summary"])

            # Custom user rename must NOT be overwritten on subsequent migrations
            bot_group.update_member(db, "master", {"name": "我的主助手"})
            bot_group.migrate_legacy_master_copy(db)
            master2 = bot_group.get_member(db, "master", store_root=self.store.root)
            self.assertEqual(master2["name"], "我的主助手")

    def test_member_summary_panel_and_matter_stats(self):
        from workbench import secretary_store as ss

        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            sub_a = bot_group.create_member(
                db,
                {"name": "A线值班", "line": "line_a", "role": "负责 A 线稳定性与告警"},
                store_root=self.store.root,
            )
            m_unowned_a = ss.upsert_matter(
                db,
                line="line_a",
                bucket="todo",
                sub_bucket="urgent",
                title="A线支付回调异常飙升",
                digest_md="需要确认是否回滚网关。",
            )
            m_owned_sub_a = ss.upsert_matter(
                db,
                line="line_a",
                bucket="todo",
                sub_bucket="decision",
                title="A线连接池上限扩容审批",
                digest_md="由 A线值班 Bot 发起跟进。",
            )
            bot_group.stamp_matter_owner_bot(db, m_owned_sub_a["id"], sub_a["id"])
            ss.upsert_matter(
                db,
                line="line_b",
                bucket="tracking",
                sub_bucket="running",
                title="B线月度对账脚本回归",
                digest_md="执行中。",
            )
            bot_group.add_private_context(db, sub_a["id"], "优先排查连接池耗尽问题", update_focus=False)
            bot_group.add_shared_memory(db, bot_id=sub_a["id"], line="line_a", summary="已定位网关超时来自连接池上限 20")

            members = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            master = members["master"]
            # Unowned external/master matters stay on master single-track; sub_a's owned matter stays on sub_a!
            self.assertEqual(master["matter_stats"]["todo"], 1)
            self.assertEqual(master["matter_stats"]["urgent"], 1)
            self.assertEqual(master["matter_stats"]["tracking"], 1)
            self.assertIn(m_unowned_a["id"], master["owned_matter_ids"])
            sp_m = master["summary_panel"]
            self.assertNotIn("汇总各工作线与子 Bot 最新进度", sp_m["headline"])
            self.assertIn("A线支付回调异常飙升", sp_m["headline"])
            self.assertIn("待处理 1", sp_m["headline"])
            self.assertIn("推进中 1", sp_m["headline"])
            self.assertTrue(any("A线支付回调异常飙升" in h["text"] for h in sp_m["highlights"]))
            self.assertFalse(any("A线连接池上限扩容审批" in h["text"] for h in sp_m["highlights"]))

            ma = members[sub_a["id"]]
            self.assertEqual(ma["matter_stats"]["todo"], 1)
            self.assertEqual(ma["matter_stats"]["tracking"], 0)
            sp_a = ma["summary_panel"]
            self.assertIn("连接池", sp_a["headline"])
            # Must NOT leak master's line_a or line_b matters into sub_a highlights
            self.assertFalse(any("B线月度对账" in h["text"] for h in sp_a["highlights"]))
            self.assertFalse(any("A线支付回调异常飙升" in h["text"] for h in sp_a["highlights"]))
            self.assertTrue(any("A线连接池上限扩容审批" in h["text"] for h in sp_a["highlights"]))

    def test_unbound_subbot_isolated_from_master_and_tracks_own_dispatched_matters(self):
        from workbench import secretary_store as ss
        from workbench.store import pack, uid

        with self.store.tx() as db:
            master = bot_group.ensure_master_member(db, store_root=self.store.root)
            tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "", "role": "全部工作线单线专项助手"},
                store_root=self.store.root,
            )
            # Master has active matters across lines + >25 newer messages in master thread
            base_ts = now()
            ss.upsert_matter(
                db,
                line="line_a",
                bucket="tracking",
                sub_bucket="running",
                title="主Bot正在推进的动画优化任务",
                digest_md="执行中。",
                updated_at=base_ts + 500,
            )
            ss.upsert_matter(
                db,
                line="line_b",
                bucket="todo",
                sub_bucket="urgent",
                title="主Bot急件确认事项",
                digest_md="待拍板。",
                updated_at=base_ts + 501,
            )
            # Tiki had an older substantive user turn in its own thread
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), tiki["thread_id"], "user", "帮我核对墨西哥 BD 寄样白名单配置", "", "", "[]", "[]", base_ts + 10),
            )
            # Master receives 25 newer messages; must NOT starve Tiki's latest_snippet
            for i in range(25):
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    (uid(), master["thread_id"], "user", f"主会话高频消息编号 {i}", "", "", "[]", "[]", base_ts + 100 + i),
                )

            members = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            mt = members[tiki["id"]]
            mm = members["master"]
            # Master still sees global matters
            self.assertEqual((mm["matter_stats"]["todo"], mm["matter_stats"]["tracking"]), (1, 1))
            # Unbound idle sub-bot must NOT inherit master's global matters, counts, or timestamp
            self.assertEqual(mt["matter_stats"], {"todo": 0, "urgent": 0, "tracking": 0, "blocked": 0})
            self.assertEqual(mt["status"], "idle")
            self.assertEqual(mt["owned_matter_ids"], [])
            self.assertEqual(mt["owned_task_ids"], [])
            self.assertFalse(any("主Bot正在推进" in h["text"] or "主Bot急件" in h["text"] for h in mt["summary_panel"]["highlights"]))
            self.assertTrue(any("墨西哥 BD 寄样白名单" in h["text"] for h in mt["summary_panel"]["highlights"]))
            self.assertLess(mt["summary_panel"]["updated_at"], base_ts + 500)

            # Now Tiki dispatches its own running task from Tiki's thread
            own_tid = "task_tiki_own_1"
            db.execute(
                "INSERT INTO candidates(id,line,goal,title,body,criteria,flow,agent,reviewer,target,source,external,status,version,created) VALUES(?,?,'','Tiki 专属跟进任务','','','direct','codex','',NULL,'bot',?,'confirmed',1,?)",
                (own_tid, "line_b", own_tid, base_ts + 600),
            )
            db.execute(
                "INSERT INTO tasks(id,line,status,revision,stage,priority,wake,reason,lease,expires,tries,created,updated) VALUES(?,?,?,1,0,1,0,'','',0,0,?,?)",
                (own_tid, "line_b", "running", base_ts + 600, base_ts + 600),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    tiki["thread_id"],
                    "assistant",
                    "已启动 Tiki 专属任务",
                    "local-deterministic",
                    "",
                    "[]",
                    pack([{"kind": "bot_task", "id": own_tid, "line": "line_b"}]),
                    base_ts + 600,
                ),
            )
            own_mat = ss.upsert_matter(
                db,
                line="line_b",
                bucket="tracking",
                sub_bucket="running",
                title="Tiki 专属跟进任务",
                digest_md="执行中。",
                source_fingerprint=f"task:{own_tid}",
                updated_at=base_ts + 605,
            )
            ss.link_source_to_matter(db, own_mat["id"], "task", own_tid)

            members2 = {m["id"]: m for m in bot_group.list_members(db, store_root=self.store.root)}
            mt2 = members2[tiki["id"]]
            self.assertEqual(mt2["matter_stats"], {"todo": 0, "urgent": 0, "tracking": 1, "blocked": 0})
            self.assertEqual(mt2["status"], "running")
            self.assertEqual(mt2["status_label"], "推进中 · 1")
            self.assertEqual(mt2["owned_matter_ids"], [own_mat["id"]])
            self.assertEqual(mt2["owned_task_ids"], [own_tid])
            self.assertTrue(any("Tiki 专属跟进任务" in h["text"] for h in mt2["summary_panel"]["highlights"]))
            self.assertFalse(any("主Bot正在推进" in h["text"] for h in mt2["summary_panel"]["highlights"]))


class BotGroupHttpApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        with self.store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-grp-test"), now() + 900))
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler(self.store, local_desktop=True))
        self.port = self.server.server_address[1]
        self.t = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.t.start()
        self.cookie = self._login()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if getattr(self, "cookie", ""):
            req.add_header("Cookie", self.cookie)
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw), resp.headers

    def _login(self) -> str:
        _, _, hdrs = self._req("POST", "/api/pair", {"code": "bot-grp-test", "device": "bot-grp-unit"})
        sc = hdrs.get("Set-Cookie") or ""
        return sc.split(";", 1)[0]

    def test_http_bot_group_lifecycle_and_chat_auto_sync(self):
        st, grp, _ = self._req("GET", "/api/bot/group")
        self.assertEqual(st, 200)
        self.assertEqual(grp["members"][0]["id"], "master")
        self.assertEqual((grp["members"][0]["shape"], grp["members"][0]["color"]), ("closeup-rabbit", "berry"))

        # Edit master bot style via HTTP PATCH
        st, patched_master, _ = self._req(
            "PATCH",
            "/api/bot/group/members/master",
            {"name": "Vixi", "shape": "closeup-calico", "color": "#ffb974"},
        )
        self.assertEqual(st, 200)
        self.assertEqual((patched_master["member"]["name"], patched_master["member"]["shape"], patched_master["member"]["color"]), ("Vixi", "closeup-calico", "#ffb974"))
        # /api/state must carry authoritative bot.members roster immediately for first-paint hydration
        st, state_payload, _ = self._req("GET", "/api/state")
        self.assertEqual(st, 200)
        state_members = (state_payload.get("bot") or {}).get("members") or []
        self.assertTrue(state_members, "Expected /api/state bot.members to be hydrated")
        self.assertEqual(
            (state_members[0]["id"], state_members[0]["name"], state_members[0]["shape"], state_members[0]["color"]),
            ("master", "Vixi", "closeup-calico", "#ffb974"),
        )
        # Restore master default for subsequent assertions
        self._req(
            "PATCH",
            "/api/bot/group/members/master",
            {"name": "Veeco Bot", "shape": "closeup-rabbit", "color": "berry"},
        )

        # Create sub-bot
        st, created, _ = self._req(
            "POST",
            "/api/bot/group/members",
            {"name": "前端架构", "shape": "bean", "color": "purple", "ctx_mode": "rw", "role": "负责 UI 规范与性能优化"},
        )
        self.assertEqual(st, 200)
        bid = created["member"]["id"]
        tid = created["thread"]["id"]

        # Add P0 private context & P1 shared memory via HTTP
        st, p_res, _ = self._req(
            "POST",
            f"/api/bot/group/members/{bid}/private-context",
            {"text": "全站保持零内联 style 与严格 CSP", "update_focus": True},
        )
        self.assertEqual(st, 200)
        pc_id = p_res["member"]["private_context"][0]["id"]
        self.assertIn("严格 CSP", p_res["member"]["private_context"][0]["text"])

        st, s_res, _ = self._req(
            "POST",
            "/api/bot/group/shared-memory",
            {"bot_id": bid, "summary": "Bot Group 左侧窄栏与右侧任务面板已联调完成", "pinned": True},
        )
        self.assertEqual(st, 200)
        sm_id = s_res["memory"]["id"]

        # Keep the HTTP handler and thread lookup real. Only the model decision is fixed.
        runner = Mock(return_value=json.dumps({"intent": "workspace", "slots": ["group"], "private": False}))
        with patch.object(agent_core, "chat_turn", partial(agent_core.chat_turn, cli_qa_runner_fn=runner)):
            st, chat_res, _ = self._req(
                "POST", "/api/agent/chat", {
                    "thread_id": tid,
                    "message": "@全组进度 汇总大家各自的进度",
                    "page_context": "bot",
                    "cli_agent": "codex",
                    "focused_context": {"focus_kind": "bot_member", "bot_id": bid, "bot_name": "前端架构"},
                },
            )
        runner.assert_called_once()
        self.assertEqual(st, 200)
        reply = chat_res["assistant_message"]["content"]
        self.assertIn("前端架构", reply)
        self.assertIn("Veeco Bot", reply)
        self.assertIn("（主 Bot）", reply)

        # Verify auto-distill writeback recorded this turn into shared memories
        st, grp2, _ = self._req("GET", "/api/bot/group")
        self.assertEqual(st, 200)
        self.assertTrue(any(m["bot_id"] == bid and m["kind"] == "auto_turn" for m in grp2["shared_memories"]))

        # Cleanup P0 & P1 entries & delete sub-bot
        st, _, _ = self._req("DELETE", f"/api/bot/group/members/{bid}/private-context/{pc_id}")
        self.assertEqual(st, 200)
        st, _, _ = self._req("DELETE", f"/api/bot/group/shared-memory/{sm_id}")
        self.assertEqual(st, 200)
        st, _, _ = self._req("DELETE", f"/api/bot/group/members/{bid}")
        self.assertEqual(st, 200)

    def test_master_and_subbot_running_pip_persists_when_focused(self):
        import subprocess
        from workbench.store import confirm, create_candidate

        # 1. Idle state: snapshot_summary aligns master status to 'done' (no false blue dot)
        with self.store.tx() as db:
            bot_group.ensure_master_member(db, store_root=self.store.root)
            snap_idle = bot_hub.snapshot_summary(db)
        master_idle = next(m for m in snap_idle["members"] if m["is_master"])
        self.assertEqual(master_idle["status"], "done")

        # 2. Unbound sub-bot dispatches a running task via /api/bot/thread/record-task:
        #    single-track ownership lights up sub-bot in 'running' while keeping idle master in 'done'!
        st, created, _ = self._req(
            "POST",
            "/api/bot/group/members",
            {"name": "Tiki", "shape": "closeup-otter", "color": "mist", "line": "", "ctx_mode": "rw"},
        )
        self.assertEqual(st, 200)
        sub_id = created["member"]["id"]
        sub_tid = created["thread"]["id"]

        with self.store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES('line_a','A业务线')")
            cid = create_candidate(
                db,
                {"line": "line_a", "title": "新寄样白名单巡检", "body": "打开新寄样白名单", "flow": "quick", "agent": "codex"},
            )
            confirm(db, [{"id": cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid,))

        st, rec, _ = self._req(
            "POST",
            "/api/bot/thread/record-task",
            {
                "thread_id": sub_tid,
                "bot_id": sub_id,
                "user_text": "帮我把新寄样白名单都开开吧",
                "line": "line_a",
                "candidate_id": cid,
                "task_id": cid,
                "confirmed": True,
                "preserve_active_thread": True,
            },
        )
        self.assertEqual(st, 200)
        self.assertIn("bot_group", rec)
        members_by_id = {m["id"]: m for m in rec["bot_group"]["members"]}
        self.assertEqual(members_by_id["master"]["status"], "done")
        self.assertEqual(members_by_id[sub_id]["status"], "running")

        # 3. JS _renderBotGroupRailButtonHtml: focusing master bot MUST keep .bot-status-pip.is-running,
        #    while idle master bot (0 in_progress, 0 action_required) renders no pip even before workspace hydration.
        root_dir = Path(__file__).resolve().parent.parent
        node_script = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync('static/bot.js', 'utf8');
const ctx = {
  console,
  page: 'bot',
  data: { bot: { counts: { action_required: 0, in_progress: 1 } }, tasks: [] },
  localStorage: { getItem: () => null, setItem: () => {}, removeItem: () => {} },
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(code, ctx);

// Focused master bot with running tasks -> keeps is-running blue dot!
ctx.botState.activeBotId = 'master';
ctx.botState.rightMode = 'chat';
ctx.botState.loaded = true;
ctx.botState.workspace = {
  counts: { action_required: 0, in_progress: 1 },
  bot_group: { members: [{ id: 'master', name: 'Vixi', is_master: true, status: 'running', shape: 'closeup-calico', color: 'coral' }] },
};
const focusedRunningHtml = ctx.renderUnifiedBotRailHtml({ inSidebar: true });

// Unfocused master bot (viewing sub-bot) with running tasks -> also keeps is-running blue dot!
ctx.botState.activeBotId = 'sub_1';
const unfocusedRunningHtml = ctx.renderUnifiedBotRailHtml({ inSidebar: true });

// Cold first-paint idle master bot (stale cached status 'running', but real counts are 0) -> no false blue dot!
ctx.botState.activeBotId = 'master';
ctx.botState.loaded = false;
ctx.botState.workspace = null;
ctx.data = {
  bot: {
    counts: { action_required: 0, in_progress: 0, todo: 0, tracking: 0 },
    members: [{ id: 'master', name: 'Vixi', is_master: true, status: 'running', shape: 'closeup-calico', color: 'coral' }],
  },
  tasks: [],
};
const coldIdleHtml = ctx.renderUnifiedBotRailHtml({ inSidebar: true });

console.log(JSON.stringify({ focusedRunningHtml, unfocusedRunningHtml, coldIdleHtml }));
"""
        out = json.loads(
            subprocess.check_output(["node", "-e", node_script], cwd=str(root_dir), text=True)
        )
        self.assertIn("is-master is-active", out["focusedRunningHtml"])
        self.assertIn("bot-status-pip is-running", out["focusedRunningHtml"])
        self.assertIn("bot-status-pip is-running", out["unfocusedRunningHtml"])
        self.assertNotIn("bot-status-pip", out["coldIdleHtml"])


if __name__ == "__main__":
    unittest.main()
