"""Isolated Playwright E2E + visual self-review for extracting 调度策略 into its own Settings menu (#set-sec-routing)."""
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(
    os.environ.get(
        "APLIOT_UI_SCREENSHOTS",
        "/tmp/settings_routing_shots",
    )
)


def _assert_no_bare_selects(page):
    bad = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.closest('.select-pill.is-custom-picker')) return false;
        const st = getComputedStyle(s);
        if (st.display === 'none' || st.visibility === 'hidden') return false;
        const r = s.getBoundingClientRect();
        return r.width > 2 && r.height > 2;
    }).length""")
    assert bad == 0, f"Found {bad} bare visible <select> element(s)"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-routing-menu-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        s = Store(folder)
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("providers:cli", json.dumps({"codex": {"enabled": True}, "claude": {"enabled": True}})),
            )

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        try:
            with s.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-secret"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-secret"), now() + 900))

            ctx_desk = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            ctx_mob = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            b = ctx_desk.new_page()
            a = ctx_mob.new_page()
            for pg, tag in ((b, "desktop"), (a, "mobile")):
                pg.set_default_timeout(12000)
                pg.on("pageerror", lambda err, t=tag: errors.append(f"{t}:pageerror:{err}"))
                pg.on("console", lambda msg, t=tag: errors.append(f"{t}:console:{msg.text}") if ("Content Security Policy" in msg.text or msg.type == "error") else None)

            # Desktop checks: lands on Messages (agent) by default, rail order has agent #1, office in bottom foot, no #refresh
            b.goto(url + "/#pair=desk-secret", wait_until="domcontentloaded")
            b.locator("#agentInput").wait_for(state="visible")
            assert b.locator("#nav .sb-rail-btn").first.get_attribute("data-key") == "agent", "First rail item must be agent (messages)"
            assert b.locator('#officeNav [data-cmd="page"][data-key="office"]').count() == 1, "Office button must sit in bottom rail foot"
            assert b.locator("#refresh").count() == 0, "Bottom #refresh button must be removed"
            office_idle_style = b.evaluate("""() => {
                const el = document.querySelector('#officeNav .sb-rail-btn');
                const cs = el ? getComputedStyle(el) : null;
                return cs ? { bg: cs.backgroundColor, bgImg: cs.backgroundImage, border: cs.borderTopWidth, shadow: cs.boxShadow, active: el.classList.contains('active') } : null;
            }""")
            assert office_idle_style and not office_idle_style["active"], f"Office nav must not be active on default Messages page: {office_idle_style}"
            assert office_idle_style["bg"] in ("rgba(0, 0, 0, 0)", "transparent") and office_idle_style["bgImg"] == "none", f"Idle office nav must not be highlighted: {office_idle_style}"
            assert office_idle_style["border"] == "0px" and office_idle_style["shadow"] == "none", f"Idle office nav must have no border/shadow glow: {office_idle_style}"
            pet_idle_bg = b.evaluate("getComputedStyle(document.querySelector('#notchPetToggle')).backgroundColor")
            assert pet_idle_bg in ("rgba(0, 0, 0, 0)", "transparent"), f"Notch pet toggle should use dot only, no active tile highlight: {pet_idle_bg}"
            assert b.locator("#notchPetToggle svg.icon-color").count() == 1, "Notch pet rail button must render colorful icon-color SVG"
            b.evaluate("applyTheme('dark'); render();")
            b.wait_for_timeout(80)
            dark_chrome = b.evaluate("""() => ({
                sb: getComputedStyle(document.querySelector('#sidebar')).backgroundColor,
                rail: getComputedStyle(document.querySelector('.sb-rail')).backgroundColor,
                tb: getComputedStyle(document.querySelector('#appTitlebar')).backgroundColor,
            })""")
            assert dark_chrome == {"sb": "rgb(15, 16, 19)", "rail": "rgb(10, 11, 14)", "tb": "rgb(15, 16, 19)"}, f"Dark chrome mismatch: {dark_chrome}"
            b.screenshot(path=str(OUT_DIR / "00a-desktop-rail-office-idle-dark.png"))
            b.locator("#themeToggle").click()
            b.wait_for_timeout(80)
            light_chrome = b.evaluate("""() => ({
                sb: getComputedStyle(document.querySelector('#sidebar')).backgroundColor,
                rail: getComputedStyle(document.querySelector('.sb-rail')).backgroundColor,
                tb: getComputedStyle(document.querySelector('#appTitlebar')).backgroundColor,
            })""")
            assert light_chrome == {"sb": "rgb(242, 244, 247)", "rail": "rgb(233, 236, 239)", "tb": "rgb(242, 244, 247)"}, f"Light chrome must follow light theme: {light_chrome}"
            b.screenshot(path=str(OUT_DIR / "00a-desktop-rail-office-idle-light.png"))
            assert b.locator('.sb-sec-btn[data-cmd="orgviewmenu"]').count() == 0
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator("#apSessionMenu.ap-org-menu").wait_for(state="visible")
            menu_bg = b.evaluate("getComputedStyle(document.querySelector('#apSessionMenu.ap-org-menu')).backgroundColor")
            assert menu_bg == "rgb(255, 255, 255)", f"Dropdown menu must use light surface in light theme, got {menu_bg}"
            b.screenshot(path=str(OUT_DIR / "00a-desktop-light-sb-menu.png"))
            b.keyboard.press("Escape")

            # Zoom layout stability checks (75% zoomed-out & 125% zoomed-in under CSS zoom + macOS traffic-light clearance)
            b.evaluate("document.documentElement.classList.add('is-native-app', 'is-native-macos'); document.documentElement.dataset.webZoom = '75'; document.documentElement.dataset.zoomPct = '75';")
            b.wait_for_timeout(80)
            z75 = b.evaluate("""() => {
                const ws = document.querySelector('#workspace').getBoundingClientRect();
                const sb = document.querySelector('#sidebar').getBoundingClientRect();
                const root = document.querySelector('#root').getBoundingClientRect();
                const toggle = document.querySelector('#appTitlebar [data-cmd="togglesidebar"]').getBoundingClientRect();
                return { vh: window.innerHeight, wsH: ws.height, sbBottom: sb.bottom, rootBottom: root.bottom, toggleLeft: toggle.left };
            }""")
            assert abs(z75["wsH"] - z75["vh"]) <= 2, f"75% zoom must fill full viewport height without bottom void: {z75}"
            assert z75["sbBottom"] >= z75["vh"] - 2 and z75["rootBottom"] >= z75["vh"] - 10, f"75% zoom sidebar/root cut short: {z75}"
            assert z75["toggleLeft"] >= 76, f"75% zoom macOS sidebar toggle collides with traffic lights: {z75}"
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator("#apSessionMenu.ap-org-menu").wait_for(state="visible")
            z75_menu = b.evaluate("""() => {
                const btn = document.querySelector('#appTitlebar [data-cmd="sessionmenu"]').getBoundingClientRect();
                const m = document.querySelector('#apSessionMenu.ap-org-menu').getBoundingClientRect();
                return { dx: Math.abs(m.right - btn.right), dy: m.top - btn.bottom };
            }""")
            assert z75_menu["dx"] <= 4 and 0 <= z75_menu["dy"] <= 14, f"75% zoom popover misaligned: {z75_menu}"
            b.screenshot(path=str(OUT_DIR / "00d-desktop-zoom-75-light-menu.png"))
            b.keyboard.press("Escape")
            b.evaluate("applyTheme('dark'); render();")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "00e-desktop-zoom-75-dark.png"))
            b.evaluate("document.documentElement.dataset.webZoom = '125'; document.documentElement.dataset.zoomPct = '125';")
            b.wait_for_timeout(80)
            z125 = b.evaluate("({ vh: window.innerHeight, wsH: document.querySelector('#workspace').getBoundingClientRect().height })")
            assert abs(z125["wsH"] - z125["vh"]) <= 2, f"125% zoom must not overflow viewport height: {z125}"
            b.screenshot(path=str(OUT_DIR / "00f-desktop-zoom-125-dark.png"))
            b.evaluate("delete document.documentElement.dataset.webZoom; delete document.documentElement.dataset.zoomPct; document.documentElement.classList.remove('is-native-app', 'is-native-macos');")
            b.wait_for_timeout(60)

            # Rail-only contextual sidebar pane checks (schedules/workflow/today auto-collapse .sb-pane to 54px rail)
            b.locator('#nav [data-cmd="page"][data-key="schedules"]').click()
            b.locator("#workspace.sidebar-collapsed").wait_for(state="attached")
            sched_sb = b.evaluate("""() => {
                const rc = document.querySelector('#railConnection');
                return {
                    sbW: Math.round(document.querySelector('#sidebar').getBoundingClientRect().width),
                    railW: Math.round(document.querySelector('.sb-rail').getBoundingClientRect().width),
                    paneDisplay: getComputedStyle(document.querySelector('.sb-pane')).display,
                    railConnDisplay: getComputedStyle(rc).display,
                    railConnTag: rc.tagName,
                    railConnCmd: rc.dataset.cmd || '',
                    railConnHasSvg: Boolean(rc.querySelector('svg')),
                    railConnHasOkDot: Boolean(rc.querySelector('.conn-dot.is-ok')),
                };
            }""")
            assert sched_sb == {
                "sbW": 54,
                "railW": 54,
                "paneDisplay": "none",
                "railConnDisplay": "grid",
                "railConnTag": "BUTTON",
                "railConnCmd": "connectmobile",
                "railConnHasSvg": True,
                "railConnHasOkDot": True,
            }, f"Schedules must auto-collapse to 54px rail-only with phone+dot button: {sched_sb}"
            b.screenshot(path=str(OUT_DIR / "00g-desktop-schedules-rail-only-dark.png"))
            # Clicking collapsed rail phone+dot button opens Connect Mobile modal directly
            b.locator("#railConnection").click()
            b.locator("dialog#modal[open]").wait_for(state="visible")
            assert "连接手机" in b.locator("dialog#modal").inner_text() or "手机" in b.locator("dialog#modal").inner_text()
            b.keyboard.press("Escape")
            b.locator("dialog#modal").wait_for(state="hidden")
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "00h-desktop-schedules-rail-only-light.png"))
            # Manual toggle on schedules temporarily opens .sb-pane (and hides #railConnection), then returning to Messages restores open state
            b.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
            b.wait_for_timeout(60)
            assert b.evaluate("Math.round(document.querySelector('#sidebar').getBoundingClientRect().width)") >= 240, "Manual toggle on schedules should open .sb-pane"
            assert b.evaluate("getComputedStyle(document.querySelector('#railConnection')).display") == "none", "Expanded sidebar must hide #railConnection"
            b.locator('#nav [data-cmd="page"][data-key="today"]').click()
            b.wait_for_timeout(60)
            assert b.evaluate("Math.round(document.querySelector('#sidebar').getBoundingClientRect().width)") == 54, "Today page must default to 54px rail-only"
            b.locator('#nav [data-cmd="page"][data-key="agent"]').click()
            b.wait_for_timeout(60)
            assert b.evaluate("Math.round(document.querySelector('#sidebar').getBoundingClientRect().width)") >= 240, "Returning to Messages must restore .sb-pane"
            b.evaluate("applyTheme('dark'); render();")
            b.wait_for_timeout(60)
            b.locator('#officeNav [data-cmd="page"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for(state="visible")
            office_active_style = b.evaluate("""() => {
                const el = document.querySelector('#officeNav .sb-rail-btn');
                const cs = el ? getComputedStyle(el) : null;
                return cs ? { bg: cs.backgroundColor, active: el.classList.contains('active') } : null;
            }""")
            assert office_active_style and office_active_style["active"] and office_active_style["bg"] not in ("rgba(0, 0, 0, 0)", "transparent"), f"Active office nav should highlight cleanly: {office_active_style}"
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            b.locator('#apPopover [data-cmd="newroutingprofilemodal"]').wait_for(state="visible")
            b.locator('#apPopover [data-cmd="newroutingprofilemodal"]').click()
            b.locator("dialog#modal.routing-profile-modal").wait_for(state="visible")
            assert b.locator("#settingsModalRoot").is_hidden(), "Adding strategy from composer must not jump into full Settings"
            assert b.evaluate("document.activeElement?.id === 'routingProfileName'")
            _assert_no_bare_selects(b)
            b.screenshot(path=str(OUT_DIR / "00-desktop-profile-modal-empty-dark.png"))
            # Apply one-click preset & verify save-and-use binds directly to composer
            b.locator('dialog#modal [data-cmd="rpmapplypreset"][data-key="code_delivery"]').click()
            assert b.locator("dialog#modal #routingProfileName").input_value() == "代码深度交付"
            b.screenshot(path=str(OUT_DIR / "00b-desktop-profile-modal-preset-dark.png"))
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "00c-desktop-profile-modal-preset-light.png"))
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('dialog#modal [data-cmd="saveroutingprofilemodal"]').click()
            b.locator("dialog#modal").wait_for(state="hidden")
            assert "代码深度交付" in b.locator('[data-picker-trigger="officeOmniAgent"]').inner_text()

            # Seed mixed built-in + custom agent health states to verify ALL 4 states (待检查/正常/异常/检查中…)
            with s.tx() as db:
                cfg_row = db.execute("SELECT value FROM meta WHERE key='providers:config'").fetchone()
                cfg_obj = json.loads(cfg_row["value"]) if cfg_row and cfg_row["value"] else {}
                cfg_obj["cli_health"] = {
                    "codex": {
                        "verified_at": now(), "last_checked_at": now(), "last_latency_ms": 2100,
                        "health_status": "healthy", "health_summary": "", "last_error": "",
                    },
                }
                cfg_obj["custom_agents"] = {
                    "cli:hermes": {
                        "id": "cli:hermes", "slug": "hermes", "name": "Hermes Agent",
                        "command": "python3", "args": ["-c", "print('OK')"], "prompt_mode": "arg",
                        "capabilities": ["code", "analysis"], "source": "agent_scan", "status": "active", "enabled": True,
                        "verified_at": now(), "last_checked_at": now(), "last_latency_ms": 4800, "health_status": "healthy",
                    },
                    "cli:cursor_agent": {
                        "id": "cli:cursor_agent", "slug": "cursor_agent", "name": "Cursor Agent CLI",
                        "command": "python3", "args": ["-c", "import sys; sys.exit(1)"], "prompt_mode": "arg",
                        "capabilities": ["code"], "source": "agent_scan", "status": "active", "enabled": True,
                        "verified_at": 0, "last_checked_at": now(), "health_status": "auth_required",
                        "health_summary": "尚未登录或缺少 API 密钥",
                        "last_error": "Error: Authentication required. Please run 'agent login' first, or set CURSOR_API_KEY.",
                        "fix_kind": "terminal_login", "fix_label": "终端登录", "fix_command": "cursor-agent login",
                    },
                    "cli:openclaw": {
                        "id": "cli:openclaw", "slug": "openclaw", "name": "OpenClaw CLI",
                        "command": "python3", "args": ["-c", "import sys; sys.exit(1)"], "prompt_mode": "arg",
                        "capabilities": ["code"], "source": "agent_scan", "status": "active", "enabled": True,
                        "verified_at": 0, "last_checked_at": now(), "health_status": "config_error",
                        "health_summary": "配置文件含失效字段「allowConversationAccess」，可一键修复",
                        "last_error": 'Config invalid Unrecognized key: "allowConversationAccess" Run: openclaw doctor --fix',
                        "fix_kind": "auto_fix", "fix_label": "一键修复", "fix_command": "openclaw doctor --fix",
                    },
                }
                db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES('providers:config', ?)", (json.dumps(cfg_obj),))
            b.evaluate("() => refresh()")
            # Now open Settings modal and check unified 本机 Agent list (ALL rows have 4-state health badges!)
            b.get_by_role("button", name="接入与设置", exact=True).click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-custom-agent-box").count() == 0, "Must merge into unified agent list"
            total_cards = b.locator("#settingsModalRoot #set-sec-ai .lw-agent-list .lw-agent-card").count()
            total_badges = b.locator("#settingsModalRoot #set-sec-ai .lw-agent-list .lw-health-badge").count()
            assert total_cards >= 5 and total_badges == total_cards, f"Every agent card must show a health badge ({total_badges}/{total_cards})"
            # Verify no typo '联通', no duplicate right-side 复检/测试中 buttons, and model-refresh icon sits in right controls (not next to health badge)
            ai_text = b.locator("#settingsModalRoot").inner_text()
            assert "联通" not in ai_text, f"Found typo '联通' in settings UI"
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-agent-lead .lw-model-refresh-btn").count() == 0, "Model refresh icon must not sit beside health badge"
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-agent-ext-acts [data-cmd='testcustomagent']").count() == 0, "Custom rows must not duplicate health re-check button on right"
            # Verify loading state (检查中…) renders cleanly on both built-in CLI row and header button
            b.evaluate("() => { onboardingUi.checkAllBusy = true; onboardingUi.checkingAgentIds.add('claude'); onboardingUi.checkingAgentIds.add('cli:hermes'); render(); }")
            assert b.locator('#settingsModalRoot [data-cmd="checkallcustomagents"]').inner_text().strip() == "检查中…"
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-health-badge.is-loading").count() == 2
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-health-badge.is-ok").count() >= 1
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-health-badge.is-err").count() == 2
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-health-badge.is-muted").count() >= 1
            assert b.locator('#settingsModalRoot [data-cmd="checkallcustomagents"]').count() == 1
            assert b.locator('#settingsModalRoot .set-pane-head-acts [data-cmd="openagentonboard"]').count() == 1
            assert b.locator('#settingsModalRoot .set-pane-head-acts [data-cmd="openagentonboard"]').inner_text().strip() == "接入新 Agent +"
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-agent-foot-right").count() == 0, "Bottom 3 onboarding buttons must be merged into top header"
            assert b.locator("#settingsModalRoot #set-sec-ai .set-diag-fold").count() == 0, "Underlying diagnostics fold must be removed from 本机 Agent"
            assert b.locator('#settingsModalRoot #set-sec-ai [data-cmd="repaircustomagent"]').count() == 1
            assert b.locator('#settingsModalRoot #set-sec-ai [data-cmd="logincustomagent"]').count() == 1
            assert b.locator('#settingsModalRoot #set-sec-ai [data-cmd="disableunhealthyagents"]').count() == 1

            # Verify menu order & clean separation from 本机 Agent
            nav_items = b.evaluate("""() => Array.from(document.querySelectorAll('#settingsModalRoot .set-nav-item')).map(el => ({
                id: el.dataset.key,
                label: el.querySelector('.set-nav-label')?.textContent?.trim(),
            }))""")
            nav_ids = [x["id"] for x in nav_items]
            assert nav_ids[:4] == ["set-sec-ai", "set-sec-models", "set-sec-routing", "set-sec-appearance"], nav_items
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-routing-box").count() == 0, "Routing box must not appear inside #set-sec-ai"
            b.screenshot(path=str(OUT_DIR / "01-desktop-settings-ai-clean-dark.png"))
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "01b-desktop-settings-ai-clean-light.png"))
            b.evaluate("() => { onboardingUi.checkAllBusy = false; onboardingUi.checkingAgentIds.clear(); document.documentElement.dataset.theme = 'dark'; render(); }")

            # Click 调度策略 menu item -> smart mode + canvas mode + collapsed advanced fold
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for(state="visible")
            _assert_no_bare_selects(b)
            assert b.locator("#settingsModalRoot .set-pane-title").inner_text().strip() == "调度策略"
            assert b.locator("#settingsModalRoot #set-sec-routing .lw-routing-head strong").inner_text().strip() != "调度策略"
            assert b.locator("#settingsModalRoot #set-sec-routing .rc-profiles-card .rc-prof-row").count() == 1
            assert not b.locator("#settingsModalRoot #routingAdvFold").evaluate("el => el.open"), "Advanced fold must be collapsed by default"
            # Anti-slop monochrome & flat-hierarchy assertions (VEECO-UI-003)
            assert b.locator("#settingsModalRoot #set-sec-routing .rc-sec-ico, #settingsModalRoot #set-sec-routing .rc-mini-ico, #settingsModalRoot #set-sec-routing .rc-row-ico, #settingsModalRoot #set-sec-routing .rc-role-ico").count() == 0, "Routing page must not render decorative rainbow icon boxes"
            inactive_nav_colors = b.evaluate("""() => Array.from(document.querySelectorAll('#settingsModalRoot .set-nav-item:not(.is-active) .set-nav-ico')).map(el => getComputedStyle(el).color)""")
            assert len(set(inactive_nav_colors)) == 1, f"Settings sidebar icons must stay uniform monochrome, got {set(inactive_nav_colors)}"

            # Switch to smart mode (auto) -> verify strategy preset, NL preference, and simulator inside Advanced fold
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot #set-sec-routing [data-cmd="setroutingmode"][data-key="auto"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .rc-strategy-row").wait_for(state="visible")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="setroutingstrategy"][data-key="fast"]').click()
            assert b.locator('#settingsModalRoot [data-cmd="setroutingstrategy"][data-key="fast"].is-active').count() == 1
            b.locator("#settingsModalRoot #routingNlPref").fill("改代码优先 Codex，方案分析用 Claude")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="saveroutingnl"]').click()
            assert b.locator("#settingsModalRoot .rc-parsed-chips .chip").count() >= 2
            b.screenshot(path=str(OUT_DIR / "02-desktop-settings-routing-auto-dark.png"))
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="setroutingstrategy"][data-key="balanced"]').click()

            # Switch to role canvas mode & assert clean 3 compact cards + live picker + add/reset stage
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot #set-sec-routing [data-cmd="setroutingmode"][data-key="role"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .lw-routing-grid").wait_for(state="visible")
            assert b.locator("#settingsModalRoot #set-sec-routing .lw-routing-grid .lw-routing-slot").count() == 3
            assert b.locator("#settingsModalRoot #set-sec-routing .rc-palette").count() == 0
            assert b.locator("#settingsModalRoot #set-sec-routing .rc-assigned-pill").count() == 0
            b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#apPopover [data-value="claude"]').click()
            assert "Claude Code" in b.locator("#settingsModalRoot .lw-routing-flow-pill strong").inner_text()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot .lw-routing-flow-pill [data-cmd="addroutingstage"]').click()
            assert b.locator("#settingsModalRoot .rc-stage-flow .lw-routing-slot").count() == 4
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="resetroutingstages"]').click()
            assert b.locator("#settingsModalRoot .lw-routing-grid .lw-routing-slot").count() == 3
            b.screenshot(path=str(OUT_DIR / "03b-desktop-settings-routing-role-dark.png"))
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "03-desktop-settings-routing-role-light.png"))

            # Expand Advanced fold -> verify brief-plan switch, simulator, and fullscreen studio
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.locator("#settingsModalRoot #routingAdvFold > summary").click()
            b.locator('#settingsModalRoot #set-sec-routing [data-cmd="openroutingfullscreen"]').wait_for(state="visible")
            assert b.locator("#settingsModalRoot #routingBriefPlanSwitch").get_attribute("aria-checked") == "true"
            b.locator('#settingsModalRoot #set-sec-routing [data-cmd="openroutingfullscreen"]').scroll_into_view_if_needed()
            b.wait_for_timeout(100)
            b.screenshot(path=str(OUT_DIR / "03c-desktop-settings-routing-adv-dark.png"))
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "03d-desktop-settings-routing-adv-light.png"))
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(60)
            b.locator("#settingsModalRoot #routingSimInput").fill("帮我改下登录接口并跑单元测试")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing/simulate") and res.status == 200):
                b.locator('#settingsModalRoot .rc-sim-input-row [data-cmd="simulaterouting"]').click()
            b.locator("#settingsModalRoot .rc-sim-result").wait_for(state="visible")
            b.locator('#settingsModalRoot #set-sec-routing [data-cmd="openroutingfullscreen"]').click()
            b.locator("#routingCanvasFsRoot .rc-fs-dialog").wait_for(state="visible")
            assert b.locator("#routingCanvasFsRoot .rc-palette").count() == 0
            assert b.locator("#routingCanvasFsRoot .rc-assigned-pill").count() == 0
            b.screenshot(path=str(OUT_DIR / "05-desktop-routing-fullscreen-dark.png"))
            b.keyboard.press("Escape")
            b.locator("#routingCanvasFsRoot").wait_for(state="hidden")
            assert b.locator("#settingsModalRoot .settings-dialog").is_visible()

            # Edit saved profile from Settings -> opens focused modal without mutating global defaults
            b.locator('#settingsModalRoot .rc-prof-row [data-cmd="editroutingprofile"]').first.click()
            b.locator("dialog#modal.routing-profile-modal #routingProfileName").wait_for(state="visible")
            assert b.locator("dialog#modal #routingProfileName").input_value() == "代码深度交付"
            b.locator('dialog#modal [data-cmd="closemodal"]').click()
            b.locator("dialog#modal").wait_for(state="hidden")

            # Deep-link test: opensettings with set-sec-routing:new opens lightweight modal and focuses #routingProfileName
            b.evaluate("() => command('opensettings', 'set-sec-routing:new')")
            b.locator("dialog#modal.routing-profile-modal #routingProfileName").wait_for(state="visible")
            assert b.evaluate("document.activeElement?.id === 'routingProfileName'")
            b.locator('dialog#modal [data-cmd="closemodal"]').click()
            b.locator("dialog#modal").wait_for(state="hidden")

            # Mobile narrow viewport check (390x844)
            a.goto(url + "/#pair=mob-secret", wait_until="domcontentloaded")
            a.locator(".mc-home-page").wait_for(state="visible")
            a.locator('[data-cmd="mopendrawer"]:visible').first.click()
            a.locator(".mc-drawer-panel").wait_for(state="visible")
            a.locator('.mc-drawer-nav-item[data-cmd="page"][data-key="settings"]').click()
            a.locator(".mc-drawer-panel").wait_for(state="detached")
            a.locator("#set-sec-ai .lw-agent-list").wait_for(state="visible")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            _assert_no_bare_selects(a)
            a.screenshot(path=str(OUT_DIR / "04a-mobile-settings-ai-unified.png"))
            a.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-routing"]').wait_for(state="visible")
            a.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            a.locator("#set-sec-routing .lw-routing-box").wait_for(state="visible")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            _assert_no_bare_selects(a)
            a.screenshot(path=str(OUT_DIR / "04-mobile-settings-routing.png"))
            a.locator('#set-sec-routing [data-cmd="newroutingprofile"]').click()
            a.locator("dialog#modal.routing-profile-modal").wait_for(state="visible")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            _assert_no_bare_selects(a)
            a.screenshot(path=str(OUT_DIR / "04b-mobile-profile-modal.png"))

            assert not errors, errors
            print("Settings Routing Menu E2E passed (0 errors, clean separation & deep-link verified).")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
