"""Playwright UI verification for Veeco Bot right-panel search experience."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright
from workbench import bot_group, line_context, providers, secretary_prep, secretary_store, smart_routing, task_todolist
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-bot-search-ui-") as td, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
    }):
        store = Store(td)
        ts = now()
        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-search-ui"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", ("veeco", "veeco"))
            proj_dir = Path(td) / "projects" / "veeco"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "veeco", "root_path": str(proj_dir), "name": "veeco"})

            # Active running task with long title containing 感觉
            t_run = create_candidate(db, {
                "line": "veeco",
                "title": "这两个大窗口切换的时候高度和左侧菜单栏感觉都会抖动，header的基本内容也不一样",
                "body": "统一窗口切换时的 header 高度与左侧栏布局",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": t_run, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 35, t_run))
            smart_routing.save_task_dispatch(db, t_run, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"})
            task_todolist.save_todolist(db, t_run, {
                "mode": "shadow",
                "items": [
                    {"id": "s1", "title": "核对两个窗口 Header 高度", "status": "done", "stage": 0},
                    {"id": "s2", "title": "统一左侧菜单栏边距", "status": "done", "stage": 0},
                    {"id": "s3", "title": "回归截图验收", "status": "in_progress", "stage": 0},
                ],
            })

            # Todo decision item matching 感觉 (cross-bucket hit!)
            secretary_store.upsert_matter(
                db,
                line="veeco",
                bucket="todo",
                sub_bucket="decision",
                title="关于右侧面板搜索结果感觉不够直观的交互拍板",
                one_line_meta="待拍板",
                digest_md="请确认搜索模式是否跨标签聚合展示，并对命中关键词高亮。",
                priority_score=88,
            )

            # Archived matters mirroring real user cases (title-end hit, digest-only hit, title-start hits)
            archived_samples = [
                (
                    "veeco",
                    "这些小头像都非常好看，但是感觉尺寸还可以稍微收一点点",
                    "已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n已将侧栏头像收敛至 32px 并校准徽章对齐。",
                    ts - 28 * 60,
                ),
                (
                    "veeco",
                    "这一行能给他找个合适的去处吗？",
                    "已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n用户反馈这一行放到顶栏总**感觉**太占空间，已迁移到设置抽屉中。",
                    ts - 53 * 60,
                ),
                (
                    "veeco",
                    "感觉推进中的单任务还是可以有一个动效图标提示",
                    "已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n已为执行中的单任务接入语义化微动效图标。",
                    ts - 10 * 3600,
                ),
                (
                    "personal",
                    "我感觉这些都可以去掉了，等后续有需要再放回来",
                    "已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n已清理次要冗余控件，保留核心操作入口。",
                    ts - 12 * 3600,
                ),
                (
                    "veeco",
                    "我在这里提的问题不会自动识别生成任务吗",
                    "已完成交付（默许通过 · 看过或 2h 无追问自动归档）：\n\n排查了路由预判链路，用户感觉提问未转任务是因为缺少关键词信号，已补齐。",
                    ts - 17 * 3600,
                ),
            ]
            for line_id, title, dig, upd in archived_samples:
                mat = secretary_store.upsert_matter(
                    db,
                    line=line_id,
                    bucket="archived",
                    sub_bucket="done",
                    title=title,
                    one_line_meta="已完成",
                    digest_md=dig,
                    priority_score=40,
                )
                db.execute("UPDATE bot_matters SET updated_at=? WHERE id=?", (upd, mat["id"]))

            # Sub-bot so "各 Bot 实时进度" renders in normal tracking view and must hide during search
            bot_group.create_member(
                db,
                {
                    "name": "Tiki",
                    "role": "全部工作线单线专项助手",
                    "line": "",
                    "shape": "mint",
                    "color": "#10B981",
                },
                store_root=store.root,
            )
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-search-ui", "device": "verify-search"})
                assert resp.ok, resp.text()
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector("#botTaskPanel", timeout=15000)

                # Switch to tracking/running filter first (single tracking sub-type hides redundant 仅进行中 aggregate)
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                fpop = page.locator("#apPopover.bot-v4-filter-pop")
                fpop.wait_for(state="visible", timeout=5000)
                assert fpop.locator('[data-filter-tab="tracking"][data-filter-sub="all"]').count() == 0, (
                    "Single non-empty tracking sub-type must omit redundant 仅进行中 aggregate"
                )
                fpop.locator('[data-filter-tab="tracking"][data-filter-sub="running"]').click()
                page.wait_for_function("() => botState.tab === 'tracking' && botState.sub === 'running' && !botState.loading", timeout=8000)
                assert page.locator("#botTaskPanel .bot-v4-filter-bar").count() == 0, "Filtered view must stay flat without a level-2 filter bar"
                assert page.locator("#botTaskPanel .bot-rp-pulse-grp").count() == 0, "Filtered view must not inject a secondary Bot pulse strip"
                assert page.locator("#botTaskPanel .bot-v4-filter-btn").get_attribute("data-active-filter") == "执行中"

                # Open search bar
                page.locator('#botTaskPanel [data-cmd="botv4togglesearch"]').click()
                inp = page.locator("#botV4SearchInput")
                inp.wait_for(state="visible", timeout=5000)

                # Type query "感觉"
                with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url and "q=" in r.url and r.ok):
                    inp.fill("感觉")
                page.wait_for_selector("#botTaskPanel .bot-search-results .bot-search-item", timeout=8000)

                # Verify search mode layout invariants
                assert page.locator("#botTaskPanel .bot-v4-tabs").count() == 0, "Legacy 3-state tabs must stay removed"
                assert page.locator("#botTaskPanel .bot-v4-filter-bar").count() == 0, "Active filter strip should hide in active search mode"
                assert page.locator("#botTaskPanel .bot-rp-pulse-grp").count() == 0, "Unrelated bot pulse strip should hide in active search mode"
                summary_text = page.locator("#botTaskPanel .bot-search-summary").inner_text()
                assert "找到 7 条相关任务" in summary_text, f"Unexpected summary: {summary_text!r}"

                # Verify filter chips reflect cross-bucket hits (tracking + todo + archived)
                chips = page.locator("#botTaskPanel .bot-search-chip")
                assert chips.count() == 4, f"Expected 4 scope chips (全部/进行中/待处理/已完成), got {chips.count()}"

                # Verify keyword highlights exist in BOTH titles and digest snippets
                marks = page.locator("#botTaskPanel .bot-search-item mark.bot-search-mark")
                assert marks.count() >= 7, f"Expected >=7 highlighted <mark> elements, got {marks.count()}"

                # Verify digest-only hit displays source tag "摘要" and highlighted match inside snippet
                digest_hit = page.locator("#botTaskPanel .bot-search-item", has_text="这一行能给他找个合适的去处吗")
                assert digest_hit.count() == 1
                assert digest_hit.locator(".bot-search-src-tag", has_text="摘要").count() == 1
                assert digest_hit.locator(".bot-search-item-snip mark.bot-search-mark", has_text="感觉").count() >= 1

                # Verify single clean clear button inside input + cancel button outside (no double ×!)
                assert page.locator("#botTaskPanel .bot-v4-search-clear-in").count() == 1
                assert page.locator("#botTaskPanel .bot-v4-search-cancel", has_text="取消").count() == 1

                if out_dir is not None:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "search-dark-panel.png"))
                    page.screenshot(path=str(out_dir / "search-dark-full.png"))

                # Test scope chip filtering -> 已完成
                page.locator('#botTaskPanel .bot-search-chip[data-key="archived"]').click()
                page.wait_for_timeout(120)
                assert page.locator("#botTaskPanel .bot-search-item").count() == 5
                page.locator('#botTaskPanel .bot-search-chip[data-key="all"]').click()
                page.wait_for_timeout(120)
                assert page.locator("#botTaskPanel .bot-search-item").count() == 7

                # Test keyboard ArrowDown + Enter selection
                inp.focus()
                page.keyboard.press("ArrowDown")
                assert page.locator("#botTaskPanel .bot-search-item.is-cursor").count() == 1
                page.keyboard.press("Enter")
                page.wait_for_function("() => Boolean(botState.selectedMatterId)", timeout=5000)
                # Search stays open after clicking/entering a result so user can inspect multiple hits
                assert inp.is_visible() and inp.input_value() == "感觉"

                # Capture Light theme screenshot
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('default'); }")
                page.wait_for_timeout(150)
                if out_dir is not None:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "search-light-panel.png"))

                # Capture Dark (default) theme screenshot
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('default'); }")
                page.wait_for_timeout(150)
                if out_dir is not None:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "search-dark-default-panel.png"))

                # Restore Codex dark skin
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); }")
                page.wait_for_timeout(120)

                # Test inner clear button clears text while keeping search open & focused
                with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url and r.ok):
                    page.locator("#botTaskPanel .bot-v4-search-clear-in").click()
                page.wait_for_function("() => !botState.query && botState.searchOpen", timeout=5000)
                assert inp.is_visible() and inp.input_value() == ""
                assert page.locator("#botTaskPanel .bot-v4-filter-bar").count() == 0
                assert page.locator("#botTaskPanel .bot-v4-filter-btn").get_attribute("data-active-filter") == "执行中"

                # Test empty-state with broaden button when filtered to a single line
                with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url and "q=" in r.url and r.ok):
                    inp.fill("不存在的测试关键词xyz")
                page.wait_for_selector("#botTaskPanel .bot-search-empty", timeout=5000)

                # Test Escape closes search bar cleanly
                inp.focus()
                with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url and r.ok):
                    page.keyboard.press("Escape")
                page.wait_for_selector("#botV4SearchInput", state="detached", timeout=5000)

                # Mobile viewport (390x844) visual verification
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { botState.mobileRailOpen = true; botState.searchOpen = true; botState.query = '感觉'; render(); }")
                with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url and "q=" in r.url and r.ok):
                    page.evaluate("() => loadBotWorkspace(true, { keepSelection: true })")
                page.wait_for_selector("#botTaskPanel .bot-search-item", timeout=5000)
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "search-mobile-390.png"))

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    run_verify(out)
    print("verify_bot_rail_search_ui: PASS")
