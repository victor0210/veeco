"""Isolated Playwright E2E + visual self-review for Workflow Hub & Onboarding node-level Skills."""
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
        "/tmp/wf_skills_shots",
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
            "DEEPSEEK_API_KEY": "sk-wf-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        skills_home = Path(folder) / "skills-home"
        plug_skill = skills_home / ".gemini" / "config" / "plugins" / "chrome-devtools-plugin" / "skills" / "a11y-debugging"
        plug_skill.mkdir(parents=True, exist_ok=True)
        (plug_skill / "SKILL.md").write_text(
            "---\nname: a11y-debugging\ndescription: Accessibility audit and verification checklist\n---\n",
            encoding="utf-8",
        )
        audit_skill = skills_home / ".agents" / "skills" / "demo-audit"
        audit_skill.mkdir(parents=True, exist_ok=True)
        (audit_skill / "SKILL.md").write_text(
            "---\nname: Demo Audit\ndescription: Independent review and edge case verification\n---\n",
            encoding="utf-8",
        )
        codex_skill = skills_home / ".codex" / "skills" / "codex-helper"
        codex_skill.mkdir(parents=True, exist_ok=True)
        (codex_skill / "SKILL.md").write_text(
            "---\nname: Codex Helper\ndescription: Fast codebase exploration checklist\n---\n",
            encoding="utf-8",
        )
        for idx in range(22):
            slug = f"z-extra-skill-{idx:02d}"
            sdir = skills_home / ".codex" / "skills" / slug
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / "SKILL.md").write_text(
                f"---\nname: Extra Skill {idx:02d}\ndescription: Extended workflow automation helper {idx:02d}\n---\n",
                encoding="utf-8",
            )

        s = Store(folder)
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("providers:cli", json.dumps({"codex": {"enabled": True}})),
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

            with patch.object(Path, "home", return_value=skills_home):
                b.goto(url + "/#pair=desk-secret", wait_until="domcontentloaded")
                b.locator("#officeCanvas").wait_for(state="visible")
                b.evaluate("document.documentElement.dataset.theme = 'light'")

                # 1. Main Workflow Hub: lazy full skill hydration + smart auto mode + recommendations
                with b.expect_response(lambda res: res.url.endswith("/api/workflow/hub") and res.status == 200):
                    b.locator('#nav [data-cmd="page"][data-key="workflow"]').click()
                b.locator('.wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').wait_for(state="visible")
                b.locator('.wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').click()
                b.locator("#wfInspectorForm").wait_for(state="visible")

                auto_info = b.evaluate("""() => ({
                    autoActive: Boolean(document.querySelector('#wfInspectorForm [data-cmd="wfsetskillmode"][data-key="auto"].is-active')),
                    status: document.querySelector('#wfInspectorForm .wf-skill-status-pill')?.textContent?.trim(),
                    recCount: document.querySelectorAll('#wfInspectorForm .wf-skill-rec-box .wf-skill-pill').length,
                    hint: document.querySelector('#wfInspectorForm .wf-skill-mode-hint')?.textContent?.trim() || '',
                })""")
                assert auto_info["autoActive"], auto_info
                assert auto_info["status"] == "自动按需", auto_info
                assert auto_info["recCount"] >= 1, auto_info
                assert "25" in auto_info["hint"], auto_info
                _assert_no_bare_selects(b)
                b.screenshot(path=str(OUT_DIR / "01-desktop-workflow-skills-auto-light.png"))

                # 2. Switch to pin mode -> full 25+ skills (no 16-pill cap), live search keeps focus
                b.locator('#wfInspectorForm .wf-skill-mode-seg [data-cmd="wfsetskillmode"][data-key="pin"]').click()
                b.locator("#wfStageSkillSearch").wait_for(state="visible")
                b.locator(".wf-node-drawer").evaluate("el => { el.scrollTop = el.scrollHeight; }")
                total_rows = b.locator("#wfInspectorForm .wf-insp-skill-row").count()
                assert total_rows >= 25, f"Expected >=25 skills without truncation, got {total_rows}"

                b.locator("#wfStageSkillSearch").click()
                b.locator("#wfStageSkillSearch").fill("z-extra-skill-21")
                assert b.evaluate("document.activeElement?.id === 'wfStageSkillSearch'")
                vis_rows = b.evaluate("""() => Array.from(document.querySelectorAll('#wfInspectorForm .wf-insp-skill-row')).filter(r => !r.classList.contains('is-filtered-out')).length""")
                assert vis_rows == 1, vis_rows
                b.locator('#wfInspectorForm .wf-insp-skill-row:not(.is-filtered-out)').first.click()
                assert b.locator("#wfInspectorForm .wf-skill-status-pill").inner_text().strip() == "已绑 1 / 8"
                assert b.locator("#wfInspectorForm .wf-skill-pinned-bar .wf-skill-pill").count() == 1
                b.locator("#wfStageSkillSearch").fill("")
                b.locator(".wf-node-drawer").evaluate("el => { el.scrollTop = el.scrollHeight; }")
                b.screenshot(path=str(OUT_DIR / "02-desktop-workflow-skills-pin-light.png"))

                # 3. Save & reload persistence check
                with b.expect_response(lambda res: res.url.endswith("/api/workflow/hub") and res.request.method == "POST" and res.status == 200):
                    b.locator('#wfInspectorForm button[type="submit"]').click()
                b.reload(wait_until="domcontentloaded")
                b.locator('#nav [data-cmd="page"][data-key="workflow"]').click()
                b.locator('.wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').wait_for(state="visible")
                b.locator('.wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').click()
                b.locator("#wfInspectorForm").wait_for(state="visible")
                assert b.locator("#wfInspectorForm .wf-skill-status-pill").inner_text().strip() == "已绑 1 / 8"
                assert b.locator('#wfInspectorForm [data-cmd="wfsetskillmode"][data-key="pin"].is-active').count() == 1

                # 4. Dark theme pin & off & auto
                b.evaluate("document.documentElement.dataset.theme = 'dark'")
                b.wait_for_timeout(80)
                b.locator(".wf-node-drawer").evaluate("el => { el.scrollTop = el.scrollHeight; }")
                b.screenshot(path=str(OUT_DIR / "03-desktop-workflow-skills-pin-dark.png"))

                b.locator('#wfInspectorForm [data-cmd="wfsetskillmode"][data-key="off"]').click()
                assert b.locator("#wfInspectorForm .wf-skill-status-pill").inner_text().strip() == "不挂载"

                b.locator('#wfInspectorForm [data-cmd="wfsetskillmode"][data-key="auto"]').click()
                assert b.locator("#wfInspectorForm .wf-skill-status-pill").inner_text().strip() == "自动按需"
                b.screenshot(path=str(OUT_DIR / "04-desktop-workflow-skills-auto-dark.png"))

                # 5. Onboarding Step 2 sandbox (dark mode) — workflow topbar removed; launch via command/settings
                assert b.locator("#root > header.topbar.is-office-bar").count() == 0, "Redundant workflow desktop topbar must be removed"
                b.evaluate("command('wfsimnewuser')")
                b.locator("#workflowOnboardRoot .wf-ob-dialog").wait_for(state="visible")
                with b.expect_response(lambda res: res.url.endswith("/api/workflow/hub/discover") and res.status == 200):
                    b.locator('#workflowOnboardRoot [data-cmd="wfobscan"]').click()
                b.locator('#workflowOnboardRoot .wf-ob-foot [data-cmd="wfobstep"][data-key="2"]').wait_for(state="visible")
                b.locator('#workflowOnboardRoot .wf-ob-foot [data-cmd="wfobstep"][data-key="2"]').click()
                b.locator('#workflowOnboardRoot .wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').wait_for(state="visible")
                b.locator('#workflowOnboardRoot .wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').click()
                b.locator("#wfObInspectorForm").wait_for(state="visible")
                assert b.locator('#wfObInspectorForm [data-cmd="wfobsetskillmode"][data-key="auto"].is-active').count() == 1
                b.screenshot(path=str(OUT_DIR / "05-desktop-ob-step2-auto-dark.png"))

                b.locator('#wfObInspectorForm .wf-skill-mode-seg [data-cmd="wfobsetskillmode"][data-key="pin"]').click()
                b.locator("#wfObStageSkillSearch").wait_for(state="visible")
                ob_rows = b.locator("#wfObInspectorForm .wf-insp-skill-row").count()
                assert ob_rows >= 25, f"Expected >=25 onboarding skills without truncation, got {ob_rows}"
                b.locator("#wfObStageSkillSearch").click()
                b.locator("#wfObStageSkillSearch").fill("a11y-debugging")
                assert b.evaluate("document.activeElement?.id === 'wfObStageSkillSearch'")
                b.locator('#wfObInspectorForm .wf-insp-skill-row:not(.is-filtered-out)').first.click()
                assert b.locator("#wfObInspectorForm .wf-skill-status-pill").inner_text().strip() == "已绑 1 / 8"
                b.locator("#wfObStageSkillSearch").fill("")
                _assert_no_bare_selects(b)
                b.locator("#workflowOnboardRoot .wf-node-drawer").evaluate("el => { el.scrollTop = el.scrollHeight; }")
                b.screenshot(path=str(OUT_DIR / "06-desktop-ob-step2-pin-dark.png"))
                b.locator('#workflowOnboardRoot [data-cmd="wfobexit"]').first.click()
                b.locator("#workflowOnboardRoot").wait_for(state="hidden")

                # 6. Mobile narrow viewport check (390x844)
                a.goto(url + "/#pair=mob-secret", wait_until="domcontentloaded")
                a.locator(".mc-home-page").wait_for(state="visible")
                a.locator('[data-cmd="mopendrawer"]:visible').first.click()
                a.locator(".mc-drawer-panel").wait_for(state="visible")
                a.locator('.mc-drawer-nav-item[data-cmd="page"][data-key="workflow"]').click()
                a.locator(".mc-drawer-panel").wait_for(state="detached")
                a.locator('.wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').wait_for(state="visible")
                a.locator('.wf-cnode[data-wf-node-id="verify"] [data-wf-drag-node="verify"]').click()
                a.locator("#wfInspectorForm").wait_for(state="visible")
                a.locator('#wfInspectorForm .wf-skill-mode-seg [data-cmd="wfsetskillmode"][data-key="pin"]').click()
                a.locator("#wfStageSkillSearch").wait_for(state="visible")
                assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
                _assert_no_bare_selects(a)
                a.locator(".wf-node-drawer").evaluate("el => { el.scrollTop = el.scrollHeight; }")
                a.screenshot(path=str(OUT_DIR / "07-mobile-workflow-skills-pin.png"))

            assert not errors, errors
            print(f"Workflow Skills E2E passed ({total_rows} desktop rows, {ob_rows} onboarding rows, 0 errors).")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
