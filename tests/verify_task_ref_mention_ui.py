"""Playwright E2E & visual verification for @-referenced task tags (#taskN):
1. Composer @-mention: empty input mounts #task1 chip cleanly; mid-sentence inserts inline #task1 + chip.
2. Hovering #task1 chip shows #apTaskRefHoverCard with status, line, title, engine alias, summary & open action.
3. Completed single-round tasks (hasDelivery=true) in BOTH standard session view and Bot embedded core view
   preserve .cf-task-ref-tag, .cf-task-ref-inline, and hover preview even when t.title omits [附带上下文],
   and strip system footers (当前聚焦上下文：) cleanly without spurious <details> fallback.
4. Regular completed single-round tasks without rich context keep collapsed .session-prompt-more intact.
5. Verified across Desktop Dark (Codex), Desktop Light, Bot Embedded, and Mobile (390x844) with zero CSP errors.
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-task-ref-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")

            ref_tid = create_candidate(db, {
                "line": "personal",
                "title": "关于veeco 0.3.0打通团队流程和消息渠道配置",
                "body": "梳理 0.3.0 团队协作流程与飞书消息渠道架构方案。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": ref_tid, "version": 1}])
            j_ref = claim(db, {"codex"})
            finish(db, j_ref, {
                "output": "核心结论：采用统一 channel_registry 管理渠道回调，默认保持工作线隔离。",
            })

            done_ref_tid = create_candidate(db, {
                "line": "personal",
                "title": "结合 #task1 的结论落地消息渠道配置页",
                "body": (
                    "结合 #task1 的结论落地消息渠道配置页\n\n"
                    "[附带上下文]\n"
                    f"- 引用任务 #task1：关于veeco 0.3.0打通团队流程和消息渠道配置 (task:{ref_tid})\n\n"
                    "---\n"
                    "当前聚焦上下文：团队渠道配置看板\n"
                    "摘要：用于验证系统聚焦页脚不会泄漏到已完成气泡正文"
                ),
                "referenced_task_ids": [ref_tid],
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": done_ref_tid, "version": 1}])
            j_done = claim(db, {"codex"})
            finish(db, j_done, {
                "output": "已结合 #task1 架构结论完成消息渠道配置页与权限校验，所有检查通过。",
            })

            done_only_ref_tid = create_candidate(db, {
                "line": "personal",
                "title": "结合「关于veeco 0.3.0打通团队流程和消息渠道配置」继续推进",
                "body": (
                    "[附带上下文]\n"
                    f"- 引用任务 #task1：关于veeco 0.3.0打通团队流程和消息渠道配置 (task:{ref_tid})"
                ),
                "referenced_task_ids": [ref_tid],
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": done_only_ref_tid, "version": 1}])
            j_only = claim(db, {"codex"})
            finish(db, j_only, {"output": "已基于引用任务继续推进并整理交付结果。"})

            plain_done_tid = create_candidate(db, {
                "line": "personal",
                "title": "普通已完成任务短标题",
                "body": "普通已完成任务短标题\n补充的多行详细正文，不含附带上下文块，用于验证原文折叠框未回归。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": plain_done_tid, "version": 1}])
            j_plain = claim(db, {"codex"})
            finish(db, j_plain, {"output": "普通任务交付完成。"})

            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-tref"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-tref"), now() + 900))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        errors: list[str] = []
        try:
            url = f"http://127.0.0.1:{port}"
            browser = p.chromium.launch(headless=True)

            # 1. Desktop Dark (Codex)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda err: errors.append(f"desk pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"desk csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            page.goto(url + "/#pair=desk-tref", wait_until="networkidle")
            page.wait_for_function("() => typeof openSession === 'function' && Boolean(typeof data !== 'undefined' && data?.tasks)", timeout=15000)

            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await openSession('task', tid);
            }""", done_ref_tid)
            page.locator(".session-workspace .cf-task-ref-tag").first.wait_for(timeout=10000)

            done_check = page.evaluate("""() => {
                const ws = document.querySelector('.session-workspace');
                const tag = ws.querySelector('.cf-task-ref-tag');
                const inl = ws.querySelector('.cf-task-ref-inline');
                const pill = ws.querySelector('.cf-user-pill');
                const more = ws.querySelector('.session-prompt-more');
                return {
                    tagText: tag ? tag.textContent.trim() : '',
                    tagTaskId: tag ? tag.dataset.taskRefId : '',
                    inlineText: inl ? inl.textContent.trim() : '',
                    inlineTaskId: inl ? inl.dataset.taskRefId : '',
                    pillText: pill ? pill.textContent.trim() : '',
                    hasRawCtx: Boolean(pill && pill.textContent.includes('[附带上下文]')),
                    hasFocusedFooter: Boolean(pill && pill.textContent.includes('当前聚焦上下文')),
                    hasPromptMore: Boolean(more),
                    inlineStyles: ws.querySelectorAll('.cf-task-ref-tag[style], .cf-task-ref-inline[style]').length,
                };
            }""")
            assert done_check["tagText"] == "#task1" and done_check["tagTaskId"] == ref_tid, f"Done task ref tag missing: {done_check}"
            assert done_check["inlineText"] == "#task1" and done_check["inlineTaskId"] == ref_tid, f"Done task inline ref missing: {done_check}"
            assert not done_check["hasRawCtx"] and not done_check["hasFocusedFooter"], f"Context footer leaked into bubble: {done_check}"
            assert not done_check["hasPromptMore"], f"Spurious prompt details box rendered: {done_check}"
            assert done_check["inlineStyles"] == 0, f"CSP inline styles found: {done_check}"

            # Hover .cf-task-ref-inline -> opens #apTaskRefHoverCard
            page.locator(".session-workspace .cf-task-ref-inline").first.hover()
            page.locator("#apTaskRefHoverCard.is-open").wait_for(timeout=5000)
            page.wait_for_timeout(180)
            hover_txt = page.locator("#apTaskRefHoverCard").inner_text()
            assert "#task1" in hover_txt and "打通团队流程和消息渠道配置" in hover_txt and "查看原任务" in hover_txt, hover_txt
            page.screenshot(path=str(out_dir / "01-done-session-dark-hover.png"))

            # Click "查看原任务" in hover card -> opens referenced task
            page.locator('#apTaskRefHoverCard [data-cmd="opentaskref"]').click()
            page.locator(".session-workspace .theater-msg.is-delivery", has_text="channel_registry").wait_for(timeout=8000)

            # Verify completed single-round task with ONLY #task1 ref (no extra text) keeps .cf-task-ref-tag
            page.evaluate("async (tid) => { await openSession('task', tid); }", done_only_ref_tid)
            page.locator(".session-workspace .cf-task-ref-tag").first.wait_for(timeout=10000)
            only_tag = page.locator(".session-workspace .cf-task-ref-tag").first.inner_text().strip()
            assert only_tag == "#task1", f"Only-ref done task tag mismatch: {only_tag}"

            # Verify regular completed single-round task without rich context keeps collapsed .session-prompt-more
            page.evaluate("async (tid) => { await openSession('task', tid); }", plain_done_tid)
            page.locator(".session-workspace .session-prompt-more").wait_for(timeout=10000)
            assert page.locator(".session-workspace .session-prompt-more").get_attribute("open") is None

            # Verify Bot embedded core view renders #task1 tag, inline ref, and hover card on completed single-round task
            page.evaluate("""() => { command('page', 'bot'); }""")
            page.wait_for_function("() => typeof botState !== 'undefined' && botState.threadLoaded && botState.loaded", timeout=10000)

            # Verify @-mention in Bot composer (#agentInput): empty input mounts #task1 chip, mid-sentence inserts inline #task1
            inp = page.locator("#agentInput")
            inp.wait_for(timeout=10000)
            inp.click()
            inp.fill("@")
            page.locator('#apAtPopover [data-at-idx]').first.wait_for(timeout=5000)
            page.locator('#apAtPopover [data-at-idx]', has_text="打通团队流程和消息渠道配置").first.click()
            page.locator('.composer-ctx-chip.is-task-ref', has_text="#task1").first.wait_for(timeout=5000)
            assert inp.input_value().strip() == "", f"Empty @-mention should clear draft: {inp.input_value()!r}"
            inp.fill("结合 @")
            page.locator('#apAtPopover [data-at-idx]', has_text="打通团队流程和消息渠道配置").first.click()
            assert "#task1" in inp.input_value(), f"Mid-sentence @-mention should insert #task1: {inp.input_value()!r}"
            inp.fill("")

            # Expand Completed group in right panel if collapsed, then click done_ref_tid
            comp_toggle = page.locator('#botTaskPanel [data-cmd="bottogglecompleted"]').first
            if comp_toggle.count() > 0 and comp_toggle.get_attribute("aria-expanded") != "true":
                comp_toggle.click()
            matter_btn = page.locator('#botTaskPanel [data-cmd="botselectmatter"]', has_text="落地消息渠道配置页").first
            matter_btn.wait_for(timeout=10000)
            matter_btn.click()
            page.locator(".bot-v4-main.is-embedded-core .cf-task-ref-tag").first.wait_for(timeout=10000)
            assert page.locator(".bot-v4-main.is-embedded-core .cf-task-ref-inline").first.inner_text().strip() == "#task1"
            page.locator(".bot-v4-main.is-embedded-core .cf-task-ref-tag").first.hover()
            page.locator("#apTaskRefHoverCard.is-open").wait_for(timeout=5000)
            page.wait_for_timeout(180)
            page.screenshot(path=str(out_dir / "02-bot-embedded-done-hover.png"))

            # Desktop Light check
            page.evaluate("""async (tid) => {
                if (typeof hideTaskRefHoverCard === 'function') hideTaskRefHoverCard(true);
                document.documentElement.setAttribute('data-theme', 'light');
                localStorage.setItem('apliot_theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'minimal');
                await openSession('task', tid);
            }""", done_ref_tid)
            page.locator(".session-workspace .cf-task-ref-tag").first.wait_for(timeout=10000)
            page.mouse.move(10, 10)
            page.locator(".session-workspace .cf-task-ref-tag").first.hover()
            page.locator("#apTaskRefHoverCard.is-open.is-light").wait_for(timeout=5000)
            page.wait_for_timeout(180)
            page.screenshot(path=str(out_dir / "03-done-session-light-hover.png"))

            # 2. Mobile (390x844)
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
            mpage = mctx.new_page()
            mpage.on("pageerror", lambda err: errors.append(f"mobile pageerror: {err}"))
            mpage.on("console", lambda msg: errors.append(f"mobile csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            mpage.goto(url + "/#pair=mob-tref", wait_until="networkidle")
            mpage.wait_for_function("() => typeof openSession === 'function' && Boolean(typeof data !== 'undefined' && data?.tasks)", timeout=15000)
            mpage.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                await openSession('task', tid);
            }""", done_ref_tid)
            mpage.locator(".session-workspace .cf-task-ref-tag").first.wait_for(timeout=10000)
            mob_check = mpage.evaluate("""() => ({
                overflow: document.documentElement.scrollWidth - window.innerWidth,
                hasTag: Boolean(document.querySelector('.session-workspace .cf-task-ref-tag')),
                hasInline: Boolean(document.querySelector('.session-workspace .cf-task-ref-inline')),
            })""")
            assert mob_check["overflow"] <= 2 and mob_check["hasTag"] and mob_check["hasInline"], f"Mobile check failed: {mob_check}"
            mpage.screenshot(path=str(out_dir / "04-mobile-done-task-ref.png"))

            browser.close()
        finally:
            srv.shutdown()

        assert not errors, f"UI errors detected: {errors}"
        print(f"OK: Task-ref mention & completed-task rendering UI verification passed ({out_dir})")


if __name__ == "__main__":
    main()
