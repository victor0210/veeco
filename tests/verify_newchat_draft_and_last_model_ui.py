"""Playwright E2E & visual verification for per-project New Chat drafts, last-used model memory, and simplified default-model settings."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now


def main() -> None:
    out_dir = Path(os.environ.get("VEECO_NEWCHAT_SHOTS", "/tmp/veeco-newchat-draft-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "agy", "antigravity", "claude") else None,
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("apliot", "apliot"))
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("demo_app", "demo_app"))
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("freshproj", "freshproj"))
            providers.save_cli_settings(db, st.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, st.root, {"agent": "antigravity", "enabled": True})
            providers.save_cli_settings(db, st.root, {"agent": "claude", "enabled": True})

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )

            page.goto(base_url + "/#pair=desk-code", wait_until="domcontentloaded")
            page.locator("#orgs").wait_for(state="visible", timeout=10000)
            page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")

            def ensure_project_tree() -> None:
                if page.locator("#orgs .sb-org-head").count() == 0:
                    toggle = page.locator('#orgs [data-cmd="sbviewtoggleview"]')
                    toggle.wait_for(state="visible", timeout=6000)
                    toggle.click()
                page.locator("#orgs .sb-org-head").first.wait_for(state="visible", timeout=6000)

            ensure_project_tree()

            def click_org_plus(line_id: str) -> None:
                ensure_project_tree()
                head = page.locator(f'#orgs .sb-org-head:has([data-cmd="orgnewthread"][data-key="{line_id}"])').first
                head.hover()
                btn = page.locator(f'#orgs [data-cmd="orgnewthread"][data-key="{line_id}"]').first
                btn.click()

            # 1. Open apliot New Chat via sidebar '+' (orgnewthread)
            click_org_plus("apliot")
            page.wait_for_selector("#agentInput", timeout=6000)

            # Switch model to antigravity + Gemini model & type a draft
            page.evaluate(
                """async () => {
                  await commitExecCascadeSelection({
                    scope: 'agent',
                    agent: 'antigravity',
                    modelParams: { model: 'gemini-3.1-pro', effort: 'high' },
                    triggerEl: document.querySelector('#agentForm .select-pill-exec .ap-picker-btn'),
                  });
                }"""
            )
            page.fill("#agentInput", "apliot 草稿：核对新会话草稿自动保存与模型记忆")
            page.wait_for_timeout(120)

            # Clicking apliot '+' again MUST NOT reset model or wipe draft!
            click_org_plus("apliot")
            page.wait_for_timeout(180)
            assert page.locator("#agentInput").input_value() == "apliot 草稿：核对新会话草稿自动保存与模型记忆"
            cur_ag_after_reclick = page.evaluate("() => activeThread?.execAgent")
            cur_mod_after_reclick = page.evaluate("() => activeThread?.execParams?.model")
            assert cur_ag_after_reclick == "antigravity" and cur_mod_after_reclick == "gemini-3.1-pro", (
                cur_ag_after_reclick,
                cur_mod_after_reclick,
            )

            # Clicking top '新会话' again on same project also keeps draft & model
            page.locator('.sb-newchat[data-cmd="newthread"]').click()
            page.wait_for_timeout(150)
            assert page.locator("#agentInput").input_value() == "apliot 草稿：核对新会话草稿自动保存与模型记忆"
            assert page.evaluate("() => activeThread?.execAgent") == "antigravity"
            page.screenshot(path=str(out_dir / "01_apliot_draft_dark.png"))

            # 2. Switch to demo_app New Chat -> choose claude + type separate draft
            click_org_plus("demo_app")
            page.wait_for_timeout(180)
            # Brand new project inherits global last-used model (antigravity/gemini-3.1-pro) initially!
            assert page.evaluate("() => activeThread?.execAgent") == "antigravity"
            assert page.locator("#agentInput").input_value() == ""
            page.evaluate(
                """async () => {
                  await commitExecCascadeSelection({
                    scope: 'agent',
                    agent: 'claude',
                    modelParams: { model: 'claude-sonnet-4-6', effort: 'medium' },
                    triggerEl: document.querySelector('#agentForm .select-pill-exec .ap-picker-btn'),
                  });
                }"""
            )
            page.fill("#agentInput", "demo_app 专属草稿内容")
            page.wait_for_timeout(120)

            # 3. Switch away to Settings, then return to apliot '+' -> apliot draft + Gemini restored!
            page.evaluate("() => command('page', 'settings')")
            page.wait_for_timeout(200)
            page.evaluate("() => { settingsOpen = false; render(); }")
            click_org_plus("apliot")
            page.wait_for_timeout(180)
            assert page.locator("#agentInput").input_value() == "apliot 草稿：核对新会话草稿自动保存与模型记忆"
            assert page.evaluate("() => activeThread?.execAgent") == "antigravity"
            assert page.evaluate("() => activeThread?.execParams?.model") == "gemini-3.1-pro"

            # Return to demo_app '+' -> demo_app draft + Claude restored!
            click_org_plus("demo_app")
            page.wait_for_timeout(180)
            assert page.locator("#agentInput").input_value() == "demo_app 专属草稿内容"
            assert page.evaluate("() => activeThread?.execAgent") == "claude"

            # 4. Reload page -> draft & chosen model survive full reload!
            page.reload(wait_until="domcontentloaded")
            page.locator("#orgs").wait_for(state="visible", timeout=10000)
            click_org_plus("demo_app")
            page.wait_for_timeout(180)
            assert page.locator("#agentInput").input_value() == "demo_app 专属草稿内容"
            assert page.evaluate("() => activeThread?.execAgent") == "claude"

            # 5. Actually create a task (in review mode) in apliot with Gemini -> draft text clears, next New Chat follows Gemini!
            click_org_plus("apliot")
            page.wait_for_timeout(180)
            page.evaluate(
                """async () => {
                  activeThread = { ...activeThread, execMode: 'review' };
                  await dispatchNewSessionTask(document.getElementById('agentInput').value);
                }"""
            )
            page.wait_for_timeout(500)
            # Re-enter apliot New Chat -> old draft text cleared, model STILL follows antigravity/gemini-3.1-pro!
            click_org_plus("apliot")
            page.wait_for_timeout(180)
            assert page.locator("#agentInput").input_value() == "", "Submitted draft text should be cleared"
            assert page.evaluate("() => activeThread?.execAgent") == "antigravity"
            assert page.evaluate("() => activeThread?.execParams?.model") == "gemini-3.1-pro"

            # Brand new third project 'freshproj' follows the global last-used model (antigravity/gemini-3.1-pro)
            click_org_plus("freshproj")
            page.wait_for_timeout(180)
            assert page.evaluate("() => activeThread?.execAgent") == "antigravity"
            assert page.evaluate("() => activeThread?.execParams?.model") == "gemini-3.1-pro"

            # Light theme screenshot
            page.evaluate("() => { document.documentElement.setAttribute('data-theme', 'light'); localStorage.setItem('apliot_theme', 'light'); }")
            click_org_plus("apliot")
            page.fill("#agentInput", "亮色草稿自动记忆验证")
            page.wait_for_timeout(140)
            page.screenshot(path=str(out_dir / "02_apliot_draft_light.png"))

            # 6. Settings UI check: simplified global default strip (no manual moveagentorder) & single save button
            page.evaluate("() => { settingsSection = 'set-sec-routing'; settingsOpen = true; render(); }")
            page.locator("#settingsModalRoot #set-sec-routing .rc-default-strip").wait_for(state="visible", timeout=5000)
            strip_txt = page.locator("#settingsModalRoot #set-sec-routing .rc-default-strip").inner_text()
            assert "无需手动配置全局默认" in strip_txt, strip_txt
            assert page.locator('#settingsModalRoot [data-cmd="moveagentorder"]').count() == 0
            page.screenshot(path=str(out_dir / "03_settings_routing_simplified.png"))

            page.evaluate("() => { settingsSection = 'set-sec-models'; render(); }")
            page.wait_for_timeout(180)
            models_txt = page.locator("#settingsModalRoot #set-sec-models").inner_text()
            assert "设为默认对话模型" not in models_txt and "保存并设为默认" not in models_txt
            page.evaluate("() => { settingsOpen = false; render(); }")

            # 7. Zero bare <select> & Mobile 390x844 zero overflow
            bare_selects = page.evaluate(
                """() => Array.from(document.querySelectorAll('select')).filter(s => {
                  if (s.classList.contains('sr-only')) return false;
                  const cs = getComputedStyle(s);
                  return cs.display !== 'none' && cs.visibility !== 'hidden' && s.offsetWidth > 2;
                }).length"""
            )
            assert bare_selects == 0, f"Found {bare_selects} bare <select>"
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            assert not page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            page.screenshot(path=str(out_dir / "04_mobile_narrow.png"))

            assert not errors, f"Console/page errors: {errors}"
            print(f"PASS verify_newchat_draft_and_last_model_ui (shots -> {out_dir})")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
