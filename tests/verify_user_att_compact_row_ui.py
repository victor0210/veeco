"""Playwright E2E & visual verification for compact single-row user message image thumbnails."""
from __future__ import annotations

import io
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import sync_playwright

from workbench import bot_hub, uploads
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, uid


def _make_wide_shot(width: int, height: int, bg: tuple[int, int, int], accent: tuple[int, int, int], label: str) -> bytes:
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    pad = max(6, min(18, width // 10, height // 10))
    header_h = max(18, min(54, height // 4))
    draw.rectangle([pad, pad, max(pad + 1, width - pad), pad + header_h], fill=accent)
    body_top = pad + header_h + pad
    if height - pad > body_top + 12:
        draw.rectangle([pad, body_top, max(pad + 1, width - pad), height - pad], outline=(180, 190, 208), width=3)
        mid = width // 2
        if mid - pad > pad + 12:
            draw.rectangle([pad + 8, body_top + 10, mid - 8, height - pad - 10], fill=(238, 241, 246))
            draw.rectangle([mid + 8, body_top + 10, width - pad - 8, height - pad - 10], fill=(226, 232, 240))
    draw.text((pad + 8, pad + 6), label, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _measure_att_strip(page, selector: str) -> dict:
    return page.evaluate(
        """(sel) => {
          const strip = document.querySelector(sel);
          if (!strip) return null;
          const items = Array.from(strip.querySelectorAll('.cf-user-att'));
          const rects = items.map(el => {
            const r = el.getBoundingClientRect();
            const img = el.querySelector('img');
            const ir = img ? img.getBoundingClientRect() : null;
            const wrap = el.closest('.image-copy-wrap');
            const wr = wrap ? wrap.getBoundingClientRect() : r;
            const cs = getComputedStyle(el);
            const borderX = (parseFloat(cs.borderLeftWidth) || 0) + (parseFloat(cs.borderRightWidth) || 0);
            return {
              x: Math.round(r.left),
              y: Math.round(r.top),
              w: Math.round(r.width),
              h: Math.round(r.height),
              right: Math.round(r.right),
              wrapW: Math.round(wr.width),
              imgW: ir ? Math.round(ir.width) : 0,
              imgH: ir ? Math.round(ir.height) : 0,
              gapX: ir ? Math.round((r.width - borderX - ir.width) * 10) / 10 : 0,
            };
          });
          const rowTops = [];
          for (const r of rects) {
            if (!rowTops.some(y => Math.abs(y - r.y) <= 6)) rowTops.push(r.y);
          }
          const sr = strip.getBoundingClientRect();
          return {
            className: strip.className,
            count: rects.length,
            rows: rowTops.length,
            stripWidth: Math.round(sr.width),
            rects,
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        }""",
        selector,
    )


def main() -> None:
    out_dir = Path(os.environ.get("VEECO_USER_ATT_SHOTS", "/tmp/veeco-user-att-shots"))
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

        palettes = [
            ((248, 250, 252), (59, 130, 246)),
            ((249, 250, 251), (16, 185, 129)),
            ((250, 250, 250), (245, 158, 11)),
            ((248, 249, 252), (139, 92, 246)),
            ((249, 250, 252), (236, 72, 153)),
            ((248, 250, 251), (14, 165, 233)),
            ((249, 249, 251), (99, 102, 241)),
            ((248, 250, 252), (239, 68, 68)),
            ((250, 249, 252), (20, 184, 166)),
            ((248, 250, 252), (234, 88, 12)),
        ]

        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

            th = bot_hub.ensure_bot_thread(db, store_root=Path(st.root))
            tid = str(th["id"])

            uploaded = []
            for idx, (bg, accent) in enumerate(palettes, start=1):
                raw = _make_wide_shot(1280, 800, bg, accent, f"Screenshot #{idx}")
                saved = uploads.save_upload_bytes(db, Path(st.root), "personal", raw, f"shot_{idx}.png")
                uploaded.append(saved)

            ultra_wide_raw = _make_wide_shot(1800, 200, (248, 250, 252), (59, 130, 246), "Ultra-wide 9:1 strip")
            ultra_wide = uploads.save_upload_bytes(db, Path(st.root), "personal", ultra_wide_raw, "ultra_wide.png")
            ultra_tall_raw = _make_wide_shot(160, 1280, (249, 250, 251), (16, 185, 129), "Tall 1:8")
            ultra_tall = uploads.save_upload_bytes(db, Path(st.root), "personal", ultra_tall_raw, "ultra_tall.png")

            def add_bot_user_msg_ids(label: str, att_ids: list[str], offset_sec: int) -> None:
                mid = uid()
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    (mid, tid, "user", label, "", "", "[]", "[]", now() - offset_sec),
                )
                pub_atts, _ = uploads.resolve_chat_attachments(
                    db, "", att_ids, Path(st.root)
                )
                uploads.bind_message_attachments(db, "agent_msg_attachments", mid, pub_atts)

            def add_bot_user_msg(label: str, count: int, offset_sec: int) -> None:
                add_bot_user_msg_ids(label, [uploaded[i]["id"] for i in range(count)], offset_sec)

            add_bot_user_msg("这是 2 张截图的消息示例", 2, 60)
            add_bot_user_msg("这是 4 张截图的消息示例，应该完整排在一行里", 4, 50)
            add_bot_user_msg("这是 6 张截图的消息示例（高密度自动收紧），也尽量一排放完", 6, 40)
            add_bot_user_msg("这是 8 张截图的消息示例（超高密度自动收紧），尽量一排放完", 8, 30)
            add_bot_user_msg("这是 10 张截图的消息示例（极高密度自动收紧），尽量一排放完", 10, 20)
            add_bot_user_msg_ids(
                "这是超宽长条(9:1)与超窄竖图(1:8)的极端比例示例，不应出现右侧黑框空白或压扁",
                [ultra_wide["id"], ultra_tall["id"]],
                10,
            )

            # Also seed a task session with 4 attachments to verify sessionView .cf-user
            task_id = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "验证会话流用户图片单排紧凑显示",
                    "body": "上传 4 张宽屏截图，确认桌面和移动端都能紧凑排成一排。",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            uploads.bind_attachments(db, task_id, "personal", [uploaded[i]["id"] for i in range(4)])
            confirm(db, [{"id": task_id, "version": 1}])

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

            page.goto(base_url + "/#pair=desk-code")
            page.locator("#sidebar").wait_for(timeout=15000)
            page.evaluate(
                """async () => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  localStorage.setItem('apliot.skin.v1', 'codex');
                  if (typeof setView === 'function') setView('bot');
                  else location.hash = '#bot';
                }"""
            )
            page.locator(".bot-chat-msg.is-user .cf-user-atts").nth(5).wait_for(state="visible", timeout=15000)
            page.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.bot-chat-msg.is-user .cf-user-att img'));
                  return imgs.length >= 32 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            page.wait_for_timeout(200)

            for idx, (expected_cnt, expected_max_h, expected_max_w) in enumerate(
                [(2, 72, 114), (4, 72, 114), (6, 64, 98), (8, 56, 86), (10, 52, 70), (2, 72, 114)]
            ):
                m = _measure_att_strip(page, f".bot-chat-msg.is-user:nth-of-type({idx + 1}) .cf-user-atts")
                assert m is not None, f"Missing strip #{idx + 1}"
                assert m["count"] == expected_cnt, m
                assert m["rows"] == 1, f"Expected 1 row for {expected_cnt} images on desktop, got {m}"
                assert m["overflow"] <= 1, m
                for r in m["rects"]:
                    assert r["h"] <= expected_max_h, f"Thumb too tall for strip #{idx + 1}: {r}"
                    assert r["w"] <= expected_max_w and r["wrapW"] <= expected_max_w, f"Thumb wrapper stretched for strip #{idx + 1}: {r}"
                    assert abs(r["gapX"]) <= 2, f"Empty horizontal void inside thumb button for strip #{idx + 1}: {r}"
                    assert r["imgW"] >= 34, f"Thumb collapsed too narrow for strip #{idx + 1}: {r}"

            # Hover check: copy button fits inside thumbnail
            first_wrap = page.locator(".bot-chat-msg.is-user .cf-user-atts .image-copy-wrap").first
            first_wrap.hover()
            btn_geo = first_wrap.evaluate("""el => {
              const wr = el.getBoundingClientRect();
              const br = el.querySelector('.image-copy-btn')?.getBoundingClientRect();
              return { w: wr.width, h: wr.height, bw: br?.width || 0, bh: br?.height || 0, inside: Boolean(br && br.left >= wr.left && br.right <= wr.right && br.top >= wr.top && br.bottom <= wr.bottom) };
            }""")
            assert btn_geo["inside"] and btn_geo["bw"] <= 26 and btn_geo["bh"] <= 26, btn_geo

            page.screenshot(path=str(out_dir / "01_bot_dark_desktop_single_row.png"))

            # Narrow desktop (1080x900) with right rail: 4, 6, 8 images still fit in 1 row via container-aware width
            page.set_viewport_size({"width": 1080, "height": 900})
            page.wait_for_timeout(160)
            for idx, expected_cnt in [(1, 4), (2, 6), (3, 8)]:
                nm = _measure_att_strip(page, f".bot-chat-msg.is-user:nth-of-type({idx + 1}) .cf-user-atts")
                assert nm and nm["rows"] == 1 and nm["overflow"] <= 1, f"Narrow desktop wrap for {expected_cnt}: {nm}"
            page.set_viewport_size({"width": 1440, "height": 960})
            page.wait_for_timeout(120)

            # Desktop Light check
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'light');
              localStorage.setItem('apliot.theme.v1', 'light');
            }""")
            page.wait_for_timeout(160)
            page.screenshot(path=str(out_dir / "02_bot_light_desktop_single_row.png"))

            # Click thumbnail -> opens Lightbox cleanly
            page.locator('.bot-chat-msg.is-user .cf-user-att[data-cmd="imgpreview"]').first.click()
            page.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for(state="visible")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.getElementById('modal').open")

            # Check Task Session view (.cf-user)
            page.evaluate("(tid) => openSession('task', tid)", task_id)
            page.locator(".session-workspace .cf-user .cf-user-atts").first.wait_for(state="visible")
            page.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.session-workspace .cf-user .cf-user-att img'));
                  return imgs.length === 4 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            sess_m = _measure_att_strip(page, ".session-workspace .cf-user .cf-user-atts")
            assert sess_m and sess_m["count"] == 4 and sess_m["rows"] == 1 and sess_m["overflow"] <= 1, sess_m

            # Mobile 390x844 check
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, has_touch=True)
            mob = mob_ctx.new_page()
            mob.on("pageerror", lambda err: errors.append(f"mob pageerror: {err}"))
            mob.goto(base_url + "/#pair=mob-code")
            mob.locator("#mobileNav, .mc-home-page, .mc-page, .bot-v4-root").first.wait_for(state="visible", timeout=15000)
            mob.evaluate(
                """async () => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  if (typeof command === 'function') await command('page', 'bot');
                  else if (typeof switchMainMode === 'function') await switchMainMode('bot');
                }"""
            )
            mob.locator(".bot-chat-msg.is-user .cf-user-atts").nth(5).wait_for(state="visible", timeout=15000)
            mob.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.bot-chat-msg.is-user .cf-user-att img'));
                  return imgs.length >= 32 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            mob.wait_for_timeout(200)

            mob_2 = _measure_att_strip(mob, ".bot-chat-msg.is-user:nth-of-type(1) .cf-user-atts")
            mob_4 = _measure_att_strip(mob, ".bot-chat-msg.is-user:nth-of-type(2) .cf-user-atts")
            mob_6 = _measure_att_strip(mob, ".bot-chat-msg.is-user:nth-of-type(3) .cf-user-atts")
            mob_ext = _measure_att_strip(mob, ".bot-chat-msg.is-user:nth-of-type(6) .cf-user-atts")
            assert mob_2 and mob_2["rows"] == 1 and mob_2["overflow"] <= 1, mob_2
            assert mob_4 and mob_4["rows"] == 1 and mob_4["overflow"] <= 1, mob_4
            assert mob_6 and mob_6["overflow"] <= 1, mob_6
            assert mob_ext and mob_ext["rows"] == 1 and mob_ext["overflow"] <= 1, mob_ext
            for r in mob_ext["rects"]:
                assert r["w"] <= 94 and r["wrapW"] <= 94, f"Mobile extreme thumb stretched: {r}"
                assert abs(r["gapX"]) <= 2, f"Mobile empty void inside thumb: {r}"
                assert r["imgW"] >= 42, f"Mobile portrait thumb collapsed: {r}"
            mob.screenshot(path=str(out_dir / "03_bot_dark_mobile_390.png"))

            assert not errors, errors
            print("OK verify_user_att_compact_row_ui passed; screenshots saved to", out_dir)
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
