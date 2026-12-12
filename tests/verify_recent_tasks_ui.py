"""Verify recent sessions & quick filters merged into the right-side Bot panel ≡ filter menu."""

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import agent_core
from workbench.server import handler
from workbench.store import Store, now


def seed(store):
    stamp = now()
    tasks = [
        ("running", "demo-web", "执行中任务", "running", stamp),
        ("delivered", "demo-app", "已交付的桌面任务", "done", stamp - 90),
        ("paused", "demo-web", "暂停的巡检任务", "paused", stamp - 86400),
        ("archived", "demo-web", "已归档的历史交付", "done", stamp - 20 * 86400),
    ] + [
        (f"older-{i}", "demo-web", f"历史交付 {i + 1:02d}", "done", stamp - 3 * 86400 - i * 120)
        for i in range(24)
    ]
    with store.tx() as db:
        db.execute("INSERT INTO meta VALUES(?,?)", ("onboarding:state", json.dumps({"completed": True, "dismissed": True})))
        db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("demo-app", "桌面演示"), ("demo-web", "网页演示")])
        for tid, line, title, status, updated in tasks:
            db.execute(
                "INSERT INTO candidates(id,line,goal,title,body,criteria,flow,agent,reviewer,target,source,external,status,version,created) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, line, "", title, "测试数据", "", "auto", "codex", "local", None, "manual", tid, "confirmed", 1, updated - 60),
            )
            db.execute(
                "INSERT INTO tasks(id,line,status,revision,stage,priority,wake,reason,lease,expires,tries,created,updated) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (tid, line, status, 1, 1, 1, 0, "", "", 0, 1, updated - 60, updated),
            )
            if status == "done":
                db.execute("INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid, f"{title}的验收结果", tid, updated))
                db.execute("INSERT INTO meta VALUES(?,?)", (f"ack:task:{tid}", str(updated)))
        db.execute("INSERT INTO meta VALUES(?,?)", ("archive:task:archived", str(stamp)))
        agent_core.create_thread(db, "demo-web", title="普通对话")


def verify_desktop(page, url, out):
    page.set_default_timeout(8000)
    # Legacy sidebar preference must never hijack the left sidebar or add a left tab.
    page.add_init_script("localStorage.setItem('veeco.taskHistory.sidebar', '1')")
    page.goto(url, wait_until="domcontentloaded")
    page.locator('#nav [data-key="bot"]').click()
    rail = page.locator("#botTaskPanel")
    expect(rail).to_be_visible()

    # Left sidebar stays collapsed by default on Bot page and has no recent-task toggle/tab.
    expect(page.locator("#workspace")).to_have_class("sidebar-collapsed")
    expect(page.locator('#sidebar [data-cmd="taskhistory"], #sidebar .task-history-list, #sidebar .bot-recent-list')).to_have_count(0)
    expect(rail.locator(".bot-task-history-nav")).to_have_count(0)

    # Quick-filter strip is merged into the ≡ filter menu (0px strip in default unified '全部' view),
    # while 「最近任务」 stays directly accessible on the right side of the 事项/目标 tab bar.
    expect(rail.locator(".bot-v4-quick-filters")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-completed-grp")).to_have_count(1)
    recent_tab_btn = rail.locator('.bgt-rail-tabs [data-cmd="botrailmode"][data-key="recent"]')
    expect(recent_tab_btn).to_be_visible()
    expect(recent_tab_btn).to_have_attribute("aria-selected", "false")
    recent_tab_btn.click()
    expect(recent_tab_btn).to_have_attribute("aria-selected", "true")
    expect(rail.get_by_role("region", name="最近会话")).to_be_visible()
    recent_tab_btn.click()
    expect(recent_tab_btn).to_have_attribute("aria-selected", "false")
    expect(rail.locator(".bot-completed-grp")).to_have_count(1)

    # Switch to fused 「最近会话」 via the ≡ filter popover (stays flat in-place without entering a secondary filter bar).
    rail.locator(".bot-v4-filter-btn").click()
    fpop_init = page.locator("#apPopover.bot-v4-filter-pop")
    expect(fpop_init).to_be_visible()
    fpop_init.locator('[data-filter-tab="recent"][data-filter-sub="all"]').click()
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-rp-pulse-grp")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-btn")).to_have_attribute("data-active-filter", "最近会话")
    # Search, filter, and inbox tools stay visible and usable.
    expect(rail.locator('[data-cmd="botv4togglesearch"]')).to_be_visible()
    expect(rail.locator(".bot-v4-filter-btn")).to_be_visible()
    expect(rail.locator(".bot-v4-filter-btn .bot-tool-dot")).to_have_count(1)
    expect(rail.locator(".bot-v4-inbox-btn")).to_be_visible()

    recent_region = rail.get_by_role("region", name="最近会话")
    expect(recent_region).to_be_visible()
    rows = recent_region.locator(".bot-recent-item")
    expect(rows).to_have_count(24)
    expect(recent_region.locator('[data-bot-key="history:priority"]')).to_contain_text("优先关注")
    expect(rows.first).to_have_attribute("data-key", "running")
    expect(recent_region).to_contain_text("普通对话")
    expect(rail.locator(".bot-completed-grp")).to_have_count(0)

    page.evaluate("applyTheme('light'); render();")
    page.screenshot(path=out / "recent-sessions-right-light.png", animations="disabled")

    # Pagination preserves keyboard focus on the first newly revealed item.
    recent_region.get_by_role("button", name="查看更多").click()
    expect(rows).to_have_count(29)
    expect(rows.nth(24)).to_be_focused()

    # Archived task lookback still opens delivery in-place.
    old = recent_region.locator('[data-key="archived"]')
    expect(old).to_contain_text("已归档")
    old.click()
    expect(page.locator(".bot-v4-main")).to_contain_text("已归档的历史交付的验收结果")
    expect(old).to_have_attribute("aria-current", "true")

    # Inbox toggle while in recent sessions enters Inbox and returns cleanly to recent sessions.
    rail.locator(".bot-v4-inbox-btn").click()
    expect(rail.locator(".bot-v4-inbox-bar")).to_be_visible()
    expect(recent_region).to_have_count(0)
    rail.locator(".bot-v4-inbox-btn").click()
    expect(recent_region).to_be_visible()
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-btn")).to_have_attribute("data-active-filter", "最近会话")

    # Dark theme + filter popover check (「最近会话」 is also integrated into ≡ filter popover).
    page.evaluate("applyTheme('dark'); render();")
    rail.locator(".bot-v4-list-scroll").evaluate("el => el.scrollTop = 0")
    page.screenshot(path=out / "recent-sessions-right-dark.png", animations="disabled")

    rail.locator(".bot-v4-filter-btn").click()
    fpop = page.locator("#apPopover.bot-v4-filter-pop")
    expect(fpop).to_be_visible()
    recent_opt = fpop.locator('[data-filter-tab="recent"][data-filter-sub="all"]')
    expect(recent_opt).to_have_attribute("aria-selected", "true")
    page.screenshot(path=out / "recent-sessions-filter-popover.png", animations="disabled")
    fpop.locator('[data-filter-tab="all"][data-filter-sub="all"]').click()
    expect(recent_region).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-completed-grp")).to_have_count(1)

    # Re-enter via ≡ filter popover, then filter by work line.
    rail.locator(".bot-v4-filter-btn").click()
    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="recent"]').click()
    expect(recent_region).to_be_visible()

    rail.locator('[data-picker-trigger="botV4LinePicker"]').click()
    picker = page.locator("#apPopover")
    expect(picker).to_be_visible()
    picker.get_by_role("option", name="桌面演示", exact=False).click()
    expect(recent_region.locator(".bot-recent-item")).to_have_count(1)
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-btn")).to_have_attribute("data-active-filter", "最近会话")
    delivery = recent_region.locator('[data-key="delivered"]')
    expect(delivery).to_contain_text("已交付的桌面任务")
    # Redundant project label is omitted when scoped to a single work line.
    expect(delivery.locator(".bot-recent-proj")).to_have_count(0)
    delivery.click()
    expect(page.locator(".bot-v4-main")).to_contain_text("已交付的桌面任务的验收结果")

    # Reload persists recent-sessions filter choice (flat in-place, no secondary filter bar).
    page.reload(wait_until="domcontentloaded")
    page.locator('#nav [data-key="bot"]').click()
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-btn")).to_have_attribute("data-active-filter", "最近会话")
    expect(recent_region.locator(".bot-recent-item")).to_have_count(24)

    # Clicking a direct chat session opens the Agent thread cleanly.
    thread_row = recent_region.locator('.bot-recent-item[data-cmd="thread"]').first
    expect(thread_row).to_contain_text("普通对话")
    thread_row.click()
    expect(page.locator("#appTitlebar")).to_contain_text("普通对话")

    # Return to Bot and toggle off 「最近会话」 by re-clicking the active option in ≡ popover.
    page.locator('#nav [data-key="bot"]').click()
    rail.locator(".bot-v4-filter-btn").click()
    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="recent"][data-filter-sub="all"]').click()
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-btn .bot-tool-dot")).to_have_count(0)
    expect(rail.locator(".bot-completed-grp")).to_have_count(1)
    expect(recent_region).to_have_count(0)


def verify_narrow(page, out):
    page.set_viewport_size({"width": 390, "height": 844})
    panel_button = page.locator('[data-cmd="botmobrail"]:visible').first
    panel_button.click()
    rail = page.locator("#botTaskPanel")
    expect(rail.locator(".bot-v4-quick-filters")).to_have_count(0)
    rail.locator(".bot-v4-filter-btn").click()
    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="recent"][data-filter-sub="all"]').click()
    expect(rail.locator(".bot-v4-filter-bar")).to_have_count(0)
    expect(rail.locator(".bot-v4-filter-btn")).to_have_attribute("data-active-filter", "最近会话")
    expect(rail.locator(".bot-recent-item").first).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert rail.locator(".bot-recent-item").evaluate_all("els => els.every(el => el.scrollWidth <= el.clientWidth + 1)")
    page.screenshot(path=out / "recent-sessions-mobile-390.png", animations="disabled")
    rail.locator('[data-key="delivered"].bot-recent-item').click()
    expect(page.locator(".bot-v4-main")).to_contain_text("已交付的桌面任务的验收结果")


def main():
    out = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-recent-tasks"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-recent-tasks-") as folder, patch.dict(
        os.environ, {"APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool")}
    ), sync_playwright() as playwright:
        store = Store(folder)
        seed(store)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            desktop = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            desktop.on("pageerror", lambda error: errors.append(str(error)))
            verify_desktop(desktop, url, out)
            verify_narrow(desktop, out)
            assert not errors, errors
        finally:
            browser.close()
            server.shutdown()
            server.server_close()
    print("Fused right-panel recent sessions quick filter verified on desktop and 390x844.")


if __name__ == "__main__":
    main()
