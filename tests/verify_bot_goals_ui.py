"""Playwright UI & visual verification for Veeco v0.3.0 Goal Progress Tree & Serene v4 Right Panel."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import expect, sync_playwright
from workbench import bot_group, goals_plans, line_context, providers, secretary_prep, smart_routing
from workbench.server import handler, mutate
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-bot-goals-ui-") as td, patch.dict(os.environ, {
        "APLIOT_AGENT_MODE": "local",
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
    }):
        store = Store(td)
        ts = now()
        start_d = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
        due_d1 = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
        due_d2 = (datetime.now() + timedelta(days=18)).strftime("%Y-%m-%d")
        due_d3 = (datetime.now() + timedelta(days=8)).strftime("%Y-%m-%d")

        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-goals-ui"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES('veeco','veeco',0,1)")
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES('vmeg','vmeg-core',0,1)")
            proj_dir = Path(td) / "projects" / "veeco"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "veeco", "root_path": str(proj_dir), "name": "veeco"})

            # Seed Goal 1: Veeco v0.3.0 (3 phases, 7 tasks, 1 external blocker, cross-task deps)
            g1_res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "veeco",
                    "scope": "org",
                    "title": "Veeco v0.3.0 团队协作与目标发布",
                    "start_date": start_d,
                    "due": due_d1,
                    "launch_first": False,
                    "criteria": [{"id": "c1", "text": "核对发布包", "kind": "human"}],
                    "phases": [
                        {"id": "p1", "title": "阶段 1 · 联机底座打通", "date_range": "12/01–12/09"},
                        {"id": "p2", "title": "阶段 2 · 跨人委派与联调", "date_range": "12/08–12/18"},
                        {"id": "p3", "title": "阶段 3 · 体验验收与发版", "date_range": "12/10–12/25"},
                    ],
                    "milestones": [
                        {"id": "t1", "phase_id": "p1", "title": "Org Hub 私网暴露与联机", "owner_type": "agent", "owner_label": "Antigravity", "status": "done", "progress": 100, "due": "12/06", "deps": []},
                        {"id": "t2", "phase_id": "p1", "title": "飞书自建应用审批配置", "owner_type": "external", "owner_label": "林川·飞书", "owner_tone": "warn", "status": "done", "progress": 100, "due": "12/05", "deps": []},
                        {"id": "t3", "phase_id": "p2", "title": "跨人委派状态机与脱敏接口", "owner_type": "agent", "owner_label": "Antigravity", "status": "running", "progress": 65, "due": "12/13", "deps": ["t1"]},
                        {"id": "t4", "phase_id": "p2", "title": "飞书交互卡权限边界确认", "owner_type": "external", "owner_label": "林川·飞书", "owner_tone": "warn", "status": "blocked", "progress": 20, "wait_text": "等回复 18h", "due": "12/11", "deps": ["t2"]},
                        {"id": "t5", "phase_id": "p2", "title": "双机 Org Hub 联调验收", "owner_type": "external", "owner_label": "陈默·Agent", "owner_tone": "accent", "status": "pending", "progress": 0, "due": "12/18", "deps": ["t3", "t4"]},
                        {"id": "t6", "phase_id": "p3", "title": "拍板目标管理轻量化 UI", "owner_type": "me", "owner_label": "我", "status": "done", "progress": 100, "due": "12/12", "deps": []},
                        {"id": "t7", "phase_id": "p3", "title": "全端三态验收与 v0.3.0 发版", "owner_type": "agent", "owner_label": "Antigravity", "status": "pending", "progress": 0, "due": "12/24", "deps": ["t5", "t6"]},
                    ],
                    "pending_approvals": [
                        {
                            "id": "ap_nudge_t4",
                            "kind": "nudge",
                            "node_id": "t4",
                            "title": "待确认 · 催办林川",
                            "target": "林川·飞书",
                            "wait_text": "等 18h",
                            "desc": "「飞书权限确认」阻塞下游 2 项，拟发提醒：",
                            "preview_text": "林川辛苦看下 v0.3.0 飞书权限边界确认单，过完就能启动双机联调，预计 5 分钟～",
                            "channel": "feishu",
                            "status": "pending",
                            "created": ts - 1800,
                            "updated": ts - 1800,
                        }
                    ],
                    "request_id": "ui-seed-g1",
                },
            )
            g1_id = g1_res["id"]

            # Link a live task to node t3 so Task Detail Goal Link Bar & Matter Row Link can be verified
            t3_id = create_candidate(db, {
                "line": "veeco",
                "goal": g1_id,
                "title": "跨人委派状态机与脱敏接口",
                "body": "补齐 delegation 状态机与 team_sanitizer 外发载荷脱敏校验",
                "flow": "build",
                "agent": "codex",
            })
            confirm(db, [{"id": t3_id, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=1, updated=? WHERE id=?", (ts - 40, t3_id))
            smart_routing.save_task_dispatch(db, t3_id, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"})
            # Attach t3_id onto milestone t3
            spec1 = db.execute("SELECT milestones_json FROM goal_specs WHERE goal=?", (g1_id,)).fetchone()
            import json
            ms1 = json.loads(spec1["milestones_json"])
            for m in ms1:
                if m["id"] == "t3":
                    m["task_id"] = t3_id
            db.execute("UPDATE goal_specs SET milestones_json=? WHERE goal=?", (json.dumps(ms1, ensure_ascii=False), g1_id))

            member = bot_group.create_member(db, {"name": "Nova", "line": "vmeg", "shape": "cloud"}, store_root=store.root)
            # Seed Goal 2 (Personal) & Goal 3 (Org)
            mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "个人 AI 知识库与工作流模板整理",
                    "start_date": start_d,
                    "due": due_d2,
                    "launch_first": False,
                    "milestones": [
                        {"id": "p_m1", "phase_id": "p1", "phase_title": "阶段 1 · 归类整理", "title": "梳理核心提示词模板", "owner_type": "me", "owner_label": "我", "status": "done", "progress": 100},
                        {"id": "p_m2", "phase_id": "p2", "phase_title": "阶段 2 · 自动化串联", "title": "搭建周报自动化流水线", "owner_type": "agent", "owner_label": "Antigravity", "status": "running", "progress": 50, "deps": ["p_m1"]},
                    ],
                    "request_id": "ui-seed-g2",
                },
            )
            mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "vmeg",
                    "scope": "org",
                    "owner_bot_id": member["id"],
                    "title": "vmeg-core 实时翻译稳定性至 99.9%",
                    "start_date": start_d,
                    "due": due_d3,
                    "launch_first": False,
                    "milestones": [
                        {"id": "v_m1", "phase_id": "p1", "phase_title": "阶段 1 · 压测诊断", "title": "长时推流内存泄漏定位", "owner_type": "agent", "owner_label": "Codex", "status": "done", "progress": 100},
                        {"id": "v_m2", "phase_id": "p1", "phase_title": "阶段 1 · 压测诊断", "title": "弱网重连队列防堆积", "owner_type": "agent", "owner_label": "Codex", "status": "done", "progress": 100},
                        {"id": "v_m3", "phase_id": "p2", "phase_title": "阶段 2 · 灰度收尾", "title": "线上灰度 72h 监控复盘", "owner_type": "me", "owner_label": "我", "status": "running", "progress": 40, "deps": ["v_m2"]},
                    ],
                    "request_id": "ui-seed-g3",
                },
            )
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}"
            with sync_playwright() as p:
                endpoint = os.getenv("VEECO_TEST_CDP_URL")
                browser = p.chromium.connect_over_cdp(endpoint) if endpoint else p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))

                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-goals-ui", "device": "verify-goals-ui"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                console_errs.clear()
                page_errs.clear()
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector(".bgt-rail-tabs", timeout=10000)

                # Verify goal-linked matter row stays clean single-line (no hanging sub-row) and exposes goal context on hover card
                expect(page.locator(".bgt-row-goal-link")).to_have_count(0)
                expect(page.locator('#botTaskPanel .bot-matter-main[data-tip-goal*="Veeco v0.3.0"]').first).to_be_visible(timeout=5000)

                # Verify zero visible bare <select>
                bare_selects = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('select')).filter(s => !s.classList.contains('sr-only') && !s.closest('.is-custom-picker') && s.offsetParent !== null).length;
                }""")
                assert bare_selects == 0, f"Found {bare_selects} bare <select> elements"

                # A slash command opens a draft. Cancelling it must leave the three seeded goals intact.
                page.fill("#agentInput", "/goal")
                page.locator("#agentSend").click()
                expect(page.locator("#bgtCreateIntentInput")).to_be_visible()
                page.locator('.bgt-icon-close[data-cmd="botgoalclosecreate"]').click()
                page.fill("#agentInput", "/goal 核对桌面安装包")
                page.locator("#agentSend").click()
                expect(page.locator("#bgtCreateIntentInput")).to_be_visible()
                expect(page.locator("#bgtCreateIntentInput")).to_have_value("核对桌面安装包")
                page.locator('.bgt-icon-close[data-cmd="botgoalclosecreate"]').click()
                page.locator('.bgt-rail-tab[data-key="matters"]').click()

                # 1. Right panel Mode A -> Verify `任务` | `专项` tabs & collapsible `个人 / 团队` dimension groups (zero 2nd-layer filter bar)
                matters_tab = page.locator('.bgt-rail-tab[data-key="matters"]')
                expect(matters_tab).to_contain_text("任务")
                goals_tab = page.locator('.bgt-rail-tab[data-key="goals"]')
                expect(goals_tab).to_be_visible()
                expect(goals_tab).to_contain_text("专项")
                expect(goals_tab).to_contain_text("3")
                goals_tab.click()
                expect(page.locator(".bgt-dir-subbar")).to_have_count(0)
                expect(page.locator(".bgt-scope-btn")).to_have_count(0)
                expect(page.locator(".bgt-dir-card")).to_have_count(3)

                # The shared scope picker must update the directory and badge together.
                page.locator('[data-picker-trigger="botV4LinePicker"]').click()
                page.locator('#apPopover [data-cmd="botgroupscope"][data-key="current"]').click()
                expect(page.locator(".bgt-dir-card")).to_have_count(2)
                expect(goals_tab.locator(".bgt-rail-tab-cnt")).to_have_text("2")
                page.locator('#apPopover [data-cmd="botgroupscope"][data-key="all"]').click()
                expect(page.locator(".bgt-dir-card")).to_have_count(3)
                expect(goals_tab.locator(".bgt-rail-tab-cnt")).to_have_text("3")
                page.keyboard.press("Escape")

                personal_grp = page.locator('.bgt-dir-grp[data-goal-scope="personal"]')
                org_grp = page.locator('.bgt-dir-grp[data-goal-scope="org"]')
                expect(personal_grp.locator(".bot-v4-grp-lbl")).to_contain_text("个人")
                expect(personal_grp.locator(".bot-v4-grp-cnt")).to_have_text("1")
                expect(org_grp.locator(".bot-v4-grp-lbl")).to_contain_text("团队")
                expect(org_grp.locator(".bot-v4-grp-cnt")).to_have_text("2")

                # Verify collapsible behavior on `团队` dimension group
                org_toggle = org_grp.locator('[data-cmd="botgoaldirgrptoggle"][data-key="org"]')
                expect(org_toggle).to_have_attribute("aria-expanded", "true")
                org_toggle.click()
                expect(org_toggle).to_have_attribute("aria-expanded", "false")
                expect(page.locator(".bgt-dir-card")).to_have_count(1)
                org_toggle.click()
                expect(org_toggle).to_have_attribute("aria-expanded", "true")
                expect(page.locator(".bgt-dir-card")).to_have_count(3)

                # Verify `+ 新建` on `团队` pre-selects `团队专项`, then close & open from `个人`
                org_grp.locator('[data-cmd="botgoalopencreate"][data-scope="org"]').click()
                expect(page.locator('[data-cmd="botgoalcreatescope"][data-key="org"]')).to_have_class(
                    "bgt-seg-btn is-active"
                )
                page.locator('.bgt-icon-close[data-cmd="botgoalclosecreate"]').click()
                expect(page.locator('[data-bgt-backdrop="create"]')).to_have_count(0)

                # Test Create Initiative Modal copy, pixel-level row alignment, custom date picker & Propose -> Vixi Chat Mini-Tree Proposal Card
                personal_grp.locator('[data-cmd="botgoalopencreate"][data-scope="personal"]').click()
                expect(page.locator('[data-cmd="botgoalcreatescope"][data-key="personal"]')).to_have_class(
                    "bgt-seg-btn is-active"
                )
                expect(page.locator("#bgtCreateIntentInput")).to_be_visible()
                expect(page.locator('[data-bgt-backdrop="create"] .bgt-modal-head h3')).to_have_text("发起专项")
                expect(page.locator('.bgt-modal label[for="bgtCreateIntentInput"]')).to_have_text("专项描述")
                expect(page.locator('[data-cmd="botgoalcreatescope"][data-key="personal"]')).to_have_text("个人专项")
                expect(page.locator('[data-cmd="botgoalcreatescope"][data-key="org"]')).to_have_text("团队专项")
                expect(page.locator('[data-bgt-backdrop="create"] .bgt-modal-hint')).to_have_count(0)
                expect(page.locator('[data-cmd="botgoalproposesubmit"]')).to_have_text("发起专项")
                expect(page.locator('[data-bgt-backdrop="create"] input[type="date"]')).to_have_count(0)
                align_metrics = page.evaluate("""() => {
                    const row = document.querySelector('[data-bgt-backdrop="create"] .bgt-field-row');
                    const fields = Array.from(row.querySelectorAll(':scope > .bgt-field'));
                    const labels = fields.map(f => f.querySelector('label').getBoundingClientRect());
                    const controls = [
                        fields[0].querySelector('.bgt-seg').getBoundingClientRect(),
                        fields[1].querySelector('.ap-picker-btn').getBoundingClientRect(),
                        fields[2].querySelector('.ap-date-btn').getBoundingClientRect(),
                    ];
                    const maxDiff = vals => Math.max(...vals) - Math.min(...vals);
                    const foot = document.querySelector('[data-bgt-backdrop="create"] .bgt-modal-foot').getBoundingClientRect();
                    const acts = document.querySelector('[data-bgt-backdrop="create"] .bgt-modal-acts').getBoundingClientRect();
                    return {
                        labelTopDiff: maxDiff(labels.map(r => r.top)),
                        ctrlTopDiff: maxDiff(controls.map(r => r.top)),
                        ctrlBottomDiff: maxDiff(controls.map(r => r.bottom)),
                        ctrlHeightDiff: maxDiff(controls.map(r => r.height)),
                        actsRightGap: Math.abs(foot.right - acts.right),
                    };
                }""")
                assert align_metrics["labelTopDiff"] <= 1.0, f"Create modal label top misaligned: {align_metrics}"
                assert align_metrics["ctrlTopDiff"] <= 1.0, f"Create modal control top misaligned: {align_metrics}"
                assert align_metrics["ctrlBottomDiff"] <= 1.0, f"Create modal control bottom misaligned: {align_metrics}"
                assert align_metrics["ctrlHeightDiff"] <= 1.0, f"Create modal control height mismatch: {align_metrics}"
                assert align_metrics["actsRightGap"] <= 24.0, f"Create modal footer acts not right-aligned: {align_metrics}"

                # Open custom floating date picker and verify popover geometry + interactions
                date_trigger = page.locator('[data-date-trigger="bgtCreateDueInput"]')
                expect(date_trigger).to_be_visible()
                date_trigger.click()
                dp_pop = page.locator("#apPopover.is-date-picker")
                expect(dp_pop).to_be_visible()
                page.wait_for_timeout(240)
                dp_box = page.evaluate("""() => {
                    const p = document.getElementById('apPopover').getBoundingClientRect();
                    return { left: p.left, top: p.top, right: p.right, bottom: p.bottom, vw: window.innerWidth, vh: window.innerHeight };
                }""")
                assert dp_box["left"] >= 0 and dp_box["right"] <= dp_box["vw"], f"Date popover overflows X: {dp_box}"
                assert dp_box["top"] >= 0 and dp_box["bottom"] <= dp_box["vh"], f"Date popover overflows Y: {dp_box}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "goal-datepicker-dark.png"))
                # Toggle 12-month view and pick a month, then select a quick preset
                dp_pop.locator('[data-dp-act="toggle-mode"]').click()
                expect(dp_pop.locator(".ap-dp-month")).to_have_count(12)
                dp_pop.locator('.ap-dp-month').first.click()
                expect(dp_pop.locator(".ap-dp-day")).to_have_count(42)
                dp_pop.locator('.ap-dp-preset').nth(2).click()
                expect(dp_pop).to_have_count(0)
                chosen_due = page.locator("#bgtCreateDueInput").input_value()
                assert len(chosen_due) == 10 and chosen_due.count("-") == 2, f"Invalid chosen due date: {chosen_due}"
                expect(date_trigger).to_contain_text(chosen_due)
                # Re-open in light mode to capture light theme screenshot & test clear button
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); }")
                page.wait_for_timeout(220)
                date_trigger.click()
                expect(dp_pop).to_be_visible()
                page.wait_for_timeout(240)
                if out_dir:
                    page.screenshot(path=str(out_dir / "goal-datepicker-light.png"))
                dp_pop.locator('[data-dp-act="clear"]').click()
                expect(dp_pop).to_have_count(0)
                assert page.locator("#bgtCreateDueInput").input_value() == ""
                expect(date_trigger).to_contain_text("选择日期")
                # Pick a date again in dark/codex mode before submitting
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); }")
                page.wait_for_timeout(160)
                date_trigger.click()
                dp_pop.locator('[data-dp-act="today"]').click()
                expect(dp_pop).to_have_count(0)
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-create-modal-dark.png"))
                # Verify selecting a project line in richPicker persists across deferred render / background poll
                page.locator('[data-picker-trigger="bgtCreateLinePicker"]').click()
                expect(page.locator('#apPopover')).to_be_visible()
                page.locator('#apPopover .ap-popover-opt[data-value="veeco"]').click()
                expect(page.locator('#apPopover')).to_have_count(0)
                page.evaluate("() => { render({ quietPoll: true, afterInteraction: true }); render(); }")
                assert page.locator("#bgtCreateLinePicker").input_value() == "veeco", page.locator("#bgtCreateLinePicker").input_value()
                expect(page.locator('[data-picker-trigger="bgtCreateLinePicker"] .ap-picker-label')).to_have_text("veeco")
                page.locator('[data-picker-trigger="bgtCreateLinePicker"]').click()
                page.locator('#apPopover .ap-popover-opt[data-value="personal"]').click()
                assert page.locator("#bgtCreateLinePicker").input_value() == "personal"

                page.fill("#bgtCreateIntentInput", "打造团队飞书审批联动与自动周报发布目标")
                page.locator('[data-cmd="botgoalproposesubmit"]').click()
                expect(page.locator('[data-bgt-backdrop="create"]')).to_have_count(0, timeout=3000)
                expect(page.locator(".bgt-coplan-empty")).to_be_visible(timeout=5000)
                assert page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('#botTaskPanel select, #bgtTreeViewport select')).filter(s => !s.classList.contains('sr-only') && !s.closest('.is-custom-picker') && s.offsetParent !== null).length;
                }""") == 0
                # The shared auto-growing textarea uses CSSOM to hide its empty scrollbar.
                expect(page.locator('#botTaskPanel [style]:not(#agentInput), #bgtTreeViewport [style]')).to_have_count(0)
                assert page.locator('#agentInput').evaluate("el=>[...el.style].every(k=>k==='overflow-y' && el.style.overflowY==='hidden')")
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-4a-coplan-empty-dark.png"))

                # Draft structured plan from co-planning chat, then test node edit modal + finalize
                page.locator('.bgt-coplan-empty [data-cmd="botgoaldraftplan"]').click()
                expect(page.locator("#bgtTreeBoard")).to_be_visible(timeout=5000)
                expect(page.locator(".bgt-plan-banner")).to_be_visible(timeout=5000)
                expect(page.locator(".bgt-node-task").first).to_be_visible(timeout=5000)
                assert page.locator(".bgt-node-task").count() >= 2, "Expected >=2 drafted nodes"
                page.wait_for_timeout(350)
                drafted_paths = page.locator("#bgtTreeSvg path").count()
                assert drafted_paths >= 3, f"Expected >=3 SVG edges in drafted tree, got {drafted_paths}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-4-chat-directory-mini-tree.png"))

                page.locator(".bgt-node-task").first.click()
                expect(page.locator('#bgtRpNodeView [data-cmd="botgoaleditnodeopen"]')).to_be_visible()
                page.locator('#bgtRpNodeView [data-cmd="botgoaleditnodeopen"]').click()
                expect(page.locator('[data-bgt-backdrop="addnode"]')).to_be_visible()
                expect(page.locator('[data-bgt-backdrop="addnode"] .bgt-dep-chips')).to_be_visible()
                assert page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('[data-bgt-backdrop="addnode"] select')).filter(s => !s.classList.contains('sr-only') && !s.closest('.is-custom-picker') && s.offsetParent !== null).length;
                }""") == 0
                expect(page.locator('[data-bgt-backdrop="addnode"] [style]')).to_have_count(0)
                page.fill("#bgtAddNodeBodyInput", "补充交付格式与风险排查步骤")
                page.locator('[data-cmd="botgoaladdnodesubmit"]').click()
                expect(page.locator('[data-bgt-backdrop="addnode"]')).to_have_count(0, timeout=5000)
                expect(page.locator(".bgt-ins-body")).to_contain_text("补充交付格式与风险排查步骤")

                page.locator('[data-cmd="botgoalact"][data-act="finalize"]').click()
                expect(page.locator(".bgt-plan-banner")).to_have_count(0, timeout=5000)
                page.locator('[data-cmd="botgoalback"]:visible').first.click()
                expect(page.locator(f'.bgt-dir-card[data-key="{g1_id}"]')).to_be_visible(timeout=5000)

                # 2. Click Goal 1 -> Center Goal Progress Tree + Right Panel Mode B (Serene `推进` tab)
                page.locator(f'.bgt-dir-card[data-key="{g1_id}"]').click()
                if page.locator('.gj-shell').count():
                    if page.locator('.gchat-more:visible').count():
                        page.locator('.gchat-more:visible').click()
                    page.locator('[data-act="tree"]:visible').first.click()
                expect(page.locator("#bgtTreeBoard")).to_be_visible()
                expect(page.locator(".bgt-node-root")).to_be_visible()
                expect(page.locator(".bgt-node-branch")).to_have_count(3)
                expect(page.locator(".bgt-node-task")).to_have_count(7)
                page.locator('[data-act="overview"]:visible').first.click()
                expect(page.locator(".bgt-v4-approval")).to_have_count(1)
                expect(page.locator(".bgt-risk-strip")).to_be_visible()
                page.wait_for_timeout(350)
                tree_paths = page.locator("#bgtTreeSvg path").count()
                assert tree_paths >= 10, f"Expected >=10 SVG edges in full tree, got {tree_paths}"

                page.locator('.bgt-rp-tab[data-key="criteria"]').click()
                assert page.locator(".bgt-rp-head").evaluate("""head => head.scrollWidth <= head.clientWidth &&
                    [...head.querySelectorAll('button > span:first-child')].every(label => label.offsetHeight <= 20)"""), "Goal tabs must fit on one line"
                expect(page.locator('.bgt-crit-text')).to_have_text("核对发布包")
                expect(page.locator('[data-cmd="botgoalcritpass"]')).to_be_visible()
                expect(page.locator('[data-cmd="botgoalcritreject"]')).to_be_visible()
                if out_dir:
                    page.screenshot(path=str(out_dir / "goals-criteria-dark.png"))
                page.locator('.bgt-rp-tab[data-key="feed"]').click()

                # Verify crisp SVG icons & pixel centering (zero raw Unicode triangle/arrow specks)
                icon_metrics = page.evaluate("""() => {
                    const sw = document.querySelector('.bgt-switch-trigger');
                    const swSvg = sw?.querySelector('.bgt-switch-caret svg.bgt-chev-down-svg');
                    const brSvgs = document.querySelectorAll('.bgt-branch-toggle svg.bgt-chev-down-svg');
                    const moreSvg = document.querySelector('.bgt-more-btn svg.bgt-more-svg');
                    const backSvg = document.querySelector('.bgt-head-back svg.bgt-back-svg');
                    const sendBtn = document.querySelector('#agentSend');
                    const sendSvg = sendBtn?.querySelector('svg');
                    const sb = sendBtn?.getBoundingClientRect();
                    const ss = sendSvg?.getBoundingClientRect();
                    const rawTriangles = ['▾', '▸', '▴', '◂'].some(ch => (document.getElementById('botTaskPanel')?.textContent || '').includes(ch) || (document.getElementById('bgtTreeViewport')?.textContent || '').includes(ch));
                    return {
                        hasSwitchSvg: Boolean(swSvg && swSvg.getBoundingClientRect().width >= 10),
                        branchSvgCount: brSvgs.length,
                        hasMoreSvg: Boolean(moreSvg && moreSvg.getBoundingClientRect().width >= 12),
                        hasBackSvg: Boolean(backSvg && backSvg.getBoundingClientRect().width >= 11),
                        sendDx: (sb && ss) ? Math.abs((sb.left + sb.width / 2) - (ss.left + ss.width / 2)) : 99,
                        sendDy: (sb && ss) ? Math.abs((sb.top + sb.height / 2) - (ss.top + ss.height / 2)) : 99,
                        rawTriangles,
                    };
                }""")
                assert icon_metrics["hasSwitchSvg"], f"Missing SVG chevron on Goal Switcher: {icon_metrics}"
                assert icon_metrics["branchSvgCount"] == 3, f"Expected 3 branch SVG chevrons: {icon_metrics}"
                assert icon_metrics["hasMoreSvg"] and icon_metrics["hasBackSvg"], f"Missing topbar SVG icons: {icon_metrics}"
                assert icon_metrics["sendDx"] <= 1.0 and icon_metrics["sendDy"] <= 1.0, f"Send button SVG off-center: {icon_metrics}"
                assert not icon_metrics["rawTriangles"], f"Found leftover raw Unicode triangle characters: {icon_metrics}"

                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-1-tree-vixi-dark.png"))

                # Verify Goal Switcher open rotation & active checkmark, plus branch collapse rotation
                sw_btn = page.locator(".bgt-switch-trigger")
                sw_btn.click()
                expect(page.locator("#bgtGoalPopover")).to_be_visible()
                expect(sw_btn).to_have_attribute("aria-expanded", "true")
                expect(page.locator("#bgtGoalPopover .bgt-pop-item.is-active .bgt-pop-item-chk svg.bgt-chk-svg")).to_be_visible()
                page.wait_for_timeout(240)
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-1b-switcher-open-dark.png"))
                sw_btn.click()
                expect(page.locator("#bgtGoalPopover")).to_have_count(0)

                first_branch = page.locator(".bgt-node-branch").first
                first_branch.click()
                expect(first_branch.locator(".bgt-branch-toggle.is-collapsed")).to_be_visible()
                first_branch.click()
                expect(first_branch.locator(".bgt-branch-toggle.is-collapsed")).to_have_count(0)

                # 3. Click blocked node t4 -> Right Panel switches cleanly to `节点` tab
                page.locator('#bgt-node-t4').click()
                expect(page.locator("#bgtRpNodeView")).to_be_visible()
                expect(page.locator(".bgt-ins-title")).to_have_text("飞书交互卡权限边界确认")
                expect(page.locator(".bgt-ins-nudge-link")).to_be_visible()
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-2-tree-node-dark.png"))

                # 4. Switch to Light Mode + `按执行方树` + `推进` tab
                page.locator('.bgt-rp-tab[data-key="feed"]').click()
                page.locator('[data-cmd="botgoalgroupby"][data-key="owner"]').click()
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); }")
                page.wait_for_timeout(350)
                expect(page.locator(".bgt-node-branch")).to_have_count(3)
                expect(page.locator(".bgt-node-task")).to_have_count(7)
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-3-tree-owner-light.png"))

                # Back to dark & phase tree for interaction verification
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); }")
                page.locator('[data-cmd="botgoalgroupby"][data-key="phase"]').click()
                page.wait_for_timeout(200)

                # 5. Test one-click approval confirm & PM chat add-node
                page.locator('[data-cmd="botgoalapproval"][data-op="confirm"]').click()
                expect(page.locator(".bgt-v4-approval")).to_have_count(0, timeout=5000)
                expect(page.locator(".bgt-rp-tab-count")).to_have_count(0)

                page.fill("#agentInput", "加一个任务：补充上线前压测回归")
                page.locator('#agentSend').click()
                expect(page.locator(".bgt-node-task")).to_have_count(8, timeout=5000)

                # 6. Open linked task t3 -> Verify 38px Goal Link Bar
                page.locator("#bgt-node-t3").click()
                expect(page.locator('#bgtRpNodeView [data-cmd="botopentaskdetail"]')).to_be_visible()
                page.locator('#bgtRpNodeView [data-cmd="botopentaskdetail"]').click()
                expect(page.locator(".bgt-goal-link-bar")).to_be_visible(timeout=6000)
                expect(page.locator(".bgt-goal-link-bar")).to_contain_text("Veeco v0.3.0 团队协作与目标发布")
                page.wait_for_timeout(250)
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-5-task-goal-link-bar.png"))

                # Click `查看目标 ↗` in Goal Link Bar -> jumps right back to Goal Progress Tree!
                page.locator(".bgt-gl-open-btn").click()
                expect(page.locator("#bgtTreeBoard")).to_be_visible(timeout=5000)

                # 7. Mobile 390x844 check
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(350)
                expect(page.locator("#bgtTreeBoard")).to_be_visible()
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 2, f"Mobile horizontal overflow detected: {overflow}px"
                if out_dir:
                    page.screenshot(path=str(out_dir / "impl-6-mobile-390.png"))

                assert not page_errs, f"Uncaught page errors: {page_errs}"
                assert not console_errs, f"Console errors: {console_errs}"
                ctx.close()
                if not endpoint:
                    browser.close()
        finally:
            httpd.shutdown()


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    run_verify(out)
    print("verify_bot_goals_ui: PASS")
