"""Playwright E2E & visual verification for compact thumbnails in feeds and summaries."""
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

from workbench import artifacts, bot_hub, secretary_graph, secretary_store, uploads
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now, uid


def _make_shot(width: int, height: int, bg: tuple[int, int, int], accent: tuple[int, int, int], label: str) -> bytes:
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    draw.rectangle([16, 16, width - 16, 68], fill=accent)
    draw.rectangle([16, 86, width - 16, height - 20], outline=(148, 163, 184), width=3)
    draw.rectangle([40, 118, width // 2 - 16, height - 44], fill=(241, 245, 249))
    draw.rectangle([width // 2 + 16, 118, width - 40, height - 44], fill=(226, 232, 240))
    draw.text((32, 34), label, fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _measure_group(page, container_sel: str, item_sel: str) -> dict:
    return page.evaluate(
        """([cSel, iSel]) => {
          const box = document.querySelector(cSel);
          if (!box) return null;
          const items = Array.from(box.querySelectorAll(iSel));
          const rects = items.map(el => {
            const r = el.getBoundingClientRect();
            return { x: Math.round(r.left), y: Math.round(r.top), w: Math.round(r.width), h: Math.round(r.height) };
          });
          const rowTops = [];
          for (const r of rects) {
            if (!rowTops.some(y => Math.abs(y - r.y) <= 8)) rowTops.push(r.y);
          }
          return {
            count: rects.length,
            rows: rowTops.length,
            rects,
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
          };
        }""",
        [container_sel, item_sel],
    )


def main() -> None:
    out_dir = Path(os.environ.get("VEECO_FEED_THUMB_SHOTS", "/tmp/veeco-feed-thumb-shots"))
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

            u1 = uploads.save_upload_bytes(db, Path(st.root), "personal", _make_shot(1280, 800, (24, 24, 27), (59, 130, 246), "Dark Desktop Shot"), "dark_desktop.png")
            u2 = uploads.save_upload_bytes(db, Path(st.root), "personal", _make_shot(1280, 800, (248, 250, 252), (16, 185, 129), "Light Desktop Shot"), "light_desktop.png")
            u3 = uploads.save_upload_bytes(db, Path(st.root), "personal", _make_shot(780, 1200, (30, 41, 59), (245, 158, 11), "Mobile Portrait"), "mobile_shot.png")
            u4 = uploads.save_upload_bytes(db, Path(st.root), "personal", _make_shot(960, 600, (17, 24, 39), (139, 92, 246), "Inline Icon"), "inline_shot.png")

            # 1) Task session with Markdown images in delivery summary + artifact thumbnail strip
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "验证信息流与总结小尺寸缩略图",
                    "body": "核对信息流产物图和交付总结 Markdown 图片均以紧凑缩略图展示。",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            aj = claim(db, {"codex"})
            summary_md = "\n".join([
                "### 改动总结与视觉验证",
                "",
                "已完成信息流与总结图片缩略图收紧，连续多图自动横向排列：",
                "",
                f"![暗色模式桌面验证截图（长标题自动省略）]({u1['url']})",
                f"![浅色模式桌面验证截图]({u2['url']})",
                f"![移动端窄屏验证]({u3['url']})",
                "",
                f"行内插图示例：![行内小图]({u4['url']}) 点击任意缩略图均可放大查看原图。",
            ])
            finish(db, aj, {"output": summary_md})
            artifacts.save_user_artifact(db, Path(st.root), tid, "01_dark_verify.png", _make_shot(1440, 900, (20, 20, 24), (99, 102, 241), "Artifact Dark"))
            artifacts.save_user_artifact(db, Path(st.root), tid, "02_light_verify.png", _make_shot(1440, 900, (250, 250, 252), (14, 165, 233), "Artifact Light"))

            # 2) Bot chat feed message containing summary markdown images
            th = bot_hub.ensure_bot_thread(db, store_root=Path(st.root))
            bot_mid = uid()
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    bot_mid,
                    str(th["id"]),
                    "assistant",
                    "\n".join([
                        "本次发布巡检已完成，以下为深/浅色双端截图摘要：",
                        "",
                        f"![Bot 汇总暗色截图]({u1['url']})",
                        f"![Bot 汇总浅色截图]({u2['url']})",
                    ]),
                    "codex",
                    "",
                    "[]",
                    "[]",
                    now(),
                ),
            )

            # 3) Bot embedded DAG node running task with artifact preview thumbnails
            dag_tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "验证 Bot 内嵌运行中节点产物缩略图",
                    "body": "在 Bot 任务详情流中，运行中阶段生成的双端截图也应保持小尺寸缩略图。",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": dag_tid, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (now() - 5, dag_tid))
            artifacts.save_user_artifact(db, Path(st.root), dag_tid, "01_bot_live_dark.png", _make_shot(1440, 900, (18, 18, 22), (59, 130, 246), "Live Dark"))
            artifacts.save_user_artifact(db, Path(st.root), dag_tid, "02_bot_live_light.png", _make_shot(1440, 900, (250, 250, 252), (16, 185, 129), "Live Light"))
            dag_mat = secretary_store.upsert_matter(
                db,
                source_fingerprint="dag:compact_thumbs_live",
                line="personal",
                title="验证 Bot 信息流与节点产物小尺寸缩略图",
                bucket="tracking",
                sub_bucket="running",
                digest_md="执行阶段产出截图应保持紧凑缩略图展示。",
            )
            secretary_graph.upsert_matter_graph(
                db,
                dag_mat["id"],
                nodes=[
                    {
                        "id": "nd_build",
                        "slug": "研发与实现",
                        "title": "研发与实现",
                        "stage_idx": 0,
                        "stage_label": "01 研发与实现",
                        "status": "running",
                        "runner": "Antigravity",
                        "linked_task_id": dag_tid,
                    },
                    {
                        "id": "nd_verify",
                        "slug": "独立验收",
                        "title": "独立验收",
                        "stage_idx": 1,
                        "stage_label": "02 独立验收",
                        "status": "waiting",
                        "runner": "Antigravity",
                    },
                ],
                edges=[{"from": "nd_build", "to": "nd_verify", "kind": "depends"}],
            )

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            # Desktop Dark + Light
            ctx = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

            page.goto(base_url + "/#pair=desk-code")
            page.locator("#sidebar").wait_for(timeout=15000)
            page.evaluate(
                """async (taskId) => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                  await refresh();
                  await openSession('task', taskId);
                }""",
                tid,
            )
            page.locator(".session-workspace .cf-art-thumb-card img").first.wait_for(state="visible", timeout=15000)
            page.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.session-workspace .md-img, .session-workspace .md-img-inline, .session-workspace .cf-art-thumb-card img'));
                  return imgs.length === 6 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            page.wait_for_timeout(180)

            md_row = _measure_group(page, ".session-workspace .md-figure-row", "img.md-img")
            assert md_row and md_row["count"] == 3 and md_row["rows"] == 1 and md_row["overflow"] <= 1, md_row
            for r in md_row["rects"]:
                assert r["h"] <= 80 and r["w"] <= 148, f"Summary md-img too large: {r}"

            # Caption must match thumbnail width and never create uneven gaps between figures
            fig_fit = page.evaluate("""() => {
              return Array.from(document.querySelectorAll('.session-workspace .md-figure-row .md-figure')).map(fig => {
                const fr = fig.getBoundingClientRect();
                const ir = fig.querySelector('img.md-img')?.getBoundingClientRect();
                return { fw: Math.round(fr.width), iw: Math.round(ir?.width || 0) };
              });
            }""")
            assert fig_fit and all(abs(item["fw"] - item["iw"]) <= 4 for item in fig_fit), fig_fit

            art_thumbs = _measure_group(page, ".session-workspace .cf-art-thumbs", ".cf-art-thumb-card")
            assert art_thumbs and art_thumbs["count"] == 2 and art_thumbs["rows"] == 1 and art_thumbs["overflow"] <= 1, art_thumbs
            for r in art_thumbs["rects"]:
                assert r["h"] <= 72 and r["w"] <= 128, f"Artifact thumb too large: {r}"

            inline_geo = page.evaluate("""() => {
              const img = document.querySelector('.session-workspace .md-img-inline');
              const r = img?.getBoundingClientRect();
              return r ? { w: Math.round(r.width), h: Math.round(r.height) } : null;
            }""")
            assert inline_geo and inline_geo["h"] <= 60 and inline_geo["w"] <= 116, inline_geo

            # Copy button fits inside compact artifact thumb on hover
            art_wrap = page.locator(".session-workspace .cf-art-thumbs .image-copy-wrap").first
            art_wrap.hover()
            btn_geo = art_wrap.evaluate("""el => {
              const wr = el.getBoundingClientRect();
              const br = el.querySelector('.image-copy-btn')?.getBoundingClientRect();
              return { bw: br?.width || 0, bh: br?.height || 0, inside: Boolean(br && br.left >= wr.left && br.right <= wr.right && br.top >= wr.top && br.bottom <= wr.bottom) };
            }""")
            assert btn_geo["inside"] and btn_geo["bw"] <= 26 and btn_geo["bh"] <= 26, btn_geo

            page.screenshot(path=str(out_dir / "01_session_dark_compact_thumbs.png"))

            # Click thumbnail opens Lightbox cleanly
            page.locator(".session-workspace .md-figure .md-img-trigger").first.click()
            page.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for(state="visible")
            page.keyboard.press("Escape")
            page.wait_for_function("() => !document.getElementById('modal').open")

            # Desktop Light
            page.mouse.move(10, 10)
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'light');
              localStorage.setItem('apliot.theme.v1', 'light');
              localStorage.setItem('apliot.bubbleSkin.v1', 'auto');
              render();
            }""")
            page.wait_for_timeout(160)
            page.screenshot(path=str(out_dir / "02_session_light_compact_thumbs.png"))

            # Bot feed summary view (dark)
            page.evaluate("""async () => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot.theme.v1', 'dark');
              if (typeof command === 'function') await command('page', 'bot');
              if (typeof ensureBotThread === 'function') await ensureBotThread(true);
              if (typeof loadBotOverview === 'function') await loadBotOverview(true);
            }""")
            page.locator(".bot-v4-shell .bot-msg-body .md-figure-row img.md-img").first.wait_for(state="visible", timeout=15000)
            page.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.bot-v4-shell .bot-msg-body .md-figure-row img.md-img'));
                  return imgs.length === 2 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            page.wait_for_timeout(160)
            bot_row = _measure_group(page, ".bot-v4-shell .bot-msg-body .md-figure-row", "img.md-img")
            assert bot_row and bot_row["count"] == 2 and bot_row["rows"] == 1 and bot_row["overflow"] <= 1, bot_row
            for r in bot_row["rects"]:
                assert r["h"] <= 80 and r["w"] <= 148, f"Bot summary md-img too large: {r}"
            page.screenshot(path=str(out_dir / "03_bot_feed_dark_compact_thumbs.png"))

            # Bot embedded DAG node live view (running task artifact strip)
            page.evaluate(
                """async (matId) => {
                  if (typeof handleBotCommand === 'function') await handleBotCommand('botselectmatter', matId);
                }""",
                dag_mat["id"],
            )
            page.locator(".bot-v4-main .session-workspace.is-bot-embedded .cf-art-thumb-card img").first.wait_for(state="visible", timeout=15000)
            page.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.bot-v4-main .session-workspace.is-bot-embedded .cf-art-thumb-card img'));
                  return imgs.length === 2 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            page.wait_for_timeout(160)
            dag_art = _measure_group(page, ".bot-v4-main .session-workspace.is-bot-embedded .cf-art-thumbs", ".cf-art-thumb-card")
            assert dag_art and dag_art["count"] == 2 and dag_art["rows"] == 1 and dag_art["overflow"] <= 1, dag_art
            for r in dag_art["rects"]:
                assert r["h"] <= 72 and r["w"] <= 128, f"Bot DAG live artifact thumb too large: {r}"
            page.screenshot(path=str(out_dir / "04_bot_dag_live_compact_thumbs.png"))

            # Mobile 390x844 (has_touch=True)
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            mob = mob_ctx.new_page()
            mob.on("pageerror", lambda err: errors.append(f"mob pageerror: {err}"))
            mob.goto(base_url + "/#pair=mob-code")
            mob.locator(".mc-home-page, #mobileNav").first.wait_for(state="visible", timeout=15000)
            mob.evaluate(
                """async (taskId) => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  await refresh();
                  await openSession('task', taskId);
                }""",
                tid,
            )
            mob.locator(".session-workspace .cf-art-thumb-card img").first.wait_for(state="visible", timeout=15000)
            mob.wait_for_function(
                """() => {
                  const imgs = Array.from(document.querySelectorAll('.session-workspace .md-img, .session-workspace .md-img-inline, .session-workspace .cf-art-thumb-card img'));
                  return imgs.length === 6 && imgs.every(img => img.complete && img.naturalWidth > 0);
                }"""
            )
            mob.wait_for_timeout(180)
            mob_art = _measure_group(mob, ".session-workspace .cf-art-thumbs", ".cf-art-thumb-card")
            assert mob_art and mob_art["count"] == 2 and mob_art["rows"] == 1 and mob_art["overflow"] <= 1, mob_art
            for r in mob_art["rects"]:
                assert r["h"] <= 62 and r["w"] <= 112, f"Mobile artifact thumb too large: {r}"
            mob_md = _measure_group(mob, ".session-workspace .md-figure-row", "img.md-img")
            assert mob_md and mob_md["count"] == 3 and mob_md["overflow"] <= 1, mob_md
            for r in mob_md["rects"]:
                assert r["h"] <= 72 and r["w"] <= 136, f"Mobile summary md-img too large: {r}"
            mob_copy_geo = mob.evaluate("""() => {
              const wrap = document.querySelector('.session-workspace .md-figure .image-copy-wrap');
              const wr = wrap?.getBoundingClientRect();
              const br = wrap?.querySelector('.image-copy-btn')?.getBoundingClientRect();
              return { bw: br?.width || 0, bh: br?.height || 0, inside: Boolean(wr && br && br.left >= wr.left && br.right <= wr.right && br.top >= wr.top && br.bottom <= wr.bottom) };
            }""")
            assert mob_copy_geo["inside"] and 26 <= mob_copy_geo["bw"] <= 30 and 26 <= mob_copy_geo["bh"] <= 30, mob_copy_geo
            mob.screenshot(path=str(out_dir / "05_mobile_390_compact_thumbs.png"))

            assert not errors, errors
            print("OK verify_feed_summary_thumbs_ui passed; screenshots saved to", out_dir)
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
