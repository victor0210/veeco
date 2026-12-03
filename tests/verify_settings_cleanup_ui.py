#!/usr/bin/env python3
"""E2E & visual verification for merged Settings tabs (Appearance + Devices, no Computer & Browser clutter)."""
from __future__ import annotations

import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/health", timeout=1.0) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.15)
    raise RuntimeError("Server failed to start within timeout")


def _assert_no_bare_selects(page) -> None:
    bare = page.evaluate("""() => {
      return [...document.querySelectorAll('select')].filter(el => {
        if (el.classList.contains('sr-only') || el.closest('.ap-picker')) return false;
        const cs = getComputedStyle(el);
        const r = el.getBoundingClientRect();
        return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
      }).map(el => el.name || el.id || el.outerHTML.slice(0, 60));
    }""")
    assert not bare, f"Found bare visible <select>: {bare}"


def _assert_no_right_clip(page, scope_sel: str) -> None:
    clipped = page.evaluate("""(sel) => {
      const root = document.querySelector(sel);
      if (!root) return [];
      const rr = root.getBoundingClientRect();
      const bad = [];
      for (const el of root.querySelectorAll('.set-row, .set-choice-card, .btn-sm, .ap-switch, .ap-picker-btn')) {
        const r = el.getBoundingClientRect();
        if (r.width === 0 || r.height === 0) continue;
        if (r.right > rr.right + 1.5 || r.left < rr.left - 1.5) {
          bad.push({ tag: el.className, left: r.left, right: r.right, rootRight: rr.right });
        }
      }
      return bad;
    }""", scope_sel)
    assert not clipped, f"Clipped settings elements in {scope_sel}: {clipped}"


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS") or "/tmp/veeco-settings-cleanup-shots")
    out_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory() as folder:
        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_DISABLE_BACKGROUND_LOOPS": "1",
        }
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py"), "serve", "--data", folder, "--host", "127.0.0.1", "--port", str(port), "--no-worker"],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            _wait_ready(base)
            import json
            from workbench.store import Store, digest, now, uid
            st = Store(Path(folder))
            tok = "tok-settings-clean"
            with st.tx() as db:
                db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(tok), now() + 3600, uid(), "本机桌面"))
                db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding:state',?)", (json.dumps({"completed": True, "dismissed": True}),))
                db.execute("INSERT OR REPLACE INTO meta VALUES('wf_hub:onboarding_completed','1')")

            console_errors: list[str] = []
            page_errors: list[str] = []

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": "apliot", "value": tok, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(base + "/", wait_until="networkidle")
                page.evaluate("""() => {
                  if (typeof workflowHubState !== 'undefined' && workflowHubState.ob) {
                    workflowHubState.ob.open = false;
                    if (typeof renderWorkflowOnboardingOverlay === 'function') renderWorkflowOnboardingOverlay();
                  }
                  document.documentElement.dataset.theme = 'dark';
                  command('opensettings', 'set-sec-ai');
                }""")
                page.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")

                # 1. Verify exact 8 nav items and complete absence of Computer & Browser / Cua / port rows
                nav_labels = page.locator("#settingsModalRoot .settings-nav-list .set-nav-label").all_inner_texts()
                assert nav_labels == [
                    "本机 Agent", "独立模型", "MCP 工具", "调度策略",
                    "外观与界面", "消息来源", "交付目标", "设备与安全",
                ], nav_labels
                assert page.locator('#settingsModalRoot [data-key="set-sec-computer"]').count() == 0

                # 2. Appearance tab (Dark): Notch Pet toggle + Language richPicker
                page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
                page.locator("#settingsModalRoot #set-sec-appearance").wait_for(state="visible")
                notch_sw = page.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchpet"]')
                assert notch_sw.count() == 1
                assert notch_sw.get_attribute("aria-checked") == "true"
                app_rows = page.locator("#settingsModalRoot #set-sec-appearance .set-row").count()
                app_icons = page.locator("#settingsModalRoot #set-sec-appearance .set-row .set-row-icon svg").count()
                assert app_rows >= 2 and app_icons == app_rows, (app_rows, app_icons)
                _assert_no_bare_selects(page)
                _assert_no_right_clip(page, "#settingsModalRoot .set-pane-scroll")
                page.screenshot(path=str(out_dir / "01-appearance-dark.png"))

                with page.expect_response(lambda r: r.url.endswith("/api/notch/config") and r.status == 200):
                    notch_sw.click()
                assert notch_sw.get_attribute("aria-checked") == "false"
                with page.expect_response(lambda r: r.url.endswith("/api/notch/config") and r.status == 200):
                    notch_sw.click()
                assert notch_sw.get_attribute("aria-checked") == "true"

                # 3. Appearance tab (Light) + #apPopover open inside dialog
                page.locator('#settingsModalRoot [data-cmd="settheme"][data-key="light"]').click()
                page.wait_for_timeout(220)
                page.locator('#settingsModalRoot [data-picker-trigger="uiLocalePicker"]').click()
                page.locator("#apPopover").wait_for(state="visible")
                page.wait_for_timeout(200)
                _assert_no_bare_selects(page)
                page.screenshot(path=str(out_dir / "02-appearance-light-popover.png"))
                page.keyboard.press("Escape")
                page.wait_for_timeout(80)

                # Switch back to Dark + Codex skin & inspect Devices tab
                page.locator('#settingsModalRoot [data-cmd="settheme"][data-key="dark"]').click()
                page.locator('#settingsModalRoot [data-cmd="bubbleskin"][data-key="codex"]').click()
                page.wait_for_timeout(100)

                # 4. Devices tab: merged on-demand Tab Bridge + Remote Screen, zero Cua/port clutter
                page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-devices"]').click()
                page.locator("#settingsModalRoot #set-sec-devices").wait_for(state="visible")
                pane_txt = page.locator("#settingsModalRoot #set-sec-devices").inner_text()
                for banned in ("Cua Driver", ":9301", ":9302", ":9303", ":9304", "隔离浏览器池"):
                    assert banned not in pane_txt, f"Unexpected '{banned}' in Devices tab"
                assert "单标签页显式授权" in pane_txt
                assert "受控桌面接管" in pane_txt
                dev_rows = page.locator("#settingsModalRoot #set-sec-devices .set-row").count()
                dev_icons = page.locator("#settingsModalRoot #set-sec-devices .set-row .set-row-icon svg").count()
                assert dev_rows >= 5 and dev_icons == dev_rows, (dev_rows, dev_icons)
                _assert_no_bare_selects(page)
                _assert_no_right_clip(page, "#settingsModalRoot .set-pane-scroll")
                page.screenshot(path=str(out_dir / "03-devices-dark.png"))

                # Test tabgrant + rscreenstart modals & actions
                page.locator('#settingsModalRoot [data-cmd="tabgrant"]').click()
                page.locator("#modal #tabgrantform").wait_for(state="visible")
                _assert_no_bare_selects(page)
                page.screenshot(path=str(out_dir / "04-tabgrant-modal-dark.png"))
                page.locator('#modal #tabgrantform button[type="submit"]').click()
                page.wait_for_function("() => !document.getElementById('modal').open")
                page.locator('#settingsModalRoot [data-cmd="rscreenstart"]').click()
                page.locator('#settingsModalRoot [data-cmd="rscreenstop"]').wait_for(state="visible")
                page.locator('#settingsModalRoot [data-cmd="rscreenstop"]').click()
                page.locator('#settingsModalRoot [data-cmd="tabrevoke"]').click()

                # 5. Legacy deep-links route cleanly
                page.evaluate("() => command('opensettings', 'set-sec-channels')")
                page.locator("#settingsModalRoot #set-sec-sources").wait_for(state="visible")
                page.evaluate("() => command('opensettings', 'set-sec-computer')")
                page.locator("#settingsModalRoot #set-sec-devices").wait_for(state="visible")

                # 6. Mobile 390x844 responsive check
                mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                mob_ctx.add_cookies([{"name": "apliot", "value": tok, "domain": "127.0.0.1", "path": "/"}])
                mob = mob_ctx.new_page()
                mob.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                mob.on("pageerror", lambda e: page_errors.append(str(e)))
                mob.goto(base + "/", wait_until="networkidle")
                mob.evaluate("""() => {
                  if (typeof workflowHubState !== 'undefined' && workflowHubState.ob) {
                    workflowHubState.ob.open = false;
                    if (typeof renderWorkflowOnboardingOverlay === 'function') renderWorkflowOnboardingOverlay();
                  }
                  command('page', 'settings');
                }""")
                mob.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-appearance"]').wait_for(state="visible")
                assert mob.locator('.settings-nav-list.is-mobile [data-key="set-sec-computer"]').count() == 0
                mob.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
                mob.locator("#set-sec-appearance [data-cmd='togglenotchpet']").wait_for(state="visible")
                overflow_app = mob.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow_app <= 0, f"Mobile appearance overflow: {overflow_app}"
                _assert_no_bare_selects(mob)
                mob.screenshot(path=str(out_dir / "05-mobile-appearance.png"))

                mob.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-devices"]').click()
                mob.locator("#set-sec-devices [data-cmd='tabgrant']").wait_for(state="visible")
                overflow_dev = mob.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow_dev <= 0, f"Mobile devices overflow: {overflow_dev}"
                _assert_no_bare_selects(mob)
                mob.screenshot(path=str(out_dir / "06-mobile-devices.png"))

                browser.close()

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            print("verify_settings_cleanup_ui: ALL CHECKS PASSED ->", out_dir)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
