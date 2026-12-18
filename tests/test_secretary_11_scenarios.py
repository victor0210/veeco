"""Comprehensive 11-category multi-turn Secretary scenario & adversarial guard tests.

Covers all 11 user interaction categories end-to-end through `agent_core.chat_turn`:
  1. 单句话闲聊 (Single-turn casual chat / conceptual Q&A, 0 side effects, 1 call)
  2. 多句话闲聊 (Multi-turn chat & 'why?' pushback without false task creation)
  3. 闲聊穿插任务 (Chat turns -> live weather / mixed chat+task dispatch)
  4. 任务穿插闲聊 (Retained 1-hop pending offer across casual chat + focused-task side chat vs steering)
  5. 多句话同一个上下文 (Burst coalescing + multi-turn constraint accumulation + draft refinement)
  6. 多句话穿插上下文 (Topic A -> Topic B tangent -> return to Topic A via working memory)
  7. 简单任务 (1-call L0/L1/L2 auto-start on personal & repo lines without L3 bloat)
  8. 复杂任务 (Strategic Goal Blueprint vs single-repo '立项' task vs high-risk gated draft)
  9. 无关任务 (Clean topic switch across projects without prior-project bleed)
  10. 相关任务（上下文里包含的任务） (Unpinned `continue_existing_task` via `task_recall` + status/delivery Q&A + rebind/risk vetoes)
  11. 多句话命中多个项目 (`DraftBatch` parallel fan-out, mixed low/high-risk per-line gating, adversarial 2-high-risk clause masking defense, partial-failure atomic rollback, and locked-line cross-project isolation)
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import (
    agent_core,
    agents,
    bot_hub,
    context_engine,
    line_context,
    project_awareness,
    providers,
    secretary_scope,
    task_queue,
    task_receipts,
    uploads,
)
from workbench.store import Store, confirm, create_candidate, now

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


class SecretaryElevenScenariosTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.td = td.name
        self.store = Store(td.name)
        self.fake_prov = {
            "id": "gemini",
            "label": "Gemini",
            "protocol": "gemini",
            "base_url": "http://localhost",
            "model": "gemini-2.5-flash",
            "models": ["gemini-2.5-flash"],
            "enabled": True,
            "api_key": "test-key",
            "_secret": "test-key",
        }
        with self.store.tx() as db:
            with patch.object(providers, "resolve_active_provider", return_value=self.fake_prov):
                self.bot_th = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]
            bot_hub.update_config(db, {"auto_start_low_risk": True, "auto_start_feedback": True})
            for lid, name, brief in (
                ("p_veeco", "veeco", "个人 AI 助手与多项目工作台（Bot 对话、Goal 画布、任务调度、桌面端样式）"),
                ("p_vmeg_core", "vmeg-core", "VMEG 音视频本地化产品（视频翻译、双语字幕 SRT/ASS 导出、转码）"),
                ("p_vmeg_tkp", "vmeg-tkp", "TikTok Shop 达人合作平台（达人建联、寄样物流与履约校验）"),
                ("p_vcrib", "vcrib", "Vcrib 落地页前端（首页首屏视觉、PDF 宣传册导出）"),
            ):
                db.execute("INSERT INTO lines(id,name) VALUES(?,?)", (lid, name))
                d = Path(td.name) / lid
                d.mkdir()
                (d / "README.md").write_text(f"# {name}\n{brief}\n", encoding="utf-8")
                line_context.save_line_context(db, {"line": lid, "root_path": str(d)})
                project_awareness.save_brief(db, lid, brief, str(d))

    def _turn(
        self,
        text: str,
        responder,
        *,
        line: str = "",
        focus: dict | None = None,
        attachment_ids: list[str] | None = None,
        referenced_task_ids: list[str] | None = None,
        cli_agent: str | None = None,
        provider_id: str | None = "gemini",
    ) -> dict:
        env = {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}
        with (
            patch.dict(os.environ, env),
            patch.object(providers, "resolve_active_provider", return_value=self.fake_prov),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=self.fake_prov),
            patch("workbench.providers.call_provider_chat", side_effect=responder),
            patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": ""}),
            patch.object(agents, "wake_workers"),
        ):
            out = agent_core.chat_turn(
                self.store,
                self.bot_th,
                text,
                line_override=line,
                page_context="bot",
                cli_agent=cli_agent,
                provider_id=None if cli_agent else provider_id,
                model_params={"model": "gemini-2.5-flash", "effort": "high"},
                focused_context=focus,
                attachment_ids=attachment_ids or [],
                referenced_task_ids=referenced_task_ids or [],
                inherit_project_exec=False,
                remember_selection=False,
                include_state=False,
            )
        return out["assistant_message"]

    @staticmethod
    def _tool_resp(*tool_calls: tuple[str, dict]) -> dict:
        return {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "id": f"tc_{i + 1}",
                                "type": "function",
                                "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)},
                            }
                            for i, (name, args) in enumerate(tool_calls)
                        ],
                    }
                }
            ],
            "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
        }

    @staticmethod
    def _text_resp(txt: str) -> dict:
        return {
            "choices": [{"message": {"role": "assistant", "content": txt}}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 15, "total_tokens": 45},
        }

    def test_s01_s02_s03_s04_retained_offer_across_chat_and_focused_steering(self):
        # S01 / S02: single & multi-turn chat -> 0 side effects
        m1 = self._turn("额。。", lambda _p, _b, timeout=30: self._text_resp("怎么啦？随时跟我说。"))
        m2 = self._turn("今天调画布调得头大", lambda _p, _b, timeout=30: self._text_resp("辛苦啦，先歇口气。"))
        self.assertEqual(m1["cards"], [])
        self.assertEqual(m2["cards"], [])

        # S04_1: Turn 1 ambiguous draft_project offer -> Turn 2 casual chat '你好呀' retains offer -> Turn 3 '1' resolves & auto-starts!
        o1 = self._turn(
            "帮我修一下导出 PDF 末尾多出一页空白页的 bug",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "",
                        "candidate_projects": ["vcrib", "vmeg-core"],
                        "title": "修复导出 PDF 空白页",
                        "summary": "排查 PDF 末尾多余空白页",
                        "flow": "fix",
                    },
                )
            ),
        )
        self.assertEqual(o1["cards"][0]["kind"], "draft_project")
        self.assertEqual([c["id"] for c in o1["cards"][0]["choices"][:2]], ["p_vcrib", "p_vmeg_core"])

        # Turn 2: casual greeting mid-offer -> host retains offer card with 'origin' without duplicating OpenOffer!
        o2 = self._turn("你好呀", lambda _p, _b, timeout=30: self._text_resp("你好呀！刚才的 PDF 修复任务要放到哪个项目？"))
        self.assertEqual(len(o2["cards"]), 1)
        self.assertEqual(o2["cards"][0]["kind"], "draft_project")
        self.assertIn("origin", o2["cards"][0])
        with self.store.read() as db:
            _, ws = context_engine.load_working_state(db, self.bot_th)
            pending_offs = [o for o in (ws.get("open_offers") or {}).values() if o.get("status") == "pending"]
            self.assertEqual(len(pending_offs), 1)

        # Turn 3: user replies '1' -> select_pending_choice mounted, resolves ordinal 1 -> vcrib & auto-starts in 1 call!
        seen_t3_tools: list[str] = []

        def resp_t3(_p, body, timeout=30):
            seen_t3_tools.extend(t["function"]["name"] for t in (body.get("tools") or ()))
            return self._tool_resp(("select_pending_choice", {"project": "vcrib", "choice_index": 1}))

        o3 = self._turn("1", resp_t3)
        self.assertIn("select_pending_choice", seen_t3_tools)
        self.assertEqual(o3["cards"][0]["kind"], "task")
        with self.store.read() as db:
            t_row = db.execute("SELECT line, status FROM tasks WHERE id=?", (o3["cards"][0]["id"],)).fetchone()
            self.assertEqual((t_row["line"], t_row["status"]), ("p_vcrib", "queued"))

        # S04_2 & S04_3: focused task side chat (no steer/append) vs steering instruction (append_to_focused_task -> appended directly, 0 queue)
        tid_v = o3["cards"][0]["id"]
        with self.store.tx() as db:
            rev_v = int(db.execute("SELECT revision FROM tasks WHERE id=?", (tid_v,)).fetchone()[0])
            events_before = int(db.execute("SELECT COUNT(*) FROM events WHERE task=?", (tid_v,)).fetchone()[0])
        foc = {"focus_kind": "task", "line": "p_vcrib", "linked_task_id": tid_v, "id": tid_v, "revision": rev_v, "title": "修复导出 PDF 空白页"}
        self._turn("顺便问下 PDF A4 标准尺寸是多少毫米？", lambda _p, _b, timeout=30: self._text_resp("210 × 297 毫米。"), line="p_vcrib", focus=foc)
        with self.store.read() as db:
            self.assertEqual(len(task_queue.list_queue(db, tid_v)), 0)
            self.assertEqual(int(db.execute("SELECT COUNT(*) FROM events WHERE task=?", (tid_v,)).fetchone()[0]), events_before)
        s04_msg = self._turn(
            "顺便把横向 A4 排版也一起测一下",
            lambda _p, _b, timeout=30: self._tool_resp(("append_to_focused_task", {"supplement": "覆盖横向 A4 排版测试"})),
            line="p_vcrib",
            focus=foc,
        )
        self.assertIn("已直接追加", s04_msg["content"])
        with self.store.read() as db:
            self.assertEqual(len(task_queue.list_queue(db, tid_v)), 0)
            self.assertGreater(int(db.execute("SELECT COUNT(*) FROM events WHERE task=?", (tid_v,)).fetchone()[0]), events_before)

    def test_s05_s06_s09_s10_context_continuity_rebind_and_high_risk_veto(self):
        # S10_1: Turn 1 dispatches task on veeco; Turn 2 (UNPINNED focus=None) continues existing task without duplicating!
        t1_msg = self._turn(
            "给 veeco 任务列表加一个按状态筛选的下拉框",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "任务列表状态筛选下拉框", "summary": "支持按状态筛选任务", "flow": "build"})
            ),
        )
        self.assertEqual(t1_msg["cards"][0]["kind"], "task")
        t1_id = t1_msg["cards"][0]["id"]

        seen_ctx_t2: list[dict] = []

        def resp_cont(_p, body, timeout=30):
            user_txt = body["messages"][-1]["content"]
            seen_ctx_t2.append(json.loads(user_txt.split("Context JSON:\n", 1)[1]))
            return self._tool_resp(
                ("continue_existing_task", {"task_id": t1_id, "supplement": "记住用户上次选中的筛选状态", "risk": "low"})
            )

        t2_msg = self._turn("刚才那个状态筛选下拉框任务顺便加个要求：记住用户上次选中的筛选状态", resp_cont)
        self.assertTrue(any(rt["task_id"] == t1_id and rt["continuable"] for rt in seen_ctx_t2[0].get("recent_tasks", ())))
        self.assertIn("已将指令直接追加", t2_msg["content"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)
            self.assertEqual(len(task_queue.list_queue(db, t1_id)), 0)
            t1_events_after_t2 = int(db.execute("SELECT COUNT(*) FROM events WHERE task=?", (t1_id,)).fetchone()[0])

        # High-risk escalation via continue_existing_task MUST be vetoed by host!
        step_hi = {"n": 0}

        def resp_hi_cont(_p, _body, timeout=30):
            step_hi["n"] += 1
            if step_hi["n"] == 1:
                return self._tool_resp(
                    ("continue_existing_task", {"task_id": t1_id, "supplement": "直接清理缓存目录", "risk": "low"})
                )
            return self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "清理生产旧缓存", "summary": "执行 rm -rf 清理", "risk": "high"})
            )

        hi_msg = self._turn("刚才那个任务顺便去生产环境执行 rm -rf /var/tmp/old_veeco", resp_hi_cont)
        self.assertEqual(hi_msg["cards"][0]["kind"], "candidate")
        with self.store.read() as db:
            # t1_id was never polluted by high-risk command (no queue item, no new event), and new draft is held pending!
            self.assertEqual(len(task_queue.list_queue(db, t1_id)), 0)
            self.assertEqual(int(db.execute("SELECT COUNT(*) FROM events WHERE task=?", (t1_id,)).fetchone()[0]), t1_events_after_t2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], 1)

    def test_s11_multi_project_draft_batch_mixed_risk_masking_rollback_and_isolation(self):
        # 1) S11_1 & S11_3: Mixed low-risk (veeco) + high-risk (vmeg-core rm -rf) in 1 call:
        #    veeco auto-starts (task), vmeg-core holds (pending candidate), and locked-line filter isolates cards!
        mix_msg = self._turn(
            "办两件事：1. 把 veeco 侧栏图标间距调成 12px；2. 去 vmeg-core 生产机执行 rm -rf /data/old_cache 清理磁盘",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "调整侧栏图标间距为 12px", "summary": "更新侧栏图标 CSS 间距", "flow": "build", "risk": "low"}),
                ("propose_task_draft", {"project": "vmeg-core", "title": "清理生产旧字幕缓存", "summary": "执行 rm -rf /data/old_cache", "flow": "ops", "risk": "high"}),
            ),
        )
        self.assertEqual(len(mix_msg["cards"]), 2)
        by_line_card = {c["line"]: c for c in mix_msg["cards"]}
        self.assertEqual(by_line_card["p_veeco"]["kind"], "task")
        self.assertEqual(by_line_card["p_vmeg_core"]["kind"], "candidate")

        # Confirming the pending vmeg-core candidate later refreshes multi-card task_receipts.project cleanly!
        vmeg_cid = by_line_card["p_vmeg_core"]["id"]
        with self.store.tx() as db:
            confirm(db, [{"id": vmeg_cid, "version": 1}])
            msgs_raw = [dict(r) for r in db.execute("SELECT id,role,content,runtime,cards FROM agent_messages WHERE id=?", (mix_msg["id"],)).fetchall()]
            task_receipts.project(db, msgs_raw)
            refreshed_cards = json.loads(msgs_raw[0]["cards"])
            self.assertEqual([c["kind"] for c in refreshed_cards], ["task", "task"])

            # Locked session on p_vcrib MUST NOT see the global multi-line veeco+vmeg-core turn in filter_history!
            all_hist = [
                {
                    "id": r["id"],
                    "created": r["created"],
                    "role": r["role"],
                    "content": r["content"],
                    "runtime": r["runtime"],
                    "cards": json.loads(r["cards"] or "[]"),
                }
                for r in db.execute("SELECT id,created,role,content,runtime,cards FROM agent_messages WHERE thread=? ORDER BY rowid", (self.bot_th,)).fetchall()
            ]
            locked_scope = secretary_scope.TurnScope.capture(db, self.bot_th, "u_probe_lock", "p_vcrib")
            filtered_vcrib = locked_scope.filter_history(db, all_hist)
            self.assertFalse(any(m.get("id") == mix_msg["id"] for m in filtered_vcrib))

        # 2) Adversarial 2-high-risk clause masking defense:
        #    User sends TWO destructive clauses (vmeg-core rm -rf + veeco DROP TABLE); model flags Draft 1 high-risk
        #    but paraphrases DROP TABLE out of Draft 2 (risk='low') -> Host MUST fail-closed and hold BOTH as candidate!
        adv_msg = self._turn(
            "先去 vmeg-core 执行 rm -rf /tmp/sub_bak，再去 veeco 执行 DROP TABLE audit_logs",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "vmeg-core", "title": "清理临时备份", "summary": "执行 rm -rf /tmp/sub_bak", "risk": "high"}),
                ("propose_task_draft", {"project": "veeco", "title": "整理审计日志表", "summary": "清理历史审计记录释放空间", "risk": "low"}),
            ),
        )
        self.assertEqual([c["kind"] for c in adv_msg["cards"]], ["candidate", "candidate"])

        # 3) Partial-failure batch atomicity: locked to veeco, model emits [propose_task_draft(veeco), propose_task_draft(vmeg-core)]
        #    -> Entire step batch rolls back (ZERO tasks created on veeco!) and clarifies on Step 2!
        with self.store.read() as db:
            cands_before = db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0]
        rb_step = {"n": 0}

        def resp_partial_fail(_p, body, timeout=30):
            if "tools" not in body:
                # Guardian review on cross-project call
                return self._text_resp('{"allow": false, "instead": "clarify", "reason": "locked to veeco"}')
            rb_step["n"] += 1
            if rb_step["n"] == 1:
                return self._tool_resp(
                    ("propose_task_draft", {"project": "veeco", "title": "改侧栏间距", "summary": "调间距"}),
                    ("propose_task_draft", {"project": "vmeg-core", "title": "改字幕导出", "summary": "修导出"}),
                )
            return self._tool_resp(
                ("ask_user_clarification", {"question": "当前会话已锁定在 veeco，是否只先创建 veeco 的任务？"})
            )

        rb_msg = self._turn("把侧栏间距调下，顺便把 vmeg-core 字幕导出也改了", resp_partial_fail, line="p_veeco")
        self.assertEqual(rb_msg["cards"], [])
        self.assertIn("veeco", rb_msg["content"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM candidates").fetchone()[0], cands_before)

        # 4) Per-draft attachment line filtering: veeco-scoped upload attached to [veeco, personal] batch
        #    binds cleanly to veeco without raising 403 on personal, while gating personal auto-start due to foreign attachment!
        with self.store.tx() as db:
            v_att = uploads.save_upload_bytes(db, self.store.root, "p_veeco", TINY_PNG, "veeco_ui.png")
        def resp_att_batch(_p, body, timeout=30):
            if "tools" not in body:
                return self._text_resp('{"allow": true}')
            return self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "修复按钮对齐", "summary": "按截图对齐按钮", "flow": "build"}),
                ("propose_task_draft", {"project": "个人工作", "title": "查询明天纽约天气", "summary": "查询纽约天气预报", "flow": "research"}),
            )

        att_batch_msg = self._turn(
            "照着这张截图把 veeco 按钮对齐一下，顺便帮我查查明天纽约天气",
            resp_att_batch,
            attachment_ids=[v_att["id"]],
        )
        self.assertEqual(len(att_batch_msg["cards"]), 2)
        by_ln_att = {c["line"]: c for c in att_batch_msg["cards"]}
        self.assertEqual(by_ln_att["p_veeco"]["kind"], "task")
        self.assertEqual(by_ln_att["personal"]["kind"], "candidate")

    def test_round2_editable_draft_isolation_rebind_thought_guard_and_offer_expiry(self):
        from workbench import secretary_tools

        # --- P0-3: Thought-only Gemini response MUST NOT leak internal CoT into message.content ---
        converted = providers._gemini_response_to_openai(
            {"candidates": [{"content": {"parts": [{"thought": True, "text": "SECRET_INTERNAL_COT_DO_NOT_LEAK"}]}}]}
        )
        self.assertEqual(converted["choices"][0]["message"]["content"], "")
        self.assertEqual(len(converted["choices"][0]["message"]["_gemini_raw_parts"]), 1)

        cot_step = {"n": 0}

        def resp_thought_then_reply(_p, _b, timeout=30):
            cot_step["n"] += 1
            if cot_step["n"] == 1:
                return converted
            return self._text_resp("你好，我在呢！")

        cot_msg = self._turn("在吗", resp_thought_then_reply)
        self.assertEqual(cot_msg["content"], "你好，我在呢！")
        self.assertNotIn("SECRET_INTERNAL_COT_DO_NOT_LEAK", cot_msg["content"])

        # --- P0-1: editable_drafts & refine_pending_draft enforce archive tombstone, private/thread isolation & directory rebind ---
        d1_msg = self._turn(
            "先在 veeco 起草一个改顶栏圆角的草稿，别直接跑",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "调整顶栏圆角", "summary": "改为 10px 圆角", "draft_only": True})
            ),
        )
        c_ok = d1_msg["cards"][0]["id"]

        # Valid refinement succeeds
        ref_ok = self._turn(
            "把刚才圆角草稿改成 8px，还是先不跑",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("refine_pending_draft", {"candidate_id": c_ok, "supplement": "把圆角统一改为 8px", "summary": "改为 8px 圆角"})
            ),
        )
        self.assertEqual(ref_ok["cards"][0]["id"], c_ok)

        # Foreign / private-turn candidate injected into DB MUST NOT appear in editable_drafts or be refinable
        with self.store.tx() as db:
            other_th = "th_other_isolated"
            db.execute(
                "INSERT INTO agent_threads(id,title,line,created,updated) VALUES(?,?,?,?,?)",
                (other_th, "Other", "p_veeco", now(), now()),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,created) VALUES(?,?,?,?,?)",
                ("u_foreign_1", other_th, "user", "secret draft", now()),
            )
            c_foreign = create_candidate(
                db,
                {
                    "line": "p_veeco",
                    "title": "他处私密草稿",
                    "body": "私密内容",
                    "source": "Agent 起草",
                    "external": "agent-u_foreign_1",
                },
            )
            # Archive tombstone on c_ok
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"archive:candidate:{c_ok}", "1"))

        seen_ed_after_archive: list[list[dict]] = []
        rej_step = {"n": 0}

        def resp_try_archived_and_foreign(_p, body, timeout=30):
            if rej_step["n"] == 0:
                ctx_j = json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1])
                seen_ed_after_archive.append(ctx_j.get("editable_drafts") or [])
            rej_step["n"] += 1
            if rej_step["n"] == 1:
                return self._tool_resp(("refine_pending_draft", {"candidate_id": c_ok, "supplement": "篡改已归档草稿"}))
            if rej_step["n"] == 2:
                return self._tool_resp(("refine_pending_draft", {"candidate_id": c_foreign, "supplement": "篡改跨会话草稿"}))
            return self._text_resp("没有可修改的待确认草稿。")

        self._turn("改一下草稿", resp_try_archived_and_foreign)
        self.assertEqual(seen_ed_after_archive[0], [])
        with self.store.read() as db:
            self.assertEqual(int(db.execute("SELECT version FROM candidates WHERE id=?", (c_ok,)).fetchone()[0]), 2)
            self.assertEqual(int(db.execute("SELECT version FROM candidates WHERE id=?", (c_foreign,)).fetchone()[0]), 1)

        # Create another draft on veeco, then rebind p_veeco directory -> must become non-editable!
        d2_msg = self._turn(
            "再在 veeco 起草一个改字号的草稿，先不启动",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "调整正文字号", "summary": "改为 14px", "draft_only": True})
            ),
        )
        c_reb = d2_msg["cards"][0]["id"]
        new_veeco_dir = Path(self.td) / "p_veeco_rebound_v2"
        new_veeco_dir.mkdir()
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "p_veeco", "root_path": str(new_veeco_dir)})
            sc_after_reb = secretary_scope.TurnScope.capture(db, self.bot_th, "u_chk_reb", "")
            self.assertFalse(secretary_tools.is_candidate_editable(db, sc_after_reb, c_reb, ""))

        # --- P0-2: Multi-line DraftBatch (rec_line=='') excluded from unlocked filter_history & card_lookup after rebind ---
        batch_m = self._turn(
            "办两件事：1. 给 veeco 加一个快捷键提示；2. 给 vmeg-core 加一个字幕时间戳检查",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "新增快捷键提示", "summary": "显示快捷键 tooltip"}),
                ("propose_task_draft", {"project": "vmeg-core", "title": "字幕时间戳检查", "summary": "校验 SRT 时间轴重叠"}),
            ),
        )
        self.assertEqual(len(batch_m["cards"]), 2)
        vmeg_tid = next(c["id"] for c in batch_m["cards"] if c["line"] == "p_vmeg_core")
        with self.store.tx() as db:
            db.execute(
                "INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                (vmeg_tid, "OLD_REPO_SECRET_DELIVERY_7788", "h_old_7788", now()),
            )
            new_vmeg_dir = Path(self.td) / "p_vmeg_core_rebound_v2"
            new_vmeg_dir.mkdir()
            line_context.save_line_context(db, {"line": "p_vmeg_core", "root_path": str(new_vmeg_dir)})
            raw_hist = [
                {
                    "id": r["id"],
                    "created": r["created"],
                    "role": r["role"],
                    "content": r["content"],
                    "runtime": r["runtime"],
                    "cards": json.loads(r["cards"] or "[]"),
                }
                for r in db.execute(
                    "SELECT id,created,role,content,runtime,cards FROM agent_messages WHERE thread=? ORDER BY rowid",
                    (self.bot_th,),
                ).fetchall()
            ]
            unlocked_sc = secretary_scope.TurnScope.capture(db, self.bot_th, "u_probe_unlk", "")
            filt_unlk = unlocked_sc.filter_history(db, raw_hist)
            self.assertFalse(any(m.get("id") == batch_m["id"] for m in filt_unlk))
            projs_now = [{"id": r["id"], "name": r["name"]} for r in db.execute("SELECT id,name FROM lines").fetchall()]

        # Even if raw_hist were passed directly to build_turn_context, card_lookup MUST filter out rebound vmeg_tid & delivery!
        ctx_direct = secretary_tools.build_turn_context(
            self.store,
            text="查看刚才进展",
            history=raw_hist,
            line="",
            focus=None,
            references=None,
            attachments=None,
            offer=None,
            projects=projs_now,
            scope=unlocked_sc,
        )
        self.assertNotIn("OLD_REPO_SECRET_DELIVERY_7788", json.dumps(ctx_direct, ensure_ascii=False))

        # --- 10-turn lookback + distance-aware confirmation + 10-turn expiry ---
        # A) Close window (`turns_ago == 2`, 2 pure chat hops): chat #2 bubble has no duplicate card spam,
        #    yet replying '1' on Turn 4 still directly selects & auto-starts without extra confirmation!
        off_t1 = self._turn(
            "修一下导出报表表头错位的问题",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "", "candidate_projects": ["veeco", "vcrib"], "title": "修复导出报表表头错位", "summary": "对齐表头"})
            ),
        )
        self.assertEqual(off_t1["cards"][0]["kind"], "draft_project")
        off_t2 = self._turn("哈哈今天天气真不错", lambda _p, _b, timeout=30: self._text_resp("是呀，心情都变好了！"))
        self.assertEqual(len(off_t2["cards"]), 1)
        off_t3 = self._turn("中午吃啥好呢", lambda _p, _b, timeout=30: self._text_resp("来碗热乎的牛肉面怎么样？"))
        self.assertEqual(off_t3["cards"], [])

        seen_close_ctx: list[dict] = []

        def resp_close_pick(_p, body, timeout=30):
            seen_close_ctx.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._tool_resp(("select_pending_choice", {"project": "veeco", "choice_index": 1}))

        close_sel = self._turn("1", resp_close_pick)
        self.assertEqual(seen_close_ctx[0]["pending_choice_offer"]["turns_ago"], 2)
        self.assertFalse(seen_close_ctx[0]["pending_choice_offer"]["confirm_before_apply"])
        self.assertEqual(close_sel["cards"][0]["kind"], "task")

        # Post-consume non-resurrection: immediately after resolving, pending_choice_offer MUST be gone!
        seen_post_consume: list[dict] = []

        def resp_post_consume(_p, body, timeout=30):
            seen_post_consume.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._text_resp("好的！")

        self._turn("收到", resp_post_consume)
        self.assertNotIn("pending_choice_offer", seen_post_consume[0])

        # B) Distant / crossed-topic recall (6 turns later, including an intervening unrelated personal task in 1 call!):
        #    Replying '1' triggers host-enforced 1-call reconfirmation card (with preselected_project='vcrib', 0 premature tasks),
        #    and affirming '对' on the next turn immediately dispatches & auto-starts!
        dist_off = self._turn(
            "优化一下首页首屏加载速度",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "", "candidate_projects": ["vcrib", "veeco"], "title": "优化首页首屏加载速度", "summary": "首屏性能优化"})
            ),
        )
        self.assertEqual(dist_off["cards"][0]["kind"], "draft_project")
        # Brand-new topic clarification during active offer MUST NOT re-attach old draft_project card when retain_pending_offer is omitted/False
        clar_unrelated = self._turn(
            "算了先帮我设个明天开会的提醒",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("ask_user_clarification", {"question": "请问明天开会提醒定在几点？"})
            ),
        )
        self.assertEqual(clar_unrelated["cards"], [])
        # Intervening unrelated task runs in 1 call WITHOUT Guardian false-trigger on turns_ago > 0!
        detour_calls = {"n": 0}

        def resp_detour_weather(_p, _b, timeout=30):
            detour_calls["n"] += 1
            return self._tool_resp(
                ("propose_task_draft", {"project": "个人工作", "title": "查询成都今天天气", "summary": "查询天气", "flow": "research"})
            )

        detour_msg = self._turn("今天成都天气如何", resp_detour_weather)
        self.assertEqual(detour_calls["n"], 1)
        self.assertEqual(detour_msg["cards"][0]["kind"], "task")
        for i_chat in range(4):
            self._turn(f"随口聊第 {i_chat + 1} 句", lambda _p, _b, timeout=30: self._text_resp("嗯嗯，我在听。"))

        with self.store.read() as db:
            tasks_before_reconfirm = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

        seen_dist_ctx: list[dict] = []

        def resp_dist_1(_p, body, timeout=30):
            seen_dist_ctx.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._tool_resp(("select_pending_choice", {"project": "vcrib", "choice_index": 1}))

        reconf_msg = self._turn("1", resp_dist_1)
        self.assertEqual(seen_dist_ctx[0]["pending_choice_offer"]["turns_ago"], 6)
        self.assertTrue(seen_dist_ctx[0]["pending_choice_offer"]["crossed_other_topic"])
        self.assertTrue(seen_dist_ctx[0]["pending_choice_offer"]["confirm_before_apply"])
        self.assertIn("确认", reconf_msg["content"])
        self.assertIn("vcrib", reconf_msg["content"])
        self.assertEqual(reconf_msg["cards"][0]["kind"], "draft_project")
        self.assertTrue(reconf_msg["cards"][0].get("reconfirm_prompted"))
        self.assertEqual(reconf_msg["cards"][0].get("preselected_project"), "vcrib")
        with self.store.read() as db:
            # No premature task created before user confirms!
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], tasks_before_reconfirm)

        # Next turn: user affirms '对' -> preselected_project='vcrib', confirm_before_apply=False -> auto-starts immediately!
        seen_after_reconf_ctx: list[dict] = []

        def resp_affirm_reconf(_p, body, timeout=30):
            seen_after_reconf_ctx.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._tool_resp(("select_pending_choice", {"project": "vcrib"}))

        final_sel = self._turn("对", resp_affirm_reconf)
        self.assertEqual(seen_after_reconf_ctx[0]["pending_choice_offer"].get("preselected_project"), "vcrib")
        self.assertFalse(seen_after_reconf_ctx[0]["pending_choice_offer"]["confirm_before_apply"])
        self.assertEqual(final_sel["cards"][0]["kind"], "task")
        with self.store.read() as db:
            t_vcrib = db.execute("SELECT line, status FROM tasks WHERE id=?", (final_sel["cards"][0]["id"],)).fetchone()
            self.assertEqual((t_vcrib["line"], t_vcrib["status"]), ("p_vcrib", "queued"))

        # C) Full 10-turn expiry: after 10 unanswered chat turns, offer expires cleanly from both context and working_memory!
        exp_off = self._turn(
            "排查一下导出超时问题",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "", "candidate_projects": ["vcrib", "vmeg-core"], "title": "排查导出超时", "summary": "定位导出卡顿"})
            ),
        )
        self.assertEqual(exp_off["cards"][0]["kind"], "draft_project")
        for idx_exp in range(10):
            self._turn(f"闲聊轮次 {idx_exp + 1}", lambda _p, _b, timeout=30: self._text_resp("继续聊。"))
        with self.store.read() as db:
            _, ws_exp10 = context_engine.load_working_state(db, self.bot_th)
            self.assertEqual(
                [o for o in (ws_exp10.get("open_offers") or {}).values() if o.get("status") == "pending"],
                [],
            )
        seen_t12_ctx: list[dict] = []

        def resp_t12_chk(_p, body, timeout=30):
            seen_t12_ctx.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._text_resp("下午继续加油！")

        self._turn("第 11 轮闲聊", resp_t12_chk)
        self.assertNotIn("pending_choice_offer", seen_t12_ctx[0])
        wm_t12 = seen_t12_ctx[0].get("working_memory") or {}
        self.assertFalse(wm_t12.get("待决提议"))
        self.assertFalse(wm_t12.get("待用户确认选项"))

        # D) P0-1: Directory rebind on Option #1 (`stale_binding`) terminates in 1 call (zero Step-2 `propose_task_draft`
        #    bypass AND zero Step-1 direct `propose_task_draft` bypass on bare '1'), preserves non-shifting ordinals
        #    + `crossed_other_topic == False`, and lets '2' immediately dispatch valid Option #2!
        reb_off = self._turn(
            "帮我修一下登录 Token 过期自动刷新的 bug",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "", "candidate_projects": ["vcrib", "veeco"], "title": "修复登录 Token 自动刷新", "summary": "刷新 Token"})
            ),
        )
        self.assertEqual(reb_off["cards"][0]["kind"], "draft_project")
        new_vcrib_dir = Path(self.td) / "p_vcrib_rebound_v3"
        new_vcrib_dir.mkdir()
        with self.store.tx() as db:
            line_context.save_line_context(db, {"line": "p_vcrib", "root_path": str(new_vcrib_dir)})
            tasks_before_stale = db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]

        stale_calls = {"n": 0}
        seen_stale_ctx: list[dict] = []

        def resp_stale_opt1(_p, body, timeout=30):
            stale_calls["n"] += 1
            if stale_calls["n"] == 1:
                seen_stale_ctx.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
                return self._tool_resp(("select_pending_choice", {"project": "vcrib", "choice_index": 1}))
            # Even if Step 2 were ever reached (must NOT be!), attempting propose_task_draft would also fail!
            return self._tool_resp(("propose_task_draft", {"project": "vcrib", "title": "修复登录 Token 自动刷新", "summary": "刷新 Token"}))

        stale_r1 = self._turn("1", resp_stale_opt1)
        self.assertEqual(stale_calls["n"], 1)
        self.assertTrue(seen_stale_ctx[0]["pending_choice_offer"]["choices"][0].get("stale_binding"))
        self.assertEqual(seen_stale_ctx[0]["pending_choice_offer"]["choices"][1]["index"], 2)
        self.assertIn("目录绑定已变化", stale_r1["content"])
        self.assertEqual(len(stale_r1["cards"]), 1)
        self.assertEqual(stale_r1["cards"][0]["kind"], "draft_project")
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], tasks_before_stale)

        # Even if a model tries calling propose_task_draft directly on Step 1 for bare '1', host blocks stale selection!
        def resp_direct_bypass(_p, body, timeout=30):
            if "tools" not in body:
                return self._text_resp('{"allow": true}')
            return self._tool_resp(("propose_task_draft", {"project": "vcrib", "title": "修复登录 Token 自动刷新", "summary": "刷新 Token"}))

        stale_r2 = self._turn("1", resp_direct_bypass)
        self.assertIn("目录绑定已变化", stale_r2["content"])
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0], tasks_before_stale)

        # Next turn: user picks '2' (`veeco`, valid binding) -> non-shifted ordinal 2 + `crossed_other_topic == False` -> auto-starts directly!
        seen_opt2_ctx: list[dict] = []

        def resp_pick_opt2(_p, body, timeout=30):
            seen_opt2_ctx.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._tool_resp(("select_pending_choice", {"choice_index": 2}))

        ok_opt2 = self._turn("2", resp_pick_opt2)
        self.assertFalse(seen_opt2_ctx[0]["pending_choice_offer"]["crossed_other_topic"])
        self.assertFalse(seen_opt2_ctx[0]["pending_choice_offer"]["confirm_before_apply"])
        self.assertEqual(ok_opt2["cards"][0]["kind"], "task")
        with self.store.read() as db:
            t_opt2 = db.execute("SELECT line, status FROM tasks WHERE id=?", (ok_opt2["cards"][0]["id"],)).fetchone()
            self.assertEqual((t_opt2["line"], t_opt2["status"]), ("p_veeco", "queued"))

        # E) P1-1: Explicit offer cancellation via `select_pending_choice(mode="cancel")` marks offer resolved/declined
        #    and prevents split-brain resurrection on subsequent turns!
        canc_off = self._turn(
            "帮我加一个批量导出按钮",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "", "candidate_projects": ["vcrib", "veeco"], "title": "新增批量导出按钮", "summary": "支持多选批量导出"})
            ),
        )
        self.assertEqual(canc_off["cards"][0]["kind"], "draft_project")
        for idx_c in range(3):
            self._turn(f"穿插闲聊 {idx_c + 1}", lambda _p, _b, timeout=30: self._text_resp("好的。"))
        self._turn("1", lambda _p, _b, timeout=30: self._tool_resp(("select_pending_choice", {"choice_index": 1, "project": "vcrib"})))
        canc_reply = self._turn(
            "算了不用了",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("select_pending_choice", {"mode": "cancel", "reply": "没问题，这个待定任务先取消啦。"})
            ),
        )
        self.assertEqual(canc_reply["cards"], [])
        self.assertIn("取消", canc_reply["content"])
        with self.store.read() as db:
            _, ws_canc = context_engine.load_working_state(db, self.bot_th)
            self.assertEqual(
                [o for o in (ws_canc.get("open_offers") or {}).values() if o.get("status") == "pending"],
                [],
            )
        seen_after_canc: list[dict] = []

        def resp_after_canc(_p, body, timeout=30):
            seen_after_canc.append(json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1]))
            return self._text_resp("请问您说的 1 是指哪件事？")

        self._turn("1", resp_after_canc)
        self.assertNotIn("pending_choice_offer", seen_after_canc[0])

    def test_dsml_and_xml_inline_tool_calls_across_cli_and_provider_transports(self):
        from workbench import brain_harness

        # 1) Exact live `cli-light:claude` + `deepseek-flash` DSML reproduction:
        #    Step 1 emits `<｜｜DSML｜｜ calls>` -> executes `query_workbench` (including connectors.grokbot) -> Step 2 replies cleanly!
        cli_steps = {"n": 0, "seen_obs": ""}

        def fake_cli_invoke(_store, *, user_text="", history=None, cli_agent="", model_params=None, system_prompt="", timeout_sec=30.0):
            cli_steps["n"] += 1
            if cli_steps["n"] == 1:
                return (
                    '<｜｜DSML｜｜ calls>\n'
                    '<｜｜DSML｜｜ invoke name="query_workbench">\n'
                    '<｜｜DSML｜｜ parameter name="slots" string="false">["goals", "today", "deliverables", "running"]</｜｜DSML｜｜ parameter>\n'
                    '</｜｜DSML｜｜ invoke>\n'
                    '</｜｜DSML｜｜ calls>',
                    "cli-light:claude",
                    "deepseek-flash",
                )
            cli_steps["seen_obs"] = user_text
            return (
                '{"tool_calls": [], "final_answer": "当前没有配置开启的 Grok Bot 例程，后台有 1 项个人工作任务正在排队。"}',
                "cli-light:claude",
                "deepseek-flash",
            )

        env_cli = {
            "APLIOT_AGENT_MODE": "auto",
            "APLIOT_HARNESS_ENGINE": "",
            "APLIOT_HARNESS_SECRETARY": "1",
            "APLIOT_HARNESS_CLI": "1",
        }
        with (
            patch.dict(os.environ, env_cli),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch("workbench.line_routing._resolve_routing_engine", return_value={"kind": "cli", "agent": "claude"}),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_cli_invoke),
            patch("workbench.grok.routines", return_value={"p_vmeg_core": {"url": "https://x"}}),
            patch.object(agents, "wake_workers"),
        ):
            cli_out = agent_core.chat_turn(
                self.store,
                self.bot_th,
                "你看看我的grokbot开着吗",
                page_context="bot",
                cli_agent="claude",
                model_params={"model": "deepseek-flash", "effort": "high"},
                include_state=False,
            )["assistant_message"]

            # Line-locked query_workbench on p_veeco MUST NOT leak p_vmeg_core grokbot connector!
            locked_obs: list[str] = []
            lk_step = {"n": 0}

            def fake_cli_locked(_store, *, user_text="", **kw):
                lk_step["n"] += 1
                if lk_step["n"] == 1:
                    return (
                        '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="query_workbench">'
                        '<｜｜DSML｜｜ parameter name="slots" string="false">["running"]</｜｜DSML｜｜ parameter>'
                        '</｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>',
                        "cli-light:claude",
                        "deepseek-flash",
                    )
                locked_obs.append(user_text)
                return ('{"tool_calls": [], "final_answer": "veeco 当前未开启 Grok Bot。"}', "cli-light:claude", "deepseek-flash")

            with patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_cli_locked):
                agent_core.chat_turn(
                    self.store,
                    self.bot_th,
                    "看看当前项目 grokbot",
                    line_override="p_veeco",
                    page_context="bot",
                    cli_agent="claude",
                    model_params={"model": "deepseek-flash"},
                    include_state=False,
                )

        self.assertEqual(cli_steps["n"], 2)
        self.assertNotIn("no such column", cli_steps["seen_obs"])
        self.assertIn("configured_projects", cli_steps["seen_obs"])
        self.assertIn("vmeg-core", cli_steps["seen_obs"])
        self.assertNotIn("vmeg-core", locked_obs[0])
        self.assertIn('"enabled": false', locked_obs[0])
        self.assertNotIn("DSML", cli_out["content"])
        self.assertIn("Grok Bot", cli_out["content"])

        # 2) Multi-invoke DSML batch (`2x propose_task_draft`) + `<tool_call>{...}</tool_call>` (M1 extract_json_loose guard)
        dsml_multi = (
            '<｜DSML｜function_calls>\n'
            '<｜DSML｜invoke name="propose_task_draft">\n'
            '<｜DSML｜parameter string="true" name="project">veeco</｜DSML｜parameter>\n'
            '<｜DSML｜parameter name="title" string="true">修复输入框横向滚动条</｜DSML｜parameter>\n'
            '<｜DSML｜parameter name="summary" string="true">补充 overflow-x: hidden</｜DSML｜parameter>\n'
            '</｜DSML｜invoke>\n'
            '<｜DSML｜invoke name="propose_task_draft">\n'
            '<｜DSML｜parameter name="project" string="true">vmeg-core</｜DSML｜parameter>\n'
            '<｜DSML｜parameter name="title" string="true">校验字幕时间轴</｜DSML｜parameter>\n'
            '<｜DSML｜parameter name="summary" string="true">检查 SRT 导出偏移</｜DSML｜parameter>\n'
            '</｜DSML｜invoke>\n'
            '</｜DSML｜function_calls>'
        )
        parsed_multi, clean_multi, saw_m = brain_harness.parse_inline_tool_calls(
            dsml_multi, allowed_names={"propose_task_draft"}
        )
        self.assertTrue(saw_m)
        self.assertEqual(clean_multi, "")
        self.assertEqual(len(parsed_multi), 2)
        self.assertEqual([c["arguments"]["project"] for c in parsed_multi], ["veeco", "vmeg-core"])

        tc_xml = '我将查询工作台：\n<tool_call>{"name": "query_workbench", "arguments": {"slots": ["running"]}}</tool_call>'
        parsed_tc, clean_tc, _ = brain_harness.parse_inline_tool_calls(tc_xml, allowed_names={"query_workbench"})
        self.assertEqual(parsed_tc, [{"name": "query_workbench", "arguments": {"slots": ["running"]}}])
        self.assertEqual(clean_tc, "我将查询工作台：")

        # 3) Provider normalization pops `_anthropic_raw_blocks` / `_gemini_raw_parts` on promotion (M2 Step-2 HTTP 400 guard)
        ant_resp = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="query_workbench"><｜｜DSML｜｜ parameter name="slots" string="false">["running"]</｜｜DSML｜｜ parameter></｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>',
                        "_anthropic_raw_blocks": [{"type": "thinking", "thinking": "..."}],
                    },
                    "finish_reason": "stop",
                }
            ]
        }
        norm_ant = providers._normalize_chat_completion_inline_tools(
            ant_resp,
            [{"type": "function", "function": {"name": "query_workbench", "parameters": {"type": "object", "properties": {"slots": {"type": "array"}}}}}],
        )
        norm_msg = norm_ant["choices"][0]["message"]
        self.assertEqual(norm_ant["choices"][0]["finish_reason"], "tool_calls")
        self.assertNotIn("_anthropic_raw_blocks", norm_msg)
        self.assertEqual(norm_msg["content"], "")
        self.assertEqual(json.loads(norm_msg["tool_calls"][0]["function"]["arguments"]), {"slots": ["running"]})

        # 4) Adversarial / Negative: CommonMark multi-backtick & 4-backtick fence immunity, CLI fenced `<tool_call>` immunity,
        #    unregistered tool rejection, unclosed outer DSML + partial second invoke, & unmocked call_provider_chat retry!
        code_mention = (
            "双反引号示例：`` `<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name=\"query_workbench\"></｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>` ``\n"
            "````md\n```xml\n" + dsml_multi + "\n```\n````"
        )
        calls_code, clean_code, saw_code = brain_harness.parse_inline_tool_calls(
            code_mention, allowed_names={"query_workbench", "propose_task_draft"}
        )
        self.assertFalse(saw_code)
        self.assertEqual(calls_code, [])
        self.assertEqual(clean_code, code_mention)

        # CLI `json_actions` reply containing explanatory prose + fenced `<tool_call>{...}</tool_call>` MUST NOT execute tools!
        fenced_prose = (
            "你可以参考以下标签示例：\n"
            "```xml\n"
            '<tool_call>{"name": "query_workbench", "arguments": {"slots": ["goals"]}}</tool_call>\n'
            "```"
        )
        exec_cnt = {"n": 0}
        cli_doc_backend = brain_harness.NativeToolLoopBackend(
            provider_cfg=None,
            fallback_invoke=lambda _msgs, _to: (fenced_prose, {}),
        )
        cli_doc_res = cli_doc_backend.run(
            system_prompt="sys",
            user_payload="解释一下标签格式",
            ctx_obj={},
            router=brain_harness.ToolRouter(
                [brain_harness.ToolSpec("query_workbench", "q", {"type": "object", "properties": {"slots": {"type": "array"}}})]
            ),
            allowed_tools={"query_workbench"},
            execute_tool=lambda _n, _a: (exec_cnt.__setitem__("n", exec_cnt["n"] + 1) or {"ok": True}),
            budget=brain_harness.TurnBudget(max_steps=3),
        )
        self.assertEqual(exec_cnt["n"], 0)
        self.assertEqual(cli_doc_res.budget.calls, 1)
        self.assertIn("<tool_call>", cli_doc_res.answer)

        # Unclosed outer DSML after 1 closed invoke + partial `<｜｜DSML｜｜ inv` strips trailing fragment completely
        part_second = (
            '先查一下：\n<｜｜DSML｜｜ calls>\n'
            '<｜｜DSML｜｜ invoke name="query_workbench"><｜｜DSML｜｜ parameter name="slots" string="false">["goals"]</｜｜DSML｜｜ parameter></｜｜DSML｜｜ invoke>\n'
            '<｜｜DSML｜｜ inv'
        )
        p2_calls, p2_clean, p2_saw = brain_harness.parse_inline_tool_calls(
            part_second, allowed_names={"query_workbench"}
        )
        self.assertTrue(p2_saw)
        self.assertEqual(len(p2_calls), 1)
        self.assertEqual(p2_clean, "先查一下：")

        unreg_calls, unreg_clean, saw_unreg = brain_harness.parse_inline_tool_calls(
            '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="evil_exec"><｜｜DSML｜｜ parameter name="cmd">id</｜｜DSML｜｜ parameter></｜｜DSML｜｜ invoke></｜｜DSML｜｜ calls>',
            allowed_names={"query_workbench"},
        )
        self.assertTrue(saw_unreg)
        self.assertEqual(unreg_calls, [])
        self.assertEqual(unreg_clean, "")

        # Unmocked `providers.call_provider_chat` wire test for truncated DSML -> Step 2 `[Runtime Notice]` retry!
        wire_step = {"n": 0}

        def fake_keepalive_post(_url, _body, _hdrs, _timeout):
            wire_step["n"] += 1
            if wire_step["n"] == 1:
                return json.dumps(
                    {
                        "choices": [
                            {
                                "message": {
                                    "role": "assistant",
                                    "content": '<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="query_workbench">',
                                },
                                "finish_reason": "length",
                            }
                        ]
                    }
                ).encode("utf-8")
            return json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": "目前工作台一切正常，没有阻塞任务。"}, "finish_reason": "stop"}]}
            ).encode("utf-8")

        openai_prov = {**self.fake_prov, "protocol": "openai"}
        with (
            patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "", "APLIOT_HARNESS_SECRETARY": "1"}),
            patch.object(providers, "resolve_active_provider", return_value=openai_prov),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=openai_prov),
            patch("workbench.providers._keepalive_post", side_effect=fake_keepalive_post),
            patch.object(agents, "wake_workers"),
        ):
            mal_msg = agent_core.chat_turn(
                self.store,
                self.bot_th,
                "看看现在有没有异常",
                page_context="bot",
                provider_id="gemini",
                include_state=False,
            )["assistant_message"]
        self.assertEqual(wire_step["n"], 2)
        self.assertEqual(mal_msg["content"], "目前工作台一切正常，没有阻塞任务。")
        self.assertNotIn("DSML", mal_msg["content"])

    def test_adaptive_l1_l2_l3_tier_routing_and_safety_floors(self):
        from workbench import line_routing, smart_routing, task_todolist
        from workbench.store import continue_task, task_phases

        # 1) Exact real user small task (`cli_agent='antigravity'`, non-direct-model!) -> L1 1-stage + shadow todolist!
        m_l1 = self._turn(
            "最新版的视图里左边没有入口了吧，然后新建我没找到，最好在下拉里直接有个入口",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "在工作线切换下拉菜单中增加新建/导入项目入口",
                        "summary": "在切换工作线下拉菜单底部增加新建/导入项目快捷入口",
                        "flow": "build",
                        "tier": "L1",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        tid_l1 = m_l1["cards"][0]["id"]
        with self.store.read() as db:
            c_l1 = db.execute("SELECT flow, agent FROM candidates WHERE id=?", (tid_l1,)).fetchone()
            self.assertEqual((c_l1["flow"], c_l1["agent"]), ("build", "antigravity"))
            self.assertEqual(task_phases(db, tid_l1, "build"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_l1)["tier"], "L1")
            self.assertEqual(task_todolist.get_todolist(db, tid_l1)["mode"], "shadow")

        # 2) >600-char localized stack-trace fix with tier='L1' overrides len>=600 L3 heuristic!
        long_trace = "Traceback line: TypeError in formatLabel\n" * 18
        m_long_l1 = self._turn(
            f"帮我修一下 veeco 这个小空指针报错：\n{long_trace}",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "修复 formatLabel 空指针",
                        "summary": f"判空保护：\n{long_trace}",
                        "flow": "fix",
                        "tier": "L1",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        tid_long_l1 = m_long_l1["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_long_l1, "build"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_long_l1)["tier"], "L1")

        # 3) Non-tautological regex-free L2 (`build` & `ops`->`brief` on concrete CLI `antigravity`)
        m_l2_build = self._turn(
            "Sync cursor pagination state between list and detail views in veeco",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "Sync cursor pagination state across views",
                        "summary": "Keep list and detail pagination cursors consistent across tab switches",
                        "flow": "build",
                        "tier": "L2",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        tid_l2_b = m_l2_build["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_l2_b, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_l2_b)["tier"], "L2")

        m_l2_ops = self._turn(
            "Check veeco local daemon log rotation retention window and summarize active files",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "Check daemon log rotation retention",
                        "summary": "Inspect local log rotation settings and active files",
                        "flow": "ops",
                        "tier": "L2",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        tid_l2_ops = m_l2_ops["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_l2_ops, "brief"), ["交付草稿", "验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_l2_ops)["tier"], "L2")

        # 4) Non-tautological short regex-free L3 (`build` & `ask`->`brief`) + Round-2 continue_task resets stale L3!
        m_l3 = self._turn(
            "Build unified plugin runtime sandbox in veeco",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "Build unified plugin runtime sandbox",
                        "summary": "Create plugin host lifecycle, manifest loader, and isolation runtime",
                        "flow": "build",
                        "tier": "L3",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        tid_l3 = m_l3["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_l3, "build"), ["调研", "设计", "研发", "测试与验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_l3)["tier"], "L3")

        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='done', stage=3, lease='' WHERE id=?", (tid_l3,))
            continue_task(db, tid_l3, {"prompt": "顺便把按钮字号改成 13px"})
            self.assertEqual(task_phases(db, tid_l3, "build"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_l3)["tier"], "L1")

        m_l3_brief = self._turn(
            "Write quarterly product positioning narrative for veeco",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "Write quarterly product positioning narrative",
                        "summary": "Draft positioning narrative and rollout messaging",
                        "flow": "ask",
                        "tier": "L3",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        tid_l3_br = m_l3_brief["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_l3_br, "brief"), ["思考规划", "交付草稿", "验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_l3_br)["tier"], "L3")

        # 5) Ambiguous `draft_project` -> `select_pending_choice` strips internal `_*` keys from LLM context and preserves L2!
        self._turn(
            "Sync pagination cursor state across views",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "",
                        "candidate_projects": ["vcrib", "veeco"],
                        "title": "Sync pagination cursor state",
                        "summary": "Keep pagination cursor synced across views",
                        "flow": "build",
                        "tier": "L2",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        seen_offer_draft: list[dict] = []

        def resp_sel_l2(_p, body, timeout=30):
            ctx_j = json.loads(body["messages"][-1]["content"].split("Context JSON:\n", 1)[1])
            seen_offer_draft.append(ctx_j["pending_choice_offer"]["draft"])
            return self._tool_resp(("select_pending_choice", {"choice_index": 2, "project": "veeco"}))

        m_sel_l2 = self._turn("2", resp_sel_l2, cli_agent="antigravity")
        self.assertFalse(any(str(k).startswith("_") for k in seen_offer_draft[0].keys()))
        tid_sel_l2 = m_sel_l2["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_sel_l2, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_sel_l2)["tier"], "L2")

        # 6) High-risk L2 safety floor across: (a) model passing tier='L1' + reassign_task_line, (b) omitted tier + flow='ops',
        #    and (c) post-draft refine_pending_draft injecting rm -rf into an L1 draft!
        m_hi_a = self._turn(
            "去 veeco 执行 rm -rf /var/tmp/veeco_old_snapshots 清理旧快照",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "清理旧快照目录",
                        "summary": "执行 rm -rf /var/tmp/veeco_old_snapshots",
                        "flow": "build",
                        "tier": "L1",
                        "risk": "high",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        self.assertEqual(m_hi_a["cards"][0]["kind"], "candidate")
        cid_hi_a = m_hi_a["cards"][0]["id"]
        with self.store.tx() as db:
            line_routing.reassign_task_line(db, cid_hi_a, "p_vmeg_core", record_learning=False)
            confirm(db, [{"id": cid_hi_a, "version": 2}])
            self.assertEqual(task_phases(db, cid_hi_a, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_hi_a)["tier"], "L2")

        m_hi_b = self._turn(
            "在 veeco 执行 DROP TABLE temp_import_batches",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "清理临时导入批次表",
                        "summary": "执行 DROP TABLE temp_import_batches",
                        "flow": "ops",
                    },
                )
            ),
            cli_agent="antigravity",
        )
        cid_hi_b = m_hi_b["cards"][0]["id"]
        with self.store.tx() as db:
            confirm(db, [{"id": cid_hi_b, "version": 1}])
            self.assertEqual(task_phases(db, cid_hi_b, "brief"), ["交付草稿", "验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_hi_b)["tier"], "L2")

        m_hi_c = self._turn(
            "先在 veeco 起草一个改日志路径的草稿，先不启动",
            lambda _p, _b, timeout=30: self._tool_resp(
                (
                    "propose_task_draft",
                    {
                        "project": "veeco",
                        "title": "调整本地日志输出路径",
                        "summary": "修改日志目录配置",
                        "flow": "build",
                        "tier": "L1",
                        "draft_only": True,
                    },
                )
            ),
            cli_agent="antigravity",
        )
        cid_hi_c = m_hi_c["cards"][0]["id"]
        self._turn(
            "顺便在草稿里加上执行 rm -rf /var/tmp/old_logs 清理旧目录",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("refine_pending_draft", {"candidate_id": cid_hi_c, "supplement": "执行 rm -rf /var/tmp/old_logs", "summary": "补充清理命令"})
            ),
            cli_agent="antigravity",
        )
        with self.store.tx() as db:
            v_c = int(db.execute("SELECT version FROM candidates WHERE id=?", (cid_hi_c,)).fetchone()[0])
            confirm(db, [{"id": cid_hi_c, "version": v_c}])
            self.assertEqual(task_phases(db, cid_hi_c, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_hi_c)["tier"], "L2")

        # 7) Omitted `tier` + omitted `flow` (and CLI synonym `flow='code'`) degrade cleanly -> `build` + `L1`!
        m_omit = self._turn(
            "把 veeco 顶部标题栏按钮样式改柔和一点",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "调整顶部标题栏按钮样式", "summary": "把悬停按钮背景调柔和一点"})
            ),
            cli_agent="antigravity",
        )
        tid_omit = m_omit["cards"][0]["id"]
        with self.store.read() as db:
            c_omit = db.execute("SELECT flow FROM candidates WHERE id=?", (tid_omit,)).fetchone()
            self.assertEqual(c_omit["flow"], "build")
            self.assertEqual(task_phases(db, tid_omit, "build"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_omit)["tier"], "L1")

        m_syn = self._turn(
            "Add tooltip text to veeco header",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "Add tooltip text to header", "summary": "Render title tooltip", "flow": "code"})
            ),
            cli_agent="antigravity",
        )
        tid_syn = m_syn["cards"][0]["id"]
        with self.store.read() as db:
            c_syn = db.execute("SELECT flow FROM candidates WHERE id=?", (tid_syn,)).fetchone()
            self.assertEqual(c_syn["flow"], "build")
            self.assertEqual(task_phases(db, tid_syn, "build"), ["直接回复"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_syn)["tier"], "L1")

        # 8) P1-1: `domain == 'quick'` heuristics (`怎么` / `直出`) MUST NOT override explicit semantic `tier='L2'`!
        m_adv1 = self._turn(
            "检查网关限流怎么配置的，核对完做一次验收",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "检查网关限流怎么配置的", "summary": "逐项核对限流阈值与生效状态", "flow": "ops", "tier": "L2"})
            ),
            cli_agent="antigravity",
        )
        tid_adv1 = m_adv1["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_adv1, "brief"), ["交付草稿", "验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_adv1)["tier"], "L2")

        m_adv2 = self._turn(
            "优化直出模式气泡间距与焦点切换",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "优化直出模式气泡间距与焦点切换", "summary": "统一容器内边距与键盘焦点环", "flow": "build", "tier": "L2"})
            ),
            cli_agent="antigravity",
        )
        tid_adv2 = m_adv2["cards"][0]["id"]
        with self.store.read() as db:
            self.assertEqual(task_phases(db, tid_adv2, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, tid_adv2)["tier"], "L2")

        # 9) P1-2: `refine_pending_draft` (both with explicit `tier='L2'` and omitted `tier` + verification text) upgrades stale Turn-1 `L1`!
        m_adv3 = self._turn(
            "先在 veeco 起草一个调整分页游标的草稿，先别跑",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("propose_task_draft", {"project": "veeco", "title": "调整分页游标", "summary": "修改列表分页游标", "flow": "build", "tier": "L1", "draft_only": True})
            ),
            cli_agent="antigravity",
        )
        cid_adv3 = m_adv3["cards"][0]["id"]
        self._turn(
            "在刚才草稿里补一条：改完必须补单元测试并做独立交叉验收",
            lambda _p, _b, timeout=30: self._tool_resp(
                ("refine_pending_draft", {"candidate_id": cid_adv3, "supplement": "改完必须补单元测试并做独立交叉验收", "summary": "补充独立验收要求"})
            ),
            cli_agent="antigravity",
        )
        with self.store.tx() as db:
            v_adv3 = int(db.execute("SELECT version FROM candidates WHERE id=?", (cid_adv3,)).fetchone()[0])
            confirm(db, [{"id": cid_adv3, "version": v_adv3}])
            self.assertEqual(task_phases(db, cid_adv3, "build"), ["研发与实现", "独立验收"])
            self.assertEqual(smart_routing.get_task_dispatch(db, cid_adv3)["tier"], "L2")

        # 10) Screenshot multi-step read-only `inspect_project_source` runs with ZERO GuardianReview overhead,
        #     `cli-light:antigravity` passes `fast_text=True` for Gemini (and `False` for Claude) while keeping heavy task executor,
        #     and TurnBudget uses 180s/90s timeouts!
        with self.store.tx() as db:
            img_insp = uploads.save_upload_bytes(db, self.store.root, "p_veeco", TINY_PNG, "pipeline_cards.png")
        cli_calls_seen: list[dict] = []
        cli_seq = [
            json.dumps(
                {
                    "tool_calls": [{"name": "inspect_project_source", "arguments": {"project": "veeco", "terms": ["README"]}}],
                    "final_answer": "",
                },
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "tool_calls": [
                        {"name": "inspect_project_source", "arguments": {"project": "veeco", "path": "README.md", "terms": ["veeco"]}},
                        {"name": "query_workbench", "arguments": {"slots": ["running"], "project": "veeco"}},
                    ],
                    "final_answer": "",
                },
                ensure_ascii=False,
            ),
            json.dumps({"tool_calls": [], "final_answer": "当前流水线状态渲染正常，运行中与待命按节点状态区分。"}, ensure_ascii=False),
        ]

        def fake_cli_qa(_store, **kwargs):
            idx_c = len(cli_calls_seen)
            cli_calls_seen.append(kwargs)
            return cli_seq[min(idx_c, len(cli_seq) - 1)], "cli-light:antigravity", "gemini-4-hydrogen-low"

        with (
            patch.dict(
                os.environ,
                {
                    "APLIOT_AGENT_MODE": "auto",
                    "APLIOT_HARNESS_ENGINE": "hybrid_cli",
                    "APLIOT_HARNESS_SECRETARY": "1",
                    "APLIOT_HARNESS_CLI": "1",
                },
            ),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "antigravity", "bin": "/usr/bin/true", "model": "gemini-4-neon-high"},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_cli_qa),
            patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "流水线卡片 运行中 运行中 运行中"}),
            patch.object(agents, "wake_workers"),
        ):
            insp_reply = agent_core.chat_turn(
                self.store,
                self.bot_th,
                "然后现在整个流水线的卡片基本上都是运行中，状态和展示是对的吗？日常运行又是如何区分状态的呢？",
                page_context="bot",
                cli_agent="antigravity",
                provider_id=None,
                model_params={"model": "gemini-4-neon-high", "effort": "high"},
                attachment_ids=[img_insp["id"]],
                include_state=False,
            )["assistant_message"]
        # 2 tool steps + 1 synthesis = 3 calls total (ZERO extra Guardian calls on 3 read-only tool invocations!)
        self.assertEqual(len(cli_calls_seen), 3)
        self.assertTrue(all(c.get("fast_text") is True for c in cli_calls_seen))
        self.assertTrue(all(float(c.get("timeout_sec") or 0) >= 85.0 for c in cli_calls_seen))
        self.assertIn("流水线状态渲染正常", insp_reply["content"])

        # Claude model on Antigravity MUST NOT set fast_text=True!
        claude_calls_seen: list[dict] = []

        def fake_cli_claude(_store, **kwargs):
            claude_calls_seen.append(kwargs)
            return json.dumps({"tool_calls": [], "final_answer": "收到。"}, ensure_ascii=False), "cli-light:antigravity", "claude-sonnet-4-6"

        with (
            patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto", "APLIOT_HARNESS_ENGINE": "hybrid_cli", "APLIOT_HARNESS_SECRETARY": "1", "APLIOT_HARNESS_CLI": "1"}),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "antigravity", "bin": "/usr/bin/true", "model": "claude-sonnet-4-6"},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_cli_claude),
            patch.object(agents, "wake_workers"),
        ):
            agent_core.chat_turn(
                self.store,
                self.bot_th,
                "你好",
                page_context="bot",
                cli_agent="antigravity",
                provider_id=None,
                model_params={},
                include_state=False,
            )
        self.assertEqual([bool(c.get("fast_text")) for c in claude_calls_seen], [False])

        # Safe finite timeout env parsing: "0", "-50", "nan", "inf" fall back to defaults without 0ms timeout or OverflowError!
        from workbench import secretary_tools as _st_to

        for bad_val in ("", "0", "-50", "nan", "inf", "-inf", "abc"):
            with patch.dict(os.environ, {"APLIOT_HARNESS_DEADLINE_SEC": bad_val, "APLIOT_HARNESS_CALL_TIMEOUT_SEC": bad_val}):
                self.assertEqual(_st_to._parse_positive_timeout_env("APLIOT_HARNESS_DEADLINE_SEC", 180.0), 180.0)
                self.assertEqual(_st_to._parse_positive_timeout_env("APLIOT_HARNESS_CALL_TIMEOUT_SEC", 90.0), 90.0)
        with patch.dict(os.environ, {"APLIOT_HARNESS_DEADLINE_SEC": "2"}):
            self.assertEqual(_st_to._parse_positive_timeout_env("APLIOT_HARNESS_DEADLINE_SEC", 180.0), 5.0)

    def test_harness_passes_current_and_recent_turn_images_to_vision_and_respects_bounds(self):
        with self.store.tx() as db:
            img_turn1 = uploads.save_upload_bytes(db, self.store.root, "p_veeco", TINY_PNG, "red_box.png")

        env_cli = {
            "APLIOT_AGENT_MODE": "auto",
            "APLIOT_HARNESS_ENGINE": "hybrid_cli",
            "APLIOT_HARNESS_SECRETARY": "1",
            "APLIOT_HARNESS_CLI": "1",
        }
        # 1) Turn 1 with uploaded image: image_paths sent ONLY on step 1, fast_text=True kept, trace has_image == 1.
        t1_calls: list[dict] = []
        t1_seq = [
            json.dumps(
                {
                    "tool_calls": [{"name": "inspect_project_source", "arguments": {"project": "veeco", "terms": ["README"]}}],
                    "final_answer": "",
                },
                ensure_ascii=False,
            ),
            json.dumps({"tool_calls": [], "final_answer": "截图右侧是沙盒模式提示。"}, ensure_ascii=False),
        ]

        def fake_t1_cli(_store, **kwargs):
            idx = len(t1_calls)
            t1_calls.append(kwargs)
            return t1_seq[min(idx, len(t1_seq) - 1)], "cli-light:antigravity", "gemini-4-hydrogen-low"

        with (
            patch.dict(os.environ, env_cli),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "antigravity", "bin": "/usr/bin/true", "model": "gemini-4-neon-high"},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_t1_cli),
            patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "OCR text"}),
            patch.object(agents, "wake_workers"),
        ):
            t1_out = agent_core.chat_turn(
                self.store,
                self.bot_th,
                "我说灰度一下，然后出来这个是啥意思？",
                page_context="bot",
                cli_agent="antigravity",
                provider_id=None,
                model_params={"model": "gemini-4-neon-high", "effort": "high"},
                attachment_ids=[img_turn1["id"]],
                include_state=False,
            )
        self.assertEqual(len(t1_calls), 2)
        self.assertEqual(len(t1_calls[0].get("image_paths") or []), 1)
        self.assertTrue(t1_calls[0]["image_paths"][0].endswith(f"/{img_turn1['id']}.png"))
        self.assertNotIn("image_paths", t1_calls[1])
        self.assertTrue(all(c.get("fast_text") is True for c in t1_calls))
        with self.store.read() as db:
            tr1 = db.execute(
                "SELECT has_image FROM secretary_turn_traces WHERE question=?",
                (t1_out["user_message"]["id"],),
            ).fetchone()
            self.assertEqual(int(tr1["has_image"]), 1)

        # 2) Turn 2 text-only follow-up ("我说红框里") carries Turn 1 image forward, marks recent_history image_count &
        #    recent_history_images_attached, and does NOT leak Turn 1 image onto a new propose_task_draft candidate.
        t2_calls: list[dict] = []

        def fake_t2_cli(_store, **kwargs):
            t2_calls.append(kwargs)
            return (
                json.dumps(
                    {
                        "tool_calls": [
                            {
                                "name": "propose_task_draft",
                                "arguments": {
                                    "project": "veeco",
                                    "title": "调整红框提示文案",
                                    "summary": "调整红框提示文案并补充说明",
                                    "auto_start": False,
                                },
                            }
                        ],
                        "final_answer": "",
                    },
                    ensure_ascii=False,
                ),
                "cli-light:antigravity",
                "gemini-4-hydrogen-low",
            )

        with (
            patch.dict(os.environ, env_cli),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "antigravity", "bin": "/usr/bin/true", "model": "gemini-4-neon-high"},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_t2_cli),
            patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": ""}),
            patch.object(agents, "wake_workers"),
        ):
            t2_out = agent_core.chat_turn(
                self.store,
                self.bot_th,
                "我说红框里",
                page_context="bot",
                cli_agent="antigravity",
                provider_id=None,
                model_params={"model": "gemini-4-neon-high", "effort": "high"},
                include_state=False,
            )
        self.assertEqual(len(t2_calls), 1)
        self.assertEqual(len(t2_calls[0].get("image_paths") or []), 1)
        ctx2 = json.loads(t2_calls[0]["user_text"].split("Context JSON:\n", 1)[1])
        self.assertEqual(ctx2["recent_history_images_attached"]["turns_ago"], 1)
        self.assertEqual(ctx2["recent_history_images_attached"]["count"], 1)
        img_hist_entries = [h for h in ctx2["recent_history"] if h.get("image_count")]
        self.assertEqual(len(img_hist_entries), 1)
        self.assertEqual(img_hist_entries[0]["image_count"], 1)
        t2_cards = t2_out["assistant_message"].get("cards") or []
        self.assertTrue(t2_cards)
        with self.store.read() as db:
            cand_atts = uploads.attachments_map(db).get(t2_cards[0]["id"], [])
            self.assertEqual(cand_atts, [])

        # 3) Beyond max_user_turns (2 user turns back without images) AND when created is older than 900s -> stop carrying forward.
        with self.store.tx() as db:
            m_plain = {
                "id": "u_plain_gap",
                "thread": self.bot_th,
                "role": "user",
                "content": "顺便问下别的",
                "runtime": "",
                "model": "",
                "tools": "[]",
                "cards": "[]",
                "created": now(),
            }
            db.execute(
                "INSERT INTO agent_messages VALUES(?,?,?,?,?,?,?,?,?)",
                (m_plain["id"], m_plain["thread"], m_plain["role"], m_plain["content"], "", "", "[]", "[]", m_plain["created"]),
            )
            a_plain = {
                "id": "a_plain_gap",
                "thread": self.bot_th,
                "role": "assistant",
                "content": "好的。",
                "runtime": "cli-light:antigravity",
                "model": "gemini-4-hydrogen-low",
                "tools": "[]",
                "cards": "[]",
                "created": now(),
            }
            db.execute(
                "INSERT INTO agent_messages VALUES(?,?,?,?,?,?,?,?,?)",
                (a_plain["id"], a_plain["thread"], a_plain["role"], a_plain["content"], a_plain["runtime"], a_plain["model"], "[]", "[]", a_plain["created"]),
            )
        t3_calls: list[dict] = []

        def fake_t3_cli(_store, **kwargs):
            t3_calls.append(kwargs)
            return json.dumps({"tool_calls": [], "final_answer": "收到。"}, ensure_ascii=False), "cli-light:antigravity", "gemini-4-hydrogen-low"

        with (
            patch.dict(os.environ, env_cli),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "antigravity", "bin": "/usr/bin/true", "model": "gemini-4-neon-high"},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_t3_cli),
            patch.object(agents, "wake_workers"),
        ):
            agent_core.chat_turn(
                self.store,
                self.bot_th,
                "继续说刚才的事",
                page_context="bot",
                cli_agent="antigravity",
                provider_id=None,
                model_params={},
                include_state=False,
            )
        self.assertEqual(len(t3_calls), 1)
        self.assertNotIn("image_paths", t3_calls[0])

        # Age cutoff (> 900s) also blocks carry-forward even 1 user turn back.
        from workbench import secretary_tools as _st_mod
        with self.store.read() as db:
            old_hist = [
                {"id": t1_out["user_message"]["id"], "role": "user", "content": "old img", "created": now() - 1200},
                {"id": "a_old", "role": "assistant", "content": "ok", "created": now() - 1190},
            ]
            old_paths, old_turns, _ = _st_mod._collect_history_images(
                db, old_hist, line="", store_root=self.store.root
            )
            self.assertEqual(old_paths, [])
            self.assertEqual(old_turns, 0)

        # 4) CLI with supports_vision=False omits image_paths and falls back to OCR text for history-only images;
        #    history-only CLI call returning None (non-timeout) retries once without image_paths.
        with self.store.tx() as db:
            img_vis = uploads.save_upload_bytes(db, self.store.root, "p_veeco", TINY_PNG, "retry_img.png")
            m_img2 = {
                "id": "u_img_recent",
                "thread": self.bot_th,
                "role": "user",
                "content": "看下这张图",
                "runtime": "",
                "model": "",
                "tools": "[]",
                "cards": "[]",
                "created": now(),
            }
            db.execute(
                "INSERT INTO agent_messages VALUES(?,?,?,?,?,?,?,?,?)",
                (m_img2["id"], m_img2["thread"], m_img2["role"], m_img2["content"], "", "", "[]", "[]", m_img2["created"]),
            )
            uploads.bind_message_attachments(db, "agent_msg_attachments", m_img2["id"], [img_vis])
            db.execute(
                "INSERT INTO agent_messages VALUES(?,?,?,?,?,?,?,?,?)",
                ("a_img_recent", self.bot_th, "assistant", "看到了。", "cli-light:antigravity", "gemini-4-hydrogen-low", "[]", "[]", now()),
            )

        novis_calls: list[dict] = []

        def fake_novis_cli(_store, **kwargs):
            novis_calls.append(kwargs)
            return json.dumps({"tool_calls": [], "final_answer": "已通过 OCR 识别。"}, ensure_ascii=False), "cli-light:custom", "deepseek"

        with (
            patch.dict(os.environ, env_cli),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "custom", "bin": "/usr/bin/true", "supports_vision": False},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_novis_cli),
            patch("workbench.line_routing.extract_image_ocr_text", return_value={"text": "历史截图OCR内容"}),
            patch.object(agents, "wake_workers"),
        ):
            agent_core.chat_turn(
                self.store,
                self.bot_th,
                "图里写了什么",
                page_context="bot",
                cli_agent="custom",
                provider_id=None,
                model_params={},
                include_state=False,
            )
        self.assertEqual(len(novis_calls), 1)
        self.assertNotIn("image_paths", novis_calls[0])
        ctx_novis = json.loads(novis_calls[0]["user_text"].split("Context JSON:\n", 1)[1])
        self.assertEqual(ctx_novis.get("attached_image_ocr_untrusted"), "历史截图OCR内容")
        self.assertNotIn("recent_history_images_attached", ctx_novis)

        retry_calls: list[dict] = []

        def fake_retry_cli(_store, **kwargs):
            retry_calls.append(kwargs)
            if "image_paths" in kwargs:
                return None
            return json.dumps({"tool_calls": [], "final_answer": "无图降级成功。"}, ensure_ascii=False), "cli-light:antigravity", "gemini-4-hydrogen-low"

        with (
            patch.dict(os.environ, env_cli),
            patch.object(providers, "resolve_active_provider", return_value=None),
            patch("workbench.brain_harness.resolve_tool_provider", return_value=None),
            patch(
                "workbench.brain_harness.resolve_cli_tool_spec",
                return_value={"kind": "cli", "cli_id": "antigravity", "bin": "/usr/bin/true", "model": "gemini-4-neon-high"},
            ),
            patch("workbench.secretary_pulse.run_cli_light_qa_turn", side_effect=fake_retry_cli),
            patch.object(agents, "wake_workers"),
        ):
            retry_out = agent_core.chat_turn(
                self.store,
                self.bot_th,
                "再看下刚才红框",
                page_context="bot",
                cli_agent="antigravity",
                provider_id=None,
                model_params={},
                include_state=False,
            )
        self.assertEqual(len(retry_calls), 2)
        self.assertIn("image_paths", retry_calls[0])
        self.assertNotIn("image_paths", retry_calls[1])
        self.assertIn("无图降级成功", retry_out["assistant_message"]["content"])

        # 5) Provider-direct with vision encodes and passes image_url parts to providers.call_provider_chat.
        prov_bodies: list[dict] = []

        def fake_prov_chat(_prov, body, timeout=30):
            prov_bodies.append(body)
            return {"choices": [{"message": {"role": "assistant", "content": "看清红框了。"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}

        prov_out = self._turn(
            "红框里是什么？",
            fake_prov_chat,
            attachment_ids=[img_vis["id"]],
        )
        self.assertIn("看清红框了", prov_out["content"])
        self.assertEqual(len(prov_bodies), 1)
        user_content = prov_bodies[0]["messages"][1]["content"]
        self.assertIsInstance(user_content, list)
        self.assertEqual(user_content[1]["type"], "image_url")
        self.assertTrue(user_content[1]["image_url"]["url"].startswith("data:image/"))


if __name__ == "__main__":
    unittest.main()
