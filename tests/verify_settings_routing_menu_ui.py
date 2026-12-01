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

            # Desktop checks: first test lightweight strategy creation directly from Office composer cascade popover
            b.goto(url + "/#pair=desk-secret", wait_until="domcontentloaded")
            b.locator("#officeCanvas").wait_for(state="visible")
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

            # Now open Settings modal and check clean separation & slimmed 调度策略 page
            b.get_by_role("button", name="接入与设置", exact=True).click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")

            # Verify menu order & clean separation from 本机 Agent
            nav_items = b.evaluate("""() => Array.from(document.querySelectorAll('#settingsModalRoot .set-nav-item')).map(el => ({
                id: el.dataset.key,
                label: el.querySelector('.set-nav-label')?.textContent?.trim(),
            }))""")
            nav_ids = [x["id"] for x in nav_items]
            assert nav_ids[:4] == ["set-sec-ai", "set-sec-models", "set-sec-routing", "set-sec-appearance"], nav_items
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-routing-box").count() == 0, "Routing box must not appear inside #set-sec-ai"
            b.screenshot(path=str(OUT_DIR / "01-desktop-settings-ai-clean-dark.png"))

            # Click 调度策略 menu item -> smart mode + canvas mode + collapsed advanced fold
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for(state="visible")
            _assert_no_bare_selects(b)
            assert b.locator("#settingsModalRoot .set-pane-title").inner_text().strip() == "调度策略"
            assert b.locator("#settingsModalRoot #set-sec-routing .lw-routing-head strong").inner_text().strip() != "调度策略"
            assert b.locator("#settingsModalRoot #set-sec-routing .rc-profiles-card .rc-prof-row").count() == 1
            assert not b.locator("#settingsModalRoot #routingAdvFold").evaluate("el => el.open"), "Advanced fold must be collapsed by default"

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
