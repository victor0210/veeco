"""Playwright E2E & visual verification for Secretary right-panel «已完成» muted section & manual/auto verify tags."""
from __future__ import annotations

import os
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import agent_core, bot_hub, providers, secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None, *, verify_first: bool = False) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
    }):
        store = Store(folder)
        stamp = now()
        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-completed-ui"), stamp + 900))

            # 1. Strict pending verify task (explicit verify -> stays in 待处理 -> 验收 even after passive session view)
            t_verify = create_candidate(db, {"line": "personal", "title": "修复秘书右栏待验收自动归档问题", "body": "分离已读与验收，做完等我验收", "agent": "codex"})
            confirm(db, [{"id": t_verify, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 60, t_verify))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_verify, "已将已读与手动验收解耦，补齐单元测试。", "", stamp - 60))

            # 2. Second strict pending verify task (pending manual verification -> manually accept in UI)
            t_manual = create_candidate(db, {"line": "personal", "title": "补齐移动端验收按钮透传参数", "body": "传递 verify=true", "agent": "codex"})
            confirm(db, [{"id": t_manual, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 120, t_manual))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_manual, "移动端交付验收按钮已透传 verify=true，iPhone 弹窗仍待真机实测。", "", stamp - 120))

            # 2b. Routine fresh local UI task -> lands in «近期完成» (默许通过), NOT inflating 待处理 badge!
            t_recent = create_candidate(db, {"line": "personal", "title": "微调右栏近期完成分割线间距", "body": "调整 CSS 间距", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_recent, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 90, t_recent))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_recent, "已微调右栏间距并通过自检。", "", stamp - 90))

            # 2c. Pure Q&A (<24h) -> ALSO stays in «近期完成» buffer (问答直出) until archived or >20/24h
            t_qa = create_candidate(db, {"line": "personal", "title": "如何判断是不是单任务的呢？", "body": "解释单任务与多阶段 DAG 区别", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_qa, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 150, t_qa))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_qa, "依据关联节点数量与阶段数判定。", "", stamp - 150))

            # 3. Already smart-verified task (secretary_auto -> 智能验收)
            t_auto = create_candidate(db, {"line": "personal", "title": "核对每日构建依赖安全基线", "body": "生产环境自动巡检", "agent": "codex"})
            confirm(db, [{"id": t_auto, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 300, t_auto))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_auto, "0 高危依赖，巡检全部通过。", "", stamp - 300))

            # 4. Already manually verified historical task
            t_done_old = create_candidate(db, {"line": "personal", "title": "优化桌面端标题栏居中对齐", "body": "做完等我验收", "agent": "codex"})
            confirm(db, [{"id": t_done_old, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 600, t_done_old))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_done_old, "标题栏居中已验收。", "", stamp - 600))

            # 5. Active running task
            t_run = create_candidate(db, {"line": "personal", "title": "联调右栏已完成折叠区视觉细节", "body": "亮暗多皮肤验证", "agent": "codex"})
            confirm(db, [{"id": t_run, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (stamp - 15, t_run))

            # 6. Second workline (`vmeg-core`) with NO active matters + historical completed tasks across 今天 / 昨天 / 更早 + pure chat thread
            import datetime as _dt
            _now_local = _dt.datetime.now()
            _today_start = int(_dt.datetime(_now_local.year, _now_local.month, _now_local.day).timestamp())
            ts_vmeg_today = max(_today_start + 5, stamp - 60)
            ts_vmeg_yday = _today_start - 12 * 3600
            ts_vmeg_old = _today_start - 3 * 86400

            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
            t_vmeg_today = create_candidate(db, {"line": "vmeg-core", "title": "移除本地 backup 冗余选项并支持多语言勾选", "body": "调整 live translation 语言选择", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_vmeg_today, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_vmeg_today, t_vmeg_today))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_vmeg_today, "已清理本地 backup 并放开多语言勾选。", "", ts_vmeg_today))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{t_vmeg_today}", str(ts_vmeg_today)))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{t_vmeg_today}", "direct_qa"))

            t_vmeg_yday = create_candidate(db, {"line": "vmeg-core", "title": "补齐语言国旗图标匹配资源", "body": "检查缺失的国旗 SVG", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_vmeg_yday, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_vmeg_yday, t_vmeg_yday))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_vmeg_yday, "已补全 18 种语言国旗映射。", "", ts_vmeg_yday))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{t_vmeg_yday}", str(ts_vmeg_yday)))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{t_vmeg_yday}", "implicit_pass"))

            t_vmeg_old = create_candidate(db, {"line": "vmeg-core", "title": "韩国用户年包白名单配置核对", "body": "仅开放前两档年包", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_vmeg_old, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_vmeg_old, t_vmeg_old))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_vmeg_old, "白名单规则已核对并生效。", "", ts_vmeg_old))

            # Pure chat thread on vmeg-core (must NOT leak into completed task history)
            agent_core.create_thread(db, line="vmeg-core", title="纯闲聊会话不进历史", store_root=store.root, include_briefing=False)

            bot_hub.record_task_in_bot_thread(db, task_id=t_verify, target_line="personal", confirmed=True, user_text="修复待验收问题", store_root=store.root)
            bot_hub.record_task_in_bot_thread(db, task_id=t_run, target_line="personal", confirmed=True, user_text="联调右栏已完成折叠区", store_root=store.root)
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

            m_auto = secretary_store.find_matter_by_link(db, "task", t_auto)
            m_old = secretary_store.find_matter_by_link(db, "task", t_done_old)
            assert m_auto and m_old
            secretary_prep.auto_verify_matter(db, m_auto["id"], expected_revision=m_auto["revision"])
            secretary_prep.execute_matter_action(db, m_old["id"], {"action": "accept", "revision": m_old["revision"], "verify_source": "manual"})

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-completed-ui", "device": "verify-completed"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")

                # 1. Verify Tier A layout: unified view shows counts.todo == 2 (strict verify only, NOT counting recent_done!), «近期完成» has 4 (two strict, routine and Q&A), bottom «已完成» collapsed by default
                expect(page.locator(".bot-rp-proj-strip")).to_have_count(0)
                expect(page.locator(".bot-v4-subpills")).to_have_count(0)
                expect(page.locator(".bot-v4-tabs")).to_have_count(0)
                assert page.evaluate("() => Number(botState.workspace?.counts?.todo || 0) === 2"), "Strict todo count must be 2 (excluding recent_done)"
                verify_grp = page.locator('[data-bot-key="grp:verify"]')
                expect(verify_grp.locator('[data-action="accept"]')).to_have_count(2)
                recent_grp = page.locator('[data-bot-key="grp:recent_done"]')
                expect(recent_grp).to_be_visible()
                expect(recent_grp.locator(".bot-row-quick-verify")).to_have_count(4)
                assert recent_grp.locator(".bot-row-quick-verify").evaluate_all(
                    "els => els.map(el => el.dataset.action)"
                ) == ["accept", "accept", "archive", "archive"]
                expect(recent_grp.locator(".bot-v4-grp-head.is-recent-done")).to_be_visible()
                expect(recent_grp.locator(".bot-grp-sub-hint.is-unread")).to_have_text("2 未读")
                expect(recent_grp.locator(".bot-v4-grp-cnt")).to_have_text("4")
                expect(recent_grp.locator(".bot-matter-row.is-recent-done-row .bot-row-ok-dot")).to_have_count(2)
                expect(recent_grp.locator(".bot-matter-row.is-recent-done-row.is-seen-row")).to_have_count(0)
                if verify_first:
                    recent_grp.get_by_role("button", name="全部验收").click()
                    expect(recent_grp.locator('[data-action="accept"]')).to_have_count(0)
                    expect(recent_grp.locator('[data-action="archive"]')).to_have_count(2)
                    expect(recent_grp.get_by_role("button", name="全部归档")).to_be_visible()
                    expect(recent_grp.locator(".bot-v4-grp-cnt")).to_have_text("2")
                    with store.read() as db:
                        for tid in (t_verify, t_manual):
                            assert secretary_store.find_matter_by_link(db, "task", tid)["bucket"] == "archived"
                        for tid in (t_recent, t_qa):
                            assert secretary_store.find_matter_by_link(db, "task", tid)["sub_bucket"] == "recent_done"
                    browser.close()
                    return
                expect(page.locator(".bot-v4-quick-filters")).to_have_count(0)
                expect(page.locator(".bot-v4-filter-bar")).to_have_count(0)
                comp_grp = page.locator('[data-bot-key="grp:completed"]')
                expect(comp_grp).to_be_visible()
                comp_toggle = comp_grp.locator('[data-cmd="bottogglecompleted"]')
                expect(comp_toggle).to_have_text("已完成")
                # «已完成» starts collapsed by default so completed history does not crowd the rail
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("5")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(0)
                if out_dir:
                    page.screenshot(path=out_dir / "tier-a-recent-done-dark.png")
                    page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                    page.wait_for_timeout(120)
                    page.screenshot(path=out_dir / "tier-a-recent-done-light.png")
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); botState.mobileRailOpen = true; render(); }")
                    page.wait_for_timeout(120)
                    page.screenshot(path=out_dir / "tier-a-recent-done-mobile.png")
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.evaluate("() => { botState.mobileRailOpen = false; render(); }")
                    page.wait_for_timeout(120)

                # 1a. Collapse «近期完成», reload page, and verify both collapsed states persist across reload
                verify_toggle = recent_grp.locator('[data-cmd="bottogglegrp"]')
                expect(verify_toggle).to_have_attribute("aria-expanded", "true")
                verify_toggle.click()
                expect(verify_toggle).to_have_attribute("aria-expanded", "false")
                expect(verify_toggle).to_contain_text("2 项待验收")
                expect(verify_grp.locator(".bot-matter-row")).to_have_count(0)
                page.reload(wait_until="networkidle")
                page.wait_for_function("() => Boolean(data) && typeof botState !== 'undefined'")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.loaded")
                expect(verify_toggle).to_have_attribute("aria-expanded", "false")
                expect(verify_toggle).to_contain_text("2 项待验收")
                expect(verify_grp.locator(".bot-matter-row")).to_have_count(0)
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(0)
                # Re-expand «近期完成» and verify expanded state persists too
                verify_toggle.click()
                expect(verify_toggle).to_have_attribute("aria-expanded", "true")
                expect(verify_grp.locator(".bot-matter-row")).to_have_count(2)

                # 1b. Filter menu option for «近期完成» filters cleanly and resets to all
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                fpop = page.locator("#apPopover.bot-v4-filter-pop")
                expect(fpop).to_be_visible()
                recent_opt = fpop.locator('.ap-popover-opt.tone-ok[data-filter-tab="todo"][data-filter-sub="recent_done"]')
                expect(recent_opt).to_be_visible()
                expect(recent_opt.locator(".ap-opt-badge")).to_have_text("2")
                if out_dir:
                    page.wait_for_timeout(180)
                    page.screenshot(path=out_dir / "tier-a-filter-popover-dark.png")
                recent_opt.click()
                expect(page.locator(".bot-v4-filter-bar")).to_have_count(0)
                expect(page.locator("#botTaskPanel .bot-v4-filter-btn")).to_have_attribute("data-active-filter", "近期完成")
                expect(recent_grp.locator(".bot-matter-row.is-recent-done-row")).to_have_count(2)
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="all"][data-filter-sub="all"]').click()
                expect(page.locator(".bot-v4-filter-bar")).to_have_count(0)
                expect(page.locator("#botTaskPanel .bot-v4-filter-btn .bot-tool-dot")).to_have_count(0)

                # 2. Passive session view on strict verify task must NOT clear 待验收
                page.evaluate(f"() => openSession('task', '{t_verify}')")
                page.wait_for_function(f"() => page === 'session' && sessionTarget?.id === '{t_verify}'")
                page.wait_for_timeout(350)
                page.evaluate("() => command('page', 'bot')")
                page.wait_for_function("() => page === 'bot'")
                page.evaluate("() => loadBotWorkspace(true)")
                page.wait_for_timeout(200)
                expect(verify_grp.locator('[data-action="accept"]')).to_have_count(2)
                expect(recent_grp.locator(".bot-v4-grp-cnt")).to_have_text("4")

                # 2b. Passive session view on routine recent_done task consumes unread dot (`is-seen-row`) WITHOUT evicting from «近期完成»;
                # AND even after ALL items in «近期完成» are viewed (`0 未读`, still un-checked-off), the group container keeps its green highlight!
                page.evaluate(f"() => openSession('task', '{t_recent}')")
                page.wait_for_function(f"() => page === 'session' && sessionTarget?.id === '{t_recent}'")
                page.wait_for_timeout(350)
                page.evaluate("() => command('page', 'bot')")
                page.wait_for_function("() => page === 'bot'")
                page.evaluate("() => loadBotWorkspace(true)")
                page.wait_for_timeout(200)
                expect(recent_grp.locator(".bot-v4-grp-cnt")).to_have_text("4")
                expect(recent_grp.locator(".bot-grp-sub-hint.is-unread")).to_have_text("1 未读")
                expect(recent_grp.locator(".bot-matter-row.is-recent-done-row.is-seen-row")).to_have_count(1)
                expect(recent_grp.locator(".bot-row-ok-dot.is-seen")).to_have_count(1)
                if out_dir:
                    page.screenshot(path=out_dir / "tier-a-recent-done-seen-dark.png")

                # View the 2nd item (`t_qa`) too so `recentUnreadCnt === 0`, while both remain un-checked-off in «近期完成»
                page.evaluate(f"() => openSession('task', '{t_qa}')")
                page.wait_for_function(f"() => page === 'session' && sessionTarget?.id === '{t_qa}'")
                page.wait_for_timeout(350)
                page.evaluate("() => command('page', 'bot')")
                page.wait_for_function("() => page === 'bot'")
                page.evaluate("() => loadBotWorkspace(true)")
                page.wait_for_timeout(200)
                expect(recent_grp).to_have_class(re.compile(r"\bhas-pending-recent\b"))
                expect(recent_grp.locator(".bot-grp-sub-hint.is-unread")).to_have_count(0)
                expect(recent_grp.locator(".bot-matter-row.is-recent-done-row.is-seen-row")).to_have_count(2)
                all_seen_bg = recent_grp.evaluate("el => getComputedStyle(el).backgroundColor")
                assert all_seen_bg not in ("rgba(0, 0, 0, 0)", "transparent"), f"Expected green card highlight when pending items remain, got {all_seen_bg}"
                if out_dir:
                    page.screenshot(path=out_dir / "tier-a-recent-done-all-seen-green-dark.png")
                    page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                    page.wait_for_timeout(120)
                    light_all_seen_bg = recent_grp.evaluate("el => getComputedStyle(el).backgroundColor")
                    assert light_all_seen_bg not in ("rgba(0, 0, 0, 0)", "transparent"), f"Expected light green card highlight, got {light_all_seen_bg}"
                    page.screenshot(path=out_dir / "tier-a-recent-done-all-seen-green-light.png")
                    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                    page.wait_for_timeout(120)

                # 2c. Active-selection fallback: selecting an older archived task while «已完成» is collapsed surfaces it in «近期完成»
                page.evaluate(f"() => loadBotMatterDetail('{m_auto['id']}', '', false)")
                page.wait_for_function(f"() => botState.selectedMatterId === '{m_auto['id']}'")
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                expect(recent_grp.locator(".bot-matter-row.is-fallback-active.is-active")).to_have_count(1)

                # Archive both routine rows; both strict rows must remain actionable.
                recent_grp.locator('[data-cmd="botackallrecent"]').click()
                page.wait_for_function("() => Number(botState.workspace?.counts?.todo_recent_done || 0) === 0")
                page.evaluate(f"() => loadBotMatterDetail('{m_auto['id']}', '', false)")
                page.wait_for_function(f"() => botState.selectedMatterId === '{m_auto['id']}'")
                expect(verify_grp.locator('[data-action="accept"]')).to_have_count(2)
                expect(recent_grp.locator('[data-cmd="botackallrecent"]')).to_have_count(0)
                page.evaluate("() => handleBotCommand('botnewchat')")
                expect(recent_grp.locator(".bot-matter-row")).to_have_count(2)
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("7")

                # 3. Click pending verify item and manually click «验收通过并归档» -> moves into «已完成» with 手动验收
                page.locator('.bot-matter-row', has_text="补齐移动端验收按钮透传参数").click()
                page.wait_for_function("() => Boolean(botState.activeDetail?.matter)")
                page.locator('[data-cmd="botmatteract"][data-action="accept"]').click()
                expect(verify_grp.locator('[data-action="accept"]')).to_have_count(1)
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("8")

                # 4. Expand «已完成» (default collapsed), verify buckets/tags, persist across reload, and collapse back across reload
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(0)
                comp_toggle.click()
                expect(comp_toggle).to_have_attribute("aria-expanded", "true")
                expect(comp_grp.locator('[data-time-bucket="today"] .bot-completed-bucket-head')).to_have_text("今天")
                expect(comp_grp.locator('[data-time-bucket="yesterday"] .bot-completed-bucket-head')).to_have_text("昨天")
                expect(comp_grp.locator('[data-time-bucket="earlier"] .bot-completed-bucket-head')).to_have_text("更早")
                expect(comp_grp).not_to_contain_text("纯闲聊会话不进历史")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(8)
                expect(comp_grp.locator(".bot-verify-tag")).to_have_count(0)
                assert comp_grp.locator(".bot-row-proj").evaluate_all(
                    "els => els.length > 0 && els.every(el => getComputedStyle(el).display === 'none')"
                )
                first_comp_row = comp_grp.locator(".bot-matter-row.is-completed-row").first
                first_comp_row.hover()
                page.wait_for_timeout(120)
                assert first_comp_row.evaluate(
                    """row => {
                        const proj = row.querySelector('.bot-row-proj');
                        const meta = row.querySelector('.bot-row-meta');
                        return Boolean(proj && getComputedStyle(proj).display !== 'none' && proj.getBoundingClientRect().width > 0)
                            && (!meta || getComputedStyle(meta).display === 'none');
                    }"""
                )
                page.mouse.move(0, 0)
                page.wait_for_timeout(80)
                completed_statuses = comp_grp.locator(".bot-matter-row.is-completed-row .bot-matter-main").evaluate_all(
                    "els => els.map(el => el.dataset.tipStatus || '')"
                )
                assert any(s == "已完成 · 智能验收" for s in completed_statuses), completed_statuses
                assert any(s == "已完成 · 默许通过" for s in completed_statuses), completed_statuses
                assert any(s == "已完成 · 问答直出" for s in completed_statuses), completed_statuses
                assert any(s == "已完成 · 手动验收" for s in completed_statuses), completed_statuses
                # Remaining pending verify item must also surface manual verify action button
                expect(page.locator('[data-cmd="botmatteract"][data-action="accept"]')).to_be_visible()
                # Reload while expanded -> stays expanded
                page.reload(wait_until="networkidle")
                page.wait_for_function("() => Boolean(data) && typeof botState !== 'undefined'")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.loaded")
                expect(comp_toggle).to_have_attribute("aria-expanded", "true")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(8)
                # Collapse -> reload -> stays collapsed; then re-expand for timeline & detail checks
                comp_toggle.click()
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                page.reload(wait_until="networkidle")
                page.wait_for_function("() => Boolean(data) && typeof botState !== 'undefined'")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.loaded")
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(0)
                comp_toggle.click()
                expect(comp_toggle).to_have_attribute("aria-expanded", "true")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(8)
                page.wait_for_timeout(200)

                if out_dir:
                    page.screenshot(path=out_dir / "completed-dark-expanded.png")

                # 4b. Switch to single workline (`vmeg-core`) with 0 active items -> compact empty hint + expanded 今天/昨天/更早 timeline
                page.evaluate("() => { const s = document.getElementById('botV4LinePicker'); s.value = 'vmeg-core'; s.dispatchEvent(new Event('change')); }")
                page.wait_for_function("() => botState.workspace?.line === 'vmeg-core'")
                expect(page.locator(".bot-v4-empty-list.is-compact")).to_be_visible()
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("3")
                expect(comp_grp.locator('[data-time-bucket="today"] .bot-matter-row.is-completed-row')).to_have_count(1)
                expect(comp_grp.locator('[data-time-bucket="yesterday"] .bot-matter-row.is-completed-row')).to_have_count(1)
                expect(comp_grp.locator('[data-time-bucket="earlier"] .bot-matter-row.is-completed-row')).to_have_count(1)
                expect(comp_grp).not_to_contain_text("纯闲聊会话不进历史")
                if out_dir:
                    page.screenshot(path=out_dir / "completed-single-line-dark.png")
                # Switch back to all lines
                page.evaluate("() => { const s = document.getElementById('botV4LinePicker'); s.value = ''; s.dispatchEvent(new Event('change')); }")
                page.wait_for_function("() => botState.workspace?.line === ''")

                # 5. Click smart-verified item inside «已完成» -> renders full delivery view with badge & 移回待验收
                comp_grp.locator(".bot-matter-row.is-completed-row", has_text="核对每日构建依赖安全基线").click()
                page.wait_for_function("() => botState.activeDetail?.matter?.bucket === 'archived'")
                expect(page.locator(".bot-v4-main")).to_contain_text("0 高危依赖，巡检全部通过")
                expect(page.locator('[data-cmd="botmatteract"][data-action="reopen_verify"]')).to_be_visible()
                expect(page.locator(".tb-crumb .bot-verify-tag.is-auto, .bot-v4-topbar .bot-verify-tag.is-auto").first).to_have_text("智能验收")

                if out_dir:
                    page.screenshot(path=out_dir / "completed-dark-detail.png")

                # 5b. Open Bot Habits in Settings -> switch to Global Rules tab -> verify Verify Policy richPickers render cleanly with zero bare <select>
                page.locator("#settingsTriggerBtn").click()
                page.locator('#apSettingsQuickMenu [data-cmd="botopenrules"]').click()
                page.locator('[data-cmd="botrulestab"][data-key="global"]').click()
                expect(page.locator(".bot-verify-policy-row")).to_be_visible()
                expect(page.locator(".bot-verify-policy-row .ap-picker-btn")).to_have_count(2)
                assert page.locator(".bot-verify-policy-row select").evaluate_all("els => els.every(el => Boolean(el.closest('.is-custom-picker')))")
                if out_dir:
                    page.screenshot(path=out_dir / "rules-verify-policy-dark.png")
                page.locator('[data-cmd="botselectmatter"]').first.click()
                page.wait_for_timeout(120)

                # 6. Light theme & Mobile 390x844 visual checks
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                page.wait_for_timeout(120)
                if out_dir:
                    page.screenshot(path=out_dir / "completed-light.png")

                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); botState.mobileRailOpen = true; render(); }")
                page.wait_for_timeout(120)
                expect(page.locator('[data-bot-key="grp:completed"]')).to_be_visible()
                if out_dir:
                    page.screenshot(path=out_dir / "completed-mobile.png")

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()



if __name__ == "__main__":
    out = os.environ.get("VEECO_COMPLETED_UI_SHOTS")
    run_verify(verify_first=True)
    run_verify(Path(out) if out else None)
    print("PASS: verify_bot_completed_verify_ui")
