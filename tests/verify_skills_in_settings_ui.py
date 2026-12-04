"""Playwright E2E & visual verification for folding Skills module into Settings (#set-sec-skills)."""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, digest, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-skills-settings-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        skills_home = Path(tmp) / "skills-home"
        for slug, name, desc in (
            ("demo-audit", "Demo Audit", "Review diffs and verify edge cases before delivery"),
            ("codex-helper", "Codex Helper", "Fast codebase exploration and verification checklist"),
            ("ui-polish", "UI Polish", "Audit typography, spacing, and contrast across themes"),
            ("release-guard", "Release Guard", "Pre-release smoke checks and rollback safety"),
        ):
            d = skills_home / ".agents" / "skills" / slug
            d.mkdir(parents=True, exist_ok=True)
            (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {desc}\n---\n\n# {name}\n\n{desc}\n", encoding="utf-8")
        (skills_home / ".codex" / "skills").mkdir(parents=True, exist_ok=True)
        os.symlink(str(skills_home / ".agents" / "skills" / "demo-audit"), str(skills_home / ".codex" / "skills" / "demo-audit"))
        (skills_home / ".claude" / "skills").mkdir(parents=True, exist_ok=True)
        os.symlink(str(skills_home / ".agents" / "skills" / "demo-audit"), str(skills_home / ".claude" / "skills" / "demo-audit"))

        with patch.dict(
            os.environ,
            {
                "APLIOT_AGENT_MODE": "local",
                "APLIOT_DISABLE_LARK_PROBE": "1",
                "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
                "APLIOT_SKILLS_HOME": str(skills_home),
            },
        ), sync_playwright() as p:
            st = Store(tmp)
            with st.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-sk"), now() + 900))
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-sk"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{port}"
            errors: list[str] = []

            try:
                browser = p.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1366, "height": 860}, device_scale_factor=2)
                page = ctx.new_page()
                page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
                page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

                page.goto(base_url + "/#pair=desk-sk", wait_until="networkidle")
                page.locator("#officeCanvas, .agent-workspace").first.wait_for(timeout=10000)

                # 1) Left icon rail must NOT have standalone skills button
                assert page.locator('#nav [data-cmd="page"][data-key="skills"]').count() == 0

                # 2) Dark mode: open Settings -> click Skills tab (#set-sec-skills)
                page.evaluate("""() => {
                    document.documentElement.setAttribute('data-theme', 'dark');
                    localStorage.setItem('apliot_theme', 'dark');
                    localStorage.setItem('apliot_bubble_skin', 'codex');
                }""")
                page.locator('#settingsNav [data-cmd="page"][data-key="settings"]').click()
                page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-skills"]').click()
                page.locator("#settingsModalRoot #set-sec-skills .sk-row").first.wait_for(state="visible", timeout=8000)
                page.wait_for_timeout(160)

                checks = page.evaluate("""() => {
                    const sm = document.getElementById('settingsModalRoot');
                    const nakedSelects = [...document.querySelectorAll('select')].filter(s => {
                        const cs = getComputedStyle(s);
                        const r = s.getBoundingClientRect();
                        return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2 && !s.classList.contains('sr-only');
                    }).length;
                    return {
                        rows: sm ? sm.querySelectorAll('#set-sec-skills .sk-row').length : 0,
                        hasSearch: Boolean(sm?.querySelector('#skillsSearchInput')),
                        hasScopePicker: Boolean(sm?.querySelector('.sk-scope-picker .ap-picker-btn')),
                        hasNewBtn: Boolean(sm?.querySelector('[data-cmd="skillnew"]')),
                        hasSyncBtn: Boolean(sm?.querySelector('[data-cmd="skillsyncall"]')),
                        nakedSelects,
                    };
                }""")
                assert checks["rows"] >= 4 and checks["hasSearch"] and checks["hasScopePicker"] and checks["hasNewBtn"] and checks["hasSyncBtn"], checks
                assert checks["nakedSelects"] == 0, checks
                page.screenshot(path=str(out_dir / "01_settings_skills_dark.png"))

                # 3) Test live search filtering, scope dropdown layering, toggle switch, and detail modal
                page.locator("#settingsModalRoot #skillsSearchInput").fill("release-guard")
                page.wait_for_timeout(120)
                assert page.locator("#settingsModalRoot #set-sec-skills .sk-row").count() == 1
                page.locator("#settingsModalRoot #skillsSearchInput").fill("")
                page.wait_for_timeout(120)
                assert page.locator("#settingsModalRoot #set-sec-skills .sk-row").count() >= 4

                # Open scope picker popover above Settings modal
                page.locator("#settingsModalRoot .sk-scope-picker .ap-picker-btn").click()
                page.locator("#apPopover").wait_for(state="visible", timeout=5000)
                page.wait_for_timeout(100)
                page.screenshot(path=str(out_dir / "02_settings_skills_dark_popover.png"))
                page.keyboard.press("Escape")

                # Toggle first skill switch
                sw = page.locator("#settingsModalRoot #set-sec-skills .sk-row .ap-switch").first
                before_checked = sw.get_attribute("aria-checked")
                sw.click()
                page.wait_for_timeout(180)
                assert sw.get_attribute("aria-checked") != before_checked

                # Open detail modal on top of Settings modal
                page.locator("#settingsModalRoot #set-sec-skills .sk-row .sk-main").first.click()
                page.locator("#modal #skilleditform").wait_for(state="visible", timeout=5000)
                page.keyboard.press("Escape")

                # 4) Light mode check + legacy command('page', 'skills') routing
                page.evaluate("""() => {
                    command('closesettings', '');
                    document.documentElement.setAttribute('data-theme', 'light');
                    localStorage.setItem('apliot_theme', 'light');
                    localStorage.setItem('apliot_bubble_skin', 'default');
                    command('page', 'skills');
                }""")
                page.locator("#settingsModalRoot #set-sec-skills .sk-row").first.wait_for(state="visible", timeout=8000)
                page.wait_for_timeout(140)
                page.screenshot(path=str(out_dir / "03_settings_skills_light.png"))

                # 5) Mobile 390x844 Settings -> Skills check
                mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                mob_page = mob_ctx.new_page()
                mob_page.on("console", lambda m: errors.append(f"mob console: {m.text}") if m.type == "error" else None)
                mob_page.on("pageerror", lambda e: errors.append(f"mob pageerror: {e}"))
                mob_page.goto(base_url + "/#pair=mob-sk", wait_until="networkidle")
                mob_page.wait_for_selector("#root", timeout=10000)
                mob_page.evaluate("""() => {
                    document.documentElement.setAttribute('data-theme', 'light');
                    command('page', 'skills');
                }""")
                mob_page.locator("#set-sec-skills .sk-row").first.wait_for(state="visible", timeout=8000)
                mob_page.wait_for_timeout(140)
                mob_overflow = mob_page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
                assert not mob_overflow, "mobile horizontal overflow in Settings -> Skills"
                mob_page.screenshot(path=str(out_dir / "04_settings_skills_mobile.png"))

                assert not errors, errors
                print("OK: Skills module cleanly folded into Settings across desktop dark/light, popover, detail modal, and mobile.")
                browser.close()
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    main()
