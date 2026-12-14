"""Verify right-panel 任务 tab active count badge across themes, filters, worklines, and 390x844 mobile."""

import json
import os
import tempfile
import threading
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import secretary_prep, smart_routing
from workbench.server import handler, mutate
from workbench.store import Store, confirm, create_candidate, digest, now


def seed(store: Store) -> None:
    stamp = now()
    today = date.today()
    start_d = (today - timedelta(days=2)).isoformat()
    due_d = (today + timedelta(days=7)).isoformat()
    with store.tx() as db:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("rail-cnt-ui"), stamp + 900))
        db.execute("INSERT INTO meta VALUES(?,?)", ("onboarding:state", json.dumps({"completed": True, "dismissed": True})))
        db.executemany(
            "INSERT INTO lines(id,name) VALUES(?,?)",
            [
                ("demo-web", "前端工作线"),
                ("demo-app", "桌面工作线"),
                ("demo-done", "归档工作线"),
            ],
        )

        # 1. demo-web: 1 running task + 1 pending candidate (todo) + 1 active goal
        t_run = create_candidate(
            db,
            {
                "line": "demo-web",
                "title": "梳理新版任务流实时状态推送",
                "body": "核对 SSE 增量同步逻辑",
                "flow": "build",
                "agent": "codex",
            },
        )
        confirm(db, [{"id": t_run, "version": 1}])
        db.execute("UPDATE tasks SET status='running', stage=1, updated=? WHERE id=?", (stamp - 20, t_run))
        smart_routing.save_task_dispatch(db, t_run, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"})

        create_candidate(
            db,
            {
                "line": "demo-web",
                "title": "确认前端静态资源缓存头配置",
                "body": "等待人工确认启动",
                "flow": "brief",
                "agent": "codex",
            },
        )

        mutate(
            db,
            "/api/goal/launch",
            {
                "line": "demo-web",
                "scope": "org",
                "title": "工作台导航体验优化专项",
                "start_date": start_d,
                "due": due_d,
                "launch_first": False,
                "milestones": [
                    {"id": "m1", "phase_id": "p1", "phase_title": "阶段 1", "title": "交互打磨与回归", "owner_type": "agent", "owner_label": "Codex", "status": "running", "progress": 50}
                ],
                "request_id": "seed-goal-rail-count",
            },
        )

        # 2. demo-app: 1 unacked explicit-verify completed task (todo/verify)
        t_ver = create_candidate(
            db,
            {
                "line": "demo-app",
                "title": "验证桌面端离线安装包签名",
                "body": "完成后需要我验收确认签章结果",
                "criteria": "交付后需要我人工验收确认",
                "flow": "brief",
                "agent": "codex",
            },
        )
        confirm(db, [{"id": t_ver, "version": 1}])
        db.execute("UPDATE tasks SET status='done', stage=1, updated=? WHERE id=?", (stamp - 45, t_ver))
        db.execute(
            "INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
            (t_ver, "已完成签名核对，待人工验收。", "h-ver", stamp - 45),
        )

        # 3. demo-done: 0 active tasks, 6 acked/archived + 1 routine recent_done
        t_rd = create_candidate(
            db,
            {
                "line": "demo-done",
                "title": "查询最近构建版本号",
                "body": "只读问答核对",
                "flow": "brief",
                "agent": "codex",
            },
        )
        confirm(db, [{"id": t_rd, "version": 1}])
        db.execute("UPDATE tasks SET status='done', stage=1, updated=? WHERE id=?", (stamp - 300, t_rd))
        db.execute("INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (t_rd, "当前构建版本为 0.5.0。", "h-rd", stamp - 300))

        for i in range(6):
            tid_a = create_candidate(
                db,
                {
                    "line": "demo-done",
                    "title": f"历史已归档交付 {i + 1}",
                    "body": "历史完成项",
                    "flow": "brief",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_a, "version": 1}])
            ts_a = stamp - (10 + i) * 86400
            db.execute("UPDATE tasks SET status='done', stage=1, updated=? WHERE id=?", (ts_a, tid_a))
            db.execute("INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid_a, f"历史交付 {i + 1} 结论", f"h-arch-{i}", ts_a))
            db.execute("INSERT INTO meta VALUES(?,?)", (f"ack:task:{tid_a}", str(ts_a)))

        secretary_prep.sync_matters_from_sources(db, store_root=store.root)


def assert_single_line_tabs(rail) -> None:
    tabs = rail.locator(".bgt-rail-tabs")
    layout = tabs.evaluate("""row => {
        const labels = [...row.querySelectorAll('button > span:first-of-type')];
        return {
            text: labels.map(label => label.textContent),
            lines: labels.map(label => {
                const range = document.createRange();
                range.selectNodeContents(label);
                return range.getClientRects().length;
            }),
            overflow: row.scrollWidth - row.clientWidth,
        };
    }""")
    assert layout["text"] == ["任务", "专项", "最近任务"], layout
    assert layout["lines"] == [1, 1, 1] and layout["overflow"] == 0, layout


def verify() -> None:
    out = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-rail-task-tab-count"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-rail-count-") as folder, patch.dict(
        os.environ,
        {
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        },
    ), sync_playwright() as playwright:
        store = Store(folder)
        seed(store)
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}"
        browser = playwright.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            console_errs: list[str] = []
            page_errs: list[str] = []
            page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errs.append(str(e)))

            page.goto(url, wait_until="domcontentloaded")
            resp = page.request.post(f"{url}/api/pair", data={"code": "rail-cnt-ui", "device": "verify-rail-cnt"})
            assert resp.ok, resp.status
            page.reload(wait_until="domcontentloaded")
            page.wait_for_function("() => Boolean(data)")
            console_errs.clear()
            page_errs.clear()

            page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
            page.wait_for_function("() => typeof botState !== 'undefined' && botState.threadLoaded && botState.loaded")

            rail = page.locator("#botTaskPanel")
            matters_tab = rail.locator('.bgt-rail-tab[data-key="matters"]')
            goals_tab = rail.locator('.bgt-rail-tab[data-key="goals"]')
            recent_tab = rail.locator('.bgt-rail-tab[data-key="recent"]')
            matters_cnt = matters_tab.locator(".bgt-rail-tab-cnt")
            goals_cnt = goals_tab.locator(".bgt-rail-tab-cnt")

            # 1. Default global view: 3 active tasks (1 running + 1 todo candidate + 1 todo/verify) & 1 active goal
            expect(matters_cnt).to_be_visible()
            expect(matters_cnt).to_have_text("3")
            expect(goals_cnt).to_be_visible()
            expect(goals_cnt).to_have_text("1")
            assert_single_line_tabs(rail)

            # Drag past the minimum, then check the restored width with both badges.
            handle = rail.locator("#botTaskResizeHandle")
            handle.hover()
            page.mouse.down()
            page.mouse.move(page.viewport_size["width"] - 200, 450, steps=8)
            page.mouse.up()
            expect(rail).to_have_css("width", "220px")
            rail.locator(".bgt-rail-tabs").screenshot(path=out / "tabs-220.png", animations="disabled")
            assert_single_line_tabs(rail)

            # Typography & inactive/active color parity check between 任务 and 专项 counts
            style_cmp = page.evaluate("""() => {
                const m = document.querySelector('.bgt-rail-tab[data-key="matters"] .bgt-rail-tab-cnt');
                const g = document.querySelector('.bgt-rail-tab[data-key="goals"] .bgt-rail-tab-cnt');
                const ms = getComputedStyle(m);
                const gs = getComputedStyle(g);
                return {
                    mFontSize: ms.fontSize, gFontSize: gs.fontSize,
                    mVariant: ms.fontVariantNumeric, gVariant: gs.fontVariantNumeric,
                    mLineHeight: ms.lineHeight, gLineHeight: gs.lineHeight,
                    mColorActive: ms.color, gColorInactive: gs.color,
                };
            }""")
            assert style_cmp["mFontSize"] == style_cmp["gFontSize"], style_cmp
            assert style_cmp["mVariant"] == style_cmp["gVariant"], style_cmp
            assert style_cmp["mLineHeight"] == style_cmp["gLineHeight"], style_cmp

            # 2. Switch to 专项 tab and 最近任务 tab -> 任务 count remains 3 and active/inactive color swaps identically
            goals_tab.click()
            expect(matters_cnt).to_have_text("3")
            assert_single_line_tabs(rail)
            swap_cmp = page.evaluate("""() => {
                const m = document.querySelector('.bgt-rail-tab[data-key="matters"] .bgt-rail-tab-cnt');
                const g = document.querySelector('.bgt-rail-tab[data-key="goals"] .bgt-rail-tab-cnt');
                return { mColorInactive: getComputedStyle(m).color, gColorActive: getComputedStyle(g).color };
            }""")
            assert swap_cmp["mColorInactive"] == style_cmp["gColorInactive"], (swap_cmp, style_cmp)
            assert swap_cmp["gColorActive"] == style_cmp["mColorActive"], (swap_cmp, style_cmp)

            recent_tab.click()
            expect(matters_cnt).to_have_text("3")
            assert_single_line_tabs(rail)
            matters_tab.click()
            expect(matters_cnt).to_have_text("3")
            handle.dblclick()
            expect(rail).to_have_css("width", "304px")

            # 3. Sub-filter via filter popover keeps total active count steady on 任务 tab
            rail.locator(".bot-v4-filter-btn").click()
            fpop = page.locator("#apPopover.bot-v4-filter-pop")
            expect(fpop).to_be_visible()
            fpop.locator('[data-filter-tab="tracking"][data-filter-sub="running"]').click()
            expect(matters_cnt).to_have_text("3")
            rail.locator(".bot-v4-filter-btn").click()
            page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="all"][data-filter-sub="all"]').click()

            # 4. Open line picker popover (capture open-popover shot), then select demo-app (1 active task, 0 goals)
            rail.locator('[data-picker-trigger="botV4LinePicker"]').click()
            lpop = page.locator("#apPopover")
            expect(lpop).to_be_visible()
            page.screenshot(path=out / "03-desktop-dark-line-popover.png", animations="disabled")
            lpop.get_by_role("option", name="桌面工作线", exact=False).click()
            expect(matters_cnt).to_have_text("1")
            expect(goals_cnt).to_have_count(0)

            # 5. Acknowledge/verify the single verify matter in demo-app -> count disappears in real time
            grp_toggle = rail.locator(".bot-v4-grp-lbl").first
            if grp_toggle.get_attribute("aria-expanded") == "false":
                grp_toggle.click()
            verify_all_btn = rail.locator('[data-cmd="botackallverify"]').first
            expect(verify_all_btn).to_be_visible()
            verify_all_btn.click()
            expect(matters_cnt).to_have_count(0)

            # 6. Switch to demo-done (0 active tasks, only recent_done + archived 已完成) -> no number on 任务 tab
            rail.locator('[data-picker-trigger="botV4LinePicker"]').click()
            lpop = page.locator("#apPopover")
            expect(lpop).to_be_visible()
            lpop.get_by_role("option", name="归档工作线", exact=False).click()
            expect(matters_cnt).to_have_count(0)
            expect(rail.locator(".bot-completed-grp")).to_be_visible()
            page.screenshot(path=out / "04-desktop-dark-zero-active.png", animations="disabled")

            # 7. Switch back to 全部工作线 -> 任务 2 | 专项 1; capture Dark/Codex and Light screenshots
            rail.locator('[data-picker-trigger="botV4LinePicker"]').click()
            page.locator("#apPopover").get_by_role("option", name="全部工作线", exact=False).click()
            expect(matters_cnt).to_have_text("2")
            expect(goals_cnt).to_have_text("1")
            page.screenshot(path=out / "02-desktop-dark-codex-active.png", animations="disabled")

            page.evaluate("() => { applyTheme('light'); render(); }")
            expect(matters_cnt).to_have_text("2")
            page.screenshot(path=out / "01-desktop-light-active.png", animations="disabled")

            # Hard UI checks on desktop
            bare_selects = page.evaluate("""() => {
                return Array.from(document.querySelectorAll('select')).filter(s => !s.classList.contains('sr-only') && !s.closest('.is-custom-picker') && s.offsetParent !== null).length;
            }""")
            assert bare_selects == 0, f"Found {bare_selects} bare <select> elements"

            # 8. Mobile 390x844 viewport check
            page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); }")
            page.set_viewport_size({"width": 390, "height": 844})
            page.evaluate("() => { render(); }")
            if page.locator('[data-cmd="botmobmore"]:visible').count() > 0:
                page.locator('[data-cmd="botmobmore"]:visible').first.click()
            page.locator('[data-cmd="botmobrail"]:visible').first.click()
            expect(rail).to_be_visible()
            expect(matters_cnt).to_have_text("2")
            expect(goals_cnt).to_have_text("1")
            assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile horizontal overflow"
            assert_single_line_tabs(rail)
            page.screenshot(path=out / "05-mobile-390x844-rail.png", animations="disabled")

            assert not console_errs, f"Console errors: {console_errs}"
            assert not page_errs, f"Page errors: {page_errs}"
        finally:
            browser.close()
            httpd.shutdown()
            httpd.server_close()
    print("bot rail task tab count UI verification passed.")


if __name__ == "__main__":
    verify()
