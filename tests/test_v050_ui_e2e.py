"""Playwright visual & interactive E2E tests for v0.5.0 Smart Browser Auth & Peer Mesh."""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import tempfile
import time
import unittest

from tests.test_peer_mesh_v050 import _PeerNodeHarness
from workbench import browser_auth, peers
from workbench.server import clear_state_snapshot_cache
from workbench.store import claim, confirm, create_candidate, finish


class V050UiPlaywrightTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = pathlib.Path(tempfile.mkdtemp(prefix="veeco-ui050-"))
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self._prev_env = os.environ.get("VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST")
        os.environ["VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST"] = "1"
        clear_state_snapshot_cache()
        peers.invalidate_overview_cache()

    def tearDown(self) -> None:
        if self._prev_env is None:
            os.environ.pop("VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST", None)
        else:
            os.environ["VEECO_ALLOW_LOOPBACK_PEERS_FOR_TEST"] = self._prev_env

    def test_desktop_light_dark_and_mobile_v050_flows(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"Playwright unavailable: {exc}")

        shots_dir = pathlib.Path(
            os.environ.get("VEECO_V050_SHOTS_DIR", "/tmp/veeco-v050-ui-shots")
        )
        shots_dir.mkdir(parents=True, exist_ok=True)

        node_a = _PeerNodeHarness(self.tmp / "mac_a", "MacBook-A")
        node_b = _PeerNodeHarness(self.tmp / "mac_b", "MacStudio-B")
        self.addCleanup(node_a.close)
        self.addCleanup(node_b.close)

        # Seed an auth-wall task on MacBook-A and a waiting candidate on MacStudio-B
        with node_a.store.tx() as db_a:
            cid_a = create_candidate(
                db_a,
                {
                    "line": "personal",
                    "title": "在 GitHub 创建 v0.5.0 发布说明并核验",
                    "body": "发布说明草稿准备完毕，访问 github.com 触发 401 登录墙",
                    "flow": "quick",
                    "agent": "local",
                    "reviewer": "local",
                },
            )
            confirm(db_a, [{"id": cid_a, "version": 1}])
            tid_a = cid_a
            job_a = claim(db_a, {"local"})
            browser_auth.record_task_auth_request(
                db_a,
                task_id=tid_a,
                line="personal",
                url="https://github.com/organizations/veeco/settings",
                reason="GitHub API 返回 401 Bad credentials，隔离浏览器尚未登录 github.com。",
            )
            finish(db_a, job_a, {"output": "检测到 GitHub 尚未认证，已发起本机浏览器登录态一键授权请求。"})

        with node_b.store.tx() as db_b:
            db_b.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('veeco', 'Veeco 协作线', 1)")
            create_candidate(
                db_b,
                {
                    "line": "veeco",
                    "title": "MacStudio-B 远端待拍板：巡检多机互联代理延迟",
                    "body": "验证跨电脑待拍板一键跳转与代理操作",
                    "flow": "quick",
                    "agent": "local",
                    "reviewer": "local",
                },
            )

        # Pair MacBook-A <-> MacStudio-B bidirectionally over real CA-pinned TLS
        st_code, pair_b, _ = node_b.local_api("POST", "/api/device/pair", {"access_scope": "full"})
        self.assertEqual(st_code, 200)
        code_b = pair_b["code"]
        pair_res = peers.pair_with_remote_peer(
            node_a.store,
            {
                "lan_url": node_b.tls_url,
                "code": code_b,
                "cert_sha256": node_b.cert_sha256,
                "bidirectional": True,
            },
            local_terminal_info={
                "lan_url": node_a.tls_url,
                "remote_url": "",
                "relay_url": "",
                "lan_cert_sha256": node_a.cert_sha256,
            },
        )
        self.assertTrue(pair_res.get("ok"))

        url_a = node_a.local_url

        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                ctx.add_cookies([{"name": "apliot", "value": node_a.desktop_token, "url": url_a}])
                page = ctx.new_page()
                csp_errors: list[str] = []
                page_errors: list[str] = []
                console_errors: list[str] = []

                page.on("pageerror", lambda err: page_errors.append(str(err)))
                page.on(
                    "console",
                    lambda msg: console_errors.append(msg.text)
                    if msg.type == "error" and "favicon" not in msg.text.lower()
                    else None,
                )

                page.add_init_script(
                    """
                    window.__veecoCspViolations = [];
                    document.addEventListener('securitypolicyviolation', e => {
                      window.__veecoCspViolations.push(e.violatedDirective + ':' + e.blockedURI);
                    });
                    """
                )

                def assert_dom_hygiene(stage_label: str) -> None:
                    bare_selects = page.evaluate(
                        "document.querySelectorAll('select:not(.select-pill.is-custom-picker > select):not(.sr-only)').length"
                    )
                    self.assertEqual(
                        bare_selects,
                        0,
                        f"Bare <select> detected during {stage_label}",
                    )
                    vios = page.evaluate("window.__veecoCspViolations || []")
                    if vios:
                        csp_errors.extend(vios)
                    self.assertEqual(csp_errors, [], f"CSP violation at {stage_label}: {csp_errors}")
                    self.assertEqual(page_errors, [], f"Uncaught JS error at {stage_label}: {page_errors}")

                def trigger_cmd(target_page, cmd: str, key: str = "") -> None:
                    target_page.evaluate(
                        """([c, k]) => {
                          const b = document.createElement('button');
                          b.type = 'button';
                          b.dataset.cmd = c;
                          if (k) b.dataset.key = k;
                          b.hidden = true;
                          document.body.appendChild(b);
                          b.click();
                          b.remove();
                        }""",
                        [cmd, key],
                    )

                # 1. Desktop Light Mode: Titlebar Host Switcher Pill & Popover
                page.goto(url_a, wait_until="networkidle")
                trigger_cmd(page, "settheme", "light")
                page.locator('#appTitlebar [data-cmd="hostswitcher"]').wait_for(timeout=10000)
                assert_dom_hygiene("desktop-light-home")

                page.locator('#appTitlebar [data-cmd="hostswitcher"]').click()
                page.locator("#apHostSwitcherPopover").wait_for(timeout=5000)
                page.wait_for_timeout(500)  # allow background overview refresh
                self.assertIn("MacStudio-B", page.locator("#apHostSwitcherPopover").inner_text())
                page.screenshot(path=str(shots_dir / "01_light_host_switcher_popover.png"))
                assert_dom_hygiene("host-switcher-popover")

                # 2. Switch into MacStudio-B and verify remote workspace & 1-click back button
                page.locator('#apHostSwitcherPopover [data-cmd="switchpeer"]:not([data-key=""])').first.click()
                page.locator("#appTitlebar .tb-host-back-btn").wait_for(timeout=8000)
                page.wait_for_timeout(450)
                page.screenshot(path=str(shots_dir / "02_light_remote_peer_active.png"))
                assert_dom_hygiene("remote-peer-active")

                page.locator("#appTitlebar .tb-host-back-btn").click()
                page.locator("#appTitlebar .tb-host-back-btn").wait_for(state="detached", timeout=8000)

                # 3. Open auth-wall task session & verify 1-Click Smart Browser Auth Card (Light + Dark)
                trigger_cmd(page, "session", f"task:{tid_a}")
                page.locator(".ap-qa-card.is-browser-auth").wait_for(timeout=10000)
                self.assertIn("github.com", page.locator(".ap-qa-card.is-browser-auth").inner_text())
                page.screenshot(path=str(shots_dir / "03_light_browser_auth_card.png"))
                assert_dom_hygiene("light-browser-auth-card")

                trigger_cmd(page, "settheme", "dark")
                page.wait_for_timeout(200)
                page.screenshot(path=str(shots_dir / "04_dark_browser_auth_card.png"))
                assert_dom_hygiene("dark-browser-auth-card")

                # Click "opt_local_remember" option (1-click auto-submit for browser_auth!)
                page.locator('.ap-qa-card.is-browser-auth [data-qa-opt-id="opt_local_remember"]').click()
                page.locator(".ap-qa-card.is-browser-auth").wait_for(state="detached", timeout=8000)
                with node_a.store.tx() as db_a:
                    pol_after = browser_auth.list_all_policies(db_a)
                    doms = [r["domain"] for r in pol_after["rules"] if r["line"] == "personal"]
                    self.assertIn("github.com", doms)

                # 4. Settings -> 设备与安全 (Peer Mesh + Smart Browser Auth Policy + Scoped Pair Modal)
                trigger_cmd(page, "opensettings", "set-sec-devices")
                page.locator(".set-mesh-panel").wait_for(timeout=8000)
                page.locator(".set-bauth-panel").wait_for(timeout=8000)
                page.wait_for_timeout(500)
                self.assertIn("github.com", page.locator(".set-bauth-panel").inner_text())
                self.assertIn("MacStudio-B", page.locator(".set-mesh-panel").inner_text())
                page.screenshot(path=str(shots_dir / "05_dark_settings_devices_mesh_and_bauth.png"))
                assert_dom_hygiene("dark-settings-devices")

                page.locator('[data-cmd="scopedpairmodal"]').first.click()
                page.locator("#scopedPairGenForm").wait_for(timeout=5000)
                page.screenshot(path=str(shots_dir / "06_dark_scoped_pair_modal.png"))
                assert_dom_hygiene("scoped-pair-modal")
                page.keyboard.press("Escape")

                # 5. Mobile Viewport (390x844): Multi-host Terminal & Cross-Host Action Deck
                mob_ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    is_mobile=True,
                    has_touch=True,
                )
                mob_ctx.add_cookies([{"name": "apliot", "value": node_a.desktop_token, "url": url_a}])
                mob_page = mob_ctx.new_page()
                mob_page.goto(url_a, wait_until="networkidle")
                mob_page.wait_for_timeout(600)
                mob_page.screenshot(path=str(shots_dir / "07_mobile_board_cross_host_deck.png"))
                mob_bare = mob_page.evaluate(
                    "document.querySelectorAll('select:not(.select-pill.is-custom-picker > select):not(.sr-only)').length"
                )
                self.assertEqual(mob_bare, 0)

                trigger_cmd(mob_page, "mterminal", "")
                mob_page.locator(".mc-peer-roster-card").wait_for(timeout=8000)
                self.assertIn("MacStudio-B", mob_page.locator(".mc-peer-roster-card").inner_text())
                mob_page.screenshot(path=str(shots_dir / "08_mobile_terminal_multi_host_roster.png"))
                mob_ctx.close()

                self.assertEqual(console_errors, [], f"Console errors: {console_errors}")
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
