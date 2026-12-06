from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from playwright.sync_api import sync_playwright

from workbench import server
from workbench.store import Store, digest, now


def main() -> None:
    out_dir = Path(
        os.environ.get(
            "APLIOT_UI_SCREENSHOTS",
            "/Users/humengtao/Documents/ChatGPT/apliot/.runtime/artifacts/70edacb010c5205a47ab99a3/2c3aa2c73a5f3e206f9b6ad1/ui_review_connect_mobile",
        )
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    os.environ["APLIOT_DISABLE_BONJOUR"] = "1"

    fake_term = {
        "hostname": "MacBook-Pro.local",
        "lan_ip": "192.168.1.19",
        "display_addr": "192.168.1.19",
        "lan_url": "https://192.168.1.19:8766",
        "lan_listening": True,
        "remote_kind": "relay",
        "remote_url": "https://m.veeco.dev/t/va80fd9a590ba6da9bb22f41",
        "relay_enabled": True,
        "relay_connected": True,
        "tls_cert_sha256": "aa" * 32,
    }

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        store = Store(root)
        with store.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta VALUES('onboarding:state',?)",
                (json.dumps({"completed": True, "dismissed": True}),),
            )
            db.execute("INSERT OR REPLACE INTO meta VALUES('wf_hub:onboarding_completed','1')")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(store, False, local_desktop=True))
        port = srv.server_port
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()

        try:
            with mock.patch.object(server, "_terminal_info", return_value=fake_term):
                with sync_playwright() as p:
                    browser = p.chromium.launch()

                    def open_page(width: int, height: int, theme: str = "light", skin: str = "default"):
                        code = f"pair-{theme}-{skin}-{width}"
                        with store.tx() as db:
                            db.execute(
                                "INSERT OR REPLACE INTO meta VALUES(?,?)",
                                ("pair:" + digest(code), now() + 900),
                            )
                        ctx = browser.new_context(
                            viewport={"width": width, "height": height},
                            device_scale_factor=2,
                        )
                        page = ctx.new_page()
                        errs: list[str] = []
                        page.on("pageerror", lambda e: errs.append(f"pageerror: {e}"))
                        page.on(
                            "console",
                            lambda m: errs.append(f"console.{m.type}: {m.text}")
                            if m.type == "error"
                            else None,
                        )
                        page.goto(f"http://127.0.0.1:{port}/#pair={code}", wait_until="networkidle")
                        page.evaluate(
                            """([th, sk]) => {
                              if (typeof applyTheme === 'function') applyTheme(th, true);
                              if (typeof applyBubbleSkin === 'function') applyBubbleSkin(sk, true);
                            }""",
                            [theme, skin],
                        )
                        page.wait_for_timeout(200)
                        return ctx, page, errs

                    def assert_connect_modal(page, label: str, *, is_mobile: bool = False):
                        if is_mobile:
                            page.evaluate("openConnectMobileModal()")
                        else:
                            page.locator('[data-cmd="connectmobile"]:visible').first.click()
                        dlg = page.locator("dialog#modal.dialog-qr")
                        dlg.wait_for(state="visible", timeout=8000)
                        page.locator("#mobilePairQrCanvas").wait_for(state="visible", timeout=5000)
                        page.wait_for_timeout(160)

                        metrics = page.evaluate(
                            """() => {
                              const dlg = document.querySelector('dialog#modal.dialog-qr');
                              const body = document.getElementById('modalBody');
                              const cv = document.getElementById('mobilePairQrCanvas');
                              const ctx = cv.getContext('2d');
                              const data = ctx.getImageData(0, 0, cv.width, cv.height).data;
                              let dark = 0, light = 0;
                              for (let i = 0; i < data.length; i += 4) {
                                if (data[i] < 40) dark++; else light++;
                              }
                              const text = dlg.innerText || '';
                              const rect = dlg.getBoundingClientRect();
                              const bareSelects = [...dlg.querySelectorAll('select')].filter(s => {
                                const st = getComputedStyle(s);
                                return st.display !== 'none' && st.visibility !== 'hidden' && !s.classList.contains('sr-only');
                              }).length;
                              return {
                                dlgScrollH: dlg.scrollHeight,
                                dlgClientH: dlg.clientHeight,
                                dlgScrollW: dlg.scrollWidth,
                                dlgClientW: dlg.clientWidth,
                                bodyScrollW: body.scrollWidth,
                                bodyClientW: body.clientWidth,
                                rectW: rect.width,
                                rectH: rect.height,
                                vpW: window.innerWidth,
                                vpH: window.innerHeight,
                                qrDark: dark,
                                qrLight: light,
                                code: (document.getElementById('mobilePairCodeVal')?.innerText || '').trim(),
                                codeClipped: (() => {
                                  const el = document.getElementById('mobilePairCodeVal');
                                  return el ? el.scrollWidth > el.clientWidth + 1 : true;
                                })(),
                                caption: (document.getElementById('mobilePairQrCaption')?.innerText || '').trim(),
                                copyLink: document.getElementById('mobileCopyLinkBtn')?.dataset?.copyVal || '',
                                theme: document.documentElement.dataset.theme || '',
                                hasSteps: dlg.querySelectorAll('.connect-steps').length,
                                hasOldRows: dlg.querySelectorAll('.connect-row').length,
                                hasVerboseLan: text.includes('HTTPS :8766') || text.includes('一次绑定配置') || text.includes('本机：'),
                                bareSelects,
                              };
                            }"""
                        )

                        assert metrics["hasSteps"] == 0, f"{label}: old steps still rendered: {metrics}"
                        assert metrics["hasOldRows"] == 0, f"{label}: old stacked rows still rendered: {metrics}"
                        assert not metrics["hasVerboseLan"], f"{label}: verbose text leaked: {metrics}"
                        assert metrics["bareSelects"] == 0, f"{label}: bare select found"
                        assert metrics["dlgScrollH"] <= metrics["dlgClientH"] + 2, f"{label}: modal has vertical scrollbar: {metrics}"
                        assert metrics["dlgScrollW"] <= metrics["dlgClientW"] + 1, f"{label}: modal has horizontal overflow: {metrics}"
                        assert metrics["bodyScrollW"] <= metrics["bodyClientW"] + 1, f"{label}: body horizontal overflow: {metrics}"
                        assert metrics["qrDark"] > 200 and metrics["qrLight"] > 200, f"{label}: blank QR: {metrics}"
                        assert len(metrics["code"]) >= 6, f"{label}: missing pair code: {metrics}"
                        assert not metrics["codeClipped"], f"{label}: pair code truncated: {metrics}"
                        assert metrics["copyLink"].startswith("veeco://pair?"), f"{label}: expected app uri copyLink: {metrics}"
                        assert "Veeco App" in metrics["caption"], f"{label}: unexpected caption: {metrics}"

                        # Verify screenshot of dialog + backdrop
                        page.screenshot(path=str(out_dir / f"{label}.png"))

                        # Switch to Safari Web tab and verify caption + dynamic copy link update
                        page.locator('.connect-qr-tab[data-qr-mode="web"]').click()
                        page.wait_for_timeout(120)
                        web_state = page.evaluate(
                            """() => ({
                              caption: (document.getElementById('mobilePairQrCaption')?.innerText || '').trim(),
                              copyLink: document.getElementById('mobileCopyLinkBtn')?.dataset?.copyVal || '',
                              activeMode: document.querySelector('.connect-qr-tab.is-active')?.dataset?.qrMode || '',
                            })"""
                        )
                        assert web_state["activeMode"] == "web", web_state
                        assert "手机相机" in web_state["caption"], web_state
                        assert web_state["copyLink"].startswith("https://192.168.1.19:8766/#pair="), web_state
                        if label == "01-desktop-dark-connect":
                            page.screenshot(path=str(out_dir / "01b-desktop-dark-web-tab.png"))

                        # Switch back to App tab
                        page.locator('.connect-qr-tab[data-qr-mode="app"]').click()
                        page.wait_for_timeout(80)

                        if label == "01-desktop-dark-connect":
                            # Test refresh generates a new pairing code
                            old_code = metrics["code"]
                            page.locator('dialog#modal.dialog-qr [data-cmd="connectmobile"]').click()
                            page.wait_for_timeout(200)
                            new_code = page.locator("#mobilePairCodeVal").inner_text().strip()
                            assert len(new_code) >= 6 and new_code != old_code, (old_code, new_code)

                        # Open relay settings modal across every viewport/theme and verify default blank UX
                        page.locator('dialog#modal.dialog-qr [data-cmd="relaytunnelcfg"]').click()
                        page.locator("#relaytunnelform").wait_for(state="visible", timeout=5000)
                        page.wait_for_timeout(160)

                        relay_metrics = page.evaluate(
                            """() => {
                              const dlg = document.querySelector('dialog#modal');
                              const form = document.getElementById('relaytunnelform');
                              const inp = form?.querySelector('input[name="relay_base_url"]');
                              const text = dlg?.innerText || '';
                              const bareSelects = [...(dlg?.querySelectorAll('select') || [])].filter(s => {
                                const st = getComputedStyle(s);
                                const r = s.getBoundingClientRect();
                                return st.display !== 'none' && st.visibility !== 'hidden' && !s.classList.contains('sr-only') && r.width > 4 && r.height > 4;
                              }).length;
                              return {
                                inputVal: inp ? inp.value : null,
                                inputRequired: inp ? inp.required : null,
                                inputPlaceholder: inp ? inp.placeholder : '',
                                hasDefaultDomain: text.toLowerCase().includes('m.veeco.dev') || (inp?.value || '').toLowerCase().includes('m.veeco.dev'),
                                hasNodeUrl: text.includes('专属节点') || text.includes('/t/'),
                                dlgScrollW: dlg ? dlg.scrollWidth : 0,
                                dlgClientW: dlg ? dlg.clientWidth : 0,
                                bareSelects,
                              };
                            }"""
                        )
                        assert relay_metrics["inputVal"] == "", f"{label}: relay input should default blank: {relay_metrics}"
                        assert relay_metrics["inputRequired"] is False, f"{label}: relay input must be optional: {relay_metrics}"
                        assert "默认云中继" in relay_metrics["inputPlaceholder"], f"{label}: missing placeholder: {relay_metrics}"
                        assert not relay_metrics["hasDefaultDomain"], f"{label}: default domain leaked in modal: {relay_metrics}"
                        assert not relay_metrics["hasNodeUrl"], f"{label}: node url leaked in modal: {relay_metrics}"
                        assert relay_metrics["bareSelects"] == 0, f"{label}: bare select in relay modal"
                        assert relay_metrics["dlgScrollW"] <= relay_metrics["dlgClientW"] + 1, f"{label}: relay modal overflow: {relay_metrics}"

                        relay_shot_name = label.replace("-connect", "-relay")
                        page.screenshot(path=str(out_dir / f"{relay_shot_name}.png"))

                        if label == "01-desktop-dark-connect":
                            # 1) Save with blank address succeeds and returns to connect modal
                            page.locator('#relaytunnelform button[type="submit"]').click()
                            page.locator("dialog#modal.dialog-qr").wait_for(state="visible", timeout=5000)
                            page.wait_for_timeout(140)

                            # 2) Enter custom self-hosted URL, save, reopen and verify persisted
                            page.locator('dialog#modal.dialog-qr [data-cmd="relaytunnelcfg"]').click()
                            page.locator("#relaytunnelform").wait_for(state="visible", timeout=5000)
                            page.locator('#relaytunnelform input[name="relay_base_url"]').fill("https://relay.example.com")
                            page.locator('#relaytunnelform button[type="submit"]').click()
                            page.locator("dialog#modal.dialog-qr").wait_for(state="visible", timeout=5000)
                            page.wait_for_timeout(140)

                            page.locator('dialog#modal.dialog-qr [data-cmd="relaytunnelcfg"]').click()
                            page.locator("#relaytunnelform").wait_for(state="visible", timeout=5000)
                            persisted_val = page.locator('#relaytunnelform input[name="relay_base_url"]').input_value()
                            assert persisted_val == "https://relay.example.com", persisted_val

                            # 3) Clear back to blank, save, reopen and verify reset to default blank
                            page.locator('#relaytunnelform input[name="relay_base_url"]').fill("")
                            page.locator('#relaytunnelform button[type="submit"]').click()
                            page.locator("dialog#modal.dialog-qr").wait_for(state="visible", timeout=5000)
                            page.wait_for_timeout(140)

                            page.locator('dialog#modal.dialog-qr [data-cmd="relaytunnelcfg"]').click()
                            page.locator("#relaytunnelform").wait_for(state="visible", timeout=5000)
                            reset_val = page.locator('#relaytunnelform input[name="relay_base_url"]').input_value()
                            assert reset_val == "", reset_val

                        page.keyboard.press("Escape")
                        page.locator("dialog#modal").wait_for(state="hidden", timeout=4000)
                        return metrics

                    # 1. Desktop Dark (matches user's screenshot theme)
                    ctx, page, errs = open_page(1440, 900, theme="dark")
                    m_dark = assert_connect_modal(page, "01-desktop-dark-connect")
                    assert not errs, errs
                    ctx.close()

                    # 2. Desktop Light
                    ctx, page, errs = open_page(1440, 900, theme="light")
                    m_light = assert_connect_modal(page, "02-desktop-light-connect")
                    assert not errs, errs
                    ctx.close()

                    # 3. Desktop Codex Skin
                    ctx, page, errs = open_page(1440, 900, theme="dark", skin="codex")
                    m_codex = assert_connect_modal(page, "03-desktop-codex-connect")
                    assert not errs, errs
                    ctx.close()

                    # 4. Mobile 390x844 Dark
                    ctx, page, errs = open_page(390, 844, theme="dark")
                    m_mob = assert_connect_modal(page, "04-mobile-dark-connect", is_mobile=True)
                    assert not errs, errs
                    ctx.close()

                    browser.close()

                    print(
                        "CONNECT_MOBILE_MODAL_UI_OK",
                        json.dumps(
                            {
                                "dark_h": round(m_dark["rectH"], 1),
                                "light_h": round(m_light["rectH"], 1),
                                "codex_h": round(m_codex["rectH"], 1),
                                "mobile_h": round(m_mob["rectH"], 1),
                                "shots": str(out_dir),
                            }
                        ),
                    )
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
