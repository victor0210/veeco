"""Verify inline pending candidate confirmation in Bot chat stream across themes and 390x844 mobile."""

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, providers, secretary_prep
from workbench.server import handler
from workbench.store import Store, create_candidate, digest, now


def seed(store: Store) -> dict[str, str]:
    stamp = now()
    with store.tx() as db:
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("inline-cand-ui"), stamp + 900))
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("inline-cand-mob"), stamp + 900))
        db.execute("INSERT INTO meta VALUES(?,?)", ("onboarding:state", json.dumps({"completed": True, "dismissed": True})))
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        db.executemany(
            "INSERT INTO lines(id,name) VALUES(?,?)",
            [
                ("demo-veeco", "veeco"),
                ("demo-other", "vmeg-tkp"),
            ],
        )
        tid = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]

        cid_inline = create_candidate(
            db,
            {
                "line": "demo-other",
                "title": "在右侧任务面板「任务」Tab 旁增加活跃任务数量角标",
                "body": "在右侧任务面板顶部「任务」Tab 旁补充活跃任务数量角标，复用 .bgt-rail-tab-cnt 样式。",
                "flow": "build",
                "agent": "codex",
            },
            source="Agent 起草",
            external="agent-u_inline_1",
        )
        cid_detail = create_candidate(
            db,
            {
                "line": "demo-veeco",
                "title": "调整会话列表空状态间距与提示文案",
                "body": "微调空状态间距。",
                "flow": "build",
                "agent": "codex",
            },
            source="Agent 起草",
            external="agent-u_inline_2",
        )
        cid_mobile = create_candidate(
            db,
            {
                "line": "demo-veeco",
                "title": "移动端测试长标题折叠截断与一行内确认启动按钮自适应布局不挤压标题",
                "body": "测试 390x844 窄屏换行布局。",
                "flow": "build",
                "agent": "codex",
            },
            source="Agent 起草",
            external="agent-u_inline_3",
        )

        msgs = [
            ("u_inline_1", "user", "这里有任务的时候要不要也加一个数字？", "[]", stamp - 90),
            ("a_inline_1", "assistant", "已在「vmeg-tkp」起草任务，请核对范围后确认启动。", json.dumps([{"kind": "candidate", "id": cid_inline}]), stamp - 85),
            ("u_inline_2", "user", "顺便起草一个空状态间距任务", "[]", stamp - 50),
            ("a_inline_2", "assistant", "已在「veeco」起草任务，请核对范围后确认启动。", json.dumps([{"kind": "candidate", "id": cid_detail}]), stamp - 45),
            ("u_inline_3", "user", "移动端也检查一下长标题卡片", "[]", stamp - 20),
            ("a_inline_3", "assistant", "已在「veeco」起草任务，请核对范围后确认启动。", json.dumps([{"kind": "candidate", "id": cid_mobile}]), stamp - 15),
        ]
        for mid, role, content, cards_json, created_ts in msgs:
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (mid, tid, role, content, "codex-cli" if role == "assistant" else "", "demo" if role == "assistant" else "", "[]", cards_json, created_ts),
            )
        db.execute(
            "INSERT INTO secretary_turns(question,reply,bot,owner,line,binding,intent,result,calls,elapsed_ms,created) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            ("u_inline_1", "a_inline_1", "master", "", "demo-other", "", "execute", "ok", 1, 120, stamp - 85),
        )
        secretary_prep.sync_matters_from_sources(db, store_root=store.root)
    return {"cid_inline": cid_inline, "cid_detail": cid_detail, "cid_mobile": cid_mobile}


def check_confirm_hover(page, card, out, theme):
    button = card.locator('[data-cmd="botinlineconfirmcand"]')
    page.mouse.move(1, 1)
    colors = "(el) => [getComputedStyle(el).backgroundColor, getComputedStyle(el).color]"
    before = button.evaluate(colors)
    button.hover()
    card.screenshot(path=str(out / f"hover-{theme}.png"), animations="disabled")
    after = button.evaluate(colors)
    assert button.evaluate("el => el.matches(':hover')"), theme
    assert before == after and after[0] != after[1], (theme, before, after)
    page.mouse.move(1, 1)
    button.focus()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Tab")
    expect(button).to_be_focused()
    assert button.evaluate("el => el.matches(':focus-visible')")
    assert button.evaluate(colors) == before
    button.blur()
    return after


def verify() -> None:
    out = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-inline-draft-confirm-ui"))
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-inline-cand-") as folder, patch.dict(
        os.environ,
        {
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        },
    ), sync_playwright() as playwright:
        store = Store(folder)
        seeded = seed(store)
        cid_inline = seeded["cid_inline"]
        cid_detail = seeded["cid_detail"]

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}"
        browser = playwright.chromium.launch(headless=True)
        try:
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            console_errs: list[str] = []
            page_errs: list[str] = []
            page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errs.append(str(e)))

            page.goto(url, wait_until="domcontentloaded")
            resp = page.request.post(f"{url}/api/pair", data={"code": "inline-cand-ui", "device": "verify-inline-cand"})
            assert resp.ok, resp.status
            page.reload(wait_until="domcontentloaded")
            page.wait_for_function("() => Boolean(data)")
            console_errs.clear()
            page_errs.clear()

            page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
            page.wait_for_function("() => typeof botState !== 'undefined' && botState.threadLoaded && botState.loaded")

            # Strict CSP & zero bare <select> audit
            csp_check = page.evaluate("""() => {
                const rawSelects = Array.from(document.querySelectorAll('select')).filter(
                    s => !s.classList.contains('sr-only') && !s.closest('.is-custom-picker') && s.offsetParent !== null
                ).length;
                const inlineStyles = document.querySelectorAll('.bot-task-followup [style]').length;
                return { rawSelects, inlineStyles };
            }""")
            assert csp_check["rawSelects"] == 0, csp_check
            assert csp_check["inlineStyles"] == 0, csp_check

            card = page.locator(f'.bot-task-followup[data-bot-key="followup:{cid_inline}"]')
            expect(card).to_be_visible()
            assert card.get_attribute("data-status") == "candidate"
            confirm_btn = card.locator('[data-cmd="botinlineconfirmcand"]')
            expect(confirm_btn).to_be_visible()
            expect(confirm_btn).to_have_text("确认启动")

            rail_matters_cnt = page.locator('#botTaskPanel .bgt-rail-tab[data-key="matters"] .bgt-rail-tab-cnt')
            expect(rail_matters_cnt).to_have_text("3")

            page.screenshot(path=str(out / "01-dark-pending-inline-card.png"), animations="disabled")
            dark_colors = check_confirm_hover(page, card, out, "dark")

            # Reassign project inline via picker (demo-other -> demo-veeco) BEFORE confirming,
            # verifying live candidate version sync avoids 409 conflict.
            line_btn = card.locator('[data-cmd="botreassignlinepicker"]')
            line_btn.click()
            pop = page.locator("#apPopover")
            expect(pop).to_be_visible()
            pop.locator('.ap-popover-opt[data-value="demo-veeco"]').click()
            page.wait_for_function(
                f"() => (data?.candidates || []).some(c => c.id === '{cid_inline}' && c.line === 'demo-veeco')"
            )

            # Click inline '确认启动' right in chat stream -> MUST stay in chat & transform card in place!
            confirm_btn.click()
            page.wait_for_function(
                f"() => (data?.tasks || []).some(t => t.id === '{cid_inline}') && !(data?.candidates || []).some(c => c.id === '{cid_inline}')"
            )
            expect(card).to_have_attribute("data-status", "queued")
            assert card.locator('[data-cmd="botinlineconfirmcand"]').count() == 0
            expect(card.locator('[data-cmd="botquickfollowup"]')).to_be_visible()
            parent_bubble = page.locator('.bot-chat-msg').filter(has=card)
            expect(parent_bubble).to_contain_text("已在「veeco」确认任务并加入执行队列。")
            right_mode = page.evaluate("() => botState.rightMode")
            assert right_mode == "chat", f"Expected to remain in chat view, got {right_mode}"
            expect(rail_matters_cnt).to_have_text("3")

            page.screenshot(path=str(out / "02-dark-inline-confirmed-in-place.png"), animations="disabled")

            # Light theme check on remaining pending card
            page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render({ quietPoll: true, suppressChatAutoFollow: true }); }")
            page.wait_for_timeout(220)
            detail_card = page.locator(f'.bot-task-followup[data-bot-key="followup:{cid_detail}"]')
            expect(detail_card.locator('[data-cmd="botinlineconfirmcand"]')).to_be_visible()
            page.screenshot(path=str(out / "03-light-pending-inline-card.png"), animations="disabled")
            light_colors = check_confirm_hover(page, detail_card, out, "light")
            assert light_colors != dark_colors, "Light theme must not keep the Codex dark skin"

            # Clicking main body on another pending candidate still opens .bot-draft-stage
            detail_card.locator(".bot-task-followup-main").click()
            expect(page.locator(".bot-draft-stage")).to_be_visible()
            page.evaluate("() => { botState.rightMode = 'chat'; botState.selectedTaskId = ''; botState.selectedMatterId = ''; render(); }")

            # Mobile 390x844 layout & horizontal overflow audit
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            mob_page = mob_ctx.new_page()
            mob_page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
            mob_page.on("pageerror", lambda e: page_errs.append(str(e)))
            mob_page.goto(url, wait_until="domcontentloaded")
            m_resp = mob_page.request.post(f"{url}/api/pair", data={"code": "inline-cand-mob", "device": "verify-inline-mob"})
            assert m_resp.ok, m_resp.status
            mob_page.reload(wait_until="domcontentloaded")
            mob_page.wait_for_function("() => Boolean(data)")
            console_errs.clear()
            page_errs.clear()
            mob_page.evaluate("() => { applyTheme('dark'); command('page', 'bot'); }")
            mob_page.wait_for_function("() => typeof botState !== 'undefined' && botState.threadLoaded")

            mob_card = mob_page.locator(f'.bot-task-followup[data-bot-key="followup:{seeded["cid_mobile"]}"]')
            expect(mob_card).to_be_visible()
            expect(mob_card.locator('[data-cmd="botinlineconfirmcand"]')).to_be_visible()
            mob_metrics = mob_page.evaluate("""(cid) => {
                const docOverflow = document.documentElement.scrollWidth - window.innerWidth;
                const el = document.querySelector(`.bot-task-followup[data-bot-key="followup:${cid}"]`);
                const rect = el ? el.getBoundingClientRect() : null;
                const main = el ? el.querySelector('.bot-task-followup-main')?.getBoundingClientRect() : null;
                const btn = el ? el.querySelector('.bot-task-followup-confirm')?.getBoundingClientRect() : null;
                return {
                    docOverflow,
                    cardRightOverflow: rect ? rect.right - window.innerWidth : -1,
                    titleWidth: main ? main.width : 0,
                    btnVisible: Boolean(btn && btn.width >= 50 && btn.height >= 26),
                    wrappedTwoRows: Boolean(main && btn && btn.top >= main.bottom - 2),
                };
            }""", seeded["cid_mobile"])
            assert mob_metrics["docOverflow"] <= 0, mob_metrics
            assert mob_metrics["cardRightOverflow"] <= 0, mob_metrics
            assert mob_metrics["titleWidth"] >= 200, mob_metrics
            assert mob_metrics["btnVisible"], mob_metrics
            assert mob_metrics["wrappedTwoRows"], mob_metrics

            mob_page.screenshot(path=str(out / "04-mobile-390x844-inline-card.png"), animations="disabled")
            mob_ctx.close()

            assert not console_errs, console_errs
            assert not page_errs, page_errs
        finally:
            browser.close()
            httpd.shutdown()


if __name__ == "__main__":
    verify()
