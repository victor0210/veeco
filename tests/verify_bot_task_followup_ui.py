"""Exercise the Bot task follow-up bar against the real workbench server."""

import json
import os
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, line_routing, providers, secretary_graph, secretary_prep, secretary_store, task_queue
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, task_params_map


ORIGINAL_TITLE = "修复跨设备的工作区与右侧浏览器面板联动问题"


def verify(page, store, url, running, delivered, draft, single, single_matter, model):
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
    assert page.evaluate("() => botState.tab") == "all"
    expect(single_bar.locator(".bot-task-followup-title")).to_have_text(ORIGINAL_TITLE)
    restored = page.locator("#botTaskPanel .bot-row-title").filter(has_text=ORIGINAL_TITLE)
    expect(restored).to_be_visible()
    page.evaluate("""() => {
        localStorage.setItem(PANE_RESIZE_CONFIG.botTask.key, '570');
        applySavedPaneWidths();
    }""")
    panel = page.locator("#botTaskPanel")
    expect(panel).to_have_css("width", "570px")
    assert restored.evaluate("el => el.scrollWidth <= el.clientWidth")
    if screenshots:
        panel.screenshot(path=Path(screenshots) / "task-title-wide.png", animations="disabled")
    page.evaluate("() => resetPaneWidth('botTask')")
    expect(panel).to_have_css("width", "304px")
    single_main.click()
    page.wait_for_function("() => Boolean(botState.activeDetail?.matter)", timeout=5000)
    assert page.evaluate("() => page === 'bot'")
    assert page.evaluate("() => botState.activeDetail.matter.id") == single_matter
    expect(page.locator("#appTitlebar .bot-v4-top-node")).to_contain_text(ORIGINAL_TITLE)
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
    expect(delivered_bar).to_contain_text("已汇总")
    running_icon = bar.locator(".bot-task-followup-glyph .bg-st-ico.is-running")
    delivered_icon = delivered_bar.locator(".bot-task-followup-glyph .bg-st-ico.is-done")
    progress = bar.locator(".bot-task-followup-count")
    expect(progress).to_have_text("1/2")
    expect(bar.locator(".bot-task-followup-jump")).to_have_count(0)
    expect(draft_bar).to_contain_text("待确认")
    expect(draft_bar.locator(".bot-task-followup-main")).to_be_visible()
    expect(draft_bar.locator(".bot-task-followup-line")).to_be_visible()
    expect(draft_bar.locator(".bot-task-followup-reply")).to_have_count(0)
    # Main action and project picker stay visible alongside any inline confirmation.
    expect(draft_bar.locator("button:not(.bot-task-followup-confirm)")).to_have_count(2)
    expect(bar.locator(".bot-task-followup-reply")).to_be_visible()
    expect(delivered_bar.locator(".bot-task-followup-reply")).to_be_visible()
    # Project switcher shows folder icon + label + switch chevron, and opens/closes #apPopover cleanly
    line_btn = bar.locator(".bot-task-followup-line")
    expect(line_btn).to_be_visible()
    expect(line_btn.locator(".bot-task-followup-line-ico")).to_have_count(1)
    expect(line_btn.locator(".bot-task-followup-line-caret")).to_have_count(1)
    expect(line_btn).not_to_have_class(re.compile(r"\bis-fallback\b"))
    expect(line_btn).to_have_attribute("aria-expanded", "false")
    line_btn.click()
    expect(page.locator("#apPopover")).to_be_visible()
    expect(line_btn).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(page.locator("#apPopover")).to_have_count(0)
    expect(line_btn).to_have_attribute("aria-expanded", "false")
    # Low-confidence fallback routing keeps .is-fallback & reason tooltip, but renders neutral folder icon (no amber dot)
    fallback_reason = "未命中明确项目信号，暂按默认归类"
    fallback_line_btn = delivered_bar.locator(".bot-task-followup-line.is-fallback")
    expect(fallback_line_btn).to_be_visible()
    assert fallback_reason in (fallback_line_btn.get_attribute("title") or "")
    assert fallback_reason in (fallback_line_btn.get_attribute("aria-label") or "")
    expect(fallback_line_btn.locator(".bot-task-followup-line-ico")).to_have_count(1)
    expect(fallback_line_btn.locator(".bot-task-followup-line-dot")).to_have_count(0)
    expect(fallback_line_btn.locator(".bot-task-followup-line-caret")).to_have_count(1)
    fallback_line_btn.click()
    expect(page.locator("#apPopover")).to_be_visible()
    expect(page.locator("#apPopover .ap-popover-opt.tone-warn")).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.locator("#apPopover")).to_have_count(0)
    expect(fallback_line_btn).to_have_attribute("aria-expanded", "false")
    fallback_line_btn.blur()
    # Follow-up button is a compact icon-only message bubble button (no visible text)
    reply_btn = bar.locator(".bot-task-followup-reply")
    expect(reply_btn.locator("svg.bot-task-followup-icon")).to_have_count(1)
    assert reply_btn.inner_text().strip() == ""
    assert reply_btn.get_attribute("aria-label")
    assert reply_btn.get_attribute("title")
    # Old clipped titles must not re-expand into instructions on the chat card.
    expect(delivered_bar.locator(".bot-task-followup-title")).to_have_text("整理桌面端截图")
    label = "优化附件预览与复制"
    expect(bar.locator(".bot-task-followup-title")).to_have_text(label)
    rail = page.locator("#botTaskPanel .bot-row-title").filter(has_text=label)
    expect(rail).to_be_visible()
    expect(rail).to_have_text(label)
    english = "Fix duplicate invoice charges on retry across offline reconnects"
    long_label = page.locator("#botTaskPanel .bot-row-title").filter(has_text=english)
    expect(long_label).to_be_visible()
    expect(draft_bar.locator(".bot-task-followup-title")).to_have_text(english)
    # The rail clips long titles visually while the preview retains the full text.
    expect(long_label).to_have_css("white-space", "nowrap")
    expect(long_label).to_have_css("text-overflow", "ellipsis")
    expect(long_label).to_have_css("overflow", "hidden")
    assert long_label.evaluate("""el => {
        const row = el.closest('.bot-matter-row');
        const title = el.getBoundingClientRect();
        const proj = row.querySelector('.bot-row-proj');
        return Boolean(proj) && getComputedStyle(proj).display === 'none' && proj.getBoundingClientRect().width === 0
            && el.scrollWidth > el.clientWidth && el.clientWidth > 0
            && title.height <= parseFloat(getComputedStyle(el).lineHeight) + 1
            && title.right <= row.getBoundingClientRect().right;
    }""")
    long_label.hover()
    page.wait_for_timeout(120)
    assert long_label.evaluate("""el => {
        const row = el.closest('.bot-matter-row');
        const title = el.getBoundingClientRect();
        const proj = row.querySelector('.bot-row-proj');
        const projR = proj?.getBoundingClientRect();
        const pin = row.querySelector('.bot-row-pin-btn')?.getBoundingClientRect();
        return Boolean(proj && projR) && getComputedStyle(proj).display !== 'none' && projR.width > 0
            && title.height <= parseFloat(getComputedStyle(el).lineHeight) + 1
            && title.right <= projR.left
            && (!pin || projR.right <= pin.left)
            && projR.right <= row.getBoundingClientRect().right;
    }""")
    expect(page.locator("#apPreviewCard.is-open .ap-tip-card-title")).to_have_text(english)
    page.mouse.move(0, 0)

    for width, height, theme, skin, shot in (
        (1440, 900, "dark", "codex", "task-status-dark"),
        (1440, 900, "light", "auto", "task-status-light"),
        (390, 844, "dark", "codex", "task-status-mobile"),
    ):
        page.set_viewport_size({"width": width, "height": height})
        page.evaluate("([theme, skin]) => { document.activeElement?.blur?.(); applyTheme(theme); applyBubbleSkin(skin); render(); }", [theme, skin])
        page.wait_for_timeout(220)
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
            clippedTitle: title.scrollWidth > title.clientWidth || title.scrollHeight > title.clientHeight + 1,
            replyWidth: r ? r.width : 0,
            lineBorderWidth: lStyle ? parseFloat(lStyle.borderTopWidth) : 0,
            titleWidth: title.getBoundingClientRect().width,
            barWidth: box.width,
          };
        }""")
        assert layout["inBounds"] and layout["align"] <= 1.5, layout
        assert layout["height"] <= (48 if width < 760 else 40), layout
        assert layout["lineBorderWidth"] >= 0.5, layout
        fb_check = page.evaluate("""([normalId, fbId]) => {
          const n = document.querySelector(`[data-bot-key="followup:${normalId}"] .bot-task-followup-line`);
          const f = document.querySelector(`[data-bot-key="followup:${fbId}"] .bot-task-followup-line.is-fallback`);
          const ico = f?.querySelector('.bot-task-followup-line-ico');
          const ns = n ? getComputedStyle(n) : null;
          const fs = f ? getComputedStyle(f) : null;
          return {
            normalBorder: ns?.borderTopColor || '',
            fbBorder: fs?.borderTopColor || '',
            icoDisplay: ico ? getComputedStyle(ico).display : '',
            dotCount: f ? f.querySelectorAll('.bot-task-followup-line-dot').length : -1,
          };
        }""", [running, delivered])
        assert fb_check["dotCount"] == 0, (theme, skin, fb_check)
        assert fb_check["fbBorder"] == fb_check["normalBorder"], (theme, skin, fb_check)
        rgb = [int(x) for x in re.findall(r"\d+", fb_check["fbBorder"])[:3]]
        assert len(rgb) == 3 and max(rgb) - min(rgb) <= 5, (theme, skin, fb_check["fbBorder"], rgb)
        assert (fb_check["icoDisplay"] == "none") if width < 760 else (fb_check["icoDisplay"] != "none"), (width, fb_check)
        if width >= 760:
            assert 26 <= layout["replyWidth"] <= 36, layout
            assert layout["titleWidth"] >= layout["barWidth"] * 0.52, layout
        assert not layout["clippedTitle"], layout
        if screenshots:
            bar.scroll_into_view_if_needed()
            page.screenshot(path=Path(screenshots) / f"{shot}.png")

    page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
    # Quick follow-up targeting: running task -> queue, delivered task -> direct Round 2 follow-up
    bar.locator(".bot-task-followup-reply").first.click()
    chip = page.locator(".bot-followup-target-chip")
    expect(chip).to_be_visible()
    expect(chip).to_contain_text("执行中")
    expect(bar.locator(".bot-task-followup-reply")).to_have_attribute("aria-pressed", "true")
    expect(page.locator("#agentInput")).to_be_focused()
    if screenshots:
        page.screenshot(path=Path(screenshots) / "task-quick-followup-targeted-dark.png")
    page.keyboard.press("Escape")
    expect(chip).to_have_count(0)
    expect(bar.locator(".bot-task-followup-reply")).to_have_attribute("aria-pressed", "false")

    # A pinned card supplies context only. The same chat endpoint handles both
    # read-only questions and instructions to continue an explicitly selected task.
    posts = []
    page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)

    def send(tid, text, mode):
        model.reset_mock()
        decision = ({"intent": "chat", "answer": "本次只解释排版。"} if mode == "chat" else
                    {"intent": "node_interject", "request": text})
        model.return_value = (json.dumps(decision), "cli-light:codex", "demo")
        page.fill("#agentInput", text)
        with page.expect_response(lambda res: res.url.endswith("/api/agent/chat"), timeout=7500) as response:
            page.locator("#agentInput").press("Enter")
        assert response.value.ok, response.value.status
        payload = response.value.request.post_data_json
        focus = payload["focused_context"]
        assert focus["linked_task_id"] == tid and focus["focus_kind"] == "task"
        assert focus["line"] == payload["line"] == "vmeg-tkp" and type(focus["revision"]) is int
        assert model.call_count == (1 if mode == "chat" else 2)
        if mode != "chat":
            assert json.loads(model.call_args.kwargs["user_text"])["阶段"] == "独立复核"
        context = json.loads(model.call_args_list[0].kwargs["user_text"])
        assert context["聚焦"]["类型"] == "选中任务" and context["当前消息"] == text
        outcome = response.value.json()["followup"]
        assert outcome["mode"] == mode and outcome["task_id"] == tid, outcome
        expect(chip).to_have_count(0, timeout=8000)
        expect(page.locator(".bot-v4-stream-inner")).to_contain_text(text, timeout=8000)
        return payload

    bar.locator(".bot-task-followup-reply").first.click()
    send(running, "只解释一下当前排版，先别改", "chat")
    expect(page.locator(".bot-v4-stream-inner")).to_contain_text("本次只解释排版。")
    with store.read() as db:
        assert not task_queue.list_queue(db, running)

    bar.locator(".bot-task-followup-reply").first.click()
    expect(chip).to_be_visible()
    with page.expect_response(lambda res: res.url.endswith("/api/office/upload")) as upload:
        page.locator("#agentImageFile").set_input_files({
            "name": "sample.txt", "mimeType": "text/plain", "buffer": b"test note",
        })
    assert upload.value.json()["line"] == "vmeg-tkp"
    page.wait_for_function("() => getComposerAttBucket('agent', document.querySelector('#agentInput').dataset.draftScope).items.length === 1")
    steered = send(running, "顺便检查下窄屏截断", "steered")
    with store.read() as db:
        assert not task_queue.list_queue(db, running)
        fb = task_queue.get_steer_feedback(db, running)
        assert fb is not None and fb["state"] == "restarting"
        assert steered["attachment_ids"]
    expect(page.locator(f'[data-bot-key="followup:{running}"] .bot-task-followup-steered').first).to_contain_text("已插队重跑")

    # Explicit /queue on pinned running task enqueues without cancelling
    with store.tx() as db:
        db.execute("UPDATE tasks SET status='running', lease='lease-ui-q' WHERE id=?", (running,))
    page.evaluate("() => refresh()")
    bar.locator(".bot-task-followup-reply").first.click()
    expect(chip).to_be_visible()
    page.locator("#agentInput").fill("/queue 下一轮补做暗色对比")
    with page.expect_response(lambda res: res.url.endswith("/api/task/queue/add")) as q_resp:
        page.locator("#agentInput").press("Enter")
    assert q_resp.value.ok, q_resp.value.status
    expect(chip).to_have_count(0, timeout=8000)
    with store.read() as db:
        items = task_queue.list_queue(db, running)
        assert len(items) == 1 and items[0]["text"] == "下一轮补做暗色对比"
    expect(page.locator(f'[data-bot-key="followup:{running}"] .bot-task-followup-queued').first).to_contain_text("+1 排队")

    delivered_bar.locator(".bot-task-followup-reply").click()
    expect(chip).to_be_visible()
    expect(chip).to_contain_text("整理桌面端截图")
    page.evaluate("""() => setBotConversationExec(document.querySelector('#agentForm').dataset.botExecKey,
            {agent:'codex',params:{model:'chosen-model'}})""")
    sent = send(delivered, "好的，顺便补一份浅色截图", "followup")
    assert sent["focused_context"]["override_params"]["model"] == "chosen-model"
    with store.read() as db:
        assert task_params_map(db)[delivered]["model"] == "chosen-model"
    assert not any(path.endswith(("/api/task/followup", "/api/bot/thread/record-task"))
                   for path in posts), posts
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
    expect(main).to_contain_text("已汇总")
    expect(bar.locator(".bot-task-followup-glyph .bg-st-ico.is-done")).to_be_visible()
    expect(progress).to_have_text("2/2")

    main.click()
    page.wait_for_function("(id) => botState.activeDetail?.matter?.source_fingerprint === 'task:' + id && page === 'bot'", arg=running)
    expect(page.locator("#appTitlebar .bot-v4-top-crumb")).to_have_text(label)
    page.evaluate("() => handleBotCommand('botbacktochat')")
    expect(main).to_be_visible()
    main.press("Enter")
    page.wait_for_function("(id) => botState.activeDetail?.matter?.source_fingerprint === 'task:' + id && page === 'bot'", arg=running)


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_AGENT_MODE": "auto",
        "CODEX_HOME": folder,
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
            title = "优化附件预览与复制：覆盖桌面端、窄屏、长标题截断及键盘访问，确保两种主题下都可用"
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
            line_routing.save_task_routing_decision(db, delivered, {
                "line": "vmeg-tkp",
                "line_name": "vmeg-tkp",
                "level": "low",
                "reason": "未命中明确项目信号，暂按默认归类",
            })
            draft = create_candidate(db, {"line": "personal", "title": "Fix duplicate invoice charges on retry across offline reconnects", "body": "On retry, only charge the invoice once.", "agent": "codex"})
            bot_hub.record_task_in_bot_thread(db, task_id=running, target_line="vmeg-tkp", confirmed=True, user_text="优化会话里的附件预览和复制体验。", store_root=store.root)
            bot_hub.record_task_in_bot_thread(db, task_id=delivered, target_line="vmeg-tkp", confirmed=True, user_text=delivered_full_body, store_root=store.root)
            bot_hub.record_task_in_bot_thread(db, candidate_id=draft, target_line="personal", user_text="After going offline and retrying, the same invoice gets charged twice. Please fix it.", store_root=store.root)
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            matter = secretary_store.find_matter_by_link(db, "task", running)
            secretary_graph.upsert_matter_graph(db, matter["id"], nodes=[
                {"slug": "预览", "status": "done"},
                {"slug": "复制", "status": "waiting"},
            ], replace=True)
            single = create_candidate(db, {"line": "personal", "title": "修复跨设…工作区与右侧浏览器面板联动问题",
                                             "body": "原始输入\n\n结合上文：" + ORIGINAL_TITLE, "agent": "codex"})
            confirm(db, [{"id": single, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (single,))
            bot_hub.record_task_in_bot_thread(db, task_id=single, target_line="personal", confirmed=True, user_text="修复跨设备的工作区联动。", store_root=store.root)
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            single_matter = secretary_store.find_matter_by_link(db, "task", single)["id"]
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-followup-ui"), now() + 1800))

        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with (patch("workbench.server.desktop.owner_browser", return_value=True),
                      patch("workbench.server.wake_workers"), patch.object(
                    providers, "_find_cli_binary", side_effect=lambda exe: "/usr/local/bin/codex" if exe == "codex" else None,
                ), patch("workbench.secretary_pulse.run_cli_light_qa_turn") as model, sync_playwright() as playwright):
                    cdp = os.environ.get("VEECO_TEST_CDP")
                    browser = playwright.chromium.connect_over_cdp(cdp) if cdp else playwright.chromium.launch()
                    context = browser.new_context(viewport={"width": 1440, "height": 900})
                    try:
                        verify(context.new_page(), store, f"http://127.0.0.1:{server.server_port}", running, delivered, draft, single, single_matter, model)
                    finally:
                        context.close()
                        browser.close()
            finally:
                server.shutdown()
    print("Bot follow-up layout, status changes and navigation passed.")


if __name__ == "__main__":
    main()
