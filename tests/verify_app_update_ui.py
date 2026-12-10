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


def run() -> None:
    major, minor, patch_version = map(int, app_update.current_version().split("-", 1)[0].split("."))
    next_version = f"{major}.{minor}.{patch_version + 1}"
    next_tag = f"v{next_version}"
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
                        "latest_version": next_version,
                        "latest_tag": next_tag,
                        "name": f"Veeco {next_tag}",
                        "body": "- Added lightning-fast China mirror auto-failover\n- Improved Pixel Office DPR crispness\n- Polished macOS Notch Pet animations",
                        "published_at": "2026-12-06T09:00:00Z",
                        "release_url": f"https://github.com/victor0210/veeco/releases/tag/{next_tag}",
                        "assets": [
                            {
                                "name": f"Veeco-{next_version}-arm64.dmg",
                                "url": f"https://github.com/victor0210/veeco/releases/download/{next_tag}/Veeco-{next_version}-arm64.dmg",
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
                    page.wait_for_selector("#vuToastCard:not([hidden])", timeout=8000)
                    assert page.locator("#vuTitlebarPill").inner_text().strip() == next_tag

                    # Zero bare visible <select> and zero inline style= inside update UI
                    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
                      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
                      const cs = getComputedStyle(s);
                      const r = s.getBoundingClientRect();
                      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
                    }).length""")
                    assert bare_selects == 0, f"Found bare selects: {bare_selects}"
                    inline_styles = page.evaluate("""() => document.querySelectorAll('#vuTitlebarPill [style], #vuToastCard [style], #vuSettingsCard [style], #veecoUpdateModal [style]').length""")
                    assert inline_styles == 0, f"Found inline styles in update UI: {inline_styles}"

                    page.screenshot(path=str(out_dir / "01-light-push-banner.png"))

                    # Open modal, probe mirrors, screenshot light modal
                    page.click("#vuTitlebarPill")
                    page.wait_for_selector("#veecoUpdateModal[open]", timeout=5000)
                    page.click('[data-vu-action="probe-mirrors"]')
                    page.wait_for_function("() => document.body.innerText.includes('64ms')", timeout=5000)
                    # Close button must NOT hold initial focus (VEECO-UI-003)
                    focused_cls = page.evaluate("() => document.activeElement?.className || ''")
                    assert "vu-icon-close" not in focused_cls, f"Close button autofocused: {focused_cls}"
                    page.screenshot(path=str(out_dir / "02-light-update-modal.png"))

                    # Open Settings -> Devices & Security card
                    page.click('[data-vu-action="close-modal"]')
                    page.click('#settingsNav .sb-rail-btn')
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

                    # 3. Mobile 390x844 viewport check (zero horizontal overflow)
                    mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mp = mob_ctx.new_page()
                    mp.on("pageerror", lambda e: errors.append(f"mob pageerror: {e}"))
                    mp.goto(base + "/#pair=update-mob-code", wait_until="domcontentloaded")
                    mp.wait_for_selector("#vuToastCard:not([hidden])", timeout=8000)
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
