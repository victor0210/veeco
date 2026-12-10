"""Playwright E2E & visual verification for Codex-style Image Studio Lightbox."""
from __future__ import annotations

import base64
from http.server import ThreadingHTTPServer
import io
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from workbench import artifacts
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def _make_sample_png_bytes(width: int, height: int, bg: tuple[int, int, int], accent: tuple[int, int, int], label: str) -> bytes:
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([24, 24, width - 24, 88], fill=accent)
    draw.rectangle([24, 112, width // 2 - 12, height - 32], outline=(148, 163, 184), width=3)
    draw.rectangle([width // 2 + 12, 112, width - 24, height - 32], outline=(148, 163, 184), width=3)
    for row in range(6):
        y = 140 + row * 56
        draw.rectangle([48, y, width // 2 - 36, y + 26], fill=(42, 46, 58))
        draw.rectangle([width // 2 + 36, y, width - 48, y + 26], fill=(56, 62, 78))
    draw.text((40, 44), label, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_sample_png_b64(width: int, height: int, bg: tuple[int, int, int], accent: tuple[int, int, int], label: str) -> str:
    return "data:image/png;base64," + base64.b64encode(_make_sample_png_bytes(width, height, bg, accent, label)).decode("ascii")


def assert_clipboard_image(page, size: tuple[int, int]) -> None:
    page.locator("#toast", has_text="已复制原图到剪贴板").wait_for()
    dimensions = page.evaluate("""async () => {
      const item = (await navigator.clipboard.read()).find(item => item.types.includes('image/png'));
      if (!item) return null;
      const bitmap = await createImageBitmap(await item.getType('image/png'));
      const size = [bitmap.width, bitmap.height];
      bitmap.close();
      return size;
    }""")
    assert dimensions == list(size), dimensions
    assert page.locator("#modal[open]").count() == 0


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_IMG_STUDIO_SHOTS", "/tmp/veeco-img-studio-shots"))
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
    ), sync_playwright() as p:
        st = Store(tmp)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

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
            page.locator("#sidebar").wait_for()

            img1_b64 = _make_sample_png_b64(1200, 760, (24, 26, 33), (59, 130, 246), "Veeco Dashboard Screenshot A")
            img2_b64 = _make_sample_png_b64(1080, 720, (248, 250, 252), (16, 185, 129), "Veeco Spec Table Screenshot B")
            tid, image_url = page.evaluate(
                """async ([d1, d2]) => {
                  const u1 = await api('/api/office/upload', { line: 'personal', filename: 'dashboard_ui.png', data_base64: d1 });
                  const u2 = await api('/api/office/upload', { line: 'personal', filename: 'spec_table.png', data_base64: d2 });
                  const res = await api('/api/candidate', {
                    request_id: 'img-studio-e2e-1',
                    line: 'personal',
                    title: '核对图片预览工作室体验',
                    body: '请查看这两张截图，标注需要调整的区域。',
                    flow: 'quick',
                    agent: 'codex',
                    attachments: [u1.id, u2.id],
                  });
                  return [res.id, u1.url];
                }""",
                [img1_b64, img2_b64],
            )
            with st.tx() as db:
                confirm(db, [{"id": tid, "version": 1}])
                j0 = claim(db, {"codex"})
                finish(db, j0, {"output": f"已收到两张截图。\n\n![桌面截图]({image_url})"})

            # Open task session in dark mode
            page.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                  await refresh();
                  await openSession('task', tid);
                }""",
                tid,
            )
            page.locator('.session-workspace [data-cmd="imgpreview"]').first.wait_for()

            # Copy the reply image directly from both entry points, at original resolution.
            page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)
            image_wrap = page.locator(".session-workspace .md-figure .image-copy-wrap")
            reply_image = image_wrap.locator("img")
            reply_image.hover()
            copy_button = image_wrap.get_by_role("button", name="复制图片")
            copy_button.hover()
            page.locator("#apTooltip.is-open", has_text="复制图片").wait_for()
            assert copy_button.evaluate("""el => {
              const style = getComputedStyle(el);
              const { x, y, width, height } = el.getBoundingClientRect();
              const hit = document.elementFromPoint(x + width / 2, y + height / 2);
              return el.contains(hit) && style.opacity === '1' && style.backgroundColor.startsWith('rgb(');
            }"""), "The hovered copy button must keep its opaque background"
            page.screenshot(path=str(out_dir / "08_dark_image_copy_hover.png"))
            page.evaluate("navigator.clipboard.writeText('before hover copy')")
            copy_button.click()
            assert_clipboard_image(page, (1200, 760))
            page.evaluate("toast('')")
            page.evaluate("navigator.clipboard.writeText('before context menu copy')")
            image_menu = page.locator("#apImageCopyMenu:popover-open")
            reply_image.hover()
            page.mouse.down(button="right")
            page.wait_for_timeout(300)
            page.mouse.up(button="right")
            menu_item = image_menu.get_by_role("button", name="复制图片")
            # Release the right button and pause before moving into the menu.
            page.wait_for_timeout(1200)
            menu_item.hover()
            page.screenshot(path=str(out_dir / "09_dark_image_copy_context.png"))
            menu_item.click()
            assert_clipboard_image(page, (1200, 760))
            image_menu.wait_for(state="hidden")

            # Right-click works on the overlay itself. Escape and outside clicks dismiss it.
            reply_image.hover()
            copy_button.click(button="right")
            image_menu.wait_for()
            page.keyboard.press("Escape")
            page.locator("#apImageCopyMenu").wait_for(state="detached")
            reply_image.click(button="right")
            image_menu.wait_for()
            page.mouse.click(2, 2)
            page.locator("#apImageCopyMenu").wait_for(state="detached")

            page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
            reply_image.hover()
            copy_button.hover()
            page.locator("#apTooltip.is-open", has_text="复制图片").wait_for()
            assert copy_button.evaluate("""el => {
              const style = getComputedStyle(el);
              return style.opacity === '1' && style.backgroundColor.startsWith('rgb(');
            }"""), "The copy button must stay visible while its tooltip is open in light mode"
            page.screenshot(path=str(out_dir / "10_light_image_copy_hover.png"))
            page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")

            page.locator('.session-workspace [data-cmd="imgpreview"]').first.click()
            page.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for()
            page.wait_for_function("() => { const img = document.querySelector('#modal .img-lb-img'); return Boolean(img && img.complete && img.naturalWidth === 1200); }")
            page.wait_for_timeout(160)

            # Assert gallery switcher & zero bare selects
            assert page.locator('#modal [data-lb-nav-idx="1"]').inner_text().strip() == "1 / 2"
            assert page.locator('#modal [data-lb-dim="1"]').inner_text().strip() == "1200 × 760"
            bare_sel = page.evaluate("[...document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)')].filter(s => s.offsetParent !== null).length")
            assert bare_sel == 0, bare_sel
            page.screenshot(path=str(out_dir / "01_dark_studio_idle.png"))

            # Gallery next & prev
            page.locator('#modal [data-lb-nav="next"]').click()
            page.wait_for_function("() => document.querySelector('#modal [data-lb-nav-idx=\"1\"]')?.textContent?.trim() === '2 / 2'")
            page.wait_for_function("() => document.querySelector('#modal [data-lb-dim=\"1\"]')?.textContent?.trim() === '1080 × 720'")
            page.locator('#modal [data-lb-nav="prev"]').click()
            page.wait_for_function("() => document.querySelector('#modal [data-lb-nav-idx=\"1\"]')?.textContent?.trim() === '1 / 2'")
            page.wait_for_function("() => document.querySelector('#modal [data-lb-dim=\"1\"]')?.textContent?.trim() === '1200 × 760'")

            # Zoom contract (ui_smoke compatibility: +, Ctrl+wheel, gesturechange, fit)
            pct0 = page.evaluate("parseInt(document.querySelector('#modal .img-lb-pct').textContent, 10)")
            page.locator('#modal [data-lb-zoom="in"]').click()
            pct1 = page.evaluate("parseInt(document.querySelector('#modal .img-lb-pct').textContent, 10)")
            assert pct1 > pct0, (pct0, pct1)
            page.evaluate("""() => {
              const st = document.querySelector('#modal [data-lb-stage="1"]');
              st.dispatchEvent(new WheelEvent('wheel', { ctrlKey: true, deltaY: -40, bubbles: true, cancelable: true }));
            }""")
            pct2 = page.evaluate("parseInt(document.querySelector('#modal .img-lb-pct').textContent, 10)")
            assert pct2 > pct1, (pct1, pct2)
            page.locator('#modal [data-lb-zoom="fit"]').click()
            pct3 = page.evaluate("parseInt(document.querySelector('#modal .img-lb-pct').textContent, 10)")
            assert abs(pct3 - pct0) <= 2, (pct0, pct3)

            # Markup tool: draw red rectangle on stage
            page.locator('#modal [data-lb-tool="markup"]').click()
            page.locator('#modal [data-lb-subbar="markup"]').wait_for(state="visible")
            box = page.locator('#modal [data-lb-stage="1"]').bounding_box()
            assert box
            page.mouse.move(box["x"] + box["width"] * 0.35, box["y"] + box["height"] * 0.30)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.62, box["y"] + box["height"] * 0.56, steps=6)
            page.mouse.up()
            page.locator('#modal [data-lb-edited="1"]').wait_for(state="visible")
            assert not page.locator('#modal [data-lb-action="undo"]').is_disabled()

            # Comment tool: drag numbered comment region & save text
            page.locator('#modal [data-lb-tool="comment"]').click()
            page.locator('#modal [data-lb-subbar="comment"]').wait_for(state="visible")
            page.mouse.move(box["x"] + box["width"] * 0.52, box["y"] + box["height"] * 0.22)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.72, box["y"] + box["height"] * 0.38, steps=6)
            page.mouse.up()
            page.locator('#modal [data-lb-comment-pop="1"]').wait_for(state="visible")
            page.locator('#modal [data-lb-comment-input="1"]').fill("把右侧卡片间距再调宽松一点")
            page.locator('#modal [data-lb-comment-save="1"]').click()
            assert page.locator('#modal [data-lb-comment-badge="1"]').inner_text().strip() == "1"
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "02_dark_studio_markup_comment.png"))

            # Erase tool: drag mosaic box
            page.locator('#modal [data-lb-tool="erase"]').click()
            page.locator('#modal [data-lb-subbar="erase"]').wait_for(state="visible")
            page.mouse.move(box["x"] + box["width"] * 0.25, box["y"] + box["height"] * 0.62)
            page.mouse.down()
            page.mouse.move(box["x"] + box["width"] * 0.42, box["y"] + box["height"] * 0.72, steps=5)
            page.mouse.up()

            # Crop & Resize tool: 16:9 + 75% scale + screenshot + apply
            page.locator('#modal [data-lb-tool="crop"]').click()
            page.locator('#modal [data-lb-crop-layer="1"]').wait_for(state="visible")
            page.locator('#modal [data-lb-aspect="16:9"]').click()
            page.locator('#modal [data-lb-scale="0.75"]').click()
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "03_dark_studio_crop.png"))
            page.locator('#modal [data-lb-action="apply-crop"]').click()
            cropped_dim = page.locator('#modal [data-lb-dim="1"]').inner_text().strip()
            assert cropped_dim != "1200 × 760", cropped_dim

            # Rotate 90 degrees -> swaps W and H
            w_before, h_before = [int(x.strip()) for x in cropped_dim.split("×")]
            page.locator('#modal [data-lb-action="rotate"]').click()
            rot_dim = page.locator('#modal [data-lb-dim="1"]').inner_text().strip()
            assert rot_dim == f"{h_before} × {w_before}", (cropped_dim, rot_dim)

            # Undo rotate -> restores pre-rotate dim; Reset -> restores 1200 × 760
            page.locator('#modal [data-lb-action="undo"]').click()
            assert page.locator('#modal [data-lb-dim="1"]').inner_text().strip() == cropped_dim
            page.locator('#modal [data-lb-action="reset"]').click()
            assert page.locator('#modal [data-lb-dim="1"]').inner_text().strip() == "1200 × 760"

            # Light mode visual check
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'light');
              localStorage.setItem('apliot.theme.v1', 'light');
            }""")
            page.wait_for_timeout(140)
            page.screenshot(path=str(out_dir / "04_light_studio.png"))

            # Back to dark, add quick comment + prompt and click "带入对话" (attach)
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot.theme.v1', 'dark');
            }""")
            page.locator('#modal [data-lb-tool="comment"]').click()
            page.mouse.click(box["x"] + box["width"] * 0.45, box["y"] + box["height"] * 0.45)
            page.locator('#modal [data-lb-comment-pop="1"]').wait_for(state="visible")
            page.locator('#modal [data-lb-comment-input="1"]').fill("这里对齐偏差 2px")
            page.locator('#modal [data-lb-comment-save="1"]').click()
            page.locator('#modal [data-lb-prompt="1"]').fill("请按图中批注修改")
            with page.expect_response(lambda res: res.url.endswith("/api/office/upload") and res.status == 200):
                page.locator('#modal [data-lb-action="attach"]').click()
            page.wait_for_function("() => !document.getElementById('modal').open")
            followup_val = page.locator("#sessionFollowupInput").input_value()
            assert "这里对齐偏差 2px" in followup_val and "请按图中批注修改" in followup_val, followup_val
            assert page.locator('#sessionFollowupForm .composer-att-item').count() >= 1

            # Reopen lightbox and test "右侧打开" (Open in side panel)
            page.locator('.session-workspace .cf-user-att[data-cmd="imgpreview"]').first.click()
            page.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for()
            page.locator('#modal [data-lb-action="sidepanel"]').click()
            page.wait_for_function("() => !document.getElementById('modal').open")
            page.locator("#contextSidePanel #ctxPaneFile .art-preview-img").wait_for(state="visible")
            page.wait_for_timeout(160)
            page.screenshot(path=str(out_dir / "05_side_panel_open.png"))

            # Artifact strip thumbnail cards (.cf-art-thumb-card) open Lightbox directly without opening right panel
            art_png1 = _make_sample_png_bytes(960, 600, (17, 24, 39), (99, 102, 241), "Artifact Preview A")
            art_png2 = _make_sample_png_bytes(840, 560, (30, 41, 59), (245, 158, 11), "Artifact Preview B")
            with st.tx() as db:
                art_tid = create_candidate(db, {
                    "line": "personal",
                    "title": "核对产物图片直开大图预览",
                    "body": "生成两张截图产物用于验证直接打开 Lightbox。",
                    "flow": "quick",
                    "agent": "codex",
                })
                confirm(db, [{"id": art_tid, "version": 1}])
                aj = claim(db, {"codex"})
                finish(db, aj, {"output": "已输出两张产物截图，点击下方缩略图应直接打开大图预览。"})
                artifacts.save_user_artifact(db, Path(st.root), art_tid, "artifact_a.png", art_png1)
                artifacts.save_user_artifact(db, Path(st.root), art_tid, "artifact_b.png", art_png2)

            page.evaluate(
                """async (tid) => {
                  if (typeof setCtxPanelOpen === 'function') setCtxPanelOpen(false);
                  await refresh();
                  await openSession('task', tid);
                }""",
                art_tid,
            )
            thumb_cards = page.locator('.session-workspace .cf-art-thumb-card')
            thumb_cards.first.wait_for()
            assert thumb_cards.count() == 2, thumb_cards.count()
            thumb_meta = page.evaluate("""() => {
              const btn = document.querySelector('.session-workspace .cf-art-thumb-card');
              return {
                cmd: btn?.dataset?.cmd || '',
                key: btn?.dataset?.key || '',
                cursor: btn ? getComputedStyle(btn).cursor : '',
              };
            }""")
            assert thumb_meta["cmd"] == "imgpreview", thumb_meta
            assert thumb_meta["key"].startswith("/api/artifact/"), thumb_meta
            assert thumb_meta["cursor"] == "zoom-in", thumb_meta

            thumb_cards.first.click()
            page.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for()
            page.wait_for_function("() => { const img = document.querySelector('#modal .img-lb-img'); return Boolean(img && img.complete && img.naturalWidth === 960); }")
            assert page.evaluate("typeof isCtxPanelOpen === 'function' ? isCtxPanelOpen() : false") is False
            assert page.locator('#modal [data-lb-nav-idx="1"]').inner_text().strip() == "1 / 2"
            page.locator('#modal [data-lb-nav="next"]').click()
            page.wait_for_function("() => document.querySelector('#modal [data-lb-nav-idx=\"1\"]')?.textContent?.trim() === '2 / 2'")
            page.wait_for_function("() => document.querySelector('#modal [data-lb-dim=\"1\"]')?.textContent?.trim() === '840 × 560'")
            page.screenshot(path=str(out_dir / "07_artifact_thumb_direct_lightbox.png"))

            # Clicking "右侧打开" inside artifact Lightbox docks that exact artifact in right file panel
            page.locator('#modal [data-lb-action="sidepanel"]').click()
            page.wait_for_function("() => !document.getElementById('modal').open")
            page.locator("#contextSidePanel #ctxPaneFile .art-preview-img").wait_for(state="visible")
            assert page.evaluate("typeof isCtxPanelOpen === 'function' ? isCtxPanelOpen() : false") is True
            assert "artifact_b.png" in page.locator("#contextSidePanel").inner_text()

            # Mobile 390x844 full-screen studio check
            mob = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            mob.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mob.on(
                "console",
                lambda msg: errors.append(f"mob-console-err: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )
            mob.goto(base_url + "/#pair=mob-code")
            mob.locator(".mc-home-page").wait_for()
            mob.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  await refresh();
                  await openSession('task', tid);
                }""",
                tid,
            )
            mobile_wrap = mob.locator(".session-workspace .md-figure .image-copy-wrap")
            mobile_copy = mobile_wrap.get_by_role("button", name="复制图片")
            # Compact 68px summary thumbnails use 28px touch copy buttons so they remain tappable without obscuring the preview
            assert mobile_copy.evaluate("el => { const r = el.getBoundingClientRect(); return r.width >= 28 && r.height >= 28 && r.width <= 32 && r.height <= 32; }")
            mob.screenshot(path=str(out_dir / "11_mobile_image_copy.png"))
            mob.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base_url)
            mob.evaluate("navigator.clipboard.writeText('before touch copy')")
            mobile_copy.tap()
            assert_clipboard_image(mob, (1200, 760))
            mob.locator('.session-workspace [data-cmd="imgpreview"]').first.click()
            mob.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for()
            mob.wait_for_function("() => { const img = document.querySelector('#modal .img-lb-img'); return Boolean(img && img.complete && img.naturalWidth === 1200); }")
            mob.wait_for_timeout(160)
            mob_geo = mob.evaluate("""() => {
              const l = document.querySelector('#modal .img-lb-top-left')?.getBoundingClientRect();
              const r = document.querySelector('#modal .img-lb-top-right')?.getBoundingClientRect();
              return {
                overflow: document.documentElement.scrollWidth > window.innerWidth,
                leftRight: l?.right ?? 0,
                rightLeft: r?.left ?? 0,
                rightRight: r?.right ?? 0,
                winW: window.innerWidth,
              };
            }""")
            assert not mob_geo["overflow"], mob_geo
            assert mob_geo["leftRight"] <= mob_geo["rightLeft"] - 2, mob_geo
            assert mob_geo["rightRight"] <= mob_geo["winW"] + 1, mob_geo
            mob.screenshot(path=str(out_dir / "06_mobile_390_studio.png"))

            assert not errors, errors
            print("OK verify_image_lightbox_ui passed; screenshots saved to", out_dir)
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
