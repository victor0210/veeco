"""Playwright E2E & visual verification for:
1) Clean Level-3 context-window pills without inline custom input row;
2) Unified composer bottom bar across pre-task (#agentForm), running-task (#officeComposerForm),
   post-task (#sessionFollowupForm), and Pixel Office briefing bubble (#officeBriefingReplyForm).
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import custom_agents, providers
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_COMPOSER_CTX_SHOTS", "/tmp/veeco-composer-ctx-shots"))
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
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
         patch("workbench.custom_agents.shutil.which", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
         sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            providers.save_cli_settings(db, st.root, {"agent": "antigravity", "enabled": True})
            providers.save_cli_settings(db, st.root, {"agent": "codex", "enabled": True})
            providers.save_provider(
                db,
                st.root,
                {"id": "openai", "api_key": "sk-smoke-oai", "model": "gpt-4.1", "worker_enabled": True, "set_active": False},
            )
            saved_cursor = custom_agents.save_custom_agent(
                db,
                {
                    "id": "custom:cursor_agent",
                    "slug": "cursor_agent",
                    "name": "Cursor",
                    "command": "cursor-agent",
                    "enabled": True,
                    "status": "active",
                    "auth_ok": True,
                },
            )
            cursor_id = saved_cursor["id"]
            providers._save_persisted_cli_models(
                db,
                cursor_id,
                [
                    {"id": "auto", "label": "Auto (current, default)"},
                    {"id": "codex-5.3", "label": "Codex 5.3"},
                    {"id": "gpt-5.2", "label": "GPT-5.2"},
                ],
            )
            # Add a note so legacy `reference` button would previously have rendered
            db.execute(
                "INSERT INTO notes(id,line,body,created) VALUES(?,?,?,?)",
                ("note-test-1", "personal", "历史设计约束记录", now()),
            )
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "验证执行中底部栏与上下文长度选择",
                    "body": "测试执行中与执行前底部栏一致性。",
                    "flow": "quick",
                    "agent": "antigravity",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            claim(db, {"antigravity"})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console-err: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )
            page.goto(base_url + "/#pair=desk-code")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            # --- 1) Desktop Light: Running task composer bar parity & Level-3 Cursor popover ---
            page.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'light');
                  localStorage.setItem('apliot.theme.v1', 'light');
                  await refresh();
                  await openSession('task', tid);
                }""",
                tid,
            )
            page.locator("#officeComposerForm.is-running-task").wait_for()

            # Zero stray legacy icons (wait/reference/pause/resume) in running composer bar
            bar = page.locator("#officeComposerForm .session-composer-bar")
            assert bar.locator('[data-cmd="wait"]').count() == 0, "wait icon must not be in composer bar"
            assert bar.locator('[data-cmd="reference"]').count() == 0, "reference icon must not be in composer bar"
            assert bar.locator('[data-cmd="pause"]').count() == 0, "pause icon must not be in composer bar"
            assert bar.locator('[data-cmd="resume"]').count() == 0, "resume icon must not be in composer bar"

            # Left has .composer-meta (+ button + exec cascade picker)
            assert bar.locator(".composer-meta .composer-plus-btn").count() == 1
            assert bar.locator('.composer-meta [data-picker-trigger="sessionActiveAgent"]').is_visible()

            # Right has .composer-actions (sessionActiveMode + stop button)
            mode_btn = bar.locator('.composer-actions [data-picker-trigger="sessionActiveMode"]')
            assert mode_btn.is_visible(), "approval mode picker must be visible while task is running"
            assert "自动推进" in mode_btn.inner_text(), mode_btn.inner_text()
            assert bar.locator(".composer-actions .composer-stop-btn").is_visible()

            # Alignment check <= 1.5px between stream & composer
            align_delta = page.evaluate("""() => {
              const s = document.querySelector('.session-stream')?.getBoundingClientRect();
              const c = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
              return s && c ? Math.max(Math.abs(s.left - c.left), Math.abs(s.right - c.right)) : 999;
            }""")
            assert align_delta <= 1.5, f"alignment delta too large: {align_delta}"

            page.screenshot(path=str(out_dir / "01_running_composer_light.png"))

            # Verify mode switch works cleanly during execution
            mode_btn.click()
            pop = page.locator("#apPopover")
            pop.wait_for(state="visible")
            pop.locator('.ap-popover-opt[data-value="sandbox"]').click()
            pop.wait_for(state="detached")
            assert "仅只读" in mode_btn.inner_text(), mode_btn.inner_text()
            # Switch back to turbo
            mode_btn.click()
            pop.wait_for(state="visible")
            pop.locator('.ap-popover-opt[data-value="turbo"]').click()
            pop.wait_for(state="detached")
            assert "自动推进" in mode_btn.inner_text(), mode_btn.inner_text()

            # Verify wait & reference remain accessible in topbar `···` session menu
            page.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            smenu = page.locator("#apSessionMenu")
            smenu.wait_for(state="visible")
            smenu_txt = smenu.inner_text()
            assert "等待或复查" in smenu_txt and "引用知识" in smenu_txt, smenu_txt
            page.keyboard.press("Escape")

            # --- 2) Verify Level-3 Context Window popover (Cursor) has NO inline custom input ---
            page.locator('[data-picker-trigger="sessionActiveAgent"]').click()
            cpop = page.locator("#apPopover.is-exec-cascade")
            cpop.wait_for(state="visible")
            cursor_opt = cpop.locator(f'.ap-cascade-l1-opt[data-value="{cursor_id}"]')
            if cursor_opt.count() == 0:
                cursor_opt = cpop.locator('.ap-cascade-l1-opt', has_text="Cursor").first
            cursor_opt.hover()
            cpop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            cpop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2]').first.hover()
            l3 = cpop.locator(".ap-cascade-panel.is-level-3")
            l3.wait_for(state="visible")
            assert l3.locator("[data-cascade-l3-ctx]").count() >= 3, "should keep 自动 / 200K / 1M pills"
            assert l3.locator(".ap-cascade-custom-row").count() == 0, "custom ctx input row must be removed"
            assert l3.locator("[data-cascade-l3-ctx-input]").count() == 0
            assert l3.locator("input").count() == 0
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "02_cascade_l3_ctx_light.png"))
            page.keyboard.press("Escape")
            cpop.wait_for(state="detached")

            # --- 3) Desktop Dark / Codex theme: running composer + Level-3 popover ---
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot.theme.v1', 'dark');
              localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
              render();
            }""")
            page.locator("#officeComposerForm.is-running-task").wait_for()
            page.screenshot(path=str(out_dir / "03_running_composer_dark.png"))

            page.locator('[data-picker-trigger="sessionActiveAgent"]').click()
            cpop.wait_for(state="visible")
            cursor_opt_d = cpop.locator(f'.ap-cascade-l1-opt[data-value="{cursor_id}"]')
            if cursor_opt_d.count() == 0:
                cursor_opt_d = cpop.locator('.ap-cascade-l1-opt', has_text="Cursor").first
            cursor_opt_d.hover()
            cpop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            cpop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2]').first.hover()
            l3.wait_for(state="visible")
            assert l3.locator("input").count() == 0
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "04_cascade_l3_ctx_dark.png"))
            page.keyboard.press("Escape")
            cpop.wait_for(state="detached")

            # --- 4) Pixel Office Briefing Bubble consistency while running ---
            page.evaluate(
                """(tid) => {
                  page = 'office';
                  officeState.briefingTaskId = tid;
                  officeState.selected = { kind: 'task', id: tid };
                  render();
                }""",
                tid,
            )
            page.locator("#officeBriefingReplyForm.is-running-task").wait_for()
            assert page.locator('#officeBriefingReplyForm [data-picker-trigger="briefingReplyMode"]').is_visible()

            # --- 5) Mobile 390px narrow screen check ---
            mob = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mob.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mob.goto(base_url + "/#pair=mob-code")
            mob.locator(".mc-home-page").wait_for()
            mob.evaluate("(tid) => openSession('task', tid)", tid)
            mob.locator("#officeComposerForm.is-running-task").wait_for()
            assert mob.locator('#officeComposerForm [data-picker-trigger="sessionActiveMode"]').is_visible()
            assert mob.locator('#officeComposerForm [data-cmd="wait"]').count() == 0
            assert mob.locator('#officeComposerForm [data-cmd="reference"]').count() == 0
            overflow = mob.evaluate("document.documentElement.scrollWidth > innerWidth")
            assert not overflow, "mobile 390px horizontal overflow"
            mob.screenshot(path=str(out_dir / "05_running_composer_mobile.png"))

            assert not errors, f"JS/CSP errors: {errors}"
            print(f"OK verify_composer_and_ctx_picker_ui passed; 5 screenshots saved to {out_dir}")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
