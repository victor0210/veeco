"""Playwright E2E & visual verification for Veeco Browser UI Annotate & Commenting."""
from __future__ import annotations

import base64
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from workbench import browser_pool
from workbench.server import handler
from workbench.store import Store, digest, now


def _make_mock_page_png_bytes(width: int = 800, height: int = 620) -> bytes:
    img = Image.new("RGB", (width, height), (249, 250, 251))
    draw = ImageDraw.Draw(img)
    # Mock webpage header
    draw.rectangle([0, 0, width, 56], fill=(255, 255, 255))
    draw.line([(0, 56), (width, 56)], fill=(228, 228, 231), width=1)
    draw.rounded_rectangle([24, 14, 150, 42], radius=8, fill=(24, 24, 27))
    draw.text((46, 22), "Veeco Demo", fill=(255, 255, 255))
    # Hero area
    draw.text((220, 118), "Software still starts with you", fill=(15, 23, 42))
    draw.rounded_rectangle([180, 178, 450, 226], radius=10, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    draw.text((200, 196), "Enter your email", fill=(148, 163, 184))
    draw.rounded_rectangle([466, 178, 636, 226], radius=10, fill=(22, 163, 74))
    draw.text((500, 196), "Sign up now", fill=(255, 255, 255))
    # Cards row
    for idx in range(3):
        x0 = 40 + idx * 246
        draw.rounded_rectangle([x0, 280, x0 + 226, 460], radius=12, fill=(255, 255, 255), outline=(226, 232, 240), width=2)
        draw.rounded_rectangle([x0 + 18, 300, x0 + 120, 318], radius=4, fill=(226, 232, 240))
        draw.rounded_rectangle([x0 + 18, 334, x0 + 190, 348], radius=4, fill=(241, 245, 249))
        draw.rounded_rectangle([x0 + 18, 360, x0 + 160, 374], radius=4, fill=(241, 245, 249))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _verify_electron_injector_script_syntax() -> None:
    check_js = """
    const mod = require('./desktop/electron/annotator_inject.js');
    if (!mod.ANNOTATOR_CSS || !mod.ANNOTATOR_CSS.includes('#veecoAnnRoot')) {
      throw new Error('ANNOTATOR_CSS missing #veecoAnnRoot');
    }
    const src = mod.buildAnnotatorScript('test-tok-123');
    new Function(src);
    const destroy = mod.buildDestroyScript();
    new Function(destroy);
    console.log('INJECTOR_OK', src.length);
    """
    proc = subprocess.run(["node", "-e", check_js], capture_output=True, text=True, check=True)
    assert "INJECTOR_OK" in proc.stdout, proc.stdout


def _verify_backend_inspect_helpers() -> None:
    class _FakeRelay:
        _frame_w = 1000
        _frame_h = 700
        last_method = ""
        last_params = None

        def call(self, method, params=None, *, timeout=5.0, target_id=None):
            self.last_method = method
            self.last_params = params or {}
            expr = str(self.last_params.get("expression") or "")
            if "const px =" in expr:
                return {
                    "result": {
                        "value": {
                            "ok": True,
                            "kind": "element",
                            "element": {
                                "tag": "button",
                                "id": "submitBtn",
                                "classes": ["primary"],
                                "selector": "#submitBtn",
                                "ancestors": ["div.hero", "form.signup"],
                                "attrs": {"type": "submit"},
                                "text": "Sign up now",
                                "rect": {"x": 466, "y": 178, "width": 170, "height": 48},
                                "norm": {"rx": 0.58, "ry": 0.28, "rw": 0.21, "rh": 0.08},
                                "styles": {"fontSize": "14px", "borderRadius": "10px"},
                            },
                            "page": {"url": "https://example.test/demo", "title": "Demo", "viewport": {"width": 800, "height": 620, "dpr": 2}},
                        }
                    }
                }
            return {
                "result": {
                    "value": {
                        "ok": True,
                        "kind": "area",
                        "rect": {"x": 40, "y": 280, "width": 226, "height": 180},
                        "norm": {"rx": 0.05, "ry": 0.45, "rw": 0.28, "rh": 0.29},
                        "elements": [{"selector": ".feature-card:nth-of-type(1)", "text": "Card 1"}],
                        "page": {"url": "https://example.test/demo", "title": "Demo", "viewport": {"width": 800, "height": 620, "dpr": 2}},
                    }
                }
            }

    fake = _FakeRelay()
    with patch.object(browser_pool, "_get_existing_relay", return_value=fake):
        pt = browser_pool.inspect_point("shared", rx=0.6, ry=0.3, with_styles=True)
        assert pt["ok"] is True and pt["element"]["selector"] == "#submitBtn"
        assert fake.last_method == "Runtime.evaluate"
        ar = browser_pool.inspect_rect("shared", rx=0.05, ry=0.45, rw=0.28, rh=0.29)
        assert ar["ok"] is True and ar["kind"] == "area" and ar["elements"][0]["selector"].startswith(".feature-card")


def main() -> None:
    _verify_electron_injector_script_syntax()
    _verify_backend_inspect_helpers()

    out_dir = Path(os.environ.get("APLIOT_ANNOTATE_SHOTS", "/tmp/veeco-browser-annotate-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)
    mock_png_bytes = _make_mock_page_png_bytes()
    mock_png_b64 = base64.b64encode(mock_png_bytes).decode("ascii")

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(tmp)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
                if msg.type == "error" and "WebSocket" not in msg.text
                else None,
            )

            mock_slot = {
                "slot": "shared",
                "label": "Veeco 共享真浏览器",
                "running": True,
                "mode": "headless",
                "viewport_w": 800,
                "viewport_h": 620,
                "active_tab_id": "tab-demo-1",
                "tabs": [
                    {
                        "id": "tab-demo-1",
                        "title": "Veeco Demo · Landing",
                        "url": "https://demo.veeco.local/landing",
                    }
                ],
                "groups": [],
            }

            def handle_browser_routes(route):
                url = route.request.url
                if "/api/browser/slots" in url:
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps(
                            {
                                "available": True,
                                "slots": [mock_slot],
                                "shared_slot": "shared",
                                "default_bg_mode": "headless",
                            }
                        ),
                    )
                    return
                if "/api/browser/action" in url:
                    body = json.loads(route.request.post_data or "{}")
                    act = body.get("action")
                    if act == "inspect_point":
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=json.dumps(
                                {
                                    "ok": True,
                                    "inspect": {
                                        "ok": True,
                                        "kind": "element",
                                        "element": {
                                            "tag": "button",
                                            "id": "heroSignupBtn",
                                            "classes": ["btn-primary", "hero-cta"],
                                            "selector": "#heroSignupBtn",
                                            "ancestors": ["section.hero", "form.signup-row"],
                                            "attrs": {"type": "submit", "aria-label": "Sign up now"},
                                            "text": "Sign up now",
                                            "rect": {"x": 466, "y": 178, "width": 170, "height": 48},
                                            "norm": {"rx": 466 / 800, "ry": 178 / 620, "rw": 170 / 800, "rh": 48 / 620},
                                            "styles": {
                                                "display": "inline-flex",
                                                "fontSize": "14px",
                                                "fontWeight": "600",
                                                "color": "rgb(255, 255, 255)",
                                                "backgroundColor": "rgb(22, 163, 74)",
                                                "padding": "10px 18px",
                                                "borderRadius": "10px",
                                            },
                                        },
                                        "page": {
                                            "url": "https://demo.veeco.local/landing",
                                            "title": "Veeco Demo · Landing",
                                            "viewport": {"width": 800, "height": 620, "dpr": 2},
                                        },
                                    },
                                }
                            ),
                        )
                        return
                    if act == "inspect_rect":
                        rx = float(body.get("rx") or 0.05)
                        ry = float(body.get("ry") or 0.45)
                        rw = float(body.get("rw") or 0.28)
                        rh = float(body.get("rh") or 0.29)
                        route.fulfill(
                            status=200,
                            content_type="application/json",
                            body=json.dumps(
                                {
                                    "ok": True,
                                    "inspect": {
                                        "ok": True,
                                        "kind": "area",
                                        "rect": {
                                            "x": round(rx * 800),
                                            "y": round(ry * 620),
                                            "width": round(rw * 800),
                                            "height": round(rh * 620),
                                        },
                                        "norm": {"rx": rx, "ry": ry, "rw": rw, "rh": rh},
                                        "elements": [
                                            {"selector": ".feature-card:nth-of-type(1)", "text": "Feature Card 1"},
                                            {"selector": ".feature-card:nth-of-type(2)", "text": "Feature Card 2"},
                                        ],
                                        "page": {
                                            "url": "https://demo.veeco.local/landing",
                                            "title": "Veeco Demo · Landing",
                                            "viewport": {"width": 800, "height": 620, "dpr": 2},
                                        },
                                    },
                                }
                            ),
                        )
                        return
                    route.fulfill(
                        status=200,
                        content_type="application/json",
                        body=json.dumps({"ok": True, "slots": [mock_slot]}),
                    )
                    return
                if "/api/browser/stream/" in url:
                    route.fulfill(status=200, content_type="image/png", body=mock_png_bytes)
                    return
                route.continue_()

            page.route("**/api/browser/**", handle_browser_routes)

            page.goto(base_url + "/#pair=desk-code")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for(timeout=8000)

            # Ensure we are in Agent chat mode so #agentInput + right panel are both visible side-by-side
            page.evaluate(
                """async () => {
                  if (typeof switchMainMode === 'function') await switchMainMode('agent');
                  if (typeof setCtxPanelOpen === 'function') setCtxPanelOpen(true);
                  await openBrowserLive('shared', { forceModal: false, forceCdp: true });
                }"""
            )
            page.wait_for_selector("#apLiveViewportWrap", timeout=8000)

            # Paint the mock webpage directly onto #apLiveCanvas (CSP-safe via fetch/createImageBitmap)
            page.evaluate(
                """async (b64) => {
                  const bin = atob(b64);
                  const arr = new Uint8Array(bin.length);
                  for (let i = 0; i < bin.length; i++) arr[i] = bin.charCodeAt(i);
                  const blob = new Blob([arr], { type: 'image/png' });
                  const bmp = await createImageBitmap(blob);
                  const c = document.getElementById('apLiveCanvas');
                  c.width = bmp.width;
                  c.height = bmp.height;
                  c.hidden = false;
                  c.getContext('2d').drawImage(bmp, 0, 0);
                  bmp.close();
                  const img = document.getElementById('apLiveStreamImg');
                  if (img) img.hidden = true;
                  const sc = document.querySelector('.ap-live-start-card');
                  if (sc) sc.hidden = true;
                }""",
                mock_png_b64,
            )
            page.wait_for_timeout(200)

            # 1. Verify Annotate toolbar button exists and toggles overlay
            ann_btn = page.locator('[data-live-cmd="annotate"]')
            assert ann_btn.is_visible(), "Annotate button not visible"
            assert not ann_btn.is_disabled(), "Annotate button should be enabled on non-blank page"
            ann_btn.click()
            page.wait_for_timeout(150)
            assert ann_btn.get_attribute("aria-pressed") == "true"
            assert page.locator("#apLiveAnnLayer").is_visible()

            # 2. Click element inside canvas -> verify #1 pin + sleek single-button floating pill
            box = page.locator("#apLiveViewportWrap").bounding_box()
            assert box is not None
            page.mouse.click(box["x"] + box["width"] * 0.68, box["y"] + box["height"] * 0.33)
            page.wait_for_selector("#apLiveAnnComposer.is-show", timeout=4000)
            assert page.locator("#apLiveAnnComposer button").count() == 1, "Floating pill should only have the send (↑) button"
            page.fill("#apLiveAnnInput", "主按钮改为克制中性深墨色，不要荧光绿")
            page.screenshot(path=str(out_dir / "01_annotate_light.png"))

            # 3. Drag marquee rectangle directly -> auto-pins #1 and creates #2 area pin
            page.mouse.move(box["x"] + box["width"] * 0.08, box["y"] + box["height"] * 0.48)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.62, box["y"] + box["height"] * 0.72, steps=6)
            page.mouse.up()
            page.wait_for_selector("#apLiveAnnComposer.is-show", timeout=4000)
            assert page.locator("#apLiveAnnBatch").is_visible()
            assert "已标 1 处" in page.locator("#apLiveAnnBatchCount").inner_text()
            page.fill("#apLiveAnnInput", "三列卡片间距再收紧 4px，标题字重统一")

            # Switch to dark mode to verify dark skin contrast and visual polish
            page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
            page.wait_for_timeout(180)
            page.screenshot(path=str(out_dir / "02_annotate_dark.png"))
            page.evaluate("() => document.documentElement.setAttribute('data-theme', 'light')")
            page.wait_for_timeout(120)

            # 4. Commit #2 with Meta+Enter -> batch bar shows 2 pinned items, then test Space passthrough
            page.locator("#apLiveAnnInput").press("Meta+Enter")
            page.wait_for_timeout(120)
            assert "已标 2 处" in page.locator("#apLiveAnnBatchCount").inner_text()
            page.keyboard.down("Space")
            page.wait_for_timeout(100)
            assert page.evaluate("() => document.getElementById('apLiveAnnLayer').classList.contains('is-passthrough')")
            page.keyboard.up("Space")
            page.wait_for_timeout(100)
            assert not page.evaluate("() => document.getElementById('apLiveAnnLayer').classList.contains('is-passthrough')")

            # 5. Click batch-attach -> verify upload to /api/office/upload + sleek ctx chip + clean comment in composer
            page.click('[data-ann-cmd="batch-attach"]')
            page.wait_for_timeout(600)
            composer_val = page.locator("#agentInput").input_value()
            assert "主按钮改为克制中性深墨色" in composer_val, composer_val
            assert "三列卡片间距再收紧 4px" in composer_val, composer_val
            assert "[veeco-ui-annotations]" not in composer_val, "Raw JSON should live in ctx chip, not textarea"
            assert page.locator(".composer-att-item").count() >= 1
            assert page.locator(".composer-ctx-chip.is-ui-ann").count() >= 1
            page.screenshot(path=str(out_dir / "03_composer_attached_light.png"))

            # 6. Verify sent message bubble rendering (Codex-style pill + expandable clean basic info, plus legacy CSS-module cleanup)
            page.evaluate(
                r"""() => {
                  const legacyRaw = `针对浏览器页面 UI 批注（GitHub · https://github.com/ · 944×780）：
1. [元素 \`span.Primer_Brand__EyebrowBanner-module__EyebrowBanner__headings___uqjq6:nth-of-type(4) > span.Primer_Brand__Text-module__Text___XeGJJ:nth-of-type(1)\` · 372,111 206×24] 改成简洁高对比标签
   - 文本: "GitHub Universe '26 Recap"
   - 样式: display: block, fontSize: 16px, color: rgb(31, 35, 40)`;
                  const parsed = parseUiAnnotationsFromText(legacyRaw);
                  if (!parsed.payload || parsed.payload.items.length !== 1) throw new Error('legacy parse failed');
                  if (parsed.cleanText !== '改成简洁高对比标签') throw new Error('unexpected cleanText: ' + parsed.cleanText);
                  const sel = parsed.payload.items[0].selector;
                  if (sel.includes('___uqjq6') || sel.includes('-module__')) throw new Error('CSS module hash not cleaned: ' + sel);
                  const host = document.querySelector('.agent-workspace') || document.getElementById('root');
                  const demo = document.createElement('div');
                  demo.id = 'verifyUiAnnPreviewHost';
                  demo.className = 'cf-stream';
                  demo.innerHTML = renderCfUserTurn(legacyRaw, []);
                  host.prepend(demo);
                }"""
            )
            page.wait_for_selector("#verifyUiAnnPreviewHost .ui-ann-pill", timeout=4000)
            # Expand the annotation card in dark mode and capture visual verification screenshot
            page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
            page.click("#verifyUiAnnPreviewHost .ui-ann-pill")
            page.wait_for_timeout(180)
            assert page.locator("#verifyUiAnnPreviewHost .ui-ann-card[open]").count() == 1
            assert "GitHub Universe '26 Recap" in page.locator("#verifyUiAnnPreviewHost .ui-ann-body").inner_text()
            assert "___uqjq6" not in page.locator("#verifyUiAnnPreviewHost").inner_text()
            page.screenshot(path=str(out_dir / "04_sent_bubble_expanded_dark.png"))
            page.evaluate("() => { document.getElementById('verifyUiAnnPreviewHost')?.remove(); document.documentElement.setAttribute('data-theme', 'light'); }")
            page.wait_for_timeout(120)

            # 7. Test native Electron IPC bridge handler directly
            page.fill("#agentInput", "")
            page.evaluate(
                """async (b64) => {
                  window.onNativeBrowserAnnotateEvent({
                    type: 'submit',
                    autoSend: false,
                    page: { url: 'http://127.0.0.1:8765/', title: 'Veeco', viewport: { width: 900, height: 700, dpr: 2 } },
                    screenshotBase64: b64,
                    annotations: [{
                      num: 1,
                      kind: 'element',
                      comment: 'Electron 原生批注回传测试',
                      rect: { x: 10, y: 20, width: 120, height: 34 },
                      element: { selector: 'button.sb-newchat', tag: 'button', classes: ['sb-newchat'], text: '新会话', ancestors: ['aside#sidebar'], styles: { fontSize: '13px' } }
                    }]
                  });
                }""",
                mock_png_b64,
            )
            page.wait_for_timeout(500)
            native_val = page.locator("#agentInput").input_value()
            assert "Electron 原生批注回传测试" in native_val, native_val
            assert page.locator(".composer-ctx-chip.is-ui-ann").count() >= 1

            # 8. Verify strict-CSP compliance & Electron fast resize IPC contract
            injector_src = subprocess.check_output(
                ["node", "-e", "process.stdout.write(require('./desktop/electron/annotator_inject.js').buildAnnotatorScript('csp-test'))"],
                text=True,
            )
            page.evaluate(injector_src)
            page.wait_for_timeout(120)
            assert page.locator("#veecoAnnRoot").count() == 1
            assert page.locator("#veecoAnnComposer button").count() == 1
            assert page.evaluate("() => document.querySelectorAll('#veecoAnnRoot [style]').length") == 0
            page.evaluate("() => window.__veecoAnnDestroy && window.__veecoAnnDestroy()")
            assert page.locator("#veecoAnnRoot").count() == 0
            main_src = Path("desktop/electron/main.js").read_text(encoding="utf-8")
            preload_src = Path("desktop/electron/preload.js").read_text(encoding="utf-8")
            assert "Math.round(lastBounds.x * zoom)" in main_src and "veeco:browser-sync" in main_src
            assert "browserSyncFast" in preload_src

            # 9. Zero visible bare <select>
            bare_selects = page.evaluate(
                """() => Array.from(document.querySelectorAll('select')).filter(s => {
                  if (s.classList.contains('sr-only')) return false;
                  const cs = getComputedStyle(s);
                  return cs.display !== 'none' && cs.visibility !== 'hidden' && s.offsetWidth > 2;
                }).length"""
            )
            assert bare_selects == 0, f"Found {bare_selects} bare <select>"

            # 10. Mobile 390x844 narrow viewport check
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(250)
            overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Mobile 390x844 horizontal overflow detected"
            page.screenshot(path=str(out_dir / "04_mobile_narrow.png"))

            assert not errors, f"Console/page errors: {errors}"
            print(f"PASS verify_browser_annotate_ui (shots -> {out_dir})")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
