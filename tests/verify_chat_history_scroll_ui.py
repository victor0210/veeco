"""Playwright verification: scrolling up to read chat history must not auto-jump to bottom on polls."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import bot_hub, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, uid


def _pair_cookie(base: str, code: str) -> tuple[str, str]:
    req = Request(
        f"{base}/api/pair",
        data=json.dumps({"code": code, "device": "pw-chat-scroll"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _seed_store(store: Store) -> tuple[str, str, str]:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("scroll-code"), now() + 3600))

        # 1. Seed Bot thread with long message history
        bot_th = bot_hub.ensure_bot_thread(db, store_root=Path(store.root))
        bot_tid = str(bot_th["id"])
        ts0 = now() - 600
        for i in range(1, 18):
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), bot_tid, "user", f"历史提问 #{i}：帮我检查一下第 {i} 个模块的滚动与状态同步表现", "", "", "[]", "[]", ts0 + i * 20),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    bot_tid,
                    "assistant",
                    f"历史回复 #{i}：已记录第 {i} 项巡检内容。\n\n- 模块编号：`mod-{i}`\n- 验证状态：通过并保留上下文，供随时上翻回看历史消息。",
                    "direct",
                    "gemini",
                    "[]",
                    "[]",
                    ts0 + i * 20 + 5,
                ),
            )
        db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (ts0 + 400, bot_tid))

        # 2. Seed an active running task so 2s background polling is active (same as screenshot)
        running_tid = create_candidate(
            db,
            {
                "line": "personal",
                "title": "后台运行中的关联任务（触发 2 秒轮询）",
                "body": "模拟对话页有进行中任务时的 2~3 秒静默轮询刷新。",
                "flow": "quick",
                "criteria": "不打断用户查看历史消息",
                "agent": "codex",
                "target": "",
            },
        )
        confirm(db, [{"id": running_tid, "version": 1}])
        db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts0 + 390, running_tid))
        for r in range(1, 10):
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (running_tid, "turn_user", json.dumps({"round": r, "prompt": f"任务追问 #{r}：检查会话流上翻历史时不被轮询或 SSE 重连拉回底部"}, ensure_ascii=False), ts0 + r * 20),
            )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (
                    running_tid,
                    "turn_assistant",
                    json.dumps(
                        {
                            "round": r,
                            "text": f"任务回复 #{r}：已完成第 {r} 轮排查并记录详细上下文。\n\n- 检查项 A：滚动容器保持原位\n- 检查项 B：SSE 重连与任务完成均不覆盖用户上翻意图",
                            "agent": "codex",
                        },
                        ensure_ascii=False,
                    ),
                    ts0 + r * 20 + 6,
                ),
            )

        # 3. Seed a direct Agent thread with long history
        agent_tid = uid()
        db.execute(
            "INSERT INTO agent_threads(id,line,title,model,created,updated) VALUES(?,?,?,?,?,?)",
            (agent_tid, "personal", "直接对话历史滚动验证", "gemini", ts0, ts0 + 400),
        )
        for i in range(1, 18):
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), agent_tid, "user", f"Agent 历史消息 #{i}：确认直接对话页轮询时也不会重置滚动条", "", "", "[]", "[]", ts0 + i * 20),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    agent_tid,
                    "assistant",
                    f"Agent 历史回复 #{i}：收到，这是第 {i} 轮详细说明文本，用于撑开足够的可滚动历史高度。",
                    "direct",
                    "gemini",
                    "[]",
                    "[]",
                    ts0 + i * 20 + 5,
                ),
            )
    return bot_tid, running_tid, agent_tid


def run_check(shot_dir: Path | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-chat-scroll-") as tmp:
        env_patch = {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        }
        with patch.dict(os.environ, env_patch, clear=False), sync_playwright() as p:
            st = Store(tmp)
            bot_tid, running_tid, agent_tid = _seed_store(st)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{server.server_port}"
            try:
                cname, cval = _pair_cookie(base_url, "scroll-code")
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "url": base_url}])
                page = ctx.new_page()
                console_errors: list[str] = []
                page.on("pageerror", lambda err: console_errors.append(str(err)))

                # ── 1. Bot Chat (Vixi) ────────────────────────────────────────
                page.goto(base_url, wait_until="networkidle")
                page.wait_for_selector('.bot-v4-stream-scroll[data-chat-scroll="1"] .bot-chat-msg', timeout=15000)
                page.wait_for_timeout(400)

                init_metrics = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return {
                    scrollTop: sc.scrollTop,
                    scrollHeight: sc.scrollHeight,
                    clientHeight: sc.clientHeight,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert init_metrics["scrollHeight"] > init_metrics["clientHeight"] + 600, f"Bot chat not tall enough: {init_metrics}"
                assert init_metrics["dist"] <= 48, f"Bot chat did not start pinned at bottom: {init_metrics}"

                # Scroll up immediately AFTER scrollChatBottom() WITHOUT a wheel event
                # (simulating scrollbar thumb drag / touch swipe within the 160ms programmatic window)
                drag_top = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  scrollChatBottom();
                  sc.scrollTop = 180;
                  sc.dispatchEvent(new Event('scroll'));
                  return sc.scrollTop;
                }""")
                assert abs(drag_top - 180) <= 2, f"Failed to set bot scrollTop=180 via scrollbar drag: {drag_top}"
                page.wait_for_timeout(250)
                drag_after_raf = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return sc.scrollTop;
                }""")
                assert abs(drag_after_raf - 180) <= 4, (
                    f"Scrollbar drag within 160ms of scrollChatBottom snapped back! expected ~180, got {drag_after_raf}"
                )

                # Also test scrolling all the way to scrollTop = 0 stays at 0 across refresh
                page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  sc.scrollTop = 0;
                  sc.dispatchEvent(new Event('scroll'));
                  refresh(true);
                  if (typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { quiet: true });
                }""")
                page.wait_for_timeout(350)
                top_zero = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return sc.scrollTop;
                }""")
                assert top_zero <= 2, f"Bot chat at scrollTop=0 jumped on poll: {top_zero}"

                # Return to bottom first, then verify a small upward scrollbar drag (~26px from bottom)
                # and a gentle macOS trackpad wheel tick (deltaY=-1) both stay put across background polls
                page.evaluate("() => scrollChatBottom()")
                page.wait_for_timeout(200)
                small_drag_top = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  const want = Math.max(0, sc.scrollHeight - sc.clientHeight - 26);
                  sc.scrollTop = want;
                  sc.dispatchEvent(new Event('scroll'));
                  refresh(true);
                  if (typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { quiet: true });
                  return want;
                }""")
                page.wait_for_timeout(450)
                small_drag_after = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return {
                    scrollTop: sc.scrollTop,
                    isBotThread: Boolean(typeof activeThread !== 'undefined' && activeThread?.isBotThread),
                  };
                }""")
                assert abs(small_drag_after["scrollTop"] - small_drag_top) <= 4, (
                    f"Small upward scrollbar drag (~26px) snapped back on poll! expected ~{small_drag_top}, got {small_drag_after}"
                )
                assert small_drag_after["isBotThread"], (
                    "Bot page background refresh overwrote activeThread with a non-bot Agent thread!"
                )

                # Verify gentle precision-trackpad upward wheel (deltaY=-1) cancels pending bottom pin immediately
                gentle_wheel_ok = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  scrollChatBottom();
                  sc.dispatchEvent(new WheelEvent('wheel', { deltaY: -1, bubbles: true, cancelable: true }));
                  sc.scrollTop = 220;
                  sc.dispatchEvent(new Event('scroll'));
                  return sc.scrollTop;
                }""")
                page.wait_for_timeout(250)
                gentle_after = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return sc.scrollTop;
                }""")
                assert abs(gentle_wheel_ok - 220) <= 2 and abs(gentle_after - 220) <= 4, (
                    f"Gentle wheel (deltaY=-1) failed to cancel pending bottom pin! expected ~220, got {gentle_after}"
                )

                # Verify stale pinChatBottom (e.g. armed before a deferred render) is cleared on upward scroll & cannot snap back on poll
                stale_pin_after = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  pinChatBottom = true;
                  sc.scrollTop = 210;
                  sc.dispatchEvent(new Event('scroll'));
                  // Even if pinChatBottom were re-armed while user is scrolled up, same-chat render must respect _chatUserScrolledUp
                  pinChatBottom = true;
                  render({ quietPoll: true });
                  return {
                    scrollTop: sc.scrollTop,
                    pinChatBottom: Boolean(pinChatBottom),
                    userScrolledUp: Boolean(_chatUserScrolledUp),
                  };
                }""")
                assert (
                    abs(stale_pin_after["scrollTop"] - 210) <= 4
                    and not stale_pin_after["pinChatBottom"]
                    and stale_pin_after["userScrolledUp"]
                ), f"Stale pinChatBottom yanked scrolled-up Bot chat back to bottom: {stale_pin_after}"

                # Verify composer auto-grow while scrolled up (~45px from bottom) does not nudge scrollTop
                grow_check = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  const inp = document.getElementById('agentInput');
                  const want = Math.max(0, sc.scrollHeight - sc.clientHeight - 45);
                  sc.scrollTop = want;
                  sc.dispatchEvent(new Event('scroll'));
                  inp.value = '第一行\\n第二行\\n第三行\\n第四行';
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                  const afterTop = sc.scrollTop;
                  inp.value = '';
                  inp.dispatchEvent(new Event('input', { bubbles: true }));
                  return { want, afterTop };
                }""")
                assert abs(grow_check["afterTop"] - grow_check["want"]) <= 2, (
                    f"Composer auto-grow nudged scrolled-up chat: {grow_check}"
                )

                # Return to bottom first, then scroll up via real wheel + explicit scrollTop
                page.evaluate("() => scrollChatBottom()")
                page.wait_for_timeout(200)
                sc_box = page.locator('.bot-v4-stream-scroll[data-chat-scroll="1"]').bounding_box()
                assert sc_box is not None
                page.mouse.move(sc_box["x"] + sc_box["width"] / 2, sc_box["y"] + sc_box["height"] / 2)
                page.mouse.wheel(0, -1200)
                page.wait_for_timeout(250)
                target_top = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  sc.scrollTop = 260;
                  sc.dispatchEvent(new Event('scroll'));
                  return sc.scrollTop;
                }""")
                assert abs(target_top - 260) <= 2, f"Failed to set bot scrollTop=260: {target_top}"

                # Mutate backend state + append a new bot message, then wait across real 2s polling + forced quiet refreshes
                with st.tx() as db:
                    db.execute("UPDATE tasks SET updated=?, revision=revision+1 WHERE id=?", (now() + 1, running_tid))
                    db.execute(
                        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                        (uid(), bot_tid, "assistant", "后台推送的新进展：不应把正在看历史消息的页面拉回底部。", "direct", "gemini", "[]", "[]", now() + 2),
                    )
                    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (now() + 2, bot_tid))

                # Trigger background refresh + workspace poll AND wait 3.2s for real timer poll
                page.evaluate("() => { refresh(true); if (typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { quiet: true }); }")
                page.wait_for_timeout(3200)
                with st.tx() as db:
                    db.execute("UPDATE tasks SET updated=?, revision=revision+1 WHERE id=?", (now() + 5, running_tid))
                page.evaluate("() => { refresh(true); if (typeof loadBotWorkspace === 'function') loadBotWorkspace(true, { quiet: true }); }")
                page.wait_for_timeout(450)

                after_bot = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return {
                    scrollTop: sc.scrollTop,
                    scrollHeight: sc.scrollHeight,
                    clientHeight: sc.clientHeight,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert abs(after_bot["scrollTop"] - 260) <= 4, (
                    f"Bot chat jumped while reading history! expected ~260, got {after_bot}"
                )
                if shot_dir:
                    shot_dir.mkdir(parents=True, exist_ok=True)
                    page.screenshot(path=str(shot_dir / "bot_history_scroll_stable.png"))

                # Non-chat Bot view (Rules) must start at top and stay at top on poll
                page.locator("#settingsTriggerBtn").click()
                page.locator('#apSettingsQuickMenu [data-cmd="botopenrules"]').click()
                page.wait_for_selector('.bot-v4-stream-scroll[data-scroll-scope="rules"]', timeout=10000)
                page.wait_for_timeout(250)
                page.evaluate("() => refresh(true)")
                page.wait_for_timeout(350)
                rules_top = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-scroll-scope="rules"]');
                  return sc ? sc.scrollTop : -1;
                }""")
                assert rules_top == 0, f"Rules view should stay at top (0), got {rules_top}"

                # Returning to Bot chat should cleanly pin to bottom
                page.evaluate("() => handleBotCommand('botbacktochat', '')")
                page.wait_for_selector('.bot-v4-stream-scroll[data-chat-scroll="1"]', timeout=10000)
                page.wait_for_timeout(350)
                back_metrics = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return {
                    scrollTop: sc.scrollTop,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert back_metrics["dist"] <= 48, f"Returning to Bot chat did not pin to bottom: {back_metrics}"

                # When user IS at the bottom, a new incoming message SHOULD auto-scroll to stay at bottom
                with st.tx() as db:
                    db.execute(
                        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                        (uid(), bot_tid, "assistant", "用户已在底部时到达的新消息：应自动跟随滚到底部。\n\n" + ("自动跟随内容验证行。\n" * 6), "direct", "gemini", "[]", "[]", now() + 10),
                    )
                    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (now() + 10, bot_tid))
                page.evaluate("() => ensureBotThread(true)")
                page.wait_for_timeout(350)
                follow_metrics = page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  return {
                    scrollTop: sc.scrollTop,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert follow_metrics["dist"] <= 48, f"Bot chat at bottom failed to auto-follow new message: {follow_metrics}"

                # ── 2. Direct Agent Chat (#chatScroll) ────────────────────────
                page.evaluate(f"() => command('thread', {json.dumps(agent_tid)})")
                page.wait_for_selector('#chatScroll .msg-row', timeout=10000)
                page.wait_for_timeout(350)

                ag_init = page.evaluate("""() => {
                  const sc = document.getElementById('chatScroll');
                  return {
                    scrollTop: sc.scrollTop,
                    scrollHeight: sc.scrollHeight,
                    clientHeight: sc.clientHeight,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert ag_init["scrollHeight"] > ag_init["clientHeight"] + 600, f"Agent chat not tall enough: {ag_init}"
                assert ag_init["dist"] <= 48, f"Agent chat did not start at bottom: {ag_init}"

                ag_box = page.locator('#chatScroll').bounding_box()
                assert ag_box is not None
                page.mouse.move(ag_box["x"] + ag_box["width"] / 2, ag_box["y"] + ag_box["height"] / 2)
                page.mouse.wheel(0, -1000)
                page.wait_for_timeout(120)
                page.evaluate("""() => {
                  const sc = document.getElementById('chatScroll');
                  sc.scrollTop = 320;
                  sc.dispatchEvent(new Event('scroll'));
                }""")
                with st.tx() as db:
                    db.execute("UPDATE tasks SET updated=?, revision=revision+1 WHERE id=?", (now() + 15, running_tid))
                    db.execute(
                        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                        (uid(), agent_tid, "assistant", "直接对话页后台新消息：也不应重置或拉回底部。", "direct", "gemini", "[]", "[]", now() + 16),
                    )
                    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (now() + 16, agent_tid))
                page.evaluate("() => refresh(true)")
                page.wait_for_timeout(450)
                ag_after = page.evaluate("""() => {
                  const sc = document.getElementById('chatScroll');
                  return {
                    scrollTop: sc.scrollTop,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert abs(ag_after["scrollTop"] - 320) <= 4, (
                    f"Agent chat scrollTop drifted on background poll! expected ~320, got {ag_after}"
                )
                if shot_dir:
                    page.screenshot(path=str(shot_dir / "agent_history_scroll_stable.png"))

                # ── 3. Task Session View (#sessionScroll) ─────────────────────
                page.evaluate(f"() => openSession('task', {json.dumps(running_tid)})")
                page.wait_for_selector('#sessionScroll .turn-history-thread', timeout=10000)
                page.wait_for_timeout(350)
                ses_init = page.evaluate("""() => {
                  const sc = document.getElementById('sessionScroll');
                  return {
                    scrollTop: sc.scrollTop,
                    scrollHeight: sc.scrollHeight,
                    clientHeight: sc.clientHeight,
                    dist: sc.scrollHeight - sc.scrollTop - sc.clientHeight,
                  };
                }""")
                assert ses_init["scrollHeight"] > ses_init["clientHeight"] + 500, f"Session scroll not tall enough: {ses_init}"
                assert ses_init["dist"] <= 48, f"Session scroll did not start at bottom: {ses_init}"

                # 3a. Small upward scrollbar drag (~36px, previously in 32..40px dead zone) must stay put on poll
                ses_small = page.evaluate("""() => {
                  const sc = document.getElementById('sessionScroll');
                  const want = Math.max(0, sc.scrollHeight - sc.clientHeight - 36);
                  sc.scrollTop = want;
                  sc.dispatchEvent(new Event('scroll'));
                  return want;
                }""")
                with st.tx() as db:
                    db.execute("UPDATE tasks SET updated=?, revision=revision+1 WHERE id=?", (now() + 20, running_tid))
                page.evaluate("() => refresh(true)")
                page.wait_for_timeout(400)
                ses_small_after = page.evaluate("() => ({ scrollTop: document.getElementById('sessionScroll').scrollTop, up: Boolean(_streamUserScrolledUp) })")
                assert ses_small_after["up"] and abs(ses_small_after["scrollTop"] - ses_small) <= 6, (
                    f"Session small upward drag (~36px) snapped back! expected ~{ses_small}, got {ses_small_after}"
                )

                # 3b. Scroll up into history, simulate SSE drop/reconnect AND task completion -> must NOT jump to bottom
                page.evaluate("""() => {
                  const sc = document.getElementById('sessionScroll');
                  sc.scrollTop = 260;
                  sc.dispatchEvent(new Event('scroll'));
                  if (_taskStreamES) { try { _taskStreamES.close(); } catch {} _taskStreamES = null; }
                  syncTaskEventStream();
                }""")
                page.wait_for_timeout(500)
                ses_reconn = page.evaluate("() => ({ scrollTop: document.getElementById('sessionScroll').scrollTop, up: Boolean(_streamUserScrolledUp) })")
                assert ses_reconn["up"] and abs(ses_reconn["scrollTop"] - 260) <= 6, (
                    f"Session SSE reconnect snapped back to bottom! expected ~260, got {ses_reconn}"
                )

                with st.tx() as db:
                    db.execute("UPDATE tasks SET status='done', updated=?, revision=revision+1 WHERE id=?", (now() + 25, running_tid))
                    db.execute(
                        "INSERT INTO deliveries(task,body,created) VALUES(?,?,?)",
                        (running_tid, "最终交付结果：后台完成后不应把正在看历史轮次的视图拉回底部。", now() + 25),
                    )
                page.evaluate("() => refresh(true)")
                page.wait_for_timeout(450)
                ses_done = page.evaluate("() => ({ scrollTop: document.getElementById('sessionScroll').scrollTop, up: Boolean(_streamUserScrolledUp) })")
                assert ses_done["up"] and abs(ses_done["scrollTop"] - 260) <= 6, (
                    f"Session completion snapped back to bottom! expected ~260, got {ses_done}"
                )

                # ── 4. Bot Dark Theme & Mobile 390x844 visual parity ──────────
                page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); command('page', 'bot'); }")
                page.wait_for_selector('.bot-v4-stream-scroll[data-chat-scroll="1"] .bot-chat-msg', timeout=10000)
                page.wait_for_timeout(250)
                page.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  sc.scrollTop = 260;
                  sc.dispatchEvent(new Event('scroll'));
                }""")
                page.wait_for_timeout(200)
                dark_check = page.evaluate("""() => ({
                  overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                  bareSelects: Array.from(document.querySelectorAll('select')).filter(s => !s.classList.contains('sr-only') && !s.closest('.ap-picker, .is-custom-picker')).length,
                  scrollTop: document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]').scrollTop,
                })""")
                assert dark_check["overflow"] <= 1 and dark_check["bareSelects"] == 0, f"Dark Bot layout violation: {dark_check}"
                assert abs(dark_check["scrollTop"] - 260) <= 4, f"Dark Bot scrollTop drifted: {dark_check}"
                if shot_dir:
                    page.screenshot(path=str(shot_dir / "bot_history_scroll_dark.png"))

                mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                mctx.add_cookies([{"name": cname, "value": cval, "url": base_url}])
                mpage = mctx.new_page()
                mpage.on("pageerror", lambda err: console_errors.append(str(err)))
                mpage.goto(base_url, wait_until="networkidle")
                mpage.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); command('page', 'bot'); }")
                mpage.wait_for_selector('.bot-v4-stream-scroll[data-chat-scroll="1"] .bot-chat-msg', timeout=10000)
                mpage.wait_for_timeout(250)
                mpage.evaluate("""() => {
                  const sc = document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]');
                  sc.scrollTop = 240;
                  sc.dispatchEvent(new Event('scroll'));
                  refresh(true);
                }""")
                mpage.wait_for_timeout(450)
                mob_check = mpage.evaluate("""() => ({
                  overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                  scrollTop: document.querySelector('.bot-v4-stream-scroll[data-chat-scroll="1"]').scrollTop,
                })""")
                assert mob_check["overflow"] <= 1, f"Mobile horizontal overflow: {mob_check}"
                assert abs(mob_check["scrollTop"] - 240) <= 4, f"Mobile Bot scrollTop drifted on poll: {mob_check}"
                if shot_dir:
                    mpage.screenshot(path=str(shot_dir / "bot_history_scroll_mobile.png"))
                mctx.close()

                assert not console_errors, f"Uncaught page errors: {console_errors}"
                browser.close()
            finally:
                server.shutdown()
                server.server_close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", default="", help="Optional directory to save verification screenshots")
    args = ap.parse_args()
    run_check(Path(args.shots) if args.shots else None)
    print("OK: chat history scroll stability verified (Bot chat, Rules view, Agent chat, Session stream, Dark/Mobile)")


if __name__ == "__main__":
    main()
