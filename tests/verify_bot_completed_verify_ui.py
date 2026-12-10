"""Playwright E2E & visual verification for Secretary right-panel «已完成» muted section & manual/auto verify tags."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import agent_core, bot_hub, providers, secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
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

            # 2b. Routine fresh local UI task -> lands in quiet «近期交付» (默许通过), NOT inflating 待处理 badge!
            t_recent = create_candidate(db, {"line": "personal", "title": "微调右栏近期交付分割线间距", "body": "调整 CSS 间距", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_recent, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 90, t_recent))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_recent, "已微调右栏间距并通过自检。", "", stamp - 90))

            # 2c. Pure Q&A -> goes straight to «已完成» with «问答直出» tag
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

            # 6. Second workline (`demo-core`) with NO active matters + historical completed tasks across 今天 / 昨天 / 更早 + pure chat thread
            import datetime as _dt
            _now_local = _dt.datetime.now()
            _today_start = int(_dt.datetime(_now_local.year, _now_local.month, _now_local.day).timestamp())
            ts_demo_today = max(_today_start + 5, stamp - 60)
            ts_demo_yday = _today_start - 12 * 3600
            ts_demo_old = _today_start - 3 * 86400

            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('demo-core', 'demo-core')")
            t_demo_today = create_candidate(db, {"line": "demo-core", "title": "移除本地 backup 冗余选项并支持多语言勾选", "body": "调整 live translation 语言选择", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_demo_today, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_demo_today, t_demo_today))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_demo_today, "已清理本地 backup 并放开多语言勾选。", "", ts_demo_today))

            t_demo_yday = create_candidate(db, {"line": "demo-core", "title": "补齐语言国旗图标匹配资源", "body": "检查缺失的国旗 SVG", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_demo_yday, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_demo_yday, t_demo_yday))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_demo_yday, "已补全 18 种语言国旗映射。", "", ts_demo_yday))

            t_demo_old = create_candidate(db, {"line": "demo-core", "title": "韩国用户年包白名单配置核对", "body": "仅开放前两档年包", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_demo_old, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_demo_old, t_demo_old))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_demo_old, "白名单规则已核对并生效。", "", ts_demo_old))

            # Pure chat thread on demo-core (must NOT leak into completed task history)
            agent_core.create_thread(db, line="demo-core", title="纯闲聊会话不进历史", store_root=store.root, include_briefing=False)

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

                # 1. Verify Tier A layout: unified view shows counts.todo == 2 (strict verify only, NOT counting recent_done!), 近期交付 has 1, bottom «已完成» expanded by default with time buckets (今天 / 昨天 / 更早)
                expect(page.locator(".bot-rp-proj-strip")).to_have_count(0)
                expect(page.locator(".bot-v4-subpills")).to_have_count(0)
                expect(page.locator(".bot-v4-tabs")).to_have_count(0)
                assert page.evaluate("() => Number(botState.workspace?.counts?.todo || 0) === 2"), "Strict todo count must be 2 (excluding recent_done)"
                verify_grp = page.locator('[data-bot-key="grp:verify"]')
                expect(verify_grp.locator(".bot-v4-grp-cnt")).to_have_text("2")
                recent_grp = page.locator('[data-bot-key="grp:recent_done"]')
                expect(recent_grp).to_be_visible()
                expect(recent_grp.locator(".bot-v4-grp-cnt")).to_have_text("1")
                comp_grp = page.locator('[data-bot-key="grp:completed"]')
                expect(comp_grp).to_be_visible()
                comp_toggle = comp_grp.locator('[data-cmd="bottogglecompleted"]')
                expect(comp_toggle).to_have_text("已完成")
                expect(comp_toggle).to_have_attribute("aria-expanded", "true")
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("6")
                expect(comp_grp.locator('[data-time-bucket="today"] .bot-completed-bucket-head')).to_have_text("今天")
                expect(comp_grp.locator('[data-time-bucket="yesterday"] .bot-completed-bucket-head')).to_have_text("昨天")
                expect(comp_grp.locator('[data-time-bucket="earlier"] .bot-completed-bucket-head')).to_have_text("更早")
                expect(comp_grp).not_to_contain_text("纯闲聊会话不进历史")
                if out_dir:
                    page.screenshot(path=out_dir / "tier-a-recent-done-dark.png")

                # 2. Passive session view on strict verify task must NOT clear 待验收
                page.evaluate(f"() => openSession('task', '{t_verify}')")
                page.wait_for_function(f"() => page === 'session' && sessionTarget?.id === '{t_verify}'")
                page.wait_for_timeout(350)
                page.evaluate("() => command('page', 'bot')")
                page.wait_for_function("() => page === 'bot'")
                page.evaluate("() => loadBotWorkspace(true)")
                page.wait_for_timeout(200)
                expect(verify_grp.locator(".bot-v4-grp-cnt")).to_have_text("2")
                expect(recent_grp.locator(".bot-v4-grp-cnt")).to_have_text("1")

                # 2b. Passive session view on routine recent_done task DOES auto-archive it into «已完成» with «默许通过»
                page.evaluate(f"() => openSession('task', '{t_recent}')")
                page.wait_for_function(f"() => page === 'session' && sessionTarget?.id === '{t_recent}'")
                page.wait_for_timeout(350)
                page.evaluate("() => command('page', 'bot')")
                page.wait_for_function("() => page === 'bot'")
                page.evaluate("() => loadBotWorkspace(true)")
                page.wait_for_timeout(200)
                expect(recent_grp).to_have_count(0)
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("7")

                # 3. Click pending verify item and manually click «验收通过并归档» -> moves into «已完成» with 手动验收
                page.locator('.bot-matter-row', has_text="补齐移动端验收按钮透传参数").click()
                page.wait_for_function("() => Boolean(botState.activeDetail?.matter)")
                page.locator('[data-cmd="botmatteract"][data-action="accept"]').click()
                expect(verify_grp.locator(".bot-v4-grp-cnt")).to_have_text("1")
                expect(comp_grp.locator(".bot-v4-grp-cnt")).to_have_text("8")

                # 4. Verify collapse/re-expand toggle & inspect muted rows + 手动验收 / 智能验收 / 默许通过 / 问答直出 tags
                comp_toggle.click()
                expect(comp_toggle).to_have_attribute("aria-expanded", "false")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(0)
                comp_toggle.click()
                expect(comp_toggle).to_have_attribute("aria-expanded", "true")
                expect(comp_grp.locator(".bot-matter-row.is-completed-row")).to_have_count(8)
                expect(comp_grp.locator(".bot-verify-tag.is-auto")).to_have_text("智能验收")
                expect(comp_grp.locator(".bot-verify-tag.is-implicit").first).to_have_text("默许通过")
                expect(comp_grp.locator(".bot-verify-tag.is-qa").first).to_have_text("问答直出")
                expect(comp_grp.locator(".bot-verify-tag.is-manual").first).to_have_text("手动验收")
                # Remaining pending verify item must also surface manual verify action button
                expect(page.locator('[data-cmd="botmatteract"][data-action="accept"]')).to_be_visible()
                page.wait_for_timeout(200)

                if out_dir:
                    page.screenshot(path=out_dir / "completed-dark-expanded.png")

                # 4b. Switch to single workline (`demo-core`) with 0 active items -> compact empty hint + expanded 今天/昨天/更早 timeline
                page.evaluate("() => { const s = document.getElementById('botV4LinePicker'); s.value = 'demo-core'; s.dispatchEvent(new Event('change')); }")
                page.wait_for_function("() => botState.workspace?.line === 'demo-core'")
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

                # 5b. Open Rules panel and verify Verify Policy richPickers render cleanly with zero bare <select>
                page.locator('[data-cmd="botopenrules"]').click()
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
    print("PASS: verify_bot_completed_verify_ui")


if __name__ == "__main__":
    out = os.environ.get("VEECO_COMPLETED_UI_SHOTS")
    run_verify(Path(out) if out else None)
