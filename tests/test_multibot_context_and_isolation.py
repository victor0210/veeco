"""Multi-bot context continuity, unique segment-alias selection, and epoch isolation tests."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from workbench import (
    agent_core,
    bot_group,
    bot_hub,
    context_engine,
    line_context,
    line_routing,
    project_inspection,
    providers,
    secretary_scope,
)
from workbench.store import Store, confirm, create_candidate, now, one


class MultiBotContextAndIsolationTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))
        self.root_path = Path(root)
        self.enterContext(patch.dict(os.environ, {
            "APLIOT_AGENT_MODE": "auto",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        }, clear=False))
        self.store = Store(self.root_path / "data")
        self.repos: dict[str, Path] = {}
        with self.store.tx() as db:
            bot_hub.update_config(db, {"approval_mode": "review"})
            self.master_tid = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            bot_group.ensure_master_member(db, store_root=self.store.root)
            for lid, lname in (
                ("veeco", "veeco"),
                ("vmeg_core", "vmeg-core"),
                ("vmeg_tkp", "vmeg-tkp"),
                ("vcrib", "vcrib"),
                ("veeco_ops", "veeco-operations"),
            ):
                db.execute("INSERT INTO lines(id,name,share,learn) VALUES(?,?,0,1)", (lid, lname))
                repo_dir = self.root_path / f"repo_{lid}"
                repo_dir.mkdir(parents=True, exist_ok=True)
                (repo_dir / "README.md").write_text(f"# {lname}\n", encoding="utf-8")
                line_context.save_line_context(db, {"line": lid, "root_path": str(repo_dir)})
                self.repos[lid] = repo_dir
            self.tiki = bot_group.create_member(
                db,
                {"name": "Tiki", "line": "", "ctx_mode": "rw", "role": "全部工作线单线专项助手"},
                store_root=self.store.root,
            )

    def _chat(self, thread_id: str, text: str, *decisions, line: str = ""):
        prompts: list[dict] = []
        queue = list(decisions)

        def runner(**req):
            payload = json.loads(req["user_text"])
            prompts.append(payload)
            ans = queue.pop(0) if queue else decisions[-1]
            return json.dumps(ans, ensure_ascii=False)

        with (
            patch.object(agent_core, "agent_status", return_value={
                "configured_mode": "auto",
                "preferred_runtime": "local-deterministic",
                "has_enabled_agent": True,
                "default_model": "fixture",
            }),
            patch.object(agent_core.providers, "resolve_active_provider", return_value=None),
            patch.object(line_routing, "_resolve_routing_engine", return_value=None),
        ):
            res = agent_core.chat_turn(
                self.store,
                thread_id,
                text,
                line_override=line,
                page_context="bot",
                cli_agent="codex",
                cli_qa_runner_fn=runner,
                remember_selection=False,
                include_state=False,
            )
        return res, prompts

    def test_unlocked_subbot_hydrates_bound_repo_cards_and_continues_cross_day_without_autostart(self):
        # Verify production `line_gen == 1` invariant triggered by `secretary_epoch_root_first`
        with self.store.read() as db:
            gen_row = one(db, "SELECT generation FROM secretary_bindings WHERE resource='line:vmeg_tkp'")
            self.assertEqual(int(gen_row["generation"]), 1)

        base_ts = now()
        past_ts = base_ts - 65 * 3600  # 65h ago (> 30m MAX_AGE, <= 72h VISIBLE_THREAD_WINDOW_SEC)
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            cid1 = create_candidate(db, {"line": "vmeg_tkp", "title": "墨西哥与菲律宾新版寄样白名单开启", "agent": "codex"})
            confirm(db, [{"id": cid1, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (past_ts, cid1))
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=self.tiki["thread_id"],
                user_text="帮我把菲律宾的新寄样白名单都开开吧",
                target_line="vmeg_tkp",
                candidate_id=cid1,
                task_id=cid1,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            # Backdate recorded messages and also strip `binding` on card to verify legacy unstamped compatibility
            msgs = db.execute(
                "SELECT id, cards FROM agent_messages WHERE thread=? ORDER BY rowid DESC LIMIT 2",
                (self.tiki["thread_id"],),
            ).fetchall()
            for m in msgs:
                raw_cards = json.loads(m["cards"] or "[]")
                for c_item in raw_cards:
                    if isinstance(c_item, dict):
                        c_item.pop("binding", None)
                db.execute(
                    "UPDATE agent_messages SET created=?, cards=? WHERE id=?",
                    (past_ts, json.dumps(raw_cards, ensure_ascii=False), m["id"]),
                )

        req_text = "帮我把所有区都切到新版本寄样吧，前几天跑了下没太大问题"
        res, prompts = self._chat(
            self.tiki["thread_id"],
            req_text,
            {
                "intent": "execute",
                "request": req_text,
                "summary": "将 vmeg-tkp 所有地区切换至新版本寄样",
                "flow": "build",
                "project": "vmeg-tkp",
            },
        )
        self.assertEqual(len(prompts), 1)
        hydrated_cards = prompts[0].get("本对话近期任务卡片") or []
        self.assertEqual(len(hydrated_cards), 1, f"Unlocked sub-bot missed own thread card: {prompts[0]}")
        self.assertEqual(hydrated_cards[0]["项目"], "vmeg-tkp")

        asst = res["assistant_message"]
        self.assertEqual(len(asst["cards"]), 1, f"Expected direct pending candidate card, got: {asst}")
        self.assertEqual(asst["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            cand = one(db, "SELECT line, status FROM candidates WHERE id=?", (asst["cards"][0]["id"],))
            running_tasks = db.execute("SELECT COUNT(*) FROM tasks WHERE id=?", (asst["cards"][0]["id"],)).fetchone()[0]
        self.assertEqual((cand["line"], cand["status"]), ("vmeg_tkp", "pending"))
        self.assertEqual(running_tasks, 0, "Cross-day (>30m) continuation must require manual confirmation")

    def test_cross_day_unrelated_request_does_not_hijack_and_model_project_hint_ranks_first(self):
        past_ts = now() - 48 * 3600
        with self.store.tx() as db:
            cid1 = create_candidate(db, {"line": "vmeg_tkp", "title": "旧寄样配置核查", "agent": "codex"})
            confirm(db, [{"id": cid1, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (past_ts, cid1))
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=self.tiki["thread_id"],
                user_text="核查旧寄样配置",
                target_line="vmeg_tkp",
                candidate_id=cid1,
                task_id=cid1,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            db.execute("UPDATE agent_messages SET created=? WHERE thread=?", (past_ts, self.tiki["thread_id"]))

        # Unrelated request with empty `project` must NOT be hijacked to `vmeg-tkp`
        unrelated = "帮我写一份通用的季度工作总结模板"
        res_unrel, _ = self._chat(
            self.tiki["thread_id"],
            unrelated,
            {
                "intent": "execute",
                "request": unrelated,
                "summary": "编写通用季度工作总结模板",
                "flow": "brief",
                "project": "",
            },
        )
        self.assertEqual(res_unrel["assistant_message"]["cards"][0]["kind"], "draft_project")

        # Fresh thread (master) where lexical routing does not hit `vmeg-tkp`, yet model supplies `project="vmeg-tkp"`
        fresh_req = "把全部大区切到新版流程"
        res_hint, _ = self._chat(
            self.master_tid,
            fresh_req,
            {
                "intent": "execute",
                "request": fresh_req,
                "summary": "将 vmeg-tkp 全部大区切换至新版流程",
                "flow": "build",
                "project": "vmeg-tkp",
            },
        )
        card = res_hint["assistant_message"]["cards"][0]
        self.assertEqual(card["kind"], "draft_project")
        self.assertEqual(card["suggested"], "vmeg_tkp")
        self.assertEqual(card["presented"][0]["id"], "vmeg_tkp")
        self.assertIn("vmeg-tkp", res_hint["assistant_message"]["content"])

    def test_unique_segment_alias_selects_cleanly_while_shared_prefix_and_superstring_clarify(self):
        # 1. Start from a `draft_project` where `vmeg-tkp` was NOT in `presented[:3]`
        req = "调整下导出配置开关"
        r1, _ = self._chat(
            self.tiki["thread_id"],
            req,
            {
                "intent": "execute",
                "request": req,
                "summary": "调整导出配置开关",
                "flow": "build",
                "project": "",
            },
        )
        self.assertEqual(r1["assistant_message"]["cards"][0]["kind"], "draft_project")

        # Ambiguous shared prefix `"vmeg"` (shared by `vmeg-core` & `vmeg-tkp`) MUST clarify, never guess
        r_amb, _ = self._chat(
            self.tiki["thread_id"],
            "vmeg",
            {"intent": "select", "project": "vmeg-tkp", "request": "vmeg"},
        )
        self.assertEqual(r_amb["assistant_message"]["cards"][0]["kind"], "draft_project")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], 0)

        # Unique segment alias `"tkp"` (even if model echoes `"project": "tkp"`) resolves to `vmeg-tkp`
        r_sel, _ = self._chat(
            self.tiki["thread_id"],
            "tkp",
            {"intent": "select", "project": "tkp", "request": "tkp"},
        )
        self.assertEqual(r_sel["assistant_message"]["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            cand = one(db, "SELECT line FROM candidates WHERE id=?", (r_sel["assistant_message"]["cards"][0]["id"],))
            _, w_state = context_engine.load_working_state(db, self.tiki["thread_id"])
        self.assertEqual(cand["line"], "vmeg_tkp")
        self.assertTrue(
            all(off.get("status") == "accepted" for off in (w_state.get("open_offers") or {}).values()),
            f"Pending draft_project offer was not marked accepted: {w_state}",
        )

        # 2. Adversarial: even when `presented == [vmeg-tkp]` (single suggestion!), `"vmeg"` must STILL clarify!
        req2 = "切换新版白名单接口"
        r2_offer, _ = self._chat(
            self.master_tid,
            req2,
            {
                "intent": "execute",
                "request": req2,
                "summary": "切换 vmeg-tkp 新版白名单接口",
                "flow": "build",
                "project": "vmeg-tkp",
            },
        )
        offer2 = r2_offer["assistant_message"]["cards"][0]
        self.assertEqual(offer2["kind"], "draft_project")
        # Force single-item `presented` in DB to test the `visible == [chosen]` guard directly
        with self.store.tx() as db:
            offer2["presented"] = [{"id": "vmeg_tkp", "name": "vmeg-tkp"}]
            db.execute(
                "UPDATE agent_messages SET cards=? WHERE id=?",
                (json.dumps([offer2], ensure_ascii=False), r2_offer["assistant_message"]["id"]),
            )
        r2_amb, _ = self._chat(
            self.master_tid,
            "vmeg",
            {"intent": "select", "project": "vmeg-tkp", "request": "vmeg"},
        )
        self.assertEqual(r2_amb["assistant_message"]["cards"][0]["kind"], "draft_project")

        # 3. Unhyphenated CJK superstring collision: `星桥-海外寄样` vs `海外寄样助手`
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('xq_sample','星桥-海外寄样'),('sample_helper','海外寄样助手')")
            all_p = [dict(r) for r in db.execute("SELECT id,name FROM lines").fetchall()]
        from workbench import harness
        self.assertEqual(harness._unique_alias_projects("海外寄样", all_p), set())
        self.assertEqual(harness._unique_alias_projects("星桥", all_p), {"xq_sample"})

    def test_subbot_rebinding_preserves_compatible_offer_blocks_foreign_history_and_detects_dir_rebind(self):
        # Seed foreign (`veeco`), `private`, and unrelated general chitchat in unlocked `Tiki` before `draft_project`
        self._chat(self.tiki["thread_id"], "聊聊通用闲聊 UNRELATED_GENERAL_MARK", {"intent": "chat", "answer": "闲聊回复 GENERAL_ANS"})
        self._chat(self.tiki["thread_id"], "私密对话 PRIVATE_SECRET_MARK", {"intent": "chat", "answer": "私密回复 PRIVATE_ANS", "private": True})
        self._chat(self.tiki["thread_id"], "查看 veeco 状态", {"intent": "chat", "answer": "讨论 VEECO_SECRET_MARK", "project": "veeco"})

        # Emit `draft_project` on a new topic where `vmeg-tkp` is NOT in `presented[:3]`
        req = "把所有地区切到新版本寄样"
        r_offer, _ = self._chat(
            self.tiki["thread_id"],
            req,
            {
                "intent": "execute",
                "request": req,
                "summary": "将所有地区切换至新版本寄样",
                "flow": "build",
                "project": "",
                "topic": {"op": "new"},
            },
        )
        card = r_offer["assistant_message"]["cards"][0]
        self.assertEqual(card["kind"], "draft_project")
        with self.store.tx() as db:
            card["presented"] = [
                {"id": "veeco", "name": "veeco"},
                {"id": "personal", "name": "个人工作"},
                {"id": "vmeg_core", "name": "vmeg-core"},
            ]
            db.execute(
                "UPDATE agent_messages SET cards=? WHERE id=?",
                (json.dumps([card], ensure_ascii=False), r_offer["assistant_message"]["id"]),
            )
            # Rebind `Tiki` to `vmeg_tkp` (bumps `bot:bot_...` generation and changes `owner`!)
            bot_group.update_member(db, self.tiki["id"], {"line": "vmeg_tkp"}, store_root=self.store.root)

        # User now sends `"好"` (affirmation of the locked bot's project) -> must connect to pending draft AND exclude foreign/private/chitchat!
        r_resume, prompts = self._chat(
            self.tiki["thread_id"],
            "好",
            {"intent": "select", "project": "vmeg-tkp", "request": "好"},
            line="vmeg_tkp",
        )
        prompt_blob = json.dumps(prompts[0], ensure_ascii=False)
        for forbidden in ("UNRELATED_GENERAL_MARK", "GENERAL_ANS", "PRIVATE_SECRET_MARK", "PRIVATE_ANS", "VEECO_SECRET_MARK"):
            self.assertNotIn(forbidden, prompt_blob)
        self.assertEqual(prompts[0]["待选项目"]["选项"], ["vmeg-tkp"])
        self.assertIn(req, prompts[0]["待选项目"]["原问题"])
        self.assertEqual(r_resume["assistant_message"]["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            cand = one(db, "SELECT line, title FROM candidates WHERE id=?", (r_resume["assistant_message"]["cards"][0]["id"],))
        self.assertEqual(cand["line"], "vmeg_tkp")
        self.assertIn("新版本寄样", cand["title"])

        # Toggling `ctx_mode` (`rw -> ro`) on locked `Tiki` must preserve `vmeg_tkp` history
        with self.store.tx() as db:
            bot_group.update_member(db, self.tiki["id"], {"ctx_mode": "ro"}, store_root=self.store.root)
            hist = agent_core.get_thread(db, self.tiki["thread_id"])["messages"]
            sc_ro = secretary_scope.TurnScope.capture(db, self.tiki["thread_id"], "probe_q", "vmeg_tkp")
            kept_ro = sc_ro.filter_history(db, hist)
        self.assertTrue(any(m["id"] == r_resume["assistant_message"]["id"] for m in kept_ro))

        # Control: if `vmeg_tkp` directory `root_path` WAS rebound after `draft_project`, locking bot must reject stale offer!
        with self.store.tx() as db:
            bot2 = bot_group.create_member(db, {"name": "TikiRebindCtrl", "line": ""}, store_root=self.store.root)
        r_off2, _ = self._chat(
            bot2["thread_id"],
            req,
            {"intent": "execute", "request": req, "summary": "将所有地区切换至新版本寄样", "flow": "build", "project": ""},
        )
        self.assertEqual(r_off2["assistant_message"]["cards"][0]["kind"], "draft_project")
        with self.store.tx() as db:
            swapped_dir = self.root_path / "repo_vmeg_tkp_swapped"
            swapped_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "vmeg_tkp", "root_path": str(swapped_dir)})
            bot_group.update_member(db, bot2["id"], {"line": "vmeg_tkp"}, store_root=self.store.root)
            _, w_view, _ = context_engine.build_prompt_working_memory_view(
                db,
                bot2["thread_id"],
                scope=secretary_scope.TurnScope.capture(db, bot2["thread_id"], "probe_q2", "vmeg_tkp"),
                locked_line="vmeg_tkp",
                by_id={"vmeg_tkp": {"id": "vmeg_tkp", "name": "vmeg-tkp"}},
                now_ts=now(),
            )
            hist2 = agent_core.get_thread(db, bot2["thread_id"])["messages"]
            kept2 = secretary_scope.TurnScope.capture(db, bot2["thread_id"], "probe_q2", "vmeg_tkp").filter_history(db, hist2)
        self.assertNotIn("待用户确认选项", w_view)
        self.assertEqual(kept2, [])

    def test_p0_1_unshared_unbinding_private_offer_foreign_material_and_member_rebind_isolation(self):
        # 1. Sub-bot bound to unshared `veeco` (`share=0`, `ctx_mode='ro'`) -> unbound to `line=""`, `ctx_mode="rw"`
        with self.store.tx() as db:
            db.execute("UPDATE lines SET share=0, learn=1 WHERE id='veeco'")
            db.execute("UPDATE lines SET share=1, learn=1 WHERE id='vmeg_tkp'")
            ro_bot = bot_group.create_member(
                db, {"name": "RoVeecoBot", "line": "veeco", "ctx_mode": "ro"}, store_root=self.store.root
            )
            peer_tkp = bot_group.create_member(
                db, {"name": "PeerTkpBot", "line": "vmeg_tkp", "ctx_mode": "rw"}, store_root=self.store.root
            )
        self._chat(
            ro_bot["thread_id"],
            "排查网关签名 SECRET_PROJECT_A_GATEWAY",
            {"intent": "chat", "answer": "已定位 VEECO_UNSHARED_TOKEN_99"},
            line="veeco",
        )
        # Rebind `ro_bot` to `vmeg_tkp`: `private_context` & `focus_title` must NOT leak `SECRET_PROJECT_A_GATEWAY`
        with self.store.tx() as db:
            bot_group.update_member(db, ro_bot["id"], {"line": "vmeg_tkp"}, store_root=self.store.root)
            blk_rebound = bot_group.build_group_prompt_block(db, thread_id=ro_bot["thread_id"], bot_id=ro_bot["id"], line="vmeg_tkp")
            blk_peer = bot_group.build_group_prompt_block(db, thread_id=peer_tkp["thread_id"], bot_id=peer_tkp["id"], line="vmeg_tkp")
        self.assertNotIn("SECRET_PROJECT_A_GATEWAY", blk_rebound)
        self.assertNotIn("SECRET_PROJECT_A_GATEWAY", blk_peer)
        self.assertNotIn("VEECO_UNSHARED_TOKEN_99", blk_rebound)

        # Unbind `ro_bot` to `line=""`, `ctx_mode="rw"`: prior `veeco` turns/topics must NOT enter prompt or global shared memory
        with self.store.tx() as db:
            bot_group.update_member(db, ro_bot["id"], {"line": "", "ctx_mode": "rw"}, store_root=self.store.root)
        _, unbind_prompts = self._chat(
            ro_bot["thread_id"],
            "把刚才咱们讨论的重点整理一句进展",
            {"intent": "chat", "answer": "当前新范围暂无历史记录", "may_sync": True},
        )
        self.assertNotIn("VEECO_UNSHARED_TOKEN_99", json.dumps(unbind_prompts[0], ensure_ascii=False))
        with self.store.read() as db:
            blk_peer_after = bot_group.build_group_prompt_block(db, thread_id=peer_tkp["thread_id"], bot_id=peer_tkp["id"], line="vmeg_tkp")
        self.assertNotIn("VEECO_UNSHARED_TOKEN_99", blk_peer_after)

        # Even on Master Bot (same `owner`!), discussing an unshared (`share=0`) line on Turn 1 must block Turn 2 `line=""` global shared memory writeback
        self._chat(
            self.master_tid,
            "查看 veeco 内部配置",
            {"intent": "chat", "answer": "MASTER_UNSHARED_VEECO_SECRET_55", "project": "veeco"},
        )
        self._chat(
            self.master_tid,
            "顺便打个招呼总结一下",
            {"intent": "chat", "answer": "总结 MASTER_UNSHARED_VEECO_SECRET_55", "may_sync": True},
        )
        with self.store.read() as db:
            shared_all = json.dumps(bot_group.list_shared_memories(db, line="", limit=50), ensure_ascii=False)
        self.assertNotIn("MASTER_UNSHARED_VEECO_SECRET_55", shared_all)

        # 2. `private=True` `draft_project` offer & `[附带上下文]` foreign-material `draft_project` offer MUST NOT cross sub-bot rebind
        with self.store.tx() as db:
            p_bot = bot_group.create_member(db, {"name": "PrivOfferBot", "line": ""}, store_root=self.store.root)
            m_bot = bot_group.create_member(db, {"name": "MatOfferBot", "line": ""}, store_root=self.store.root)
        p_req = "处理 PRIVATE_OFFER_SECRET_777 切换"
        r_priv, _ = self._chat(
            p_bot["thread_id"],
            p_req,
            {"intent": "execute", "request": p_req, "summary": p_req, "flow": "build", "project": "", "private": True},
        )
        self.assertEqual(r_priv["assistant_message"]["cards"][0]["kind"], "draft_project")
        m_req = "整理接口文档"
        m_full = m_req + "\n\n[附带上下文]\n- 引用：VEECO_COMPOSER_CTX_SECRET_888"
        r_mat, _ = self._chat(
            m_bot["thread_id"],
            m_full,
            {"intent": "execute", "request": m_req, "summary": "整理接口文档", "flow": "brief", "project": ""},
        )
        self.assertEqual(r_mat["assistant_message"]["cards"][0]["kind"], "draft_project")
        with self.store.tx() as db:
            bot_group.update_member(db, p_bot["id"], {"line": "vmeg_tkp"}, store_root=self.store.root)
            bot_group.update_member(db, m_bot["id"], {"line": "vmeg_tkp"}, store_root=self.store.root)
        _, p_prompts = self._chat(
            p_bot["thread_id"],
            "好",
            {"intent": "chat", "answer": "请说明具体需求"},
            line="vmeg_tkp",
        )
        _, m_prompts = self._chat(
            m_bot["thread_id"],
            "好",
            {"intent": "chat", "answer": "请说明具体需求"},
            line="vmeg_tkp",
        )
        self.assertNotIn("PRIVATE_OFFER_SECRET_777", json.dumps(p_prompts[0], ensure_ascii=False))
        self.assertNotIn("待选项目", p_prompts[0])
        self.assertNotIn("VEECO_COMPOSER_CTX_SECRET_888", json.dumps(m_prompts[0], ensure_ascii=False))
        self.assertNotIn("待选项目", m_prompts[0])

    def test_p0_2_unlocked_unreceipted_card_dropped_after_directory_rebind_never_auto_starts(self):
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            ubot = bot_group.create_member(db, {"name": "UnlockedDirFence", "line": ""}, store_root=self.store.root)
            cid_old = create_candidate(db, {"line": "vmeg_tkp", "title": "旧目录寄样任务", "agent": "codex"})
            confirm(db, [{"id": cid_old, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=ubot["thread_id"],
                user_text="先处理旧目录寄样任务",
                target_line="vmeg_tkp",
                candidate_id=cid_old,
                task_id=cid_old,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            new_dir = self.root_path / "repo_vmeg_tkp_rebound_v2"
            new_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "vmeg_tkp", "root_path": str(new_dir)})

        req = "再把日志开关也顺手打开"
        res, prompts = self._chat(
            ubot["thread_id"],
            req,
            {
                "intent": "execute",
                "request": req,
                "summary": "在 vmeg-tkp 打开日志开关",
                "flow": "build",
                "project": "vmeg-tkp",
            },
        )
        # Rebound directory card must be excluded from `filter_history` and MUST NOT silently auto-start a running task!
        self.assertEqual(prompts[0].get("对话历史", []), [])
        self.assertEqual(res["assistant_message"]["cards"][0]["kind"], "draft_project")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks WHERE id<>?", (cid_old,)).fetchone()[0], 0)

    def test_p1_1_unified_segment_alias_across_status_inspect_execute_and_multi_project_disambiguation(self):
        # Seed a recognizable file in `vmeg_tkp` repo for 1-turn `inspect`
        (self.root_path / "repo_vmeg_tkp" / "README.md").write_text("# VMEG TKP Sample README\nTKP_MARKER_42\n", encoding="utf-8")

        # 1. First-turn `status` with unique short alias `"tkp"` resolves directly without asking `"想了解哪个项目的进度？"`
        r_st, _ = self._chat(
            self.tiki["thread_id"],
            "看看 tkp 的进度",
            {"intent": "status", "project": "tkp"},
        )
        self.assertNotIn("想了解哪个项目的进度", r_st["assistant_message"]["content"])

        # 2. First-turn `inspect` with unique short alias `"tkp"` inspects directly in 1 turn without `inspect_project` prompt
        r_ins, ins_prompts = self._chat(
            self.tiki["thread_id"],
            "查一下 tkp 里的 README",
            {"intent": "inspect", "relation": "new", "project": "tkp", "path": "README.md"},
            {"intent": "chat", "answer": "README 包含 TKP_MARKER_42"},
        )
        self.assertEqual(r_ins["assistant_message"]["cards"], [])
        self.assertIn("TKP_MARKER_42", json.dumps(ins_prompts[1], ensure_ascii=False))

        # 3. First-turn `execute` with model echoing `"project": "tkp"` creates `vmeg_tkp` `candidate` directly
        req_exec = "帮我把 tkp 寄样开关打开"
        r_ex, _ = self._chat(
            self.tiki["thread_id"],
            req_exec,
            {"intent": "execute", "request": req_exec, "summary": "打开 tkp 寄样开关", "flow": "build", "project": "tkp"},
        )
        self.assertEqual(r_ex["assistant_message"]["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            c_ex = one(db, "SELECT line FROM candidates WHERE id=?", (r_ex["assistant_message"]["cards"][0]["id"],))
        self.assertEqual(c_ex["line"], "vmeg_tkp")

        # 4. Multi-project coordination (`"tkp 和 core"` with `project=""`, or `"tkp 和 veeco"` under `auto_start_clear_intent=True`, or ambiguous `"vmeg 和 veeco"`)
        #    - Coordinate multi-project (`project=""`) -> `draft_project` with both projects ranked
        #    - Even if model claims `project="veeco"` when 2 projects (`tkp` + `veeco`) are in `named`, `clear_target=False` prevents silent `auto_start` (`candidate`, zero running `tasks`)!
        #    - Unresolved ambiguous prefix (`"vmeg 和 veeco"`) -> `draft_project` even if model claims `project="veeco"`!
        with self.store.tx() as db:
            bot_hub.update_config(db, {"auto_start_clear_intent": True})
            m_bot = bot_group.create_member(db, {"name": "MultiProjBot", "line": ""}, store_root=self.store.root)
        req_coord = "帮我把 tkp 和 core 的日志格式统一一下"
        r_coord, _ = self._chat(
            m_bot["thread_id"],
            req_coord,
            {
                "intent": "execute",
                "request": req_coord,
                "summary": "统一 tkp 和 core 的日志格式",
                "flow": "build",
                "project": "",
            },
        )
        self.assertEqual(r_coord["assistant_message"]["cards"][0]["kind"], "draft_project")

        req_multi = "帮我把 tkp 和 veeco 的日志格式统一一下"
        r_multi, _ = self._chat(
            m_bot["thread_id"],
            req_multi,
            {
                "intent": "execute",
                "request": req_multi,
                "summary": "把 tkp 和 veeco 的日志格式统一",
                "flow": "build",
                "project": "veeco",
            },
        )
        # Never auto-starts a running task when multiple projects (`tkp` + `veeco`) were mentioned!
        self.assertEqual(r_multi["assistant_message"]["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks WHERE id=?", (r_multi["assistant_message"]["cards"][0]["id"],)).fetchone()[0], 0)

        req_amb = "把 vmeg 和 veeco 的鉴权配置对齐"
        r_amb, _ = self._chat(
            m_bot["thread_id"],
            req_amb,
            {
                "intent": "execute",
                "request": req_amb,
                "summary": "对齐鉴权配置",
                "flow": "build",
                "project": "veeco",
            },
        )
        self.assertEqual(r_amb["assistant_message"]["cards"][0]["kind"], "draft_project")

    @unittest.skipUnless(os.getenv("VEECO_LIVE_EVAL") == "1", "Set VEECO_LIVE_EVAL=1 for live CLI multi-bot context smoke")
    def test_opt_in_live_cli_multibot_cross_day_and_short_alias_selection(self):
        live_engine = next(
            (eng for eng, binary in (("codex", "codex"), ("antigravity", "agy"), ("claude", "claude")) if shutil.which(binary)),
            "",
        )
        if not live_engine:
            self.skipTest("No live CLI binary installed in PATH")

        past_ts = now() - 48 * 3600
        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": live_engine, "enabled": True})
            bot_hub.update_config(db, {"auto_start_clear_intent": False})
            live_bot = bot_group.create_member(db, {"name": "LiveTiki", "line": ""}, store_root=self.store.root)
            cid_prev = create_candidate(db, {"line": "vmeg_tkp", "title": "开启墨西哥与菲律宾新版寄样白名单", "agent": live_engine})
            confirm(db, [{"id": cid_prev, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (past_ts, cid_prev))
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=live_bot["thread_id"],
                user_text="帮我把墨西哥和菲律宾的新版寄样白名单打开",
                target_line="vmeg_tkp",
                candidate_id=cid_prev,
                task_id=cid_prev,
                confirmed=True,
                preserve_active_thread=True,
                store_root=self.store.root,
            )
            db.execute("UPDATE agent_messages SET created=? WHERE thread=?", (past_ts, live_bot["thread_id"]))

        t1 = agent_core.chat_turn(
            self.store,
            live_bot["thread_id"],
            "帮我把所有区都切到新版本寄样吧，前几天跑了下没太大问题",
            line_override="",
            page_context="bot",
            cli_agent=live_engine,
            include_state=False,
        )
        m1 = t1["assistant_message"]
        self.assertTrue(m1["cards"], f"Expected candidate or draft_project card from live CLI, got: {m1}")
        if m1["cards"][0]["kind"] == "draft_project":
            self.assertEqual(m1["cards"][0]["presented"][0]["id"], "vmeg_tkp")
            t2 = agent_core.chat_turn(
                self.store,
                live_bot["thread_id"],
                "tkp",
                line_override="",
                page_context="bot",
                cli_agent=live_engine,
                include_state=False,
            )
            m_final = t2["assistant_message"]
        else:
            m_final = m1

        self.assertEqual(m_final["cards"][0]["kind"], "candidate", f"Expected pending candidate card, got: {m_final}")
        with self.store.read() as db:
            cand = one(db, "SELECT line FROM candidates WHERE id=?", (m_final["cards"][0]["id"],))
        self.assertEqual(cand["line"], "vmeg_tkp")


if __name__ == "__main__":
    unittest.main()
