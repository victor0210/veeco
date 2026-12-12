"""Playwright E2E & visual verification for flicker-free Quick Settings 'What's new' flyout."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import bot_group, providers
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("VEECO_SQM_FLYOUT_SHOTS", "/tmp/veeco-settings-flyout-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-sqm-flyout-") as tmp, patch.dict(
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
        with patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude") else None,
        ):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "claude", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                bot_group.create_member(
                    db,
                    {
                        "name": "Kuma",
                        "role": "研发与代码审查专员",
                        "shape": "closeup-bear",
                        "color": "amber",
                        "line": "personal",
                    },
                    store_root=store.root,
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("sqm-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("sqm-mob"), now() + 900))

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

                    # 1. Desktop 1440x900 Dark + Light zero-flicker verification
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                    page.on(
                        "console",
                        lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None,
                    )
                    mock_update_payload = {
                        "ok": True,
                        "current_version": "0.1.2",
                        "latest_version": "0.2.0",
                        "latest_tag": "v0.2.0",
                        "has_update": True,
                        "dismissed": False,
                        "checked_at": now(),
                        "release_url": "https://github.com/victor0210/veeco/releases/tag/v0.2.0",
                        "release_notes": "\n".join(
                            [
                                "- Verify downloads with SHA256SUMS.txt (automatic checksum verification)",
                                "- Machine-readable update manifest: latest.json for fast mirror probing",
                                "- Secretary workspace and dispatch: Organization line task routing",
                                "- Team collaboration and Feishu: Added a self-check diagnostics flow",
                            ]
                        ),
                        "channels": [],
                        "prefs": {"preferred_mirror": "auto", "custom_mirror": ""},
                        "download": {"status": "idle", "percent": 0},
                    }
                    page.route(
                        "**/api/update/status",
                        lambda route: route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=__import__("json").dumps(mock_update_payload),
                        ),
                    )

                    page.goto(base_url + "/#pair=sqm-desk", wait_until="domcontentloaded")
                    page.locator("#sidebar #settingsTriggerBtn").wait_for(state="visible", timeout=15000)
                    page.wait_for_timeout(300)

                    # Ensure update state is loaded and dark theme is active matching user screenshot
                    page.evaluate(
                        """async () => {
                        applyTheme('dark');
                        await window.VeecoAppUpdate?.refreshStatus?.();
                      }"""
                    )

                    page.click("#settingsTriggerBtn")
                    page.locator("#apSettingsQuickMenu .ap-sqm-card").wait_for(state="visible", timeout=5000)

                    # Hover '版本与更新' -> opens flyout once with .is-entering, then clears .is-entering after animationend
                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").hover()
                    page.locator("#apSettingsQuickFlyout.is-open").wait_for(state="visible", timeout=5000)
                    page.wait_for_timeout(220)

                    fly_init = page.evaluate(
                        """() => {
                        const fly = document.getElementById('apSettingsQuickFlyout');
                        const card = document.querySelector('#apSettingsQuickMenu .ap-sqm-card');
                        const verBtn = document.querySelector('#apSettingsQuickMenu .ap-sqm-ver-trigger');
                        window.__sqmTestRefs = { fly, card, verBtn, animReplays: 0 };
                        fly.addEventListener('animationstart', () => { window.__sqmTestRefs.animReplays += 1; });
                        return {
                          hasEnteringAfterSettle: fly.classList.contains('is-entering'),
                          flyTitle: fly.querySelector('[data-sqm-slot="fly-ver-title"]')?.textContent,
                          flySub: fly.querySelector('[data-sqm-slot="fly-ver-sub"]')?.textContent,
                          flyBadge: fly.querySelector('[data-sqm-slot="fly-badge"]')?.textContent,
                        };
                      }"""
                    )
                    assert not fly_init["hasEnteringAfterSettle"], f".is-entering must clear after pop-in: {fly_init}"
                    assert fly_init["flyTitle"] == "Veeco v0.2.0", f"Flyout version heading must match release notes version: {fly_init}"
                    assert fly_init["flySub"] == "当前 v0.1.2", f"Flyout subtitle must show installed version: {fly_init}"
                    assert fly_init["flyBadge"] == "发现 v0.2.0", fly_init

                    # Verify 0 DOM mutations inside flyout during steady-state background heartbeats
                    idle_mutations = page.evaluate(
                        """async () => {
                        const fly = document.getElementById('apSettingsQuickFlyout');
                        let muts = 0;
                        const mo = new MutationObserver(list => { muts += list.length; });
                        mo.observe(fly, { attributes: true, childList: true, characterData: true, subtree: true });
                        for (let i = 0; i < 6; i++) {
                          if (typeof shell === 'function') shell();
                          if (typeof setConnectionState === 'function') {
                            setConnectionState('ok', '服务在线', '本机 Veeco 后台服务心跳正常，任务调度与状态实时同步中');
                          }
                          await new Promise(r => setTimeout(r, 15));
                        }
                        mo.disconnect();
                        return muts;
                      }"""
                    )
                    assert idle_mutations == 0, f"Steady-state background ticks must cause 0 flyout DOM mutations, got {idle_mutations}"

                    # Simulate 12 consecutive background poll / shell / setConnectionState / live token & download ticks!
                    stability = page.evaluate(
                        """async () => {
                        for (let i = 1; i <= 12; i++) {
                          if (data) {
                            if (!data.usage_summary) data.usage_summary = { totals: {} };
                            if (!data.usage_summary.totals) data.usage_summary.totals = {};
                            data.usage_summary.totals.total_tokens = 3742910000 + i * 50000;
                          }
                          const st = window.VeecoAppUpdate?.getState?.();
                          if (st && st.status && i === 6) {
                            st.status.download = { status: 'downloading', percent: 45 };
                          }
                          if (typeof shell === 'function') shell();
                          if (typeof setConnectionState === 'function') {
                            setConnectionState('ok', '服务在线', '本机 Veeco 后台服务心跳正常，任务调度与状态实时同步中');
                          }
                          await new Promise(r => setTimeout(r, 25));
                        }
                        await refresh(true);
                        // Re-apply mock update state after refresh in case /api/state touched anything
                        const flyNow = document.getElementById('apSettingsQuickFlyout');
                        const cardNow = document.querySelector('#apSettingsQuickMenu .ap-sqm-card');
                        const verBtnNow = document.querySelector('#apSettingsQuickMenu .ap-sqm-ver-trigger');
                        return {
                          sameFlyNode: flyNow === window.__sqmTestRefs.fly,
                          sameCardNode: cardNow === window.__sqmTestRefs.card,
                          sameVerBtnNode: verBtnNow === window.__sqmTestRefs.verBtn,
                          animReplays: window.__sqmTestRefs.animReplays,
                          stillOpen: Boolean(flyNow && flyNow.classList.contains('is-open')),
                          verRightText: cardNow?.querySelector('[data-sqm-slot="ver-right"]')?.textContent?.trim(),
                        };
                      }"""
                    )
                    assert stability["sameFlyNode"], f"Flyout DOM node was destroyed/recreated during polling: {stability}"
                    assert stability["sameCardNode"], f"Primary card DOM node was destroyed/recreated during polling: {stability}"
                    assert stability["sameVerBtnNode"], f"Version trigger button lost DOM identity: {stability}"
                    assert stability["animReplays"] == 0, f"Flyout entry animation replayed {stability['animReplays']} times: {stability}"
                    assert stability["stillOpen"], f"Flyout closed unexpectedly during background refreshes: {stability}"
                    assert "下载中 45%" in (stability["verRightText"] or ""), f"In-place slot update failed: {stability}"

                    # Reset download status to idle so screenshot reflects normal '新版本 v0.2.0' state
                    page.evaluate(
                        """() => {
                        const st = window.VeecoAppUpdate?.getState?.();
                        if (st && st.status) st.status.download = { status: 'idle', percent: 0 };
                        window.refreshSettingsQuickMenuInPlace?.();
                      }"""
                    )
                    page.wait_for_timeout(80)
                    page.screenshot(path=str(OUT_DIR / "01-dark-settings-flyout-stable.png"))

                    # Test 8px gap hover bridge: move mouse right into the 8px gap between card and flyout for 360ms (>260ms close timer)
                    gap_pt = page.evaluate(
                        """() => {
                        const card = document.querySelector('#apSettingsQuickMenu .ap-sqm-card').getBoundingClientRect();
                        const fly = document.getElementById('apSettingsQuickFlyout').getBoundingClientRect();
                        return {
                          x: Math.round((card.right + fly.left) / 2),
                          y: Math.round(fly.bottom - 48),
                        };
                      }"""
                    )
                    page.mouse.move(gap_pt["x"], gap_pt["y"])
                    page.wait_for_timeout(360)
                    assert page.locator("#apSettingsQuickFlyout.is-open").is_visible(), "Flyout must stay open while cursor crosses or rests in 8px gap bridge"

                    # Test hover-then-click pin behavior: clicking .ap-sqm-ver-trigger while hover-opened must PIN it open (not close & bounce!)
                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").hover()
                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").click()
                    assert page.locator("#apSettingsQuickFlyout.is-open").is_visible(), "First click after hover must pin flyout open without closing"
                    # Move onto another row on .ap-sqm-card for 340ms -> must STAY open because pinned!
                    page.locator('#apSettingsQuickMenu [data-cmd="connectmobile"]').hover()
                    page.wait_for_timeout(340)
                    assert page.locator("#apSettingsQuickFlyout.is-open").is_visible(), "Pinned flyout must stay open when hovering other rows"

                    # Second click on .ap-sqm-ver-trigger while pinned -> cleanly closes and does not immediately re-open on child jitter
                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").click()
                    assert page.locator("#apSettingsQuickFlyout.is-open").count() == 0, "Second click on pinned trigger must close flyout"
                    ver_box = page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").bounding_box()
                    assert ver_box is not None
                    page.mouse.move(ver_box["x"] + 16, ver_box["y"] + ver_box["height"] / 2)
                    page.wait_for_timeout(100)
                    assert page.locator("#apSettingsQuickFlyout.is-open").count() == 0, "Hover suppression must prevent immediate bounce re-open before leaving trigger"

                    # Switch to Light mode in-place, leave trigger and re-enter -> opens cleanly in Light mode
                    page.click('#apSettingsQuickMenu [data-cmd="settheme"][data-key="light"]')
                    page.wait_for_timeout(120)
                    page.evaluate("() => { const t = document.getElementById('toast'); if (t) t.className = 'toast'; }")
                    page.locator("#apSettingsQuickMenu .ap-sqm-ver-trigger").hover()
                    page.locator("#apSettingsQuickFlyout.is-open").wait_for(state="visible", timeout=5000)
                    page.wait_for_timeout(160)
                    assert page.locator('#apSettingsQuickMenu [data-cmd="settheme"][data-key="light"].is-active').count() == 1
                    page.screenshot(path=str(OUT_DIR / "02-light-settings-flyout-stable.png"))

                    # Also verify Codex skin surface + direct applyTheme('dark') syncs segmented control + zero inline style attributes (strict CSP)
                    page.evaluate(
                        "() => { const t = document.getElementById('toast'); if (t) t.className = 'toast'; applyBubbleSkin('codex'); applyTheme('dark'); }"
                    )
                    page.wait_for_timeout(120)
                    assert page.locator('#apSettingsQuickMenu [data-cmd="settheme"][data-key="dark"].is-active').count() == 1
                    assert page.locator('#apSettingsQuickMenu [data-sqm-slot="theme-ico"][data-theme-key="dark"]').count() == 1
                    page.screenshot(path=str(OUT_DIR / "03-codex-dark-settings-flyout-stable.png"))

                    inline_styled = page.evaluate(
                        """() => {
                        return [...document.querySelectorAll('#apSettingsQuickMenu *')]
                          .filter(el => el.hasAttribute('style'))
                          .map(el => el.tagName + '.' + el.className);
                      }"""
                    )
                    assert inline_styled == [], f"CSP violation: inline style found inside quick menu children: {inline_styled}"
                    ctx.close()

                    # 2. Mobile 390x844 responsive check
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mpage = mctx.new_page()
                    mpage.on("pageerror", lambda exc: errors.append(f"mobile pageerror: {exc}"))
                    mpage.goto(base_url + "/#pair=sqm-mob", wait_until="domcontentloaded")
                    mpage.wait_for_timeout(450)
                    mpage.evaluate("() => command('page', 'bot')")
                    mpage.locator(".bot-v4-shell .bot-grok-topbar").wait_for(state="visible", timeout=15000)
                    mpage.wait_for_timeout(250)
                    assert mpage.locator("#apSettingsQuickMenu").count() == 0
                    assert mpage.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
                    mpage.screenshot(path=str(OUT_DIR / "04-mobile-390x844-clean.png"))
                    mctx.close()

                    browser.close()
            finally:
                server.shutdown()
                server.server_close()

            assert not errors, f"Console/Page errors encountered: {errors}"
            print(f"OK: Settings flyout zero-flicker E2E passed. Screenshots in {OUT_DIR}")


if __name__ == "__main__":
    run()
