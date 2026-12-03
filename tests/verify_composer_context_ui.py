"""Playwright E2E + visual self-review for unified composer '+' Add Context trigger & capabilities."""

from __future__ import annotations

import base64
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import line_context, providers
from workbench.agents import work_once
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate


PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _assert_no_naked_selects(page) -> None:
    naked = page.evaluate(
        """() => Array.from(document.querySelectorAll('select')).filter(el => {
            if (el.classList.contains('sr-only') || el.closest('.select-pill')) return false;
            const r = el.getBoundingClientRect();
            const cs = getComputedStyle(el);
            return r.width > 1 && r.height > 1 && cs.display !== 'none' && cs.visibility !== 'hidden';
        }).map(el => el.id || el.name || el.outerHTML.slice(0, 80))"""
    )
    assert not naked, f"Found naked <select>: {naked}"


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOTS_DIR", "/tmp/veeco-composer-ctx-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        proj_dir = tmp_path / "apliot-demo"
        (proj_dir / "docs").mkdir(parents=True, exist_ok=True)
        (proj_dir / "static").mkdir(parents=True, exist_ok=True)
        (proj_dir / "README.md").write_text("# Apliot Demo\n", encoding="utf-8")
        (proj_dir / "docs" / "design_spec.md").write_text("# Design Spec\n", encoding="utf-8")
        (proj_dir / "static" / "agent.js").write_text("// demo\n", encoding="utf-8")

        store = Store(tmp_path / "store")
        with patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None,
        ):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                line_context.save_line_context(db, {"line": "personal", "root_path": str(proj_dir)})
                cid = create_candidate(db, {
                    "line": "personal",
                    "title": "现在deepseek还有多少额度",
                    "body": "帮我查询一下当前 DeepSeek 账户剩余额度",
                    "flow": "archive",
                    "agent": "local",
                    "reviewer": "local",
                })
                confirm(db, [{"id": cid, "version": 1}])
            for _ in range(2):
                work_once(store, {"local"})

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1280, "height": 820}, device_scale_factor=2)
                    page = ctx.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on(
                        "console",
                        lambda m: errors.append(f"console.{m.type}: {m.text}")
                        if m.type == "error" and "favicon" not in m.text.lower() and "401 (unauthorized)" not in m.text.lower()
                        else None,
                    )

                    # 1) Open desktop workspace (dark mode first, matching user's screenshot)
                    page.goto(base, wait_until="networkidle")
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; localStorage.setItem('ap_theme', 'dark'); }")
                    page.locator("#agentInput").wait_for(state="visible")

                    # Check Agent Home '+' menu (Add Context + existing shortcuts)
                    page.locator('[data-cmd="agentplus"]').click()
                    page.locator("#apAgentPlusMenu").wait_for(state="visible")
                    menu_txt = page.locator("#apAgentPlusMenu").inner_text()
                    for expected in ("添加上下文", "文件与图片", "文件夹", "引用", "快捷指令", "浏览器", "表单交办"):
                        assert expected in menu_txt, f"Missing {expected!r} in Agent + menu: {menu_txt}"
                    for dup in ("@ 引用", "/ 快捷指令"):
                        assert dup not in menu_txt, f"Duplicate symbol prefix {dup!r} in Agent + menu: {menu_txt}"
                    page.screenshot(path=str(out_dir / "04-agent-add-context-dark.png"))
                    page.keyboard.press("Escape")
                    page.locator("#apAgentPlusMenu").wait_for(state="detached")

                    # 2) Open the done task session (exact screen from user's screenshot!)
                    page.locator('.sb-tree-item', has_text="现在deepseek还有多少额度").first.click()
                    page.locator("#sessionFollowupForm").wait_for(state="visible")
                    _assert_no_naked_selects(page)

                    # Verify circular '+' button exists (NOT old image icon)
                    plus_btn = page.locator('#sessionFollowupForm [data-cmd="composerctx"][data-key="followup"]')
                    plus_btn.wait_for(state="visible")
                    btn_geo = plus_btn.evaluate(
                        """el => {
                            const cs = getComputedStyle(el);
                            const r = el.getBoundingClientRect();
                            return { w: Math.round(r.width), h: Math.round(r.height), radius: cs.borderRadius, border: cs.borderTopWidth };
                        }"""
                    )
                    assert btn_geo["w"] == 28 and btn_geo["h"] == 28, btn_geo
                    assert "50%" in btn_geo["radius"] or int(btn_geo["radius"].replace("px", "").split(".")[0]) >= 14, btn_geo

                    # Open Add Context popover in Dark Mode
                    plus_btn.click()
                    page.locator("#apAgentPlusMenu").wait_for(state="visible")
                    ses_menu_txt = page.locator("#apAgentPlusMenu").inner_text()
                    for expected in ("添加上下文", "文件与图片", "文件夹", "引用", "快捷指令", "浏览器"):
                        assert expected in ses_menu_txt, f"Missing {expected!r} in Session + menu: {ses_menu_txt}"
                    for dup in ("@ 引用", "/ 快捷指令"):
                        assert dup not in ses_menu_txt, f"Duplicate symbol prefix {dup!r} in Session + menu: {ses_menu_txt}"
                    # Ensure popover is cleanly positioned inside viewport
                    pop_geo = page.locator("#apAgentPlusMenu").evaluate(
                        """el => {
                            const r = el.getBoundingClientRect();
                            return { left: r.left, top: r.top, right: r.right, bottom: r.bottom, vw: window.innerWidth, vh: window.innerHeight };
                        }"""
                    )
                    assert pop_geo["left"] >= 4 and pop_geo["top"] >= 4 and pop_geo["right"] <= pop_geo["vw"] and pop_geo["bottom"] <= pop_geo["vh"], pop_geo
                    page.screenshot(path=str(out_dir / "01-session-add-context-dark.png"))

                    # Verify content stream and composer box alignment <= 1.5px
                    align_diff = page.evaluate(
                        """() => {
                            const s = document.querySelector('.session-stream')?.getBoundingClientRect();
                            const c = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
                            if (!s || !c) return 0;
                            return Math.max(Math.abs(s.left - c.left), Math.abs(s.right - c.right));
                        }"""
                    )
                    assert align_diff <= 1.5, f"Alignment drift {align_diff}px"

                    # Switch to Light Mode and capture Add Context popover
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; localStorage.setItem('ap_theme', 'light'); }")
                    page.screenshot(path=str(out_dir / "02-session-add-context-light.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; localStorage.setItem('ap_theme', 'dark'); }")

                    # 3) Test Capability: Folder (web fallback modal -> 1-click bound project folder)
                    page.locator('#apAgentPlusMenu [data-cmd="ctxaction"][data-key="followup:folder"]').click()
                    page.locator("#ctxFolderPickForm").wait_for(state="visible")
                    page.locator('#ctxFolderPickForm [data-cmd="ctxpickfolderpath"]').first.click()
                    page.locator('#sessionFollowupForm .composer-ctx-chip.is-folder').wait_for(state="visible")

                    # 4) Test Capability: Files (upload both .md file and .png image)
                    with page.expect_response(lambda r: r.url.endswith("/api/office/upload") and r.status == 200):
                        page.locator("#sessionFollowupFile").set_input_files([
                            {"name": "notes.md", "mimeType": "text/markdown", "buffer": b"# Context Notes\nHello\n"},
                            {"name": "shot.png", "mimeType": "image/png", "buffer": PNG_1PX},
                        ])
                    page.locator('#sessionFollowupForm .composer-ctx-chip.is-file', has_text="notes.md").wait_for(state="visible")
                    page.locator('#sessionFollowupForm .composer-att-item img').wait_for(state="visible")

                    # 5) Test Capability: Mentions (@) -> inserts '@' & opens #apAtPopover with project files
                    plus_btn.click()
                    page.locator('#apAgentPlusMenu [data-cmd="ctxaction"][data-key="followup:mentions"]').click()
                    page.locator("#apAtPopover").wait_for(state="visible")
                    page.locator("#apAtPopover .ap-at-item", has_text="design_spec.md").wait_for(state="visible")
                    page.screenshot(path=str(out_dir / "03-session-chips-and-mentions-dark.png"))
                    page.locator("#apAtPopover .ap-at-item", has_text="design_spec.md").click()
                    val_after_at = page.locator("#sessionFollowupInput").input_value()
                    assert "@docs/design_spec.md" in val_after_at, f"Unexpected input after @ pick: {val_after_at!r}"

                    # 6) Test Capability: Actions (/) -> inserts '/' & opens #apSlashPopover
                    page.locator("#sessionFollowupInput").fill("")
                    plus_btn.click()
                    page.locator('#apAgentPlusMenu [data-cmd="ctxaction"][data-key="followup:actions"]').click()
                    page.locator("#apSlashPopover").wait_for(state="visible")
                    assert "/plan" in page.locator("#apSlashPopover").inner_text()
                    page.keyboard.press("Escape")
                    page.locator("#apSlashPopover").wait_for(state="detached")

                    # 7) Test Capability: Browser (in dark mode) -> attaches active browser tab when present
                    page.evaluate(
                        """() => {
                            window._apLiveNativeState = {
                              activeTabId: 't1',
                              tabs: [{ id: 't1', title: 'DeepSeek Platform', url: 'https://platform.deepseek.com/usage' }],
                            };
                        }"""
                    )
                    plus_btn.click()
                    page.locator("#apAgentPlusMenu").wait_for(state="visible")
                    assert "当前页" in page.locator('#apAgentPlusMenu [data-key="followup:browser"]').inner_text()
                    page.locator('#apAgentPlusMenu [data-cmd="ctxaction"][data-key="followup:browser"]').click()
                    page.locator('#sessionFollowupForm .composer-ctx-chip.is-browser', has_text="DeepSeek Platform").wait_for(state="visible")
                    page.screenshot(path=str(out_dir / "05-session-all-chips-dark.png"))

                    # 8) Verify Pixel Office Omni Dock '+' button opens Add Context menu too
                    page.locator('.sb-rail-btn[data-cmd="page"][data-key="office"]').click()
                    page.locator("#officeOmniForm").wait_for(state="visible")
                    page.locator('#officeOmniForm [data-cmd="composerctx"][data-key="omni"]').click()
                    page.locator("#apAgentPlusMenu").wait_for(state="visible")
                    assert "添加上下文" in page.locator("#apAgentPlusMenu").inner_text()
                    page.keyboard.press("Escape")

                    # 9) Mobile 390x844 narrow viewport check
                    mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, device_scale_factor=2)
                    mp = mob_ctx.new_page()
                    mp.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
                    mp.goto(base, wait_until="networkidle")
                    mp.locator(".mc-group, .mc-feed-row, .mc-empty, #agentInput").first.wait_for(state="visible")
                    overflow = mp.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                    assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
                    _assert_no_naked_selects(mp)
                    mp.screenshot(path=str(out_dir / "06-mobile-agent.png"))
                    mob_ctx.close()

                    assert not errors, f"Console/Page errors: {errors}"
                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print(f"OK: composer context UI & capabilities verified, screenshots in {out_dir}")


if __name__ == "__main__":
    run()
