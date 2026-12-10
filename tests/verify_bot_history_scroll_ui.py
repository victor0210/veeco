"""Playwright E2E & visual verification for scrolling up into historical Bot sessions after starting a new session."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workbench import bot_group, bot_hub, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, uid

OUT_DIR = Path(
    os.environ.get(
        "VEECO_BOT_HISTORY_SHOTS",
        os.environ.get("APLIOT_TASK_WORKSPACE", "/tmp/veeco-bot-history-shots"),
    )
)
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "bot-hist-ui", "device": "pw-bot-hist"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _add_msg(db, thread_id: str, role: str, content: str, created: int) -> None:
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid(), thread_id, role, content, "direct" if role == "assistant" else "", "gemini" if role == "assistant" else "", "[]", "[]", created),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (created, thread_id))


def _seed_store(store: Store) -> tuple[str, str]:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-hist-ui"), now() + 3600))
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")

        ts0 = now() - 7200
        # Historical master session 1 (older, 16 messages)
        th1 = bot_hub.new_bot_thread(db, store_root=store.root)
        for i in range(1, 9):
            _add_msg(db, str(th1["id"]), "user", f"更早会话提问 #{i}：检查历史滚动分页衔接是否完整", ts0 + i * 30)
            _add_msg(
                db,
                str(th1["id"]),
                "assistant",
                f"更早会话回复 #{i}：已记录第 {i} 轮排查结果，供后续上滑回看完整上下文。",
                ts0 + i * 30 + 10,
            )

        # Historical master session 2 (recent previous session, 12 messages)
        th2 = bot_hub.new_bot_thread(db, store_root=store.root)
        for i in range(1, 7):
            _add_msg(db, str(th2["id"]), "user", f"上一会话提问 #{i}：梳理 Veeco 快捷键与状态栏体验", ts0 + 2000 + i * 30)
            _add_msg(
                db,
                str(th2["id"]),
                "assistant",
                f"上一会话回复 #{i}：已安排第 {i} 项优化并同步到右侧事项流。",
                ts0 + 2000 + i * 30 + 10,
            )

        # Active master session (current thread with 2 messages, like user's screenshot)
        th3 = bot_hub.new_bot_thread(db, store_root=store.root)
        _add_msg(db, str(th3["id"]), "user", "1. 加一个快捷键：command + n开启新会话；2. inbox高亮的时候再醒目一点", ts0 + 5000)
        _add_msg(
            db,
            str(th3["id"]),
            "assistant",
            "好哒，看截图像是 **veeco** 这边的，我已经帮你安排下去看看啦～ 进度我先帮你盯着，有结果第一时间放到下面。",
            ts0 + 5005,
        )

        # Seed a running task so 2~3s background polls stay active during scroll tests
        rtid = create_candidate(
            db,
            {
                "line": "veeco",
                "title": "验证新会话上滑查看历史会话",
                "body": "后台运行中的任务，触发 2~3 秒轮询刷新。",
                "flow": "quick",
                "criteria": "上滑历史会话不回弹",
                "agent": "codex",
                "target": "",
            },
        )
        confirm(db, [{"id": rtid, "version": 1}])
        db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts0 + 5010, rtid))

        # Seed sub-bot (Tiki) with a message, then rename to Tiki Pro
        sub = bot_group.create_member(
            db,
            {"name": "Tiki", "shape": "cloud", "color": "green", "line": "veeco", "ctx_mode": "rw", "role": "专项助手"},
            store_root=store.root,
        )
        sub_tid = str(sub["thread_id"])
        _add_msg(db, sub_tid, "user", "Tiki 历史对话：帮我核对昨晚发版脚本", ts0 + 3000)
        _add_msg(db, sub_tid, "assistant", "Tiki 历史回复：昨晚发版脚本已核对通过。", ts0 + 3005)
        db.execute("DELETE FROM meta WHERE key=?", (bot_hub.BOT_THREAD_OWNER_META_PREFIX + sub_tid,))
        bot_group.update_member(db, str(sub["id"]), {"name": "Tiki Pro"}, store_root=store.root)

        return str(th3["id"]), str(sub["id"])


def run_verify() -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []

    with tempfile.TemporaryDirectory(prefix="veeco-bot-hist-ui-") as td, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(td, "skills-home"),
            "NO_PROXY": "127.0.0.1,localhost",
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
        store = Store(Path(td))
        initial_tid, sub_id = _seed_store(store)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            cname, cval = _pair_cookie(base)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    # 1. Desktop Dark verification
                    ctx = browser.new_context(viewport={"width": 1380, "height": 860}, device_scale_factor=2)
                    ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                    page = ctx.new_page()
                    page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                    page.on("pageerror", lambda e: page_errors.append(str(e)))

                    page.goto(f"{base}/#bot", wait_until="networkidle")
                    page.wait_for_selector('.bot-v4-stream-scroll[data-chat-scroll="1"]', timeout=10000)
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")
                    page.wait_for_function(
                        "() => document.querySelectorAll('.bot-chat-msg.is-history-msg').length >= 12 && document.querySelectorAll('.bot-session-divider.is-current').length === 1",
                        timeout=10000,
                    )
                    page.wait_for_timeout(300)

                    # 1a. Verify reload on a short new session already auto-hydrated historical sessions above
                    #     with current divider tucked tightly under header and ZERO history peeking out by default
                    m0 = page.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        const scRect = sc.getBoundingClientRect();
                        const curDiv = document.querySelector('.bot-session-divider.is-current');
                        const curDivRect = curDiv ? curDiv.getBoundingClientRect() : null;
                        const histNodes = Array.from(document.querySelectorAll('.bot-chat-msg.is-history-msg'));
                        const lastHistBottom = histNodes.length ? histNodes[histNodes.length - 1].getBoundingClientRect().bottom : -9999;
                        return {
                            scrollHeight: sc.scrollHeight,
                            clientHeight: sc.clientHeight,
                            scrollTop: sc.scrollTop,
                            dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                            histMsgs: histNodes.length,
                            hasMoreBtn: Boolean(document.querySelector('.bot-history-more-btn')),
                            dividerTopGap: curDivRect ? Math.round((curDivRect.top - scRect.top) * 10) / 10 : null,
                            lastHistLeakPx: Math.round((lastHistBottom - scRect.top) * 10) / 10,
                            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                            bareSelects: Array.from(document.querySelectorAll('select')).filter(s => !s.classList.contains('sr-only') && !s.closest('.ap-picker, .is-custom-picker')).length,
                        };
                    }""")
                    assert m0["scrollHeight"] > m0["clientHeight"] + 300, f"History not scrollable above short session: {m0}"
                    assert m0["dist"] <= 48, f"Did not start pinned at bottom: {m0}"
                    assert m0["hasMoreBtn"], f"Expected load-more button for older session 1: {m0}"
                    assert m0["dividerTopGap"] is not None and 6 <= m0["dividerTopGap"] <= 16, f"Short session divider should sit snug under header: {m0}"
                    assert m0["lastHistLeakPx"] <= -2, f"Historical messages must NOT leak above divider by default: {m0}"
                    assert m0["overflow"] <= 1 and m0["bareSelects"] == 0, f"Layout/select violation: {m0}"

                    # 1b. Click '+' (new session) -> creates fresh empty session while keeping previous sessions scrollable above
                    page.locator(".bot-v4-newchat").click()
                    page.wait_for_function(
                        "prevId => botState.thread && botState.thread.id !== prevId && (botState.thread.messages || []).length === 0",
                        arg=initial_tid,
                        timeout=8000,
                    )
                    page.wait_for_timeout(350)
                    m_new = page.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        const scRect = sc.getBoundingClientRect();
                        const curDiv = document.querySelector('.bot-session-divider.is-current');
                        const curDivRect = curDiv ? curDiv.getBoundingClientRect() : null;
                        const histNodes = Array.from(document.querySelectorAll('.bot-chat-msg.is-history-msg'));
                        const lastHistBottom = histNodes.length ? histNodes[histNodes.length - 1].getBoundingClientRect().bottom : -9999;
                        return {
                            scrollHeight: sc.scrollHeight,
                            clientHeight: sc.clientHeight,
                            scrollTop: sc.scrollTop,
                            histMsgs: histNodes.length,
                            dividerText: (curDiv?.innerText || '').trim(),
                            dividerTopGap: curDivRect ? Math.round((curDivRect.top - scRect.top) * 10) / 10 : null,
                            lastHistLeakPx: Math.round((lastHistBottom - scRect.top) * 10) / 10,
                        };
                    }""")
                    assert m_new["scrollHeight"] > m_new["clientHeight"] + 300, f"Fresh new session cannot scroll up: {m_new}"
                    assert m_new["scrollTop"] > 200, f"Fresh new session should start below history: {m_new}"
                    assert m_new["histMsgs"] >= 14, f"Previous session messages must remain in history: {m_new}"
                    assert "上滑查看历史" in m_new["dividerText"], f"Expected scroll hint in fresh divider: {m_new}"
                    assert m_new["dividerTopGap"] is not None and 6 <= m_new["dividerTopGap"] <= 16, f"Fresh divider not snug under header: {m_new}"
                    assert m_new["lastHistLeakPx"] <= -2, f"History leaked into fresh new session viewport: {m_new}"
                    page.screenshot(path=str(OUT_DIR / "bot-history-new-session-dark.png"))

                    # 1c. Scroll up via mouse wheel into historical messages and verify background poll does NOT snap back
                    box = page.locator('.bot-v4-stream-scroll[data-chat-scroll="1"]').bounding_box()
                    assert box is not None
                    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    for _ in range(6):
                        page.mouse.wheel(0, -360)
                        page.wait_for_timeout(90)
                    page.wait_for_timeout(250)
                    up_top = page.evaluate("() => document.querySelector('.bot-v4-stream-scroll[data-chat-scroll=\"1\"]').scrollTop")
                    assert up_top < m_new["scrollTop"] - 300, f"Wheel up did not move scrollTop: {up_top} vs {m_new['scrollTop']}"
                    page.screenshot(path=str(OUT_DIR / "bot-history-scrolled-up-dark.png"))

                    # Trigger background polls and verify reading position stays stable
                    page.evaluate("""() => {
                        if (typeof refresh === 'function') refresh(true);
                        if (typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { quiet: true });
                    }""")
                    page.wait_for_timeout(600)
                    after_poll_top = page.evaluate("() => document.querySelector('.bot-v4-stream-scroll[data-chat-scroll=\"1\"]').scrollTop")
                    assert abs(after_poll_top - up_top) <= 6, f"Poll snapped reading position: before={up_top}, after={after_poll_top}"

                    # 1d. Scroll all the way to top & click '↑ 加载更早会话' (or auto-load) -> loads remaining older messages & stays away from bottom
                    page.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        sc.scrollTop = 0;
                        sc.dispatchEvent(new Event('scroll'));
                    }""")
                    page.wait_for_function(
                        "() => document.body.innerText.includes('更早会话提问 #1')",
                        timeout=8000,
                    )
                    page.wait_for_timeout(350)
                    after_older = page.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        return {
                            scrollTop: sc.scrollTop,
                            dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                            endText: (document.querySelector('.bot-history-top')?.innerText || '').trim(),
                            userScrolledUp: Boolean(_chatUserScrolledUp),
                        };
                    }""")
                    assert after_older["dist"] > 200, f"Loading older history snapped back to bottom: {after_older}"
                    assert after_older["userScrolledUp"], f"_chatUserScrolledUp should stay true after loading older history: {after_older}"
                    assert "已显示全部历史会话" in after_older["endText"], f"Expected end marker after loading all history: {after_older}"

                    # 1e. Switch to renamed sub-bot (Tiki Pro), start new session -> old history stays scrollable & isolated
                    page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{sub_id}"]').click()
                    page.wait_for_function("sid => botState.activeBotId === sid", arg=sub_id, timeout=8000)
                    page.wait_for_function("() => document.body.innerText.includes('Tiki 历史对话')", timeout=8000)
                    sub_prev_tid = page.evaluate("() => String(botState.thread?.id || '')")
                    page.locator(".bot-v4-newchat").click()
                    page.wait_for_function(
                        "prevId => botState.thread && botState.thread.id !== prevId",
                        arg=sub_prev_tid,
                        timeout=8000,
                    )
                    page.wait_for_timeout(300)
                    # Reload page and re-select sub-bot to confirm server-side persistence after rename
                    page.reload(wait_until="networkidle")
                    page.wait_for_selector(f'.bot-group-rail .bot-avatar-btn[data-key="{sub_id}"]', timeout=10000)
                    page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{sub_id}"]').click()
                    page.wait_for_function(
                        "() => document.body.innerText.includes('Tiki 历史对话') && !document.body.innerText.includes('上一会话提问')",
                        timeout=10000,
                    )

                    # 2. Light theme visual screenshot (new session default + scrolled up across divider)
                    page.locator('.bot-group-rail .bot-avatar-btn[data-key="master"]').click()
                    page.wait_for_function("() => botState.activeBotId === 'master'", timeout=8000)
                    page.wait_for_function("() => document.querySelectorAll('.bot-chat-msg.is-history-msg').length >= 10", timeout=8000)
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); }")
                    page.wait_for_timeout(250)
                    page.screenshot(path=str(OUT_DIR / "bot-history-new-session-light.png"))
                    page.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        const curDiv = document.querySelector('.bot-session-divider.is-current');
                        if (sc && curDiv) {
                            sc.scrollTop = Math.max(0, curDiv.offsetTop - 260);
                            sc.dispatchEvent(new Event('scroll'));
                        }
                    }""")
                    page.wait_for_timeout(200)
                    page.screenshot(path=str(OUT_DIR / "bot-history-scrolled-up-light.png"))
                    ctx.close()

                    # 3. Mobile 390x844 Dark verification
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                    mpage = mctx.new_page()
                    mpage.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                    mpage.on("pageerror", lambda e: page_errors.append(str(e)))
                    mpage.goto(f"{base}/", wait_until="networkidle")
                    mpage.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); if (typeof command === 'function') command('page', 'bot'); }")
                    mpage.wait_for_selector('.bot-v4-stream-scroll[data-chat-scroll="1"]', timeout=10000)
                    mpage.wait_for_function("() => document.querySelectorAll('.bot-chat-msg.is-history-msg').length >= 10", timeout=10000)
                    mpage.wait_for_timeout(250)
                    m_mob = mpage.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        const scRect = sc.getBoundingClientRect();
                        const curDiv = document.querySelector('.bot-session-divider.is-current');
                        const curDivRect = curDiv ? curDiv.getBoundingClientRect() : null;
                        const histNodes = Array.from(document.querySelectorAll('.bot-chat-msg.is-history-msg'));
                        const lastHistBottom = histNodes.length ? histNodes[histNodes.length - 1].getBoundingClientRect().bottom : -9999;
                        return {
                            dividerTopGap: curDivRect ? Math.round((curDivRect.top - scRect.top) * 10) / 10 : null,
                            lastHistLeakPx: Math.round((lastHistBottom - scRect.top) * 10) / 10,
                            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                        };
                    }""")
                    assert m_mob["overflow"] <= 1, f"Mobile horizontal overflow: {m_mob}"
                    assert m_mob["dividerTopGap"] is not None and 6 <= m_mob["dividerTopGap"] <= 16, f"Mobile divider not snug under header: {m_mob}"
                    assert m_mob["lastHistLeakPx"] <= -2, f"Mobile history leaked into new session viewport: {m_mob}"
                    mpage.screenshot(path=str(OUT_DIR / "bot-history-mobile-new-dark.png"))
                    mpage.evaluate("""() => {
                        const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                        const curDiv = document.querySelector('.bot-session-divider.is-current');
                        if (sc && curDiv) {
                            sc.scrollTop = Math.max(0, curDiv.offsetTop - 220);
                            sc.dispatchEvent(new Event('scroll'));
                        }
                    }""")
                    mpage.wait_for_timeout(200)
                    mpage.screenshot(path=str(OUT_DIR / "bot-history-mobile-dark.png"))
                    mctx.close()
                finally:
                    browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    assert not console_errors, f"Console errors: {console_errors}"
    assert not page_errors, f"Page errors: {page_errors}"
    print(f"OK: Bot continuous history scroll verified across Dark/Light/Mobile (shots in {OUT_DIR})")


if __name__ == "__main__":
    run_verify()
