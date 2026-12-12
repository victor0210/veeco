"""Unit & HTTP API tests for semantic status labels, inline Bot summaries, and lightweight read-only progress routing."""
from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from workbench import bot_hub, secretary_graph, smart_routing
from workbench.server import handler, mobile_snapshot, snapshot
from workbench.store import (
    Store,
    archive,
    confirm,
    create_candidate,
    digest,
    infer_flow,
    is_readonly_progress_query,
    now,
    task_phases,
)


def _http_json(url: str, *, method: str = "GET", payload: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urlopen(req, timeout=8) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8"))


class BotSemanticSummaryTests(unittest.TestCase):
    def test_readonly_progress_queries_stay_quick_single_stage(self):
        light_cases = [
            "帮我看看 vmeg live-translation的进展到哪里了",
            "vmeg live-translation 现在什么进度",
            "帮我总结一下今天的讨论要点",
            "帮我看看昨天做了什么",
            "把这段对话总结一下",
            "查一下这个项目的最新状态",
        ]
        for text in light_cases:
            self.assertTrue(is_readonly_progress_query(text, text), f"Expected readonly progress query: {text}")
            self.assertEqual(infer_flow(text, text), "quick", f"Expected quick flow: {text}")
            disp = smart_routing.classify_dispatch_tier(text, flow="quick")
            self.assertEqual(disp["tier"], "L0", f"Expected L0 tier: {text}")
            self.assertEqual(disp["phases"], ["直接回复"], f"Expected 1-stage phases: {text}")

        # Negative cases: build, deep research, formal reports, external target, or attachments must NOT collapse to readonly quick
        heavy_cases = [
            ("修一下登录页报错并补充单测", False, ""),
            ("帮我做一份竞品对比调研报告", False, ""),
            ("帮我写一份本周周报", False, ""),
            ("帮我看看 vmeg live-translation的进展到哪里了", True, ""),
            ("帮我看看 vmeg live-translation的进展到哪里了", False, "feishu:chat_1"),
        ]
        for text, has_att, tgt in heavy_cases:
            self.assertFalse(
                is_readonly_progress_query(text, text, has_attachments=has_att, target=tgt),
                f"Should NOT match readonly progress query: {text} att={has_att} tgt={tgt}",
            )

    def test_confirm_readonly_progress_task_uses_single_stage_not_3_stage(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
            cid = create_candidate(
                db,
                {
                    "line": "vmeg-core",
                    "title": "帮我看看 vmeg live-translation的进展到哪里了",
                    "body": "帮我看看 vmeg live-translation的进展到哪里了",
                    "flow": "auto",
                },
            )
            confirm(db, [{"id": cid, "version": 1}])
            cand = db.execute("SELECT flow FROM candidates WHERE id=?", (cid,)).fetchone()
            self.assertEqual(cand["flow"], "quick")
            phases = task_phases(db, cid, cand["flow"])
            self.assertEqual(phases, ["直接回复"])

    def test_semantic_kind_and_labels_stratification(self):
        self.assertEqual(bot_hub.classify_task_semantic_kind("quick", title="今天几点开会"), "qa")
        self.assertEqual(bot_hub.semantic_done_label("qa"), "已回复")

        self.assertEqual(
            bot_hub.classify_task_semantic_kind("quick", title="帮我看看 vmeg live-translation的进展到哪里了"),
            "summary",
        )
        self.assertEqual(bot_hub.semantic_done_label("summary"), "已汇总")

        self.assertEqual(bot_hub.classify_task_semantic_kind("research", title="调研竞品方案"), "research")
        self.assertEqual(bot_hub.semantic_done_label("research"), "已整理")

        self.assertEqual(bot_hub.classify_task_semantic_kind("build", changed_files_count=3, title="修复样式"), "build")
        self.assertEqual(bot_hub.semantic_done_label("build"), "已完成")

        self.assertEqual(
            bot_hub.classify_task_semantic_kind("quick", title="汇总进展", artifacts_count=1),
            "delivery",
        )
        self.assertEqual(
            bot_hub.classify_task_semantic_kind("brief", title="同步群消息", has_target=True),
            "delivery",
        )
        self.assertEqual(bot_hub.semantic_done_label("delivery"), "已交付")

    def test_extract_inline_summary_skips_generic_headings_and_meta_footer(self):
        body = """## 核心结论
**live-translation** 已完成主干联调，当前停留在灰度验证阶段。

- PR #412 已合并至 `main`，包含 WebRTC 字幕流修复
- 预发环境延迟从 620ms 降至 310ms
- 待业务方确认日文/韩文术语表后放量

### 依据与备注
- 本地 git log 与 staging 监控面板核对
"""
        extracted = bot_hub.extract_task_inline_summary(body)
        self.assertIn("live-translation", extracted["headline"])
        self.assertNotEqual(extracted["headline"], "核心结论")
        self.assertEqual(len(extracted["bullets"]), 3)
        self.assertTrue(any("PR #412" in b for b in extracted["bullets"]))
        self.assertFalse(any("监控面板" in b for b in extracted["bullets"]))
        self.assertTrue(extracted["truncated"])

    def test_bot_thread_inline_vs_scrolled_summary_echo_and_direct_qa_ack(self):
        with tempfile.TemporaryDirectory() as folder, Store(folder).tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
            th = bot_hub.ensure_bot_thread(db)
            tid_inline = create_candidate(
                db,
                {
                    "line": "vmeg-core",
                    "title": "帮我看看 vmeg live-translation的进展到哪里了",
                    "body": "帮我看看 vmeg live-translation的进展到哪里了",
                    "flow": "quick",
                },
            )
            confirm(db, [{"id": tid_inline, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="帮我看看 vmeg live-translation的进展到哪里了",
                task_id=tid_inline,
                target_line="vmeg-core",
                confirmed=True,
            )
            # Latest message is the original capsule -> should expand in-place (no duplicate message appended)
            deliv_text = (
                "## 核心结论\n"
                "live-translation 目前已完成核心开发，正在预发回归。\n\n"
                "- 字幕同步延迟已降至 310ms\n"
                "- 剩余 1 项音频断连重连单测待补齐\n"
            )
            archive(db, tid_inline, deliv_text, "", "工作台")
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid_inline))
            before_cnt = db.execute("SELECT COUNT(*) AS c FROM agent_messages WHERE thread=?", (th["id"],)).fetchone()["c"]
            appended = bot_hub.notify_bot_thread_task_attention(db, tid_inline)
            after_cnt = db.execute("SELECT COUNT(*) AS c FROM agent_messages WHERE thread=?", (th["id"],)).fetchone()["c"]
            self.assertFalse(appended)
            self.assertEqual(before_cnt, after_cnt)
            # Direct QA / progress lookup records `direct_qa` provenance without setting `ack:done:`,
            # so it stays visible in right-rail «近期完成» without inflating actionable pending-verify badges.
            src_row = db.execute("SELECT value FROM meta WHERE key=?", (f"verify:source:{tid_inline}",)).fetchone()
            self.assertIsNotNone(src_row)
            self.assertEqual(src_row["value"], "direct_qa")
            ack_done_row = db.execute("SELECT value FROM meta WHERE key=?", (f"ack:done:{tid_inline}",)).fetchone()
            self.assertIsNone(ack_done_row)

            # Now test a second task whose original capsule gets scrolled up by a newer chat message
            tid_scrolled = create_candidate(
                db,
                {
                    "line": "vmeg-core",
                    "title": "查一下发版版本号到哪了",
                    "body": "查一下发版版本号到哪了",
                    "flow": "quick",
                },
            )
            confirm(db, [{"id": tid_scrolled, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="查一下发版版本号到哪了",
                task_id=tid_scrolled,
                target_line="vmeg-core",
                confirmed=True,
            )
            # Simulate a newer user turn arriving while tid_scrolled is running
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_newer_1", th["id"], "user", "顺便一会儿帮我看看另一个问题", "", "", "[]", "[]", now() + 1),
            )
            archive(db, tid_scrolled, "当前已发版至 v2.8.4。\n- iOS 与桌面端均已同步发布", "", "工作台")
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now() + 2, tid_scrolled))
            appended2 = bot_hub.notify_bot_thread_task_attention(db, tid_scrolled)
            self.assertTrue(appended2)
            # Idempotent on repeated call
            self.assertFalse(bot_hub.notify_bot_thread_task_attention(db, tid_scrolled))
            last_msg = db.execute(
                "SELECT content, cards FROM agent_messages WHERE thread=? ORDER BY rowid DESC LIMIT 1",
                (th["id"],),
            ).fetchone()
            self.assertIn("v2.8.4", last_msg["content"])
            last_cards = json.loads(last_msg["cards"])
            self.assertTrue(last_cards[0].get("completion_summary"))
            self.assertEqual(last_cards[0].get("semantic_kind"), "summary")

            # Build task completion must stay silent (no extra summary reply spam)
            tid_build = create_candidate(
                db,
                {
                    "line": "vmeg-core",
                    "title": "修复登录按钮样式",
                    "body": "改一下登录按钮间距",
                    "flow": "build",
                },
            )
            confirm(db, [{"id": tid_build, "version": 1}])
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=th["id"],
                user_text="修复登录按钮样式",
                task_id=tid_build,
                target_line="vmeg-core",
                confirmed=True,
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_newer_2", th["id"], "user", "还有别的吗", "", "", "[]", "[]", now() + 3),
            )
            archive(db, tid_build, "已完成按钮样式调整。", "验收通过", "工作台")
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now() + 4, tid_build))
            self.assertFalse(bot_hub.notify_bot_thread_task_attention(db, tid_build))

    def test_snapshot_compact_snapshot_and_dag_semantic_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(folder)
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
                t_sum = create_candidate(
                    db,
                    {
                        "line": "vmeg-core",
                        "title": "帮我看看 vmeg live-translation的进展到哪里了",
                        "body": "帮我看看 vmeg live-translation的进展到哪里了",
                        "flow": "quick",
                    },
                )
                confirm(db, [{"id": t_sum, "version": 1}])
                archive(db, t_sum, "live-translation 已进入预发验收。\n- 延迟 310ms\n- 剩余 1 项待确认", "", "工作台")
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), t_sum))

                t_bld = create_candidate(
                    db,
                    {
                        "line": "vmeg-core",
                        "title": "重构字幕流重连逻辑",
                        "body": "修改重连退避策略并补单测",
                        "flow": "build",
                    },
                )
                confirm(db, [{"id": t_bld, "version": 1}])
                db.execute(
                    "INSERT INTO task_turn_changes(id, task, line, round, files_count, added, removed, summary_json, diff_json, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ("tc_1", t_bld, "vmeg-core", 1, 3, 45, 12, "[]", "{}", now(), now()),
                )
                archive(db, t_bld, "已重构退避重连逻辑并跑通单测。", "通过", "工作台")
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), t_bld))

                snap = snapshot(db, store_root=store.root, local_desktop=True)
                comp = mobile_snapshot(db, store_root=store.root)
                by_id_full = {t["id"]: t for t in snap["tasks"]}
                by_id_comp = {t["id"]: t for t in comp["tasks"]}

                for tbl in (by_id_full, by_id_comp):
                    self.assertEqual(tbl[t_sum]["semantic_kind"], "summary")
                    self.assertIsInstance(tbl[t_sum]["delivery_summary"], dict)
                    self.assertIn("预发验收", tbl[t_sum]["delivery_summary"]["headline"])
                    self.assertEqual(tbl[t_bld]["semantic_kind"], "build")
                    self.assertEqual(tbl[t_bld]["changed_files_count"], 3)

                # DAG helper returns semantic done labels instead of hardcoding 已交付
                self.assertEqual(
                    secretary_graph._task_done_progress_label(db, t_sum, {"flow": "quick", "title": "帮我看看 vmeg live-translation的进展到哪里了"}),
                    "已汇总",
                )
                self.assertEqual(
                    secretary_graph._task_done_progress_label(db, t_bld, {"flow": "build", "title": "重构字幕流重连逻辑"}),
                    "已完成",
                )


if __name__ == "__main__":
    unittest.main()
