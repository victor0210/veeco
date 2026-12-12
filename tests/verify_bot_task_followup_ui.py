"""Exercise the Bot task follow-up bar against the real workbench server."""

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, providers, secretary_graph, secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def verify(page, store, url, running, delivered, draft, single, single_matter):
    screenshots = os.environ.get("VEECO_BOT_UI_SHOTS")
    if screenshots:
        Path(screenshots).mkdir(parents=True, exist_ok=True)
    page.goto(url)
    response = page.request.post(f"{url}/api/pair", data={"code": "bot-followup-ui", "device": "status-test"})
    assert response.ok, response.status
    page.reload()
    page.wait_for_function("() => Boolean(data)")
    page.evaluate("() => command('page', 'bot')")
    page.wait_for_function("() => botState.threadLoaded && botState.loaded")

    single_bar = page.locator(f'[data-bot-key="followup:{single}"]')
    single_main = single_bar.locator(".bot-task-followup-main")
    expect(single_bar.locator(".bot-task-followup-jump")).to_have_count(0)
    assert page.evaluate("() => botState.tab") == "todo"
    single_main.click()
    page.wait_for_function("() => Boolean(botState.activeDetail?.matter)", timeout=5000)
    assert page.evaluate("() => page === 'bot'")
    assert page.evaluate("() => botState.activeDetail.matter.id") == single_matter
    expect(page.locator('#appTitlebar [data-cmd="botbacktochat"]')).to_be_visible()
    if screenshots:
        page.screenshot(path=Path(screenshots) / "task-card-navigation.png")
    page.locator('#appTitlebar [data-cmd="botbacktochat"]').click()
    page.wait_for_function("() => botState.rightMode === 'chat'")
    single_main.click()
    page.wait_for_function("(id) => botState.activeDetail?.matter?.id === id", arg=single_matter)
    page.locator('#appTitlebar [data-cmd="botbacktochat"]').click()
    page.wait_for_function("() => botState.rightMode === 'chat'")

    bar = page.locator(f'[data-bot-key="followup:{running}"]')
    main = bar.locator(".bot-task-followup-main")
    delivered_bar = page.locator(f'[data-bot-key="followup:{delivered}"]')
    draft_bar = page.locator(f'[data-bot-key="followup:{draft}"]')
    expect(main).to_contain_text("执行中")
    expect(delivered_bar).to_contain_text("已交付")
    running_icon = bar.locator(".bot-task-followup-glyph .bg-st-ico.is-running")
    delivered_icon = delivered_bar.locator(".bot-task-followup-glyph .bg-st-ico.is-done")
    progress = bar.locator(".bot-task-followup-count")
    expect(progress).to_have_text("1/2")
    expect(bar.locator(".bot-task-followup-jump")).to_have_count(0)
    expect(draft_bar).to_contain_text("待确认")
    expect(draft_bar.locator(".bot-task-followup-main")).to_be_visible()
    expect(draft_bar.locator(".bot-task-followup-line")).to_be_visible()
    expect(draft_bar.locator(".bot-task-followup-reply")).to_have_count(0)
    expect(draft_bar.get_by_role("button")).to_have_count(2)
    expect(bar.locator(".bot-task-followup-reply")).to_be_visible()
    expect(delivered_bar.locator(".bot-task-followup-reply")).to_be_visible()
    # Project switcher shows folder icon + label + switch chevron, and opens/closes #apPopover cleanly
    line_btn = bar.locator(".bot-task-followup-line")
    expect(line_btn).to_be_visible()
    expect(line_btn.locator(".bot-task-followup-line-ico")).to_have_count(1)
    expect(line_btn.locator(".bot-task-followup-line-caret")).to_have_count(1)
    expect(line_btn).to_have_attribute("aria-expanded", "false")
    line_btn.click()
    expect(page.locator("#apPopover")).to_be_visible()
    expect(line_btn).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#apPopover")).to_have_count(0)
    expect(line_btn).to_have_attribute("aria-expanded", "false")
    # Follow-up button is a compact icon-only message bubble button (no visible text)
    reply_btn = bar.locator(".bot-task-followup-reply")
    expect(reply_btn.locator("svg.bot-task-followup-icon")).to_have_count(1)
    assert reply_btn.inner_text().strip() == ""
    assert reply_btn.get_attribute("aria-label")
    assert reply_btn.get_attribute("title")
    # Truncated legacy 36-char title expands from body_excerpt so summary fills full bar width
    expect(delivered_bar.locator(".bot-task-followup-title")).to_contain_text("管理员也都打开")

    for width, height, theme, skin, shot in (
        (1440, 900, "dark", "codex", "task-status-dark"),
        (1440, 900, "light", "auto", "task-status-light"),
        (390, 844, "dark", "codex", "task-status-mobile"),
    ):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("([theme, skin]) => { applyTheme(theme); applyBubbleSkin(skin); render(); }", [theme, skin])
        expect(running_icon).to_be_visible()
        expect(delivered_icon).to_be_visible()
        red, green, blue = running_icon.evaluate("el => getComputedStyle(el).color.match(/\\d+/g).map(Number)")
        assert blue > green > red, (theme, red, green, blue)
        red, green, blue = delivered_icon.evaluate("el => getComputedStyle(el).color.match(/\\d+/g).map(Number)")
        assert green > max(red, blue), (theme, red, green, blue)
        expect(running_icon).to_have_css("animation-name", "bg-st-spin")
        expect(delivered_icon).to_have_css("animation-name", "none")
        layout = bar.evaluate("""bar => {
          const box = bar.getBoundingClientRect();
          const main = bar.querySelector('.bot-task-followup-main');
          const line = bar.querySelector('.bot-task-followup-line');
          const reply = bar.querySelector('.bot-task-followup-reply');
          const title = bar.querySelector('.bot-task-followup-title');
          const body = bar.parentElement.querySelector('.bot-msg-body');
          const a = main.getBoundingClientRect();
          const l = line ? line.getBoundingClientRect() : null;
          const r = reply ? reply.getBoundingClientRect() : null;
          const lStyle = line ? getComputedStyle(line) : null;
          return {
            height: box.height,
            inBounds: box.left >= 0 && box.right <= innerWidth && a.right <= box.right + 1 && (!l || l.right <= box.right + 1) && (!r || r.right <= box.right + 1),
            align: Math.abs(box.left - body.getBoundingClientRect().left - parseFloat(getComputedStyle(body).paddingLeft)),
            clippedTitle: title.scrollWidth > title.clientWidth,
            replyWidth: r ? r.width : 0,
            lineBorderWidth: lStyle ? parseFloat(lStyle.borderTopWidth) : 0,
            titleWidth: title.getBoundingClientRect().width,
            barWidth: box.width,
          };
        }""")
        assert layout["inBounds"] and layout["align"] <= 1.5, layout
        assert layout["height"] <= (48 if width < 760 else 40), layout
        assert layout["lineBorderWidth"] >= 0.5, layout
        if width >= 760:
            assert 26 <= layout["replyWidth"] <= 36, layout
            assert layout["titleWidth"] >= layout["barWidth"] * 0.52, layout
        if width < 760:
            assert layout["clippedTitle"], layout
        if screenshots:
            bar.scroll_into_view_if_needed()
            page.screenshot(path=Path(screenshots) / f"{shot}.png")

    page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
    # Quick follow-up targeting: running task -> queue, delivered task -> direct Round 2 follow-up
    bar.locator(".bot-task-followup-reply").click()
    chip = page.locator(".bot-followup-target-chip")
    expect(chip).to_be_visible()
    expect(chip).to_contain_text("执行中 · 排入下轮")
    expect(bar.locator(".bot-task-followup-reply")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#agentInput")).to_be_focused()
    if screenshots:
        page.screenshot(path=Path(screenshots) / "task-quick-followup-targeted-dark.png")
    page.keyboard.press("Escape")
    expect(chip).to_have_count(0)
    expect(bar.locator(".bot-task-followup-reply")).to_have_attribute("aria-pressed", "false")

    # Queue follow-up onto running task directly from Bot chat
    bar.locator(".bot-task-followup-reply").click()
    expect(chip).to_be_visible()
    page.fill("#agentInput", "顺便检查下窄屏截断")
    page.locator("#agentInput").press("Enter")
    expect(chip).to_have_count(0, timeout=8000)
    expect(page.locator(".bot-v4-stream-inner")).to_contain_text("顺便检查下窄屏截断", timeout=8000)
    expect(page.locator(".bot-v4-stream-inner")).to_contain_text("下一轮队列", timeout=8000)
    expect(page.locator(f'[data-bot-key="followup:{running}"] .bot-task-followup-queued').first).to_contain_text("+1 排队")

    # Direct follow-up onto delivered task (bypasses smart routing, starts Round 2)
    delivered_bar.locator(".bot-task-followup-reply").click()
    expect(chip).to_be_visible()
    expect(chip).to_contain_text("整理桌面端截图")
    page.fill("#agentInput", "好的，顺便补一份浅色截图")
    page.locator("#agentInput").press("Enter")
    expect(chip).to_have_count(0, timeout=8000)
    expect(page.locator(".bot-v4-stream-inner")).to_contain_text("好的，顺便补一份浅色截图", timeout=8000)
    expect(page.locator(".bot-v4-stream-inner")).to_contain_text("第 2 轮追问", timeout=8000)
    expect(page.locator(f'[data-bot-key="followup:{delivered}"] .bot-task-followup-rounds').first).to_contain_text("2 轮")
    if screenshots:
        page.screenshot(path=Path(screenshots) / "task-quick-followup-sent-dark.png")
        page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
        page.screenshot(path=Path(screenshots) / "task-quick-followup-sent-light.png")
        page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")

    bar = page.locator(f'[data-bot-key="followup:{running}"]').first
    main = bar.locator(".bot-task-followup-main")
    progress = bar.locator(".bot-task-followup-count")
    running_icon = bar.locator(".bot-task-followup-glyph .bg-st-ico.is-running")

    page.emulate_media(reduced_motion="reduce")
    expect(running_icon).to_have_css("animation-name", "none")
    expect(running_icon).to_be_visible()
    page.emulate_media(reduced_motion="no-preference")

    page.evaluate("""async () => {
        botState.query = '没有匹配的事项';
        await loadBotWorkspace(true);
    }""")
    expect(progress).to_have_text("1/2")
    with store.tx() as db:
        db.execute("UPDATE bot_task_nodes SET status='done' WHERE slug='复制'")
    page.evaluate("() => loadBotWorkspace(true, { quiet: true })")
    expect(progress).to_have_text("2/2")
    page.evaluate("() => handleBotCommand('botv4searchclear')")

    main.focus()
    with store.tx() as db:
        db.execute("UPDATE tasks SET status='blocked', reason='需补充访问权限', updated=? WHERE id=?", (now(), running))
    page.evaluate("() => refresh(true)")
    expect(bar).to_have_attribute("data-status", "blocked")
    expect(main).to_be_focused()
    expect(main).to_contain_text("需处理")

    with store.tx() as db:
        db.execute("UPDATE tasks SET status='waiting', reason='plan_confirm', updated=? WHERE id=?", (now(), running))
    page.evaluate("() => refresh(true)")
    expect(main).to_contain_text("方案待确认")
    expect(bar.locator(".bot-task-followup-jump")).to_have_count(0)

    with store.tx() as db:
        db.execute("UPDATE tasks SET status='done', reason='', updated=? WHERE id=?", (now(), running))
        db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?, ?, '', ?)", (running, "测试交付", now()))
    page.evaluate("async () => { await refresh(true); await loadBotWorkspace(true); }")
    expect(main).to_contain_text("已交付")
    expect(bar.locator(".bot-task-followup-glyph .bg-st-ico.is-done")).to_be_visible()
    expect(progress).to_have_text("2/2")

    main.click()
    page.wait_for_function("(id) => botState.activeDetail?.matter?.source_fingerprint === 'task:' + id && page === 'bot'", arg=running)
    page.evaluate("() => handleBotCommand('botbacktochat')")
    expect(main).to_be_visible()
    main.press("Enter")
    page.wait_for_function("(id) => botState.activeDetail?.matter?.source_fingerprint === 'task:' + id && page === 'bot'", arg=running)


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
    }):
        store = Store(folder)
        with patch.object(providers, "_find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-tkp', 'vmeg-tkp')")
            title = "会话页附件预览与复制体验优化，覆盖桌面端、窄屏、长标题截断及键盘访问"
            running = create_candidate(db, {"line": "vmeg-tkp", "title": title, "body": "验证聊天中的任务状态栏", "agent": "codex"})
            confirm(db, [{"id": running, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (running,))
            delivered_full_body = "整理桌面端截图，把新版寄样的白名单（通过campaign api获取的）打开，管理员也都打开"
            delivered = create_candidate(db, {
                "line": "vmeg-tkp",
                "title": delivered_full_body[:35] + "…",
                "body": delivered_full_body,
                "agent": "codex",
            })
            confirm(db, [{"id": delivered, "version": 1}])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (delivered,))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?, ?, '', ?)", (delivered, "截图已整理", now()))
            draft = create_candidate(db, {"line": "personal", "title": "整理交付说明", "body": "汇总验证记录", "agent": "codex"})
            bot_hub.record_task_in_bot_thread(db, task_id=running, target_line="vmeg-tkp", confirmed=True, user_text="优化会话里的附件预览和复制体验。", store_root=store.root)
            bot_hub.record_task_in_bot_thread(db, task_id=delivered, target_line="vmeg-tkp", confirmed=True, user_text=delivered_full_body, store_root=store.root)
            bot_hub.record_task_in_bot_thread(db, candidate_id=draft, target_line="personal", user_text="准备一份交付说明草案。", store_root=store.root)
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            matter = secretary_store.find_matter_by_link(db, "task", running)
            secretary_graph.upsert_matter_graph(db, matter["id"], nodes=[
                {"slug": "预览", "status": "done"},
                {"slug": "复制", "status": "waiting"},
            ], replace=True)
            single = create_candidate(db, {"line": "personal", "title": "修正侧栏入口", "body": "单任务", "agent": "codex"})
            confirm(db, [{"id": single, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (single,))
            bot_hub.record_task_in_bot_thread(db, task_id=single, target_line="personal", confirmed=True, user_text="修正侧栏入口。", store_root=store.root)
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            single_matter = secretary_store.find_matter_by_link(db, "task", single)["id"]
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-followup-ui"), now() + 1800))

        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as playwright:
                    cdp = os.environ.get("VEECO_TEST_CDP")
                    browser = playwright.chromium.connect_over_cdp(cdp) if cdp else playwright.chromium.launch()
                    context = browser.new_context(viewport={"width": 1440, "height": 900})
                    try:
                        verify(context.new_page(), store, f"http://127.0.0.1:{server.server_port}", running, delivered, draft, single, single_matter)
                    finally:
                        context.close()
                        browser.close()
            finally:
                server.shutdown()
    print("Bot follow-up layout, status changes and navigation passed.")


if __name__ == "__main__":
    main()
