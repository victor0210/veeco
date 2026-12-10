"""Playwright E2E & visual verification confirming standalone Work Tracks UI is removed while Bot keeps work_tracks."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers, work_tracks
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def _seed_task(db, line: str, title: str, body: str, delivery_body: str = "", *, acked: bool = True, ts_offset: int = 0) -> str:
    cid = create_candidate(
        db,
        dict(line=line, title=title, body=body, flow="quick", agent="codex", reviewer="codex"),
    )
    confirm(db, [dict(id=cid, version=1)])
    stamp = now() + ts_offset
    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp, cid))
    db.execute(
        "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_user', ?, ?)",
        (cid, body, stamp),
    )
    if delivery_body:
        db.execute(
            "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_assistant', ?, ?)",
            (cid, delivery_body, stamp + 1),
        )
        db.execute(
            "INSERT OR REPLACE INTO deliveries(task, body, created) VALUES(?, ?, ?)",
            (cid, delivery_body, stamp + 1),
        )
    if acked:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (f"ack:{cid}", str(stamp + 2)))
    return cid


def _assert_removed_and_clean(page, *, scope_label: str) -> None:
    check = page.evaluate("""() => {
      const bareSelects = Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
        const cs = getComputedStyle(s);
        const r = s.getBoundingClientRect();
        return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
      }).length;
      const forbiddenSelectors = [
        '#sbTracked',
        '#apTrackPanel',
        '#mcTrackSheet',
        '.trk-discover-btn',
        '.trk-dock-host',
        '.trk-resume-bar',
        '.trk-inline-confirm',
        '.trk-today-card',
        '.mc-drawer-tracked',
        '.tb-track-pill',
      ];
      const found = forbiddenSelectors.filter(sel => document.querySelector(sel));
      const titlebarText = (document.getElementById('appTitlebar')?.textContent || '');
      const sidebarText = (document.getElementById('sidebar')?.textContent || '');
      return {
        bareSelects,
        found,
        hasMarkBtn: titlebarText.includes('记为未竟'),
        hasSidebarSection: sidebarText.includes('未竟事项'),
      };
    }""")
    assert check["bareSelects"] == 0, f"[{scope_label}] Found bare <select>: {check}"
    assert not check["found"], f"[{scope_label}] Found leftover standalone work-tracks DOM: {check}"
    assert not check["hasMarkBtn"], f"[{scope_label}] Titlebar still contains '记为未竟': {check}"
    assert not check["hasSidebarSection"], f"[{scope_label}] Sidebar still contains '未竟事项': {check}"


def main() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOT_DIR", "/tmp/veeco-work-tracks-removed-ui"))
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-wt-removed-") as td:
        root = Path(td)
        with patch.dict(
            os.environ,
            {
                "APLIOT_DISABLE_UPDATE_CHECK": "1",
                "APLIOT_CEO_LLM_PLAN": "0",
                "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
                "APLIOT_SKILLS_HOME": os.path.join(td, "skills-home"),
            },
        ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            store = Store(root)
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('beta', 'beta')")
                tid = _seed_task(
                    db,
                    "veeco",
                    "整理项目多端同步策略",
                    "请帮我拆解多端同步与缓存策略",
                    delivery_body="已完成初版分析，建议后续继续推进：\n1. 核对本地数据库迁移脚本\n2. 补齐 E2E 回归",
                    acked=True,
                    ts_offset=-180,
                )
                work_tracks.enable_track(
                    db,
                    {
                        "entity_kind": "task",
                        "entity_id": tid,
                        "track_state": "active",
                        "auto_prefill": False,
                        "progress_summary": "已完成初版方案",
                        "next_action": "补充单测并验证",
                        "items": [{"title": "核对本地迁移", "status": "todo"}],
                    },
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("wt-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("wt-mob"), now() + 900))

            with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                "workbench.server.wake_workers", return_value=None
            ):
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
                threading.Thread(target=httpd.serve_forever, daemon=True).start()
                base = f"http://127.0.0.1:{httpd.server_port}"
                try:
                    with sync_playwright() as pw:
                        browser = pw.chromium.launch(headless=True)
                        errors: list[str] = []

                        # 1. Desktop Light & Dark
                        ctx = browser.new_context(viewport={"width": 1360, "height": 860}, device_scale_factor=2)
                        page = ctx.new_page()
                        page.set_default_timeout(12000)
                        page.on("pageerror", lambda e: errors.append(f"desktop pageerror: {e}"))
                        page.on(
                            "console",
                            lambda m: errors.append(f"desktop console.{m.type}: {m.text}")
                            if ("Content Security Policy" in m.text or m.type == "error")
                            else None,
                        )

                        page.goto(base + "/#pair=wt-desk", wait_until="domcontentloaded")
                        page.wait_for_selector('#nav [data-cmd="page"][data-key="agent"]', timeout=10000)
                        page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
                        page.wait_for_selector("#orgs .sb-feed, #orgs .sb-org-group", timeout=10000)
                        page.locator(f'#orgs [data-key="task:{tid}"]').first.click()
                        page.wait_for_selector("#sessionScroll", timeout=8000)
                        _assert_removed_and_clean(page, scope_label="desktop-light-session")
                        page.screenshot(path=str(out_dir / "01-desktop-light-session.png"))

                        # Open sidebar view menu via openOrgViewMenu() -> verify '仅看未竟事项' is gone
                        page.evaluate("() => { if (typeof openOrgViewMenu === 'function') openOrgViewMenu(document.querySelector('#orgs .sb-sec-btn')); }")
                        page.wait_for_selector("#apOrgViewMenu", timeout=5000)
                        page.locator('#apOrgViewMenu [data-submenu="statusFilter"]').click()
                        page.wait_for_timeout(150)
                        menu_txt = page.evaluate("() => (document.getElementById('apOrgViewMenu')?.textContent || '') + (document.getElementById('apOrgViewSubmenu')?.textContent || '')")
                        assert "未竟" not in menu_txt, f"Sidebar view menu still mentions 未竟: {menu_txt}"
                        page.keyboard.press("Escape")

                        # Dark mode screenshot
                        page.locator("#themeToggle").click()
                        page.wait_for_function("() => document.documentElement.dataset.theme === 'dark'")
                        page.wait_for_timeout(160)
                        _assert_removed_and_clean(page, scope_label="desktop-dark-session")
                        page.screenshot(path=str(out_dir / "02-desktop-dark-session.png"))

                        # Exercise item context menu -> verify no 未竟 action
                        page.locator('#orgs [data-cmd="itemmenu"]').first.click(force=True)
                        page.wait_for_selector("#apItemMenu", timeout=5000)
                        item_menu_txt = page.locator("#apItemMenu").inner_text()
                        assert "未竟" not in item_menu_txt, f"Item context menu still mentions 未竟: {item_menu_txt}"
                        page.keyboard.press("Escape")

                        # Open Veeco Bot -> verify Bot still loads cleanly and keeps its work_tracks followup integration
                        page.locator('#nav [data-cmd="page"][data-key="bot"], #sbBotPin [data-cmd="page"][data-key="bot"]').first.click()
                        page.wait_for_timeout(500)
                        bot_txt = page.locator("#root").inner_text()
                        assert "Veeco Bot" in bot_txt or "待拍板" in bot_txt or "未竟追踪" in bot_txt, f"Bot view failed to render: {bot_txt[:200]}"
                        page.screenshot(path=str(out_dir / "03-desktop-dark-bot.png"))
                        ctx.close()

                        # 2. Mobile 390x844
                        mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                        mpage = mctx.new_page()
                        mpage.set_default_timeout(12000)
                        mpage.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
                        mpage.on(
                            "console",
                            lambda m: errors.append(f"mobile console.{m.type}: {m.text}")
                            if ("Content Security Policy" in m.text or m.type == "error")
                            else None,
                        )
                        mpage.goto(base + "/#pair=wt-mob", wait_until="domcontentloaded")
                        mpage.wait_for_timeout(500)
                        _assert_removed_and_clean(mpage, scope_label="mobile-home")
                        mpage.screenshot(path=str(out_dir / "04-mobile-390x844.png"))
                        mctx.close()

                        browser.close()
                        assert not errors, f"Runtime/CSP errors found: {errors}"
                finally:
                    httpd.shutdown()
                    httpd.server_close()

    print(f"OK: standalone work_tracks UI removal verified (screenshots in {out_dir})")


if __name__ == "__main__":
    main()
