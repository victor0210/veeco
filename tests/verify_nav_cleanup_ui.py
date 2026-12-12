"""Playwright E2E & visual verification for hiding workflow & projects navigation entries."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("VEECO_NAV_CLEANUP_SHOTS", "/tmp/veeco-nav-cleanup-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-nav-cleanup-") as tmp, patch.dict(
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
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("nav-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("nav-mob"), now() + 900))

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

                    # 1. Desktop dark & light verification
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                    page = ctx.new_page()
                    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                    page.on("console", lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)

                    page.add_init_script("""() => {
                      if (!localStorage.getItem('apliot.theme.v1')) localStorage.setItem('apliot.theme.v1', 'dark');
                      if (!localStorage.getItem('apliot.navState.v1')) localStorage.setItem('apliot.navState.v1', JSON.stringify({ page: 'workflow' }));
                    }""")
                    page.goto(base_url + "/#pair=nav-desk", wait_until="domcontentloaded")
                    page.locator("#sidebar .bot-group-rail").wait_for(state="visible", timeout=15000)

                    # Saved 'workflow' nav state should redirect to 'bot'
                    active_page = page.evaluate("() => page")
                    assert active_page == "bot", f"Expected fallback to 'bot' from persisted 'workflow', got {active_page!r}"

                    # Unified single left rail (old .sb-rail / .sb-pane / outer theme & notch pet buttons retired)
                    assert page.locator(".bot-group-rail").count() == 1
                    assert page.locator(".sb-rail").count() == 0
                    assert page.locator(".sb-pane").count() == 0
                    assert page.locator("#notchPetToggle").count() == 0
                    assert page.locator("#themeToggle").count() == 0
                    assert page.locator("#sidebar #railSchedulesBtn").count() == 1
                    assert page.locator("#sidebar #settingsTriggerBtn").count() == 1

                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.setAttribute('data-theme', 'dark'); }")
                    page.wait_for_timeout(150)
                    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "dark", "Expected dark theme before dark screenshot"
                    page.screenshot(path=str(OUT_DIR / "desktop_dark_rail.png"))

                    # Verify overview popover excludes 'projects'
                    page.evaluate("() => toggleOverviewPopover()")
                    page.locator("#apOverviewPopover").wait_for(state="visible", timeout=5000)
                    assert page.locator('#apOverviewPopover [data-cmd="page"][data-key="projects"]').count() == 0
                    page.evaluate("() => closeOverviewPopover()")

                    # Verify light theme too
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); else document.documentElement.setAttribute('data-theme', 'light'); }")
                    page.wait_for_timeout(150)
                    assert page.evaluate("() => document.documentElement.getAttribute('data-theme')") == "light", "Expected light theme before light screenshot"
                    page.screenshot(path=str(OUT_DIR / "desktop_light_rail.png"))

                    # Verify Cmd+K quick jump excludes workflow, projects, office & skins
                    page.evaluate("() => jump()")
                    page.locator("#jumpResults").wait_for(state="visible", timeout=5000)
                    idle_jump_keys = page.evaluate("""() => Array.from(document.querySelectorAll('#jumpResults [data-cmd="page"]')).map(el => el.dataset.key)""")
                    for hidden_key in ("workflow", "projects", "office", "skins", "agent"):
                        assert hidden_key not in idle_jump_keys, f"Hidden page {hidden_key!r} leaked into idle jump list: {idle_jump_keys}"
                    page.fill("#jumpQuery", "工作流")
                    page.wait_for_timeout(150)
                    assert page.locator('#jumpResults [data-cmd="page"][data-key="workflow"]').count() == 0
                    page.fill("#jumpQuery", "目标")
                    page.wait_for_timeout(150)
                    assert page.locator('#jumpResults [data-cmd="page"][data-key="projects"]').count() == 0
                    page.fill("#jumpQuery", "办公室")
                    page.wait_for_timeout(150)
                    assert page.locator('#jumpResults [data-cmd="page"][data-key="office"]').count() == 0

                    # Verify persisted 'projects', 'office', 'skins', and retired desktop 'agent' fall back to 'bot'
                    for legacy_page in ("projects", "office", "skins", "agent"):
                        page.evaluate("""(p) => localStorage.setItem('apliot.navState.v1', JSON.stringify({ page: p }))""", legacy_page)
                        page.reload(wait_until="domcontentloaded")
                        page.locator("#sidebar .bot-group-rail").wait_for(state="visible", timeout=15000)
                        assert page.evaluate("() => page") == "bot", f"Expected fallback to 'bot' from persisted {legacy_page!r}"

                    ctx.close()

                    # 2. Mobile 390x844 verification
                    mctx = browser.new_context(viewport={"width": 390, "height": 844})
                    mpage = mctx.new_page()
                    mpage.on("pageerror", lambda exc: errors.append(f"mobile.pageerror: {exc}"))
                    mpage.on("console", lambda msg: errors.append(f"mobile.console.{msg.type}: {msg.text}") if msg.type == "error" else None)

                    mpage.goto(base_url + "/#pair=nav-mob", wait_until="domcontentloaded")
                    mpage.locator('[data-cmd="mopendrawer"]').first.wait_for(state="visible", timeout=15000)
                    mpage.locator('[data-cmd="mopendrawer"]').first.click()
                    mpage.locator(".mc-drawer-nav-item").first.wait_for(state="visible", timeout=5000)
                    drawer_keys = mpage.evaluate("""() => Array.from(document.querySelectorAll('.mc-drawer-nav-item[data-cmd="page"]')).map(el => el.dataset.key)""")
                    for hidden_key in ("workflow", "projects", "office", "skins"):
                        assert hidden_key not in drawer_keys, f"Hidden page {hidden_key!r} leaked into mobile drawer: {drawer_keys}"
                    mpage.screenshot(path=str(OUT_DIR / "mobile_drawer.png"))

                    # Mobile terminal tools grid
                    mpage.evaluate("() => { if (typeof closeMobileOverlays === 'function') closeMobileOverlays(true); page = 'mterminal'; render(); }")
                    mpage.locator(".mc-terminal-page").wait_for(state="visible", timeout=5000)
                    term_keys = mpage.evaluate("""() => Array.from(document.querySelectorAll('.mc-terminal-page [data-cmd="page"]')).map(el => el.dataset.key)""")
                    for hidden_key in ("workflow", "projects", "office", "skins"):
                        assert hidden_key not in term_keys, f"Hidden page {hidden_key!r} leaked into mobile terminal tools: {term_keys}"
                    overflow = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                    assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
                    mpage.screenshot(path=str(OUT_DIR / "mobile_terminal.png"))

                    mctx.close()
                    browser.close()
            finally:
                server.shutdown()
                server.server_close()

            assert not errors, f"Runtime browser errors: {errors}"
            print(f"[verify_nav_cleanup_ui] ALL PASSED. Shots: {OUT_DIR}")


if __name__ == "__main__":
    run()
