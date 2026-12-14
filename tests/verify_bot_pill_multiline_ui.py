"""Playwright E2E & visual verification for Bot session composer auto-growth and attachment stacking."""
from __future__ import annotations

import base64
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now

# 1x1 dark PNG for real attachment preview test
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)

LONG_PARAGRAPH = (
    "我觉得这些信息也有点多余，看看是不是可以删掉，再就是关于静默合并的任务如何可以集成到这个视图里呢也可以考虑下，"
    "换句话说，每一个大item正常某一个或者多个项目的一个任务，但是后面有插入了一个任务需要协作或者merge一起搞，"
    "在bot对话里也是明确的两组消息和任务，看看可以怎么整合"
)

MULTILINE_OVERFLOW = "\n".join(f"{i}. 这是第 {i} 行测试清单，用于验证 Bot 输入框超长多行自适应与滚动渐隐表现" for i in range(1, 16))


def _layout_metrics(page) -> dict:
    return page.evaluate(
        """() => {
          const box = document.querySelector('.bot-pill-box');
          const ta = document.querySelector('.bot-pill-box #agentInput');
          const plus = document.querySelector('.bot-pill-box .bot-pill-plus-btn');
          const send = document.querySelector('.bot-pill-box .bot-pill-send-btn');
          const actions = document.querySelector('.bot-pill-box .bot-pill-actions');
          const stream = document.querySelector('.bot-v4-stream-inner');
          const compInner = document.querySelector('.bot-v4-composer-dock .composer-inner');
          if (!box || !ta || !plus || !send) return null;
          const br = box.getBoundingClientRect();
          const tr = ta.getBoundingClientRect();
          const pr = plus.getBoundingClientRect();
          const sr = send.getBoundingClientRect();
          const ar = actions ? actions.getBoundingClientRect() : sr;
          const cs = getComputedStyle(ta);
          const bcs = getComputedStyle(box);
          const host = ta.closest('.kb-mention-wrap') || ta;
          const streamRect = stream ? stream.getBoundingClientRect() : null;
          const compRect = compInner ? compInner.getBoundingClientRect() : null;
          return {
            hasAttStrip: Boolean(box.querySelector('[data-composer-att-strip]')),
            boxW: Math.round(br.width),
            boxH: Math.round(br.height),
            boxRadius: Math.round(parseFloat(bcs.borderRadius) || 0),
            taW: Math.round(tr.width),
            taH: Math.round(tr.height),
            taWidthRatio: Number((tr.width / Math.max(1, br.width)).toFixed(3)),
            taTop: Math.round(tr.top),
            taBottom: Math.round(tr.bottom),
            plusTop: Math.round(pr.top),
            plusBottom: Math.round(pr.bottom),
            plusLeft: Math.round(pr.left),
            sendTop: Math.round(sr.top),
            sendBottom: Math.round(sr.bottom),
            sendRight: Math.round(sr.right),
            sendW: Math.round(sr.width),
            sendH: Math.round(sr.height),
            hasStandardSendIcon: Boolean(send.querySelector('svg.icon-send')),
            actionsTop: Math.round(ar.top),
            overflowY: cs.overflowY,
            hasTopFade: host.classList.contains('ap-ta-scroll-top'),
            hasBottomFade: host.classList.contains('ap-ta-scroll-bottom'),
            overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
            alignLeftDiff: streamRect && compRect ? Math.abs(streamRect.left - compRect.left) : 0,
            alignRightDiff: streamRect && compRect ? Math.abs(streamRect.right - compRect.right) : 0,
          };
        }"""
    )


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_BOT_PILL_SHOTS", "/tmp/veeco-bot-pill-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ):
        store = Store(Path(tmp))
        img_path = Path(tmp) / "sample.png"
        img_path.write_bytes(TINY_PNG)
        with patch("workbench.providers._find_cli_binary", return_value=None):
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
                providers.save_provider(
                    db,
                    store.root,
                    {
                        "id": "conn_pill_test",
                        "label": "Gemini 4 Neon",
                        "provider": "openai",
                        "base_url": "http://127.0.0.1:1/v1",
                        "api_key": "test-key",
                        "model": "gemini-4-neon",
                        "models": ["gemini-4-neon"],
                        "enabled": True,
                        "is_default": True,
                    },
                )
                providers.update_onboarding_state(
                    db, store.root, {"completed": True, "line": "personal"}, local_desktop=True
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-pill-code"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{srv.server_port}"

            page_errors: list[str] = []
            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1360, "height": 880}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda m: page_errors.append(f"console.{m.type}: {m.text}")
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    page.goto(base_url + "/#pair=bot-pill-code", wait_until="domcontentloaded")
                    page.wait_for_selector("#sidebar:not([hidden])", timeout=10000)
                    page.evaluate("() => command('page', 'bot')")
                    page.wait_for_selector(".bot-pill-box #agentInput", timeout=10000)

                    # 1. Dark mode two-row session card
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; localStorage.setItem('apliot_theme', 'dark'); }")
                    page.wait_for_timeout(120)
                    m_idle = _layout_metrics(page)
                    assert m_idle and m_idle["boxRadius"] == 18, m_idle
                    assert m_idle["taH"] == 51 and m_idle["taWidthRatio"] >= 0.90, m_idle
                    assert m_idle["plusTop"] >= m_idle["taBottom"] + 8, m_idle
                    assert m_idle["sendW"] == 36 and m_idle["sendH"] == 36, f"Bot pill send button must match standard 36x36 composer-send-btn: {m_idle}"
                    assert abs(m_idle["plusTop"] - m_idle["sendTop"]) <= 3, f"Single-line controls misaligned: {m_idle}"
                    assert m_idle["alignLeftDiff"] <= 1.5 and m_idle["alignRightDiff"] <= 1.5, f"Alignment drift: {m_idle}"
                    assert page.locator(".bot-free-starters, .bot-starter-chip").count() == 0, "Preset starter chips must be removed"
                    page.screenshot(path=str(out_dir / "bot-pill-dark-single.png"))

                    # 2. Typing a short draft keeps the same full-width input
                    page.fill("#agentInput", "你好，帮我看一下今天进度")
                    page.wait_for_timeout(80)
                    m_short = _layout_metrics(page)
                    assert m_short["hasStandardSendIcon"], m_short
                    assert m_short["taW"] == m_idle["taW"], m_short
                    assert m_short["boxH"] == m_idle["boxH"], f"1-line height jumped: idle={m_idle} short={m_short}"

                    # 3. Auto-wrap long paragraph -> stacks cleanly into 2-row card, full-width textarea, bottom toolbar
                    page.fill("#agentInput", LONG_PARAGRAPH)
                    page.wait_for_timeout(120)
                    m_wrap = _layout_metrics(page)
                    assert m_wrap["taH"] > m_idle["taH"], m_wrap
                    assert m_wrap["taWidthRatio"] >= 0.90, f"Expanded textarea not full width: {m_wrap}"
                    assert m_wrap["plusTop"] >= m_wrap["taBottom"] - 2, f"Plus button not below textarea: {m_wrap}"
                    assert m_wrap["sendTop"] >= m_wrap["taBottom"] - 2, f"Send button not below textarea: {m_wrap}"
                    assert abs(m_wrap["plusTop"] - m_wrap["sendTop"]) <= 3, f"Bottom bar controls misaligned: {m_wrap}"
                    assert m_wrap["boxRadius"] == m_idle["boxRadius"], m_wrap
                    assert not m_wrap["overflowX"], f"Horizontal overflow in dark multiline: {m_wrap}"

                    # 4. Wrapping and deleting text must not move controls onto the input line.
                    for text in ("", LONG_PARAGRAPH[:50], LONG_PARAGRAPH[:60], "短消息"):
                        page.fill("#agentInput", text)
                        cur = _layout_metrics(page)
                        assert cur["taW"] == m_idle["taW"] and cur["boxH"] == m_idle["boxH"], cur
                        assert cur["sendTop"] >= cur["taBottom"] + 8, cur

                    # 5. Exact user screenshot scenario: image attachment + 4-line wrapped paragraph (Dark mode)
                    page.set_input_files("#agentImageFile", str(img_path))
                    page.wait_for_selector('.bot-pill-box [data-composer-att-strip="agent"] .composer-att-item', timeout=8000)
                    page.fill("#agentInput", LONG_PARAGRAPH)
                    page.wait_for_timeout(150)
                    m_att_dark = _layout_metrics(page)
                    assert m_att_dark and m_att_dark["hasAttStrip"] and m_att_dark["taH"] > m_idle["taH"], f"Attachment+multiline state unexpected: {m_att_dark}"
                    assert m_att_dark["taWidthRatio"] >= 0.90, f"Attachment+multiline textarea not full width: {m_att_dark}"
                    assert m_att_dark["plusTop"] >= m_att_dark["taBottom"] - 2, f"Plus not below textarea with attachment: {m_att_dark}"
                    assert m_att_dark["sendTop"] >= m_att_dark["taBottom"] - 2, f"Send not below textarea with attachment: {m_att_dark}"
                    assert m_att_dark["alignLeftDiff"] <= 1.5 and m_att_dark["alignRightDiff"] <= 1.5, f"Alignment drift with attachment: {m_att_dark}"
                    page.screenshot(path=str(out_dir / "bot-pill-dark-att-multiline.png"))

                    # 6. Light mode: Shift+Enter multiline + overflow scroll fade (no attachment)
                    page.locator('.bot-pill-box [data-composer-att-strip="agent"] .composer-att-rm').click()
                    page.wait_for_timeout(120)
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; localStorage.setItem('apliot_theme', 'light'); }")
                    page.fill("#agentInput", "第一行需求\n第二行补充说明\n第三行验收标准")
                    page.wait_for_timeout(120)
                    m_light = _layout_metrics(page)
                    assert m_light and m_light["taH"] > m_idle["taH"] and not m_light["hasAttStrip"], f"Light multiline unexpected: {m_light}"
                    assert m_light["taWidthRatio"] >= 0.90 and m_light["plusTop"] >= m_light["taBottom"] - 2, f"Light stacked layout wrong: {m_light}"
                    page.screenshot(path=str(out_dir / "bot-pill-light-multiline.png"))

                    # Overflow check (>10 lines -> scrollable + fade)
                    page.fill("#agentInput", MULTILINE_OVERFLOW)
                    page.evaluate("() => { const el = document.querySelector('#agentInput'); el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); }")
                    page.wait_for_timeout(80)
                    m_over = _layout_metrics(page)
                    assert m_over and m_over["overflowY"] == "auto" and m_over["taH"] == 268 and m_over["hasTopFade"], f"Overflow fade unexpected: {m_over}"

                    # 7. Mobile 390x844 (Dark mode, multiline)
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; localStorage.setItem('apliot_theme', 'dark'); }")
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.fill("#agentInput", LONG_PARAGRAPH)
                    page.wait_for_timeout(180)
                    m_mob = _layout_metrics(page)
                    assert m_mob and m_mob["taH"] > m_idle["taH"] and not m_mob["overflowX"], f"Mobile multiline failed: {m_mob}"
                    assert m_mob["taWidthRatio"] >= 0.88 and m_mob["plusTop"] >= m_mob["taBottom"] - 2, f"Mobile stacked layout wrong: {m_mob}"
                    page.screenshot(path=str(out_dir / "bot-pill-mobile-multiline.png"))

                    browser.close()
            finally:
                srv.shutdown()
                srv.server_close()

    assert not page_errors, f"Uncaught page errors: {page_errors}"
    print("OK bot pill multiline verified:", out_dir)


if __name__ == "__main__":
    run()
