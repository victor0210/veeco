"""Exercise real secretary, candidate, task turns and Bot matter projections."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agent_core, bot_hub, harness, providers, secretary_prep, server, task_titles
from workbench.store import Store, claim, confirm, create_candidate, one, rename_item, task_turns


class TaskTitles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('demo','Demo')")
            self.thread = bot_hub.ensure_bot_thread(db, store_root=self.store.root)["id"]

    def test_draft_title_is_independent_of_the_execution_brief(self):
        text = "我把导出前后的情况写详细一些。\n" + "两次导出的行数不同，" * 14 + "请修复 Demo 订单漏行。"
        summary = "对比订单列表和导出文件，定位漏行原因并修复；覆盖分页边界，验证跨页导出。"
        answer = dict(intent="execute", request=text, title="修复订单导出漏行", summary=summary,
                      project="Demo", flow="build", criteria="分页前后总数一致", constraints=["保留原列顺序"])
        with patch("workbench.secretary_pulse.run_cli_light_qa_turn",
                   return_value=(json.dumps(answer), "codex-cli", "fixture")) as model:
            result = agent_core.chat_turn(self.store, self.thread, text, line_override="demo", cli_agent="codex")
        self.assertEqual(model.call_count, 1)
        card, = result["assistant_message"]["cards"]
        tid = card["id"]
        with self.store.tx() as db:
            row = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
            self.assertEqual(row["title"], "修复订单导出漏行")
            self.assertEqual(row["body"], text + "\n\n结合上文：" + summary + "\n\n执行限制\n- 保留原列顺序")
            if card["kind"] == "candidate":
                confirm(db, [{"id": tid, "version": 1}])
            self.assertEqual(task_turns(db, tid)[0]["text"], row["body"])
            job = claim(db, {"codex", "local", "antigravity"})
            self.assertEqual(job["body"], row["body"])
            self.assertIn("分页前后总数一致", job["criteria"])

    def test_legacy_card_rail_mobile_and_rename_agree(self):
        raw = "修复订单导出漏行：核对列表、分页与筛选条件，在不改变现有格式的前提下增加覆盖边界的自动回归。"
        with self.store.tx() as db:
            tid = create_candidate(db, dict(line="demo", title=raw, body="结合上文：" + raw), "Agent 起草")

            def check(kind, expected):
                secretary_prep.sync_matters_from_sources(db)
                ws = secretary_prep.build_workspace(db, line="demo", tab="all", sync=False)
                matter = next(m for m in ws["matters"] if m["source_fingerprint"] == kind + ":" + tid)
                for state in (server.snapshot(db), server.mobile_snapshot(db, lite=True)):
                    entry = next(t for t in state["tasks" if kind == "task" else "candidates"] if t["id"] == tid)
                    self.assertEqual(entry.get("display_title", entry["title"]), expected)
                self.assertEqual(matter.get("display_title", matter["title"]), expected)

            check("cand", "修复订单导出漏行")
            confirm(db, [{"id": tid, "version": 1}])
            check("task", "修复订单导出漏行")
            self.assertEqual(one(db, "SELECT title FROM candidates WHERE id=?", (tid,))["title"], raw)
            custom = "季度导出复核与验收（保留完整的人工标题和批次编号 123456789）"
            rename_item(db, "task", tid, custom)
            check("task", custom)

    def test_direct_submission_with_and_without_router_label(self):
        text = "Reconcile invoice totals: review all batches across the entire fiscal year and list discrepancies."
        with self.store.tx() as db:
            for i, (title, hint, expected) in enumerate((
                (text[:35] + "…", "Audit invoice totals", "Audit invoice totals"),
                (text[:79] + "…", ["malformed"], "Reconcile invoice totals"),
                ("Custom audit", "Ignore this title", "Custom audit"),
            )):
                out = server.mutate(db, "/api/candidate", dict(
                    line="demo", auto_line=True, title=title, body=text, request_id=f"submit-{i}",
                    routing_decision={"line": "demo", "semantic_used": True, "suggested_title": hint}))
                row = one(db, "SELECT title, body FROM candidates WHERE id=?", (out["id"],))
                self.assertEqual((row["title"], row["body"]), (expected, text))

    def test_invalid_or_missing_label_does_not_promote_a_constraint(self):
        text = "请修复 Demo 中退款重复入账的问题，保留现有校验和告警。"
        summary = "核查并修复跨月退款在结算系统中重复入账的问题：逐一核对所有账目，保留原有告警。"
        for hint in (None, "…", "核查...问题", summary, ["invalid"]):
            proposal = dict(intent="execute", request=text, project="Demo", flow="build", summary=summary)
            if hint is not None:
                proposal["title"] = hint
            with patch("workbench.secretary_pulse.run_cli_light_qa_turn",
                       return_value=(json.dumps(proposal), "codex-cli", "fixture")):
                draft, *_ = harness.turn(self.store, text=text, history=[], line="demo", engine="codex",
                                         params={}, attachments=[], executor="codex")
            self.assertIn("重复入账", draft.data["title"])
            self.assertNotIn("保留", draft.data["title"])
            self.assertIn(summary, draft.data["body"])

    def test_short_main_clause_precedes_details(self):
        for text, label in (
            ("生成周报。不要发布。仅供内部参考。", "生成周报"),
            ("查日志。不要发布。", "查日志"),
            ("审计；请保留所有原始数据", "审计"),
            ("Fix bug. Do not deploy to staging or release.", "Fix bug"),
            ("你好，生成周报。仅供内部参考。", "生成周报"),
        ):
            with self.subTest(text=text), self.store.tx() as db:
                result = bot_hub.dispatch_message(db, {
                    "mode": "task", "line": "demo", "text": text
                }, store_root=self.store.root)
                self.assertEqual(result["candidate"]["title"], label)

    def test_legacy_mixed_script_identifier_stays_whole(self):
        title = "排查并修复 Demo 对话输入框引用斜杠 Skill（如 /demo）时出现的文字重叠问题"
        with self.store.tx() as db:
            tid = create_candidate(db, dict(line="demo", title=title, body=title))
            item = next(c for c in server.snapshot(db)["candidates"] if c["id"] == tid)
            self.assertIn("Skill时出现的文字重叠问题", item["display_title"])
            self.assertEqual(item["title"], title)

    def test_no_middle_cut_when_a_clause_exceeds_the_model_budget(self):
        with self.store.tx() as db:
            for phrase in ("修复跨设备的工作区与右侧浏览器面板联动问题",
                           "Correct invoice reconciliation errors when retrying bank imports"):
                body = phrase + "。保持原有流程。"
                result = bot_hub.dispatch_message(db, {"mode": "task", "line": "demo", "text": body},
                                                  store_root=self.store.root)
                self.assertEqual(result["candidate"]["title"], phrase)
                tid = create_candidate(db, dict(line="demo", title=body, body=body))
                item = next(c for c in server.snapshot(db)["candidates"] if c["id"] == tid)
                self.assertEqual(item["display_title"], phrase)
            long_text = "測" * 500
            result = bot_hub.dispatch_message(db, {"mode": "task", "line": "demo", "text": long_text},
                                              store_root=self.store.root)
            self.assertLessEqual(len(result["candidate"]["title"]), 180)
            self.assertNotIn("…", result["candidate"]["title"])
            row = one(db, "SELECT body FROM candidates WHERE id=?", (result["candidate"]["id"],))
            self.assertEqual(row["body"], long_text)

    def test_restore_old_middle_cut_only_with_unique_evidence(self):
        full = "修复跨设备的工作区与右侧浏览器面板联动问题"
        clipped = "修复跨设…工作区与右侧浏览器面板联动问题"
        body = "背景" * 130 + "\n\n结合上文：" + full + "：保留原会话。"
        with self.store.tx() as db:
            tid = create_candidate(db, dict(line="demo", title=clipped, body=body))
            confirm(db, [{"id": tid, "version": 1}])

            def check(expected):
                secretary_prep.sync_matters_from_sources(db)
                ws = secretary_prep.build_workspace(db, line="demo", tab="all", sync=False)
                matter = next(m for m in ws["matters"] if m["source_fingerprint"] == "task:" + tid)
                self.assertEqual(matter.get("display_title", matter["title"]), expected)
                for state in (server.snapshot(db), server.mobile_snapshot(db, lite=True)):
                    row = next(t for t in state["tasks"] if t["id"] == tid)
                    self.assertEqual(row.get("display_title", row["title"]), expected)
                    self.assertEqual(row["title"], clipped)

            check(full)
            decorated = "# " + full.replace("工作区", "工作区（跨屏，滑动）")
            db.execute("UPDATE candidates SET body=? WHERE id=?", (decorated, tid))
            check(full)
            oversized = full.replace("设备", "设备" + "測" * 500)
            db.execute("UPDATE candidates SET body=? WHERE id=?", (oversized, tid))
            check(clipped)
            db.execute("UPDATE candidates SET body=? WHERE id=?", (body + "\n" + full.replace("设备", "设备间"), tid))
            check(clipped)
            db.execute("UPDATE candidates SET body=? WHERE id=?", (body, tid))
            rename_item(db, "task", tid, "自定义")
            rename_item(db, "task", tid, clipped)
            check(clipped)

    def test_display_cache_is_scoped_and_does_not_change_execution(self):
        title = "Correct invoice reconciliation errors when retrying bank imports"
        body = "Check monthly totals and prevent double counting."
        label = "Fix duplicate invoice totals"
        with self.store.tx() as db:
            tid = create_candidate(db, dict(line="demo", title=title, body=body, agent="codex"))
            confirm(db, [{"id": tid, "version": 1}])
            source = dict(line="demo", task_id=tid, title=title, body=body, suggestion=label)

            def current():
                item = next(t for t in server.snapshot(db)["tasks"] if t["id"] == tid)
                return item.get("display_title", item["title"])

            for patch_data in (dict(line="personal"), dict(body="old"), dict(suggestion="bad…title")):
                self.assertFalse(task_titles.cache_display_title(db, **{**source, **patch_data}))
            self.assertTrue(task_titles.cache_display_title(db, **source))
            self.assertFalse(task_titles.cache_display_title(db, **{**source, "suggestion": "Another title"}))
            self.assertEqual(current(), label)
            secretary_prep.sync_matters_from_sources(db)
            ws = secretary_prep.build_workspace(db, line="demo", tab="all", sync=False)
            matter = next(m for m in ws["matters"] if m["source_fingerprint"] == "task:" + tid)
            self.assertEqual(matter["display_title"], label)
            detail = secretary_prep.get_matter_detail(db, matter["id"], store_root=self.store.root)
            self.assertEqual(detail["matter"].get("display_title"), label)
            job = claim(db, {"codex", "local", "antigravity"})
            self.assertEqual((job["title"], job["body"]), (title, body))
            db.execute("UPDATE candidates SET body='changed' WHERE id=?", (tid,))
            self.assertEqual(current(), title)
            db.execute("UPDATE candidates SET body=? WHERE id=?", (body, tid))
            rename_item(db, "task", tid, "Custom title")
            rename_item(db, "task", tid, title)
            self.assertEqual(current(), title)

    def test_local_punctuation_and_edited_candidate(self):
        with self.store.tx() as db:
            tid = create_candidate(db, dict(line="demo", title="修复 C# 导入 (API)", body="原始说明"))
            def label():
                secretary_prep.sync_matters_from_sources(db)
                ws = secretary_prep.build_workspace(db, line="demo", tab="all", sync=False)
                row = next(m for m in ws["matters"] if m["source_fingerprint"] == "cand:" + tid)
                return row.get("display_title", row["title"])
            self.assertEqual(label(), "修复 C# 导入 (API)")
            custom = "保留完整的自定义导入任务名称，包括批次号和环境标识"
            server.mutate(db, "/api/candidate/edit", dict(id=tid, version=1, title=custom,
                          body="原始说明", criteria="验证导入"))
            self.assertEqual(label(), custom)

    @unittest.skipUnless(os.environ.get("VEECO_LIVE_EVAL") == "1", "Opt-in live CLI task title")
    def test_live_title(self):
        with self.store.tx() as db:
            providers.save_cli_settings(db, self.store.root, {"agent": "codex", "enabled": True})
        text = ("我在 Demo 里选了五十多条订单，页面上能看到所有记录，下载后却只有第一页的二十条。"
                "请修复订单导出时漏掉后续分页的问题，保持原有列顺序和日期格式，并补上回归测试。")
        draft, _, runtime, _ = harness.turn(self.store, text=text, history=[], line="demo", engine="codex",
                                            params={}, attachments=[], executor="codex")
        self.assertIsInstance(draft, harness.Draft)
        label = draft.data["title"]
        print(runtime, label)
        self.assertIn("导出", label)
        self.assertLessEqual(len(label), 20)
        self.assertNotIn("…", label)
        self.assertIn(text, draft.data["body"])
