"""Playwright E2E & visual verification for Bot v4 Single-Task Live View, Shadow Steps, L1->L2 Upgrade, and Subtle Project Attribution."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import line_context, providers, smart_routing, stream_bus, task_todolist
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, now, task_phases

OUT_DIR = Path(os.environ.get("VEECO_SINGLE_TASK_SHOTS", "/tmp/veeco-single-task-live-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _assert_ui_invariants(page) -> None:
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
      const cs = getComputedStyle(s);
      const r = s.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
    }).length""")
    assert bare_selects == 0, f"Found visible bare <select>: {bare_selects}"
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"Horizontal overflow: {overflow}px"
    align = page.evaluate("""() => {
      const stream = document.querySelector('#sessionScroll .session-stream') || document.querySelector('.bot-v4-stream-inner');
      const comp = document.querySelector('#sessionFollowupForm, #officeComposerForm') || document.querySelector('.bot-v4-composer-dock .composer-inner');
      if (!stream || !comp) return null;
      const sr = stream.getBoundingClientRect();
      const fr = comp.getBoundingClientRect();
      return { left: Math.abs(sr.left - fr.left), right: Math.abs(sr.right - fr.right) };
    }""")
    assert align is not None and align["left"] <= 1.5 and align["right"] <= 1.5, f"Alignment mismatch: {align}"


def run_verify() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        proj_dir = root / "workspace" / "veeco-app"
        proj_dir.mkdir(parents=True)
        store = Store(root / "data")
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("single-ui"), now() + 1800))
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'Veeco 桌面端')")
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
                line_context.save_line_context(db, {"line": "veeco", "root_path": str(proj_dir), "name": "Veeco 桌面端"})
                cid = create_candidate(db, {
                    "line": "veeco",
                    "title": "修一下设置页按钮样式与间距",
                    "body": "把设置页顶部按钮间距对齐到 8px 并自检样式",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                })
                confirm(db, [{"id": cid, "version": 1}])
                job = claim(db, {"codex", "claude", "antigravity"})
                assert job is not None

                stream_bus.start_stage(cid, phase="直接回复", runner="codex")
                stream_bus.publish(cid, "tool_start", {"call_id": "t1", "name": "read_file", "label": "读取 static/app.css", "path": "static/app.css"})
                stream_bus.publish(cid, "tool_end", {"call_id": "t1", "name": "read_file", "label": "读取 static/app.css"})
                stream_bus.publish(cid, "tool_start", {"call_id": "t2", "name": "edit_file", "label": "修改 static/app.css 按钮间距", "path": "static/app.css", "added": 12, "removed": 4})
                stream_bus.publish(cid, "text_delta", {"delta": "已定位 `.settings-topbar` 按钮间距偏差（6px → 8px），正在执行视觉自检与回归校验。"})
                task_todolist.sync_from_stream_signals(db, cid, stage=0, runner="codex")

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_port}"
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    console_errs: list[str] = []
                    page.on("pageerror", lambda err: console_errs.append(str(err)))
                    page.goto(base + "/", wait_until="networkidle")
                    page.evaluate("""async () => {
                      await fetch('/api/pair', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ code: 'single-ui', device: 'single-pw' })
                      });
                    }""")
                    page.reload(wait_until="networkidle")
                    page.evaluate("() => { if (typeof page !== 'undefined' && page !== 'bot' && typeof goPage === 'function') goPage('bot'); }")
                    page.wait_for_selector("#botTaskPanel .bot-v4-filter-btn", timeout=10000)
                    page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"][data-filter-sub="running"]').click()
                    page.wait_for_function("() => botState.tab === 'tracking' && !botState.loading", timeout=10000)
                    page.wait_for_selector("#botTaskPanel .bot-matter-row", timeout=10000)
                    assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Switching to 进行中 must keep Bot chat until a task is clicked"
                    assert page.locator(".bot-v4-main.is-embedded-core #sessionScroll").count() == 0, "Single-task execution view must not hijack chat on tab switch"
                    page.locator("#botTaskPanel .bot-matter-row").first.click()
                    page.wait_for_selector(".bot-v4-main.is-embedded-core #sessionScroll", timeout=10000)
                    page.wait_for_timeout(350)

                    body_txt = page.inner_text(".bot-v4-shell")
                    top_txt = page.evaluate("() => (document.getElementById('desktopTitlebar')?.innerText || '')")
                    assert "Veeco 桌面端" in body_txt, "Missing project line attribution"
                    assert page.locator(".bot-dispatch-tier-tag").count() == 0, "Dispatch tier tag must not be rendered in UI"
                    for jargon in ("L0", "L1", "L2", "L3", "单体", "双步", "编排"):
                        assert jargon not in body_txt and jargon not in top_txt, f"Unexpected tier jargon {jargon!r} in UI"
                    assert "单任务" not in page.inner_text(".bot-v4-rail"), "Opaque '单任务' should be replaced by shadow step progress"
                    rail_meta = page.locator("#botTaskPanel .bot-matter-row.is-active .bot-row-meta").first.inner_text().strip()
                    assert rail_meta == "1/3", f"Expected right-rail progress '1/3', got {rail_meta!r}"
                    todo_pill = page.locator("#sessionScroll .bot-core-todo-pill").first
                    assert todo_pill.is_visible(), "Expected left top-strip progress pill for single-stage todolist"
                    assert todo_pill.inner_text().strip() == "1/3 步", f"Unexpected left top-strip pill: {todo_pill.inner_text()!r}"
                    todo_card = page.locator("#sessionScroll .ap-todo-card").first
                    assert todo_card.is_visible(), "Expected left detail .ap-todo-card to render for single-stage heuristic todolist"
                    todo_ratio = todo_card.locator(".ap-todo-ratio").first.inner_text().strip()
                    assert todo_ratio == rail_meta, f"Left/right progress mismatch: card={todo_ratio!r} vs rail={rail_meta!r}"
                    assert todo_card.locator(".ap-todo-row").count() == 3, "Expected 3 todolist rows in left detail card"
                    todo_pill.click()
                    page.wait_for_timeout(120)
                    _assert_ui_invariants(page)

                    stream_bus.publish(cid, "text_delta", {"delta": "\n\n所有 CSS 规则已通过严格 CSP 检查。"})
                    page.wait_for_timeout(450)
                    assert "严格 CSP 检查" in page.inner_text("#sessionScroll"), "Live SSE text_delta did not patch in-place"

                    page.screenshot(path=str(OUT_DIR / "single_task_light_desktop.png"))

                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "single_task_dark_desktop.png"))

                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(250)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "single_task_mobile.png"))

                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.wait_for_timeout(200)
                    up_btn = page.locator("button[data-action='upgrade_l2_verify']").first
                    assert up_btn.is_visible(), "Missing + 独立验收 button for running task"
                    up_btn.click()
                    page.wait_for_function("() => document.querySelectorAll(\"button[data-action='upgrade_l2_verify']\").length === 0", timeout=5000)
                    page.wait_for_timeout(300)
                    after_txt = page.inner_text(".bot-v4-shell")
                    after_top = page.evaluate("() => (document.getElementById('desktopTitlebar')?.innerText || '')")
                    assert page.locator(".bot-dispatch-tier-tag").count() == 0, "Dispatch tier tag must not appear after upgrade"
                    for jargon in ("L0", "L1", "L2", "L3", "单体", "双步", "编排"):
                        assert jargon not in after_txt and jargon not in after_top, f"Unexpected tier jargon {jargon!r} after upgrade"
                    with store.tx() as db:
                        assert "独立验收" in task_phases(db, cid, "auto"), "Upgraded phase missing 独立验收"
                        assert (smart_routing.get_task_dispatch(db, cid) or {}).get("cross_review") is True, "cross_review not enabled after upgrade"

                    assert not console_errs, f"Console/Page errors: {console_errs}"
                    browser.close()
            finally:
                stream_bus.reset(cid)
                srv.shutdown()
                srv.server_close()
    print("OK: single_task_live_ui verified ->", OUT_DIR)


if __name__ == "__main__":
    run_verify()
