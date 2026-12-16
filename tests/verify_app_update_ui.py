"""Playwright UI verification & real screenshot capture for Veeco software update UI."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import app_update, providers
from workbench.server import handler
from workbench.store import Store, digest, now


# Keep the simulated upgrade independent of the checkout version.
@patch.object(app_update, "current_version", return_value="0.3.0")
def run(_current_version) -> None:
    out_dir = Path(os.environ.get("VEECO_UPDATE_SHOTS", "/tmp/veeco-update-ui-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
        },
    ):
        store = Store(Path(tmp))
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                app_update._save_cached_release(
                    db,
                    {
                        "latest_version": "0.3.1",
                        "latest_tag": "v0.3.1",
                        "name": "Veeco v0.3.1",
                        "body": (
                            "## Veeco v0.3.1\n\n"
                            "### Fast Download Mirrors / 高速下载通道\n\n"
                            "| Package | Platform | Global Direct | China Mirror (`gh-proxy`) |\n"
                            "| --- | --- | --- | --- |\n"
                            "| `Veeco-0.3.1-arm64.dmg` | macos (arm64) | [GitHub](https://github.com/victor0210/veeco/releases/download/v0.3.1/Veeco-0.3.1-arm64.dmg) | [gh-proxy](https://gh-proxy.com/example.dmg) |\n\n"
                            "### Checksums & Manifest\n"
                            "- Verify downloads with `SHA256SUMS.txt` (automatic in Veeco's built-in updater).\n"
                            "- Machine-readable update manifest: `latest.json`.\n\n"
                            "---\n\n"
                            "### Highlights (English)\n"
                            "- **Lightning-Fast China Mirror Auto-Failover**: Added concurrent mirror latency probes.\n"
                            "- **Pixel Office DPR Crispness**: Improved crisp rendering on Retina displays.\n\n"
                            "### 更新摘要（简体中文）\n"
                            "- **国内镜像自动测速与故障切换**：新增并发节点测速、一键高速下载与 `SHA-256` 自动校验。\n"
                            "- **像素办公室高清适配**：优化 Retina 屏清晰度与刘海屏桌宠动画。\n"
                        ),
                        "published_at": "2026-12-06T09:00:00Z",
                        "release_url": "https://github.com/victor0210/veeco/releases/tag/v0.3.1",
                        "assets": [
                            {
                                "name": "Veeco-0.3.1-arm64.dmg",
                                "url": "https://github.com/victor0210/veeco/releases/download/v0.3.1/Veeco-0.3.1-arm64.dmg",
                                "size": 94_500_000,
                                "sha256": "e" * 64,
                                "platform": "macos",
                                "arch": "arm64",
                            }
                        ],
                        "checked_at": 1796460000,
                        "check_source": "github_api",
                    },
                )

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with store.tx() as db:
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("update-desk-code"), now() + 900))
                    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("update-mob-code"), now() + 900))
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)

                    # 1. Desktop Light Mode: update pill + floating push notification card + update modal
                    ctx = browser.new_context(viewport={"width": 1360, "height": 840}, device_scale_factor=2)
                    page = ctx.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

                    page.route(
                        "**/api/update/probe",
                        lambda route: route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=json.dumps({
                                "ok": True,
                                "channels": [
                                    {"id": "gh-proxy", "label": "国内高速镜像 1 (gh-proxy)", "label_en": "China Mirror 1 (gh-proxy)", "region": "cn", "url": "https://gh-proxy.com/example.dmg", "ok": True, "latency_ms": 64, "status": 200, "recommended": True},
                                    {"id": "ghfast", "label": "国内高速镜像 3 (ghfast)", "label_en": "China Mirror 3 (ghfast)", "region": "cn", "url": "https://ghfast.top/example.dmg", "ok": True, "latency_ms": 112, "status": 200, "recommended": False},
                                    {"id": "direct", "label": "GitHub 官方直连", "label_en": "GitHub Direct", "region": "global", "url": "https://github.com/example.dmg", "ok": True, "latency_ms": 480, "status": 200, "recommended": False},
                                    {"id": "ghproxy-net", "label": "国内高速镜像 2 (ghproxy.net)", "label_en": "China Mirror 2 (ghproxy.net)", "region": "cn", "url": "https://ghproxy.net/example.dmg", "ok": False, "latency_ms": 3500, "status": 0, "recommended": False},
                                ],
                            }),
                        ),
                    )

                    page.goto(base + "/#pair=update-desk-code", wait_until="domcontentloaded")
                    page.wait_for_selector("#vuTitlebarPill", timeout=8000)
                    page.wait_for_selector("#vuRailUpdateBtn:not([hidden])", timeout=8000)
                    page.wait_for_selector("#vuToastCard:not([hidden])", timeout=8000)
                    assert page.locator("#officeNav").count() == 0, "Office rail entry must be removed"
                    assert page.locator("#vuTitlebarPill").inner_text().strip() == "v0.3.1"
                    rail_tip = page.locator("#vuRailUpdateBtn").get_attribute("data-tip") or ""
                    assert "v0.3.1" in rail_tip, f"Expected version in rail update tooltip, got: {rail_tip!r}"
                    rail_pos = page.evaluate("""() => {
                      const vu = document.getElementById('vuRailUpdateBtn').getBoundingClientRect();
                      const foot = document.querySelector('#sidebar .bot-group-foot').getBoundingClientRect();
                      const ov = document.querySelector('#sidebar [data-cmd="botgrouptoggleoverview"]').getBoundingClientRect();
                      const sch = document.getElementById('railSchedulesBtn').getBoundingClientRect();
                      const set = document.getElementById('settingsTriggerBtn').getBoundingClientRect();
                      return {
                        vuBottom: vu.bottom,
                        footTop: foot.top,
                        ovTop: ov.top,
                        schTop: sch.top,
                        setTop: set.top,
                        vuInFoot: Boolean(document.querySelector('.bot-group-foot #vuRailUpdateBtn')),
                      };
                    }""")
                    assert not rail_pos["vuInFoot"], f"vuRailUpdateBtn must sit above .bot-group-foot, got: {rail_pos}"
                    assert rail_pos["vuBottom"] <= rail_pos["footTop"] + 1, f"vuRailUpdateBtn must sit above .bot-group-foot divider, got: {rail_pos}"
                    assert rail_pos["footTop"] < rail_pos["ovTop"] < rail_pos["schTop"] < rail_pos["setTop"], f"Unexpected bottom tool order: {rail_pos}"

                    toast_desc = page.locator("#vuToastCard .vu-toast-desc").inner_text().strip()
                    assert "| Package |" not in toast_desc and "SHA256SUMS" not in toast_desc, f"Raw markdown leaked into toast: {toast_desc}"
                    assert "**" not in toast_desc and "`" not in toast_desc, f"Inline markdown syntax leaked into toast: {toast_desc}"
                    assert "国内镜像自动测速与故障切换" in toast_desc, f"Expected zh highlight in toast desc, got: {toast_desc}"

                    # Zero bare visible <select> and zero inline style= inside update UI
                    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
                      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
                      const cs = getComputedStyle(s);
                      const r = s.getBoundingClientRect();
                      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
                    }).length""")
                    assert bare_selects == 0, f"Found bare selects: {bare_selects}"
                    inline_styles = page.evaluate("""() => document.querySelectorAll('#vuTitlebarPill [style], #vuRailUpdateBtn [style], #vuToastCard [style], #vuSettingsCard [style], #veecoUpdateModal [style]').length""")
                    assert inline_styles == 0, f"Found inline styles in update UI: {inline_styles}"

                    page.wait_for_timeout(260)
                    page.screenshot(path=str(out_dir / "01-light-push-banner.png"))

                    # Dark mode floating push card screenshot (verify elevated contrast over dark rail)
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(out_dir / "01b-dark-push-banner.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(120)

                    # Open modal, probe mirrors, screenshot light modal
                    page.click("#vuTitlebarPill")
                    page.wait_for_selector("#veecoUpdateModal[open]", timeout=5000)
                    modal_notes = page.locator("#veecoUpdateModal .vu-notes-pre").inner_text().strip()
                    assert "| Package |" not in modal_notes and "SHA256SUMS" not in modal_notes, f"Raw table leaked into modal notes: {modal_notes}"
                    assert modal_notes.startswith("更新摘要") or "国内镜像自动测速与故障切换" in modal_notes.splitlines()[0], f"Expected zh highlights prioritized in modal notes: {modal_notes}"
                    page.click('[data-vu-action="probe-mirrors"]')
                    page.wait_for_function("() => document.body.innerText.includes('64ms')", timeout=5000)
                    # Close button must NOT hold initial focus (VEECO-UI-003)
                    focused_cls = page.evaluate("() => document.activeElement?.className || ''")
                    assert "vu-icon-close" not in focused_cls, f"Close button autofocused: {focused_cls}"
                    page.screenshot(path=str(out_dir / "02-light-update-modal.png"))

                    # Open Level-1 Quick Settings Menu -> Level-2 Settings -> Devices & Security card
                    page.click('[data-vu-action="close-modal"]')
                    page.click('#settingsTriggerBtn')
                    page.wait_for_selector('#apSettingsQuickMenu .ap-sqm-card', timeout=5000)
                    page.click('#apSettingsQuickMenu [data-cmd="opensettings"][data-key=""]')
                    page.wait_for_selector('#settingsModalRoot .settings-dialog', timeout=5000)
                    page.click('#settingsModalRoot [data-cmd="settingsjump"][data-key="set-sec-devices"]')
                    page.wait_for_selector('#settingsModalRoot #vuSettingsCard', timeout=5000)
                    page.locator('#settingsModalRoot #vuSettingsCard').scroll_into_view_if_needed()
                    page.screenshot(path=str(out_dir / "03-light-settings-card.png"))

                    # 2. Switch to Dark theme & inspect modal
                    page.click('#settingsModalRoot .set-modal-close[data-cmd="closesettings"]')
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.click("#vuTitlebarPill")
                    page.wait_for_selector("#veecoUpdateModal[open]", timeout=5000)
                    page.screenshot(path=str(out_dir / "04-dark-update-modal.png"))

                    # 2b. Desktop: Skip this version -> banner & titlebar pill hide,
                    #     but bottom-left rail button stays visible across reload and reopens update modal
                    page.click('[data-vu-action="close-modal"]')
                    page.wait_for_selector("#vuToastCard:not([hidden])", timeout=5000)
                    page.click('#vuToastCard [data-vu-action="dismiss-persist"]')
                    page.wait_for_timeout(350)
                    assert page.locator("#vuToastCard:not([hidden])").count() == 0, "Toast card should hide after skipping version"
                    assert page.locator("#vuTitlebarPill").count() == 0, "Titlebar pill should hide after skipping version"
                    assert page.locator("#vuRailUpdateBtn:not([hidden])").count() == 1, "Bottom-left rail update button must stay visible after skipping version"
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_selector("#vuRailUpdateBtn:not([hidden])", timeout=8000)
                    page.wait_for_timeout(400)
                    assert page.locator("#vuToastCard:not([hidden])").count() == 0, "Skipped toast must stay hidden after reload"
                    assert page.locator("#vuTitlebarPill").count() == 0, "Skipped titlebar pill must stay hidden after reload"
                    # Capture hovered dark & light screenshots showing the bottom-left update button + right tooltip
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.locator("#vuRailUpdateBtn").hover()
                    page.wait_for_timeout(240)
                    page.screenshot(path=str(out_dir / "07-dark-rail-after-skip.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.locator("#vuRailUpdateBtn").hover()
                    page.wait_for_timeout(240)
                    page.screenshot(path=str(out_dir / "08-light-rail-after-skip.png"))
                    # Clicking bottom-left rail button after skip must reopen update modal
                    page.click("#vuRailUpdateBtn")
                    page.wait_for_selector("#veecoUpdateModal[open]", timeout=5000)
                    page.click('[data-vu-action="close-modal"]')

                    # A stale ready response from a legacy process must not resurrect installation.
                    page.evaluate("document.documentElement.dataset.localDesktop = 'on'")
                    status = page.evaluate("VeecoAppUpdate.getState().status")
                    status["platform"]["os"] = "macos"
                    status["download"] = {"status": "ready", "file_path": "/tmp/Veeco.dmg", "target_version": "0.3.1"}
                    page.route("**/api/update/status", lambda route: route.fulfill(json=status))
                    page.evaluate("VeecoAppUpdate.refreshStatus()")
                    page.click("#vuRailUpdateBtn")
                    page.wait_for_selector('[data-vu-action="open-installer"][data-reveal="0"]')
                    assert "⌘Q" in page.locator("#veecoUpdateModal").inner_text()
                    page.screenshot(path=str(out_dir / "09-ready-installer.png"))
                    status.update(has_update=False, current_version="0.3.1")
                    page.evaluate("VeecoAppUpdate.refreshStatus()")
                    assert page.locator('#vuRailUpdateBtn:not([hidden]), [data-vu-action="open-installer"], [data-vu-action="start-download"]').count() == 0
                    page.screenshot(path=str(out_dir / "10-after-install.png"))

                    # Reset dismissed_version so mobile test verifies fresh push banner + dismiss flow
                    with store.tx() as db:
                        app_update.save_update_prefs(db, {"dismissed_version": ""})

                    # 3. Mobile 390x844 viewport check (zero horizontal overflow)
                    mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mp = mob_ctx.new_page()
                    mp.on("pageerror", lambda e: errors.append(f"mob pageerror: {e}"))
                    mp.goto(base + "/#pair=update-mob-code", wait_until="domcontentloaded")
                    mp.wait_for_selector("#vuToastCard:not([hidden])", timeout=8000)
                    mp.wait_for_timeout(260)
                    mp.screenshot(path=str(out_dir / "05-mobile-push-banner.png"))
                    mp.click('#vuToastCard [data-vu-action="open-modal"]')
                    mp.wait_for_selector("#veecoUpdateModal[open]", timeout=5000)
                    overflow = mp.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
                    assert not overflow, "Mobile horizontal overflow detected"
                    mp.screenshot(path=str(out_dir / "06-mobile-update-modal.png"))

                    # 4. Dismiss persist survives reload
                    mp.click('[data-vu-action="close-modal"]')
                    mp.wait_for_selector("#vuToastCard:not([hidden])", timeout=5000)
                    mp.click('[data-vu-action="dismiss-persist"]')
                    mp.wait_for_timeout(400)
                    mp.reload(wait_until="domcontentloaded")
                    mp.wait_for_timeout(1800)
                    assert mp.locator("#vuToastCard:not([hidden])").count() == 0

                    assert not errors, f"Browser errors found: {errors}"
                    browser.close()
                    print("verify_app_update_ui OK ->", out_dir)
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    run()
