"""Playwright E2E & visual verification for unified single left rail and 2-level Codex-style settings menu."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import bot_group, providers, schedules
from workbench.server import handler
from workbench.store import Store, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_UNIFIED_RAIL_SHOTS", "/tmp/veeco-unified-rail-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-unified-rail-") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "auto",
            "CODEX_HOME": tmp,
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
                providers.save_cli_settings(db, store.root, {"agent": "claude", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg_core', 'vmeg-core')")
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
                        title="待确认的设计规范同步事项",
                        body="核对最新单栏设计规范",
                        flow="brief",
                    ),
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("rail-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("rail-mob"), now() + 900))

            server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{port}"
            errors: list[str] = []

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), patch(
                    "workbench.secretary_pulse.run_cli_light_qa_turn",
                    return_value=('{"intent":"workspace","slots":["schedule_list"]}', "cli-light:codex", "demo"),
                ) as model, sync_playwright() as p:
                    browser = p.chromium.launch()

                    # 1. Desktop 1440x900 Light & Dark + 2-level Settings Menu + Cross-page Persistence
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                    page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
                    page.add_init_script("localStorage.setItem('apliot.sidebarCollapsed.v1', '1')")

                    page.goto(base_url + "/#pair=rail-desk", wait_until="domcontentloaded")
                    page.locator("#sidebar .bot-group-rail").wait_for(state="visible", timeout=15000)
                    page.wait_for_timeout(350)

                    # Assert ONLY ONE left rail exists (no double column!) and exact 64px width
                    assert page.locator(".bot-group-rail").count() == 1, "Must render exactly one unified Bot rail on desktop"
                    assert page.locator(".sb-rail").count() == 0, "Legacy .sb-rail must be gone"
                    assert page.locator(".sb-pane").count() == 0, "Legacy .sb-pane must be gone"
                    assert page.locator("#sidebarResizeHandle").count() == 0, "Legacy sidebar resize handle must be gone"
                    assert page.locator("#notchPetToggle").count() == 0, "Outer notch pet button must be removed"
                    assert page.locator("#themeToggle").count() == 0, "Outer theme button must be removed"
                    assert page.locator('#appTitlebar [data-cmd="togglesidebar"]').count() == 0, "Left sidebar collapse button must be removed"
                    assert page.locator("#workspace.sidebar-collapsed").count() == 0, "Stale sidebarCollapsed preference must be cleared"

                    sb_box = page.locator("#sidebar").bounding_box()
                    assert sb_box and 63 <= sb_box["width"] <= 65, f"Unified sidebar width must be ~64px, got {sb_box}"
                    assert page.locator("#sidebar .bot-avatar-btn").count() >= 2, "Master Bot + Sub-Bot must render in unified sidebar"
                    assert page.locator("#sidebar .bot-avatar-add-btn").count() == 1, "Add Bot button must sit below Bot avatars"
                    assert page.locator("#sidebar #railSchedulesBtn .bot-foot-dot.is-ok").count() == 1, "Active schedule indicator dot must render"

                    # Light mode full workbench screenshot
                    page.evaluate("() => applyTheme('light')")
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(OUT_DIR / "01-desktop-light-unified-rail.png"))

                    # Open Level-1 Codex-style Quick Settings Menu + hover Version & Updates flyout
                    page.click("#settingsTriggerBtn")
                    page.locator("#apSettingsQuickMenu .ap-sqm-card").wait_for(state="visible", timeout=5000)
                    assert page.locator("#apSettingsQuickMenu .ap-sqm-brand-badge svg").count() == 1, "Quick settings header must render sculpted Veeco SVG brand mark"
                    assert page.locator("#apSettingsQuickMenu .ap-sqm-brand-badge").inner_text().strip() == "", "Quick settings brand badge must not render plain text 'V'"
                    assert page.locator('#apSettingsQuickMenu [data-cmd="jump"]').count() == 0, "Redundant jump row must be absent from quick settings menu"
                    assert "快速跳转与搜索" not in page.locator("#apSettingsQuickMenu .ap-sqm-card").inner_text()
                    assert page.locator('#appTitlebar [data-cmd="jump"]').count() == 1, "Titlebar search/jump button remains available"
                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").hover()
                    page.locator("#apSettingsQuickFlyout.is-open").wait_for(state="visible", timeout=5000)
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "02-desktop-light-quick-settings-flyout.png"))

                    # Verify quick menu stays within viewport and zero CSP inline style attributes inside rendered cards
                    menu_metrics = page.evaluate("""() => {
                      const card = document.querySelector('#apSettingsQuickMenu .ap-sqm-card').getBoundingClientRect();
                      const fly = document.querySelector('#apSettingsQuickFlyout').getBoundingClientRect();
                      return {
                        cardLeft: card.left, cardBottom: window.innerHeight - card.bottom,
                        flyLeft: fly.left, flyRight: fly.right, vw: window.innerWidth, vh: window.innerHeight,
                        gap: Math.round(fly.left - card.right),
                        bottomDiff: Math.abs(Math.round(fly.bottom - card.bottom)),
                      };
                    }""")
                    assert 68 <= menu_metrics["cardLeft"] <= 80, f"Quick menu left alignment off: {menu_metrics}"
                    assert 6 <= menu_metrics["gap"] <= 12, f"Flyout gap off: {menu_metrics}"
                    assert menu_metrics["bottomDiff"] <= 2, f"Flyout bottom must align with primary card: {menu_metrics}"
                    assert menu_metrics["flyRight"] <= menu_metrics["vw"] - 8, f"Flyout overflowed viewport: {menu_metrics}"

                    overflow_cfg = page.evaluate("""() => {
                      const cardStyle = getComputedStyle(document.querySelector('#apSettingsQuickMenu .ap-sqm-card'));
                      const flyStyle = getComputedStyle(document.querySelector('#apSettingsQuickFlyout'));
                      return {
                        cardOverflowY: cardStyle.overflowY,
                        cardMaxH: parseFloat(cardStyle.maxHeight || '0'),
                        flyOverflowY: flyStyle.overflowY,
                        flyMaxH: parseFloat(flyStyle.maxHeight || '0'),
                      };
                    }""")
                    assert overflow_cfg["cardOverflowY"] == "auto" and overflow_cfg["cardMaxH"] > 100, overflow_cfg
                    assert overflow_cfg["flyOverflowY"] == "auto" and overflow_cfg["flyMaxH"] > 100, overflow_cfg

                    # Pressing Cmd+, / Ctrl+, while Quick Menu is open must close Quick Menu (zero z-index overlap!) and open Settings Modal
                    page.keyboard.press("Meta+,")
                    page.locator("#settingsModalRoot .settings-dialog").wait_for(state="visible", timeout=5000)
                    assert page.locator("#apSettingsQuickMenu").count() == 0, "Quick menu must close when Cmd+, opens Settings modal"
                    page.keyboard.press("Escape")
                    page.locator("#settingsModalRoot").wait_for(state="hidden", timeout=5000)

                    # Pressing Cmd+K / Ctrl+K while Quick Menu is open must close Quick Menu and let single Escape dismiss Jump modal
                    page.click("#settingsTriggerBtn")
                    page.locator("#apSettingsQuickMenu .ap-sqm-card").wait_for(state="visible", timeout=5000)
                    page.keyboard.press("Meta+k")
                    page.locator("dialog#modal.dialog-jump[open]").wait_for(state="visible", timeout=5000)
                    assert page.locator("#apSettingsQuickMenu").count() == 0, "Quick menu must close when Cmd+K opens Jump dialog"
                    page.keyboard.press("Escape")
                    page.locator("dialog#modal").wait_for(state="hidden", timeout=5000)

                    # Reopen Quick Menu for dark-theme & switch checks
                    page.click("#settingsTriggerBtn")
                    page.locator("#apSettingsQuickMenu .ap-sqm-card").wait_for(state="visible", timeout=5000)

                    # In-place theme switch inside Level-1 Quick Menu (Dark mode) keeps menu open!
                    page.click('#apSettingsQuickMenu [data-cmd="settheme"][data-key="dark"]')
                    page.wait_for_timeout(180)
                    assert page.evaluate("() => document.documentElement.dataset.theme") == "dark"
                    assert page.locator("#apSettingsQuickMenu.is-dark").count() == 1, "Quick menu must stay open & switch to dark"

                    # In-place Notch Pet switch inside Level-1 Quick Menu keeps menu open and hits /api/notch/config!
                    with page.expect_response(lambda res: res.url.endswith("/api/notch/config") and res.status == 200):
                        page.click('#apSettingsQuickMenu .ap-sqm-switch[data-cmd="togglenotchpet"]')
                    assert page.locator('#apSettingsQuickMenu .ap-sqm-switch[data-cmd="togglenotchpet"]').get_attribute("aria-checked") == "false"
                    with page.expect_response(lambda res: res.url.endswith("/api/notch/config") and res.status == 200):
                        page.click('#apSettingsQuickMenu .ap-sqm-switch[data-cmd="togglenotchpet"]')
                    assert page.locator('#apSettingsQuickMenu .ap-sqm-switch[data-cmd="togglenotchpet"]').get_attribute("aria-checked") == "true"

                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").hover()
                    page.locator("#apSettingsQuickFlyout.is-open").wait_for(state="visible", timeout=5000)
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "03-desktop-dark-quick-settings-flyout.png"))

                    # Click "上下文与知识库" in Quick Menu -> closes Quick Menu & opens Settings Modal directly at set-sec-knowledge!
                    page.click('#apSettingsQuickMenu [data-cmd="opensettings"][data-key="set-sec-knowledge"]')
                    page.locator("#settingsModalRoot #set-sec-knowledge").wait_for(state="visible", timeout=5000)
                    assert page.locator("#apSettingsQuickMenu").count() == 0, "Quick menu must close when opening Settings modal"
                    assert "点击上方「添加知识源」" in page.locator("#settingsModalRoot #set-sec-knowledge").inner_text()
                    page.wait_for_timeout(160)
                    page.screenshot(path=str(OUT_DIR / "04-desktop-dark-settings-knowledge.png"))

                    # Close Settings modal -> capture clean Dark mode unified rail & verify workline switcher semantic icons
                    page.keyboard.press("Escape")
                    page.locator("#settingsModalRoot").wait_for(state="hidden", timeout=5000)
                    page.wait_for_timeout(140)
                    assert page.locator(".bot-v4-line-shell .bot-v4-brand-badge").count() == 0, "Legacy raw 'V' box inside workline shell must be removed"
                    assert page.locator('[data-picker-trigger="botV4LinePicker"] .ap-opt-lead svg').count() == 1, "Workline trigger must render semantic SVG leading icon"
                    all_icon_d = page.evaluate("""() => document.querySelector('[data-picker-trigger="botV4LinePicker"] .ap-opt-lead svg path')?.getAttribute('d') || ''""")
                    page.click('[data-picker-trigger="botV4LinePicker"]')
                    page.locator('#apPopover[data-for-select="botV4LinePicker"]').wait_for(state="visible", timeout=5000)
                    assert page.locator('#apPopover[data-for-select="botV4LinePicker"] .ap-popover-opt .ap-opt-lead svg').count() >= 3, "Every workline option in popover must render its semantic SVG icon"
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(OUT_DIR / "05a-desktop-dark-workline-popover.png"))
                    # Switch to 'personal' (briefcase) -> verify leading icon updates dynamically, then switch to 'veeco' (folder) -> then back to '' (all lines / layers)
                    page.click('#apPopover[data-for-select="botV4LinePicker"] .ap-popover-opt[data-value="personal"]')
                    page.wait_for_timeout(180)
                    personal_icon_d = page.evaluate("""() => document.querySelector('[data-picker-trigger="botV4LinePicker"] .ap-opt-lead svg')?.innerHTML || ''""")
                    assert personal_icon_d and all_icon_d not in personal_icon_d, "Personal workline must switch trigger icon from layers to briefcase"
                    page.click('[data-picker-trigger="botV4LinePicker"]')
                    page.locator('#apPopover[data-for-select="botV4LinePicker"]').wait_for(state="visible", timeout=5000)
                    page.click('#apPopover[data-for-select="botV4LinePicker"] .ap-popover-opt[data-value="veeco"]')
                    page.wait_for_timeout(180)
                    repo_icon_d = page.evaluate("""() => document.querySelector('[data-picker-trigger="botV4LinePicker"] .ap-opt-lead svg')?.innerHTML || ''""")
                    assert repo_icon_d and repo_icon_d != personal_icon_d, "Project workline must switch trigger icon to folder"
                    page.click('[data-picker-trigger="botV4LinePicker"]')
                    page.locator('#apPopover[data-for-select="botV4LinePicker"]').wait_for(state="visible", timeout=5000)
                    page.click('#apPopover[data-for-select="botV4LinePicker"] .ap-popover-opt[data-value=""]')
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(OUT_DIR / "05-desktop-dark-unified-rail.png"))

                    # Navigate to Scheduled Tasks via bottom-left rail -> unified Bot rail persists on left & Master Bot shows urgent status pip!
                    page.click("#railSchedulesBtn")
                    page.locator("#appTitlebar .tb-crumb-cur", has_text="定时任务").wait_for(state="visible", timeout=5000)
                    assert page.locator("#sidebar .bot-group-rail").is_visible()
                    assert page.locator("#railSchedulesBtn.is-active").count() == 1
                    assert page.locator("#sidebar .bot-avatar-btn.is-active").count() == 0, "Bot avatar must deactivate while on Schedules"
                    assert page.locator("#sidebar .bot-avatar-btn.is-master .bot-status-pip.is-urgent").is_visible(), "Master Bot must show status pip on subpages when action_required > 0"
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "06-desktop-dark-schedules-with-unified-rail.png"))

                    # Click Master Bot avatar in persistent left rail -> immediately returns to Bot workspace!
                    page.locator("#sidebar .bot-avatar-btn.is-master").click()
                    page.locator(".bot-v4-shell").wait_for(state="visible", timeout=5000)
                    assert page.evaluate("() => page") == "bot"
                    assert page.locator("#sidebar .bot-avatar-btn.is-master.is-active").count() == 1

                    # Navigate to Team via unified left rail (or fallback panel) -> unified Bot rail persists, click Master Bot returns to Bot!
                    page.click('#sidebar [data-cmd="page"][data-key="team"], #botTaskPanel [data-cmd="page"][data-key="team"]')
                    page.locator("#sidebar .bot-group-rail").wait_for(state="visible", timeout=5000)
                    assert page.evaluate("() => page") == "team"
                    page.locator("#sidebar .bot-avatar-btn.is-master").click()
                    page.locator(".bot-v4-shell").wait_for(state="visible", timeout=5000)
                    assert page.evaluate("() => page") == "bot"

                    # Top-left nav group renders only [navback, navforward, jump]; left 64px rail never collapses
                    nav_cmds = page.evaluate(
                        "() => Array.from(document.querySelectorAll('#appTitlebar .tb-nav-group [data-cmd]')).map(el => el.dataset.cmd)"
                    )
                    assert nav_cmds == ["navback", "navforward", "jump"], f"Unexpected titlebar left nav buttons: {nav_cmds}"
                    page.keyboard.press("Meta+b")
                    page.wait_for_timeout(120)
                    assert page.locator("#workspace.sidebar-collapsed").count() == 0, "Cmd+B must not collapse the 64px rail"
                    assert 63 <= page.locator("#sidebar").bounding_box()["width"] <= 65

                    # macOS native fullscreen dark mode screenshot (verifies top-left nav spacing without traffic lights or collapse icon)
                    page.evaluate(
                        "() => { applyTheme('dark'); document.documentElement.classList.add('is-native-app', 'is-native-macos', 'is-native-fullscreen'); render(); }"
                    )
                    page.wait_for_timeout(180)
                    fs_left = page.evaluate(
                        """() => {
                            const back = document.querySelector('#appTitlebar [data-cmd="navback"]')?.getBoundingClientRect();
                            const centerEl = document.querySelector('#appTitlebar .tb-island-cluster') || document.querySelector('#appTitlebar .bot-tb-pill');
                            const pill = centerEl?.getBoundingClientRect();
                            return {
                                backLeft: back ? back.left : -1,
                                pillCenter: pill ? (pill.left + pill.right) / 2 : -1,
                                vwCenter: window.innerWidth / 2,
                            };
                        }"""
                    )
                    assert 10 <= fs_left["backLeft"] <= 20, f"Fullscreen navback left offset unexpected: {fs_left}"
                    assert abs(fs_left["pillCenter"] - fs_left["vwCenter"]) <= 1.5, f"Bot titlebar pill must stay centered: {fs_left}"
                    page.screenshot(path=str(OUT_DIR / "05b-desktop-dark-macos-fullscreen-no-collapse.png"))
                    page.evaluate(
                        "() => { document.documentElement.classList.remove('is-native-app', 'is-native-macos', 'is-native-fullscreen'); render(); }"
                    )
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(OUT_DIR / "05c-desktop-dark-windowed-no-collapse.png"))

                    # Conversational schedule inspection in Bot chat
                    page.fill("#agentInput", "看看我的定时任务")
                    page.keyboard.press("Enter")
                    page.locator(".bot-chat-msg", has_text="每日晨间研发简报").wait_for(state="visible", timeout=10000)
                    model.assert_called_once()

                    ctx.close()

                    # 2. Mobile 390x844 regression check
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mpage = mctx.new_page()
                    mpage.on("pageerror", lambda exc: errors.append(f"mobile.pageerror: {exc}"))
                    mpage.on("console", lambda msg: errors.append(f"mobile.console.{msg.type}: {msg.text}") if msg.type == "error" else None)

                    mpage.goto(base_url + "/#pair=rail-mob", wait_until="domcontentloaded")
                    mpage.wait_for_timeout(400)
                    mpage.evaluate("() => command('page', 'bot')")
                    mpage.locator(".bot-v4-shell .bot-grok-topbar").wait_for(state="visible", timeout=10000)
                    assert mpage.locator(".bot-group-rail").count() == 0, "Mobile Bot view must remove left 54px bot rail"
                    assert mpage.evaluate("() => Boolean(document.getElementById('mobileTabbarHost')?.hidden)"), "Mobile Tabbar must auto-hide in full-screen Grok Bot mode"
                    assert mpage.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
                    mpage.screenshot(path=str(OUT_DIR / "07-mobile-bot-rail.png"))

                    mpage.evaluate("() => command('page', 'knowledge')")
                    mpage.locator(".settings-page #set-sec-knowledge").wait_for(state="visible", timeout=5000)
                    assert mpage.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
                    mpage.screenshot(path=str(OUT_DIR / "08-mobile-settings-knowledge.png"))

                    mctx.close()
                    browser.close()
            finally:
                server.shutdown()

            assert not errors, "Browser console/page errors detected:\n" + "\n".join(errors)
            print(f"[verify_unified_rail_and_settings_menu_ui] All assertions passed! Screenshots in {OUT_DIR}")


if __name__ == "__main__":
    run()
