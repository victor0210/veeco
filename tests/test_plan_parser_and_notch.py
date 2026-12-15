"""Tests for Plan output DSML/XML cleanup, current-turn fallback headline, and Notch waiting-approval status."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from workbench import goals_plans, server
from workbench.store import Store, confirm, continue_task, create_candidate, event, now, pack, rename_item, resolve_task_titles


class PlanParserAndNotchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_parse_plan_output_strips_dsml_and_tool_markup(self) -> None:
        leaked = (
            "< ｜ DSML ｜ calls>\n"
            "<｜｜DSML｜｜ invoke name=\"Bash\">\n"
            "<｜DSML｜function_calls>\n"
            "<｜DSML｜invoke name=\"Bash\">\n"
            "<｜DSML｜parameter name=\"command\">curl wttr.in</｜DSML｜parameter>\n"
            "</｜DSML｜invoke>\n"
            "</｜DSML｜function_calls>\n"
        )
        parsed = goals_plans.parse_plan_output(
            leaked,
            fallback_title="今天天气怎么样",
            fallback_criteria="完整回应交办内容，注明依据和待验证事项",
        )
        self.assertNotIn("DSML", parsed["summary"])
        self.assertNotIn("<", parsed["summary"])
        self.assertIn("今天天气怎么样", parsed["summary"])
        self.assertEqual(parsed["criteria"], [])
        self.assertEqual(len(parsed["steps"]), 1)
        self.assertIn("今天天气怎么样", parsed["steps"][0]["title"])

    def test_parse_plan_output_strips_thinking_before_json(self) -> None:
        raw = (
            "<thinking>先整理两个步骤</thinking>\n"
            "<tool_call>ignored</tool_call>\n"
            "```json\n"
            + json.dumps(
                {
                    "summary": "先查本地天气接口再汇总建议",
                    "criteria": ["注明观测时间与数据来源"],
                    "questions": [],
                    "steps": [
                        {"id": "s1", "title": "查询实时天气", "detail": "调用 wttr.in 获取温度与风速", "risk": "low"},
                        {"id": "s2", "title": "输出穿衣与出行建议", "detail": "1-2 句直给结论", "risk": "low"},
                    ],
                },
                ensure_ascii=False,
            )
            + "\n```"
        )
        parsed = goals_plans.parse_plan_output(raw, fallback_title="今天天气怎么样")
        self.assertEqual(parsed["summary"], "先查本地天气接口再汇总建议")
        self.assertEqual([c["text"] for c in parsed["criteria"]], ["注明观测时间与数据来源"])
        self.assertEqual([s["title"] for s in parsed["steps"]], ["查询实时天气", "输出穿衣与出行建议"])

    def test_on_plan_stage_finished_uses_current_body_not_stale_title(self) -> None:
        with self.store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="今天天气怎么样",
                    flow="brief",
                    criteria="完整回应交办内容，注明依据和待验证事项",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            goals_plans.on_plan_stage_finished(db, cid, "< ｜ DSML ｜ calls>")
            plan = goals_plans.get_task_plan(db, cid)
            self.assertIsNotNone(plan)
            self.assertEqual(plan["status"], "awaiting_confirm")
            self.assertNotIn("DSML", plan["summary"])
            self.assertNotIn("hello", plan["summary"])
            self.assertIn("今天天气怎么样", plan["summary"])
            self.assertIn("今天天气怎么样", plan["steps"][0]["title"])
            self.assertNotIn("hello", plan["steps"][0]["title"])
            self.assertEqual(plan["criteria"], [])

    def test_notch_status_classifies_plan_confirm_as_pending_not_running(self) -> None:
        with self.store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="今天天气怎么样",
                    flow="brief",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            goals_plans.on_plan_stage_finished(db, cid, "< ｜ DSML ｜ calls>")
            # Simulate an older leaked event body to verify _humanize_notch_activity also stays clean
            event(db, cid, "plan_ready", "< ｜ DSML ｜ calls>")

            st = server.build_notch_status(db, self.store.root)
            self.assertEqual(st["running_count"], 0)
            self.assertEqual(st["pending_count"], 1)
            self.assertEqual(st["attention_count"], 1)
            self.assertEqual(len(st["tasks"]), 1)
            entry = st["tasks"][0]
            self.assertEqual(entry["id"], cid)
            self.assertEqual(entry["bucket"], "attention")
            self.assertEqual(entry["status"], "pending")
            self.assertNotIn("DSML", entry["activity"])
            self.assertIn("待批准", entry["activity"])
            server.set_ui_prefs(db, {"locale": "en"})
            translated = server.build_notch_status(db, self.store.root)["tasks"][0]
            self.assertEqual(translated["activity"], "Plan ready · Review")
            for key in ("id", "title", "status", "attention_sig"):
                self.assertEqual(translated[key], entry[key])

    def test_legacy_corrupted_plan_row_auto_heals_on_read(self) -> None:
        with self.store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="今天天气怎么样",
                    flow="brief",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            db.execute(
                "UPDATE task_plans SET status='awaiting_confirm', summary=?, steps_json=?, criteria_json=?, raw_plan=? WHERE task=?",
                (
                    "< ｜ DSML ｜ calls>",
                    json.dumps([{"id": "s1", "title": "执行并完成：hello", "detail": "按计划完成核心改动与本地核验", "risk": "low", "enabled": True, "done": False}], ensure_ascii=False),
                    json.dumps([{"id": "c1", "text": "完整回应交办内容，注明依据和待验证事项", "checked": True, "evidence": ""}], ensure_ascii=False),
                    "< ｜ DSML ｜ calls>",
                    cid,
                ),
            )
            healed = goals_plans.get_task_plan(db, cid)
            self.assertIsNotNone(healed)
            self.assertNotIn("DSML", healed["summary"])
            self.assertIn("今天天气怎么样", healed["summary"])
            self.assertIn("今天天气怎么样", healed["steps"][0]["title"])
            self.assertNotIn("hello", healed["steps"][0]["title"])
            self.assertEqual(healed["criteria"], [])

    def test_multiturn_title_separation_upgrade_nudge_and_manual_rename(self) -> None:
        with self.store.connect() as db:
            # Round 1: trivial greeting "hello"
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="hello",
                    flow="quick",
                    agent="antigravity",
                    reviewer="antigravity",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))

            # Round 2: first real topic -> upgrades trivial session title from "hello"
            r2 = continue_task(db, cid, {"prompt": "介绍下这个项目的整体架构"})
            self.assertEqual(r2["title"], "介绍下这个项目的整体架构")
            self.assertEqual(r2["current_title"], "介绍下这个项目的整体架构")
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))

            # Round 3: new task in same session -> session title stays stable, Notch & current_title show Round 3
            r3 = continue_task(db, cid, {"prompt": "我想修在聊天框粘贴进来图片粘贴不进来呢"})
            self.assertEqual(r3["title"], "介绍下这个项目的整体架构")
            self.assertEqual(r3["current_title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid,))

            st = server.build_notch_status(db, self.store.root)
            entry = next(x for x in st["tasks"] if x["id"] == cid)
            self.assertEqual(entry["title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")
            self.assertEqual(entry["session_title"], "介绍下这个项目的整体架构")

            snap = server.snapshot(db, self.store.root)
            snap_task = next(x for x in snap["tasks"] if x["id"] == cid)
            self.assertEqual(snap_task["title"], "介绍下这个项目的整体架构")
            self.assertEqual(snap_task["current_title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")

            # Round 4: minor nudge "继续" must NOT overwrite current_title
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))
            r4 = continue_task(db, cid, {"prompt": "继续"})
            self.assertEqual(r4["title"], "介绍下这个项目的整体架构")
            self.assertEqual(r4["current_title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")

            # Manual rename locks session title even if user picks a short name
            rename_item(db, "task", cid, "test")
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (cid,))
            r5 = continue_task(db, cid, {"prompt": "顺便排查移动端键盘遮挡问题"})
            self.assertEqual(r5["title"], "test")
            self.assertEqual(r5["current_title"], "顺便排查移动端键盘遮挡问题")

    def test_legacy_trivial_title_heals_on_read_and_preserves_custom_single_turn(self) -> None:
        with self.store.connect() as db:
            # Simulate an existing DB task whose title remained "hello" across multiple turns
            cid_legacy = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="我想修在聊天框粘贴进来图片粘贴不进来呢",
                    flow="build",
                    agent="antigravity",
                    reviewer="antigravity",
                ),
            )
            confirm(db, [dict(id=cid_legacy, version=1)])
            event(db, cid_legacy, "turn_user", pack({"round": 1, "prompt": "hello", "agent": "antigravity", "at": now() - 60}))
            event(db, cid_legacy, "turn_user", pack({"round": 2, "prompt": "我想修在聊天框粘贴进来图片粘贴不进来呢", "agent": "antigravity", "at": now()}))
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid_legacy,))

            # Single-turn task with intentional custom title + long body must stay intact
            cid_custom = create_candidate(
                db,
                dict(
                    line="personal",
                    title="研发线周报草稿 · 2026-12-03",
                    body="根据本周飞书研发群聊天记录整理出重点进展与风险项",
                    flow="brief",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            confirm(db, [dict(id=cid_custom, version=1)])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (cid_custom,))

            st = server.build_notch_status(db, self.store.root)
            legacy_entry = next(x for x in st["tasks"] if x["id"] == cid_legacy)
            custom_entry = next(x for x in st["tasks"] if x["id"] == cid_custom)
            self.assertEqual(legacy_entry["title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")
            self.assertEqual(legacy_entry["session_title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")
            self.assertEqual(custom_entry["title"], "研发线周报草稿 · 2026-12-03")

            snap = server.snapshot(db, self.store.root)
            snap_legacy = next(x for x in snap["tasks"] if x["id"] == cid_legacy)
            snap_custom = next(x for x in snap["tasks"] if x["id"] == cid_custom)
            self.assertEqual(snap_legacy["title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")
            self.assertEqual(snap_legacy["current_title"], "我想修在聊天框粘贴进来图片粘贴不进来呢")
            self.assertEqual(snap_custom["title"], "研发线周报草稿 · 2026-12-03")
            self.assertEqual(snap_custom["current_title"], "研发线周报草稿 · 2026-12-03")

    def test_notch_auto_expand_config_partial_update_and_updated_at(self) -> None:
        with self.store.tx() as db:
            cfg0 = server.get_notch_config(db)
            self.assertEqual(cfg0, {"enabled": True, "auto_expand": True})

            st0 = server.build_notch_status(db, self.store.root)
            self.assertTrue(st0["enabled"])
            self.assertTrue(st0["auto_expand"])

            # Toggling auto_expand off preserves enabled=True
            cfg1 = server.set_notch_config(db, auto_expand=False)
            self.assertEqual(cfg1, {"enabled": True, "auto_expand": False})

            # Toggling enabled off preserves auto_expand=False
            cfg2 = server.set_notch_config(db, False)
            self.assertEqual(cfg2, {"enabled": False, "auto_expand": False})

            # Restoring both
            cfg3 = server.set_notch_config(db, True, auto_expand=True)
            self.assertEqual(cfg3, {"enabled": True, "auto_expand": True})

            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="需要我拍板的任务",
                    body="请确认发布渠道",
                    flow="brief",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            st1 = server.build_notch_status(db, self.store.root)
            cand_entry = next(x for x in st1["tasks"] if x["id"] == cid)
            self.assertEqual(cand_entry["kind"], "candidate")
            self.assertEqual(cand_entry["bucket"], "attention")
            self.assertGreater(cand_entry["updated_at"], 0)

    def test_notch_hermes_error_label_and_seen_dismissal_resurfaces_on_new_revision(self) -> None:
        with self.store.tx() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="现在deepseek还有多少额度",
                    body="nihao",
                    flow="brief",
                    agent="cli:hermes",
                    reviewer="cli:hermes",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            err_msg = (
                "Hermes 执行失败 (1): hermes -z: agent failed: "
                "No Google OAuth credentials found. Run `hermes auth add google-gemini-cli` first."
            )
            db.execute(
                "UPDATE tasks SET status='blocked', revision=5, reason=?, updated=? WHERE id=?",
                (err_msg, now(), cid),
            )

            st_before = server.build_notch_status(db, self.store.root)
            self.assertEqual(st_before["blocked_count"], 1)
            self.assertEqual(st_before["attention_count"], 1)
            entry = next(x for x in st_before["tasks"] if x["id"] == cid)
            self.assertEqual(entry["agent_label"], "Hermes")
            self.assertNotIn("翻看项目文件", entry["activity"])
            self.assertIn("Hermes 执行失败", entry["activity"])

            # Viewing in foreground or clicking in Notch marks current revision seen -> disappears from Notch
            marked = server.mark_notch_seen(db, [{"kind": "task", "id": cid}])
            self.assertEqual(marked, [f"task:{cid}"])
            st_seen = server.build_notch_status(db, self.store.root)
            self.assertEqual(st_seen["blocked_count"], 0)
            self.assertEqual(st_seen["attention_count"], 0)
            self.assertEqual([x for x in st_seen["tasks"] if x["id"] == cid], [])
            # Task row itself remains blocked in workbench DB
            t_row = db.execute("SELECT status FROM tasks WHERE id=?", (cid,)).fetchone()
            self.assertEqual(t_row["status"], "blocked")

            # A new turn that blocks at a higher revision resurfaces in Notch
            db.execute(
                "UPDATE tasks SET status='blocked', revision=6, reason=?, updated=? WHERE id=?",
                ("Hermes 执行失败 (1): token expired", now() + 5, cid),
            )
            st_again = server.build_notch_status(db, self.store.root)
            self.assertEqual(st_again["blocked_count"], 1)
            self.assertEqual(st_again["attention_count"], 1)
            self.assertEqual(len([x for x in st_again["tasks"] if x["id"] == cid]), 1)

            # Candidate seen dismissal keeps candidate pending in DB while clearing Notch alert
            cand_id = create_candidate(
                db,
                dict(
                    line="personal",
                    title="待拍板新需求",
                    body="确认排期",
                    flow="brief",
                    agent="codex",
                    reviewer="codex",
                ),
            )
            self.assertEqual(server.build_notch_status(db, self.store.root)["pending_count"], 1)
            server.mark_notch_seen(db, {"kind": "candidate", "id": cand_id})
            self.assertEqual(server.build_notch_status(db, self.store.root)["pending_count"], 0)
            c_row = db.execute("SELECT status FROM candidates WHERE id=?", (cand_id,)).fetchone()
            self.assertEqual(c_row["status"], "pending")

    def test_desktop_close_window_shortcut_hides_main_window(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        electron_main = repo_root / "desktop" / "electron" / "main.js"
        swift_delegate = repo_root / "macos" / "ApliotApp" / "Sources" / "AppDelegate.swift"

        chk = subprocess.run(
            ["node", "--check", str(electron_main)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(chk.returncode, 0, chk.stderr)

        js_src = electron_main.read_text(encoding="utf-8")
        self.assertIn("accelerator: 'CommandOrControl+W'", js_src)
        self.assertIn("accelerator: 'CommandOrControl+Shift+W'", js_src)
        self.assertIn("function hideMainWindow()", js_src)
        self.assertIn("function handleCloseWindowShortcut(event, input, opts = {})", js_src)
        self.assertIn("function closeActiveEmbeddedTabOrPanel(", js_src)
        self.assertIn("function requestRendererCloseSurface(", js_src)
        # Both main window webContents and embedded browser WebContentsView must wire Cmd/Ctrl+W through handleCloseWindowShortcut
        self.assertIn("handleCloseWindowShortcut(event, input, { source: 'embedded-browser', tabId: id })", js_src)
        self.assertIn("if (handleCloseWindowShortcut(event, input)) return;", js_src)
        self.assertIn("mainWin.setFullScreen(false)", js_src)

        swift_src = swift_delegate.read_text(encoding="utf-8")
        self.assertIn('action: #selector(handleCloseShortcut), keyEquivalent: "w"', swift_src)
        self.assertIn('action: #selector(hideMainWindow), keyEquivalent: "W"', swift_src)
        self.assertIn("@objc private func handleCloseShortcut()", swift_src)
        self.assertIn("__apliotNativeCloseSurface", swift_src)
        self.assertIn("@objc private func hideMainWindow()", swift_src)
        self.assertIn("hideAfterExitFullScreen = true", swift_src)

    def test_electron_notch_uses_fixed_stage_and_fluid_spring_transitions(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        electron_main = (repo_root / "desktop" / "electron" / "main.js").read_text(encoding="utf-8")
        notch_preload = (repo_root / "desktop" / "electron" / "notch_preload.js").read_text(encoding="utf-8")
        notch_html = (repo_root / "desktop" / "electron" / "notch.html").read_text(encoding="utf-8")

        self.assertIn("USE_FIXED_NOTCH_STAGE", electron_main)
        self.assertIn("collapsedBadgeWidth", electron_main)
        self.assertIn("veeco:notch-collapsed-width", electron_main)
        self.assertIn("setIgnoreMouseEvents(true, { forward: true })", electron_main)
        self.assertIn("ipcMain.on('veeco:notch-interactive'", electron_main)
        self.assertIn("veeco:notch-pointer-leave", electron_main)
        self.assertIn("setInteractive:", notch_preload)
        self.assertIn("setCollapsedWidth:", notch_preload)
        self.assertIn("onPointerLeave:", notch_preload)
        self.assertIn("--collapsed-badge-w:", notch_html)
        self.assertIn(".island.has-badge:not(.is-expanded)", notch_html)
        self.assertIn("--ease-spring:", notch_html)
        self.assertIn("--ease-collapse:", notch_html)
        self.assertIn("--drawer-h", notch_html)
        self.assertIn("MAX_VISIBLE_TASKS", notch_html)
        self.assertIn("sortNotchTasks", notch_html)
        self.assertIn(".task.is-priority", notch_html)
        self.assertIn(".task.is-background", notch_html)
        self.assertNotIn("display: none", notch_html)

    def test_notch_status_orders_attention_then_review_before_running_and_caps_at_20(self) -> None:
        with self.store.tx() as db:
            def _make(title: str, status: str, reason: str = "", offset: int = 0) -> str:
                cid = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title=title,
                        body=title,
                        flow="brief",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=cid, version=1)])
                db.execute(
                    "UPDATE tasks SET status=?, reason=?, updated=? WHERE id=?",
                    (status, reason, now() + offset, cid),
                )
                return cid

            blk_id = _make("需人工接管任务", "blocked", "等待人工登录", offset=1)
            plan_id = _make("方案待审批任务", "waiting", "plan_confirm", offset=2)
            rev_ids = [_make(f"已完成交付 {i}", "done", offset=10 + i) for i in range(2)]
            run_ids = [_make(f"后台执行 {i}", "running", offset=20 + i) for i in range(5)]
            q_id = _make("排队等待任务", "queued", offset=30)

            st = server.build_notch_status(db, self.store.root)
            self.assertEqual(st["blocked_count"], 1)
            self.assertEqual(st["pending_count"], 1)
            self.assertEqual(st["review_count"], 2)
            self.assertEqual(st["running_count"], 6)
            got_statuses = [(x["bucket"], x["status"]) for x in st["tasks"]]
            self.assertEqual(
                got_statuses,
                [
                    ("attention", "blocked"),
                    ("attention", "pending"),
                    ("review", "review"),
                    ("review", "review"),
                    ("running", "running"),
                    ("running", "running"),
                    ("running", "running"),
                    ("running", "running"),
                    ("running", "running"),
                    ("running", "queued"),
                ],
            )
            self.assertEqual(st["tasks"][0]["id"], blk_id)
            self.assertEqual(st["tasks"][1]["id"], plan_id)
            self.assertEqual({st["tasks"][2]["id"], st["tasks"][3]["id"]}, set(rev_ids))
            self.assertEqual(st["tasks"][-1]["id"], q_id)
            self.assertTrue(set(run_ids).issubset({x["id"] for x in st["tasks"]}))

            # Create 14 more running tasks -> total 24 active items, API caps at 20 while keeping priority items first
            for i in range(14):
                _make(f"更多后台任务 {i}", "running", offset=40 + i)
            st_many = server.build_notch_status(db, self.store.root)
            self.assertEqual(len(st_many["tasks"]), 20)
            self.assertEqual(
                [(x["bucket"], x["status"]) for x in st_many["tasks"][:4]],
                [
                    ("attention", "blocked"),
                    ("attention", "pending"),
                    ("review", "review"),
                    ("review", "review"),
                ],
            )

    def test_electron_notch_startup_recovery_and_rail_cleanup(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        electron_main = (repo_root / "desktop" / "electron" / "main.js").read_text(encoding="utf-8")
        index_html = (repo_root / "static" / "index.html").read_text(encoding="utf-8")
        app_css = (repo_root / "static" / "app.css").read_text(encoding="utf-8")
        app_js = (repo_root / "static" / "app.js").read_text(encoding="utf-8")

        # Electron main.js must self-heal notch window on boot/poll/activate even if main loadURL transiently fails
        self.assertIn("function ensureNotchWindowReady()", electron_main)
        self.assertIn("Number(prev.pid) !== process.pid", electron_main)
        self.assertIn("render-process-gone", electron_main)
        self.assertIn("powerMonitor.on('unlock-screen'", electron_main)
        self.assertIn("const loadWorkbench = async", electron_main)
        # Frontend initial bootstrap reconciles notch_pet state with Electron host
        self.assertIn("function syncInitialNativeNotchState(st)", app_js)
        # Left rail cleanup: no green dot pseudo-element on active notch toggle, no standalone quotaNav
        self.assertNotIn(".sb-rail-btn.is-pet-on::after", app_css)
        self.assertNotIn('id="quotaNav"', index_html)

    def test_bot_view_no_unexpected_session_hijack_and_notch_click_guard(self) -> None:
        repo_root = Path(__file__).resolve().parent.parent
        app_js = (repo_root / "static" / "app.js").read_text(encoding="utf-8")
        browser_live_js = (repo_root / "static" / "browser_live.js").read_text(encoding="utf-8")
        native_bridge_js = (repo_root / "static" / "native_bridge.js").read_text(encoding="utf-8")
        slash_plan_js = (repo_root / "static" / "slash_plan.js").read_text(encoding="utf-8")
        notch_html = (repo_root / "desktop" / "electron" / "notch.html").read_text(encoding="utf-8")
        electron_main_js = (repo_root / "desktop" / "electron" / "main.js").read_text(encoding="utf-8")

        # Auto-expanded notch drawer must ignore accidental clicks within 450ms of expanding
        self.assertIn("if (autoExpandedByAttention && (Date.now() - lastAutoExpandAt) < 450)", notch_html)
        # Do not auto-expand notch drawer over an already focused Veeco main window (prevents click-hijack jumps out of Bot view)
        self.assertIn("function isMainWindowFocused()", electron_main_js)
        self.assertIn("suppress_auto_expand: isMainWindowFocused()", electron_main_js)
        self.assertIn("mainWin.on('focus'", electron_main_js)
        self.assertIn("const suppressAutoExpand = Boolean(latest.suppress_auto_expand);", notch_html)
        self.assertIn("if (hasNewNotice && autoExpandEnabled && !suppressAutoExpand)", notch_html)
        self.assertIn("else if (autoExpandedByAttention && (suppressAutoExpand || nextExpandable.size === 0) && !isPointerInside)", notch_html)
        # Composer target detection in Bot mode must stay in Bot chat instead of falling through to switchMainMode('agent')
        self.assertIn("ensureBotChat:true", app_js)
        self.assertIn("target.ensureBotChat && typeof botState !== 'undefined'", browser_live_js)
        # Async dispatch / slash / assignForm must not hijack back to Bot or kick out of Bot to Session
        self.assertIn("const stayedInBot=page==='bot'||page==='today';", app_js)
        self.assertIn("await openSession(run?'task':'candidate',submitted.id,{traceReason:'dispatchNewSessionTask'});", app_js)
        self.assertIn("const stayBot=page==='bot'||page==='today';", app_js)
        self.assertIn("else if (typeof page !== 'undefined' && (page === 'bot' || page === 'today'))", slash_plan_js)
        # Navigation trace ring buffer records programmatic session/native jumps
        self.assertIn("window.__veecoNavTrace=_veecoNavTrace;", app_js)
        self.assertIn("window.__veecoRecordNavTrace?.('nativeNavigateTask'", native_bridge_js)
        # In-app Dynamic Island and macOS Dynamic Island clicks prefer Bot workspace instead of entering Agent workbench
        self.assertIn("async function openTaskInBotWorkspace(", app_js)
        self.assertIn("openTaskInBotWorkspace(resolvedKind,cleanId,{traceReason:'inAppTaskIsland'})", app_js)
        self.assertIn("openTaskInBotWorkspace(resolvedKind, cleanId, { traceReason: 'nativeNavigateTask' })", native_bridge_js)


if __name__ == "__main__":
    unittest.main()
