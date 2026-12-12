"""Playwright E2E & visual verification for moving 团队与飞书 from right panel footer to left unified rail."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workbench import bot_group, providers, schedules
from workbench.server import handler
from workbench.store import Store, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_TEAM_RAIL_SHOTS", "/tmp/veeco-team-left-rail-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-team-rail-") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ):
        store = Store(Path(tmp))
        with patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude") else None,
        ):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                bot_group.create_member(
                    db,
                    {
                        "name": "Kuma",
                        "role": "研发与代码审查专员",
                        "shape": "closeup-bear",
                        "color": "amber",
                        "line": "personal",
                    },
                    store_root=store.root,
                )
                schedules.mutate(
                    db,
                    "create",
                    {
                        "title": "每日晨间研发简报",
                        "line": "personal",
                        "repeat_kind": "daily",
                        "time_of_day": "09:00",
                        "instructions": "汇总昨日提交与今日待办",
                        "confirm_mode": "auto",
                    },
                    store_root=store.root,
                )
                create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="核对左侧导航栏团队入口",
                        body="确认右下角团队与飞书已移至左侧菜单",
                        flow="brief",
                    ),
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("team-rail-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("team-rail-mob"), now() + 900))

            server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{port}"
            errors: list[str] = []

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch()

                    # 1. Desktop 1440x900 Light & Dark verification
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                    page.on(
                        "console",
                        lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
                        if msg.type == "error" or "Content Security Policy" in msg.text
                        else None,
                    )

                    page.goto(base_url + "/#pair=team-rail-desk", wait_until="domcontentloaded")
                    page.locator("#sidebar .bot-group-rail").wait_for(state="visible", timeout=15000)
                    page.locator("#botTaskPanel").wait_for(state="visible", timeout=10000)
                    page.wait_for_timeout(300)

                    # Right task panel must have ZERO 团队与飞书 or .bot-v4-rail-foot
                    assert page.locator('#botTaskPanel [data-cmd="page"][data-key="team"]').count() == 0
                    assert page.locator("#botTaskPanel .bot-v4-rail-foot").count() == 0
                    assert "团队与飞书" not in page.locator("#botTaskPanel").inner_text()

                    # Left unified rail .bot-group-foot must have #railTeamBtn with crisp SVG & right tooltip
                    team_btn = page.locator("#sidebar .bot-group-foot #railTeamBtn")
                    assert team_btn.count() == 1
                    assert team_btn.is_visible()
                    assert team_btn.get_attribute("data-tip") == "团队与飞书"
                    assert team_btn.locator("svg").count() == 1

                    # Check vertical order inside .bot-group-foot: overview -> team -> schedules -> settings
                    foot_order = page.evaluate("""() => {
                        return Array.from(document.querySelectorAll('#sidebar .bot-group-foot .bot-group-action')).map(
                            el => el.id || el.dataset.cmd || ''
                        );
                    }""")
                    assert foot_order == [
                        "botgrouptoggleoverview",
                        "railTeamBtn",
                        "railSchedulesBtn",
                        "settingsTriggerBtn",
                    ], f"Unexpected .bot-group-foot order: {foot_order}"

                    # Dark mode Bot view screenshot (shows clean bottom-right panel & bottom-left #railTeamBtn)
                    page.evaluate("() => applyTheme('dark')")
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(OUT_DIR / "01-desktop-dark-bot-left-team-rail.png"))

                    # Light mode Bot view screenshot
                    page.evaluate("() => applyTheme('light')")
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(OUT_DIR / "02-desktop-light-bot-left-team-rail.png"))

                    # Click #railTeamBtn -> navigates to page === 'team', #railTeamBtn gets .is-active & aria-current="page"
                    page.evaluate("() => applyTheme('dark')")
                    page.wait_for_timeout(120)
                    team_btn.click()
                    page.wait_for_function("() => page === 'team'", timeout=5000)
                    page.wait_for_function(
                        "() => typeof teamState !== 'undefined' && teamState.loaded && !String(document.getElementById('root')?.innerText || '').includes('正在加载团队协作')",
                        timeout=10000,
                    )
                    page.wait_for_timeout(150)
                    assert page.locator("#sidebar #railTeamBtn.is-active").count() == 1
                    assert page.locator("#sidebar #railTeamBtn").get_attribute("aria-current") == "page"
                    assert page.locator("#sidebar .bot-avatar-btn.is-active").count() == 0
                    sb_box = page.locator("#sidebar").bounding_box()
                    assert sb_box and 63 <= sb_box["width"] <= 65, f"Sidebar width drifted on team page: {sb_box}"
                    page.screenshot(path=str(OUT_DIR / "03-desktop-dark-team-page-active-rail.png"))

                    # Simulate connected & pending team items -> verify subtle amber dot & tooltip update cleanly in-place
                    tip_and_dot = page.evaluate("""() => {
                        data.team = Object.assign({}, data.team || {}, { enabled: true, pending_count: 0 });
                        shell();
                        const connectedTip = document.getElementById('railTeamBtn')?.getAttribute('data-tip') || '';
                        data.team = Object.assign({}, data.team || {}, { enabled: true, pending_count: 2 });
                        shell();
                        const btn = document.getElementById('railTeamBtn');
                        return {
                            connectedTip,
                            tip: btn?.getAttribute('data-tip') || '',
                            hasWarnDot: Boolean(btn?.querySelector('.bot-foot-dot.is-warn')),
                            inlineStyles: Array.from(document.querySelectorAll('#sidebar [style]:not([data-bot-mascot-color])')).length,
                        };
                    }""")
                    assert tip_and_dot["connectedTip"] == "团队与飞书 · 已连接", tip_and_dot
                    assert tip_and_dot["tip"] == "团队与飞书 · 2 项待处理", tip_and_dot
                    assert tip_and_dot["hasWarnDot"] is True, tip_and_dot
                    assert tip_and_dot["inlineStyles"] == 0, tip_and_dot

                    # Click Master Bot avatar -> returns cleanly to Bot workspace & deactivates #railTeamBtn
                    page.locator("#sidebar .bot-avatar-btn.is-master").click()
                    page.locator(".bot-v4-shell").wait_for(state="visible", timeout=5000)
                    assert page.evaluate("() => page") == "bot"
                    assert page.locator("#sidebar #railTeamBtn.is-active").count() == 0
                    ctx.close()

                    # 2. Mobile 390x844 regression check
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mpage = mctx.new_page()
                    mpage.on("pageerror", lambda exc: errors.append(f"mobile.pageerror: {exc}"))
                    mpage.on(
                        "console",
                        lambda msg: errors.append(f"mobile.console.{msg.type}: {msg.text}")
                        if msg.type == "error" or "Content Security Policy" in msg.text
                        else None,
                    )
                    mpage.goto(base_url + "/#pair=team-rail-mob", wait_until="domcontentloaded")
                    mpage.wait_for_timeout(400)
                    mpage.evaluate("() => command('page', 'bot')")
                    mpage.locator(".bot-v4-shell .bot-grok-topbar").wait_for(state="visible", timeout=10000)
                    assert mpage.locator('#botTaskPanel [data-cmd="page"][data-key="team"]').count() == 0
                    mpage.evaluate("""() => {
                        if (data && data.terminal) {
                            data.terminal = Object.assign({}, data.terminal, {
                                hostname: 'Veeco-Mac',
                                display_addr: 'Veeco-Mac',
                                lan_url: 'https://192.168.0.10:8766',
                                remote_url: 'https://m.veeco.dev/t/demo',
                                tunnel_url: 'https://m.veeco.dev/t/demo',
                            });
                        }
                        command('mterminal', '');
                    }""")
                    mpage.locator('[data-cmd="page"][data-key="team"]').first.wait_for(state="visible", timeout=10000)
                    assert mpage.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
                    mpage.screenshot(path=str(OUT_DIR / "04-mobile-workbench-team-entry.png"))
                    mpage.locator('[data-cmd="mopendrawer"]').first.click()
                    mpage.locator('.mc-drawer-panel [data-cmd="page"][data-key="team"]').wait_for(state="visible", timeout=5000)
                    mctx.close()
                    browser.close()
            finally:
                server.shutdown()

            assert not errors, "Console/page errors detected:\n" + "\n".join(errors)
            print(f"[verify_team_left_rail_ui] OK — screenshots saved to {OUT_DIR}")


if __name__ == "__main__":
    run()
