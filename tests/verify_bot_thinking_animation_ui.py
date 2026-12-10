"""Headless Playwright E2E + visual verification for Bot thinking animation, phased copy, and send isolation."""
from __future__ import annotations

import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, bot_hub, line_context, line_routing, providers
from workbench.server import handler
from workbench.store import Store, digest, now


def main() -> None:
    shots_dir = Path(os.environ.get("VEECO_THINKING_UI_SHOTS") or "") if os.environ.get("VEECO_THINKING_UI_SHOTS") else None
    if shots_dir:
        shots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = Store(root)
        with store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_veeco', 'veeco')")
            (root / "veeco").mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "line_veeco", "root_path": str(root / "veeco")})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("thinking-ui"), now() + 900))
            bot_hub.ensure_bot_thread(db, store_root=root)
            bot_group.create_member(
                db,
                {
                    "name": "Tiki",
                    "shape": "closeup-calico",
                    "color": "amber",
                    "line": "line_veeco",
                    "role": "单线助手",
                },
                store_root=root,
            )

        line_routing.invalidate_cache()
        fake_cli = [
            {"id": "codex", "label": "Codex", "enabled": True, "installed": True, "available": True, "models": [], "default_model": ""},
        ]
        llm_calls: list[bool] = []
        orig_analyze = line_routing.analyze_line_routing_outside_tx

        def spy_analyze(*args, **kwargs):
            llm_calls.append(bool(kwargs.get("allow_llm")))
            return orig_analyze(*args, **kwargs)

        with patch.object(providers, "list_cli_agents", return_value=fake_cli), \
             patch("workbench.server.wake_workers", lambda: None), \
             patch.object(line_routing, "analyze_line_routing_outside_tx", side_effect=spy_analyze):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = httpd.server_address[1]
            url = f"http://127.0.0.1:{port}"
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()
            console_errors: list[str] = []
            try:
                with sync_playwright() as pw:
                    browser = pw.chromium.launch()
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900})
                    page = ctx.new_page()
                    page.goto(url)
                    resp = page.request.post(f"{url}/api/pair", data={"code": "thinking-ui", "device": "pw-test"})
                    assert resp.ok, resp.status

                    # Backend guard: route_preview_attempted=True must NOT trigger a second LLM call
                    cand_resp = page.request.post(
                        f"{url}/api/candidate",
                        data={
                            "line": "",
                            "title": "排查截图问题",
                            "body": "帮我看下这个界面",
                            "flow": "brief",
                            "agent": "codex",
                            "auto_line": True,
                            "route_preview_attempted": True,
                            "request_id": "req-no-double-llm",
                        },
                    )
                    assert cand_resp.ok, cand_resp.text()
                    assert llm_calls == [False], f"Expected allow_llm=False when route_preview_attempted=True, got {llm_calls}"

                    page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
                    page.on("console", lambda msg: console_errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
                    page.reload()
                    page.wait_for_function("() => Boolean(data)")
                    page.evaluate("() => command('page', 'bot')")
                    page.wait_for_function("() => Boolean(botState && botState.threadLoaded && botState.loaded)")

                    # 1. Cross-page isolation: global isChatSending=true from general chat (thinking.active=false)
                    #    must NOT show Vixi thinking row or Stop button.
                    leaked = page.evaluate("""() => {
                        isChatSending = true;
                        clearBotThinkingState();
                        render();
                        return {
                            hasThinking: Boolean(document.querySelector('.bot-thinking-row')),
                            hasStop: Boolean(document.getElementById('agentStop')),
                        };
                    }""")
                    assert leaked == {"hasThinking": False, "hasStop": False}, f"General chat leaked into Bot: {leaked}"

                    # 2. Active Vixi route_vision thinking state + optimistic user message
                    page.evaluate("""() => {
                        const base = botState.thread || { id: '', isBotThread: true, _botMemberId: 'master', messages: [] };
                        botState.thread = {
                            ...base,
                            messages: [
                                ...(base.messages || []),
                                { id: 'pending-user-1', role: 'user', content: '帮我看看这张截图是哪里卡住了', attachments: [], created: Math.floor(Date.now() / 1000) }
                            ]
                        };
                        botState.memberThreads.master = botState.thread;
                        isChatSending = true;
                        setBotThinkingPhase('route_vision', { hasImages: true, targetBotId: 'master', targetMatterId: '' });
                        render();
                    }""")
                    row = page.locator(".bot-thinking-row")
                    expect(row).to_be_visible()
                    expect(page.locator("#agentStop")).to_be_visible()
                    expect(row.locator(".bot-thinking-phrase")).to_contain_text("正在看你发的截图")

                    # Check mascot hop animation, orbit bubbles, shadow, shimmer, and motion.webp source
                    anim_info = page.evaluate("""() => {
                        const bob = document.querySelector('.bot-thinking-bob');
                        const shadow = document.querySelector('.bot-thinking-shadow');
                        const phrase = document.querySelector('.bot-thinking-phrase');
                        const dots = document.querySelectorAll('.bot-thinking-dots > i');
                        const orbit = document.querySelectorAll('.bot-thinking-orbit > i');
                        const src = document.querySelector('.bot-thinking-avatar-wrap source');
                        return {
                            bobAnim: bob ? getComputedStyle(bob).animationName : '',
                            shadowAnim: shadow ? getComputedStyle(shadow).animationName : '',
                            phraseAnim: phrase ? getComputedStyle(phrase).animationName : '',
                            dotCount: dots.length,
                            orbitCount: orbit.length,
                            hasMotionWebp: Boolean(src && String(src.getAttribute('srcset') || '').includes('-motion.webp')),
                        };
                    }""")
                    assert "bot-mascot-think-hop" in anim_info["bobAnim"], anim_info
                    assert "bot-mascot-think-shadow" in anim_info["shadowAnim"], anim_info
                    assert "cf-shimmer" in anim_info["phraseAnim"], anim_info
                    assert anim_info["dotCount"] == 3 and anim_info["orbitCount"] == 2, anim_info
                    assert anim_info["hasMotionWebp"], anim_info

                    # 3. Progressive phrase rotation + live elapsed seconds pill when wait > 4s
                    rotated = page.evaluate("""() => {
                        botState.thinking.startedAt = Date.now() - 8200;
                        botState.thinking.phaseStartedAt = Date.now() - 8200;
                        _syncBotThinkingDom();
                        const phrase = document.querySelector('.bot-thinking-phrase')?.textContent || '';
                        const elapsed = document.querySelector('.bot-thinking-elapsed')?.textContent || '';
                        const visible = document.querySelector('.bot-thinking-elapsed')?.classList.contains('is-visible');
                        return { phrase, elapsed, visible };
                    }""")
                    assert "线索" in rotated["phrase"] or "核对" in rotated["phrase"], rotated
                    assert rotated["elapsed"].endswith("s") and rotated["visible"], rotated

                    # 3b. Long wait (>15s) keeps cycling phrases instead of freezing on the last phrase
                    long_wait = page.evaluate("""() => {
                        botState.thinking.startedAt = Date.now() - 16500;
                        botState.thinking.phaseStartedAt = Date.now() - 16500;
                        _syncBotThinkingDom();
                        const p1 = document.querySelector('.bot-thinking-phrase')?.textContent || '';
                        botState.thinking.startedAt = Date.now() - 20000;
                        botState.thinking.phaseStartedAt = Date.now() - 20000;
                        _syncBotThinkingDom();
                        const p2 = document.querySelector('.bot-thinking-phrase')?.textContent || '';
                        const elapsed = document.querySelector('.bot-thinking-elapsed')?.textContent || '';
                        // Reset back to 8.2s for consistent screenshot timing below
                        botState.thinking.startedAt = Date.now() - 8200;
                        botState.thinking.phaseStartedAt = Date.now() - 8200;
                        _syncBotThinkingDom();
                        return { p1, p2, elapsed };
                    }""")
                    assert long_wait["p1"] and long_wait["p2"] and long_wait["p1"] != long_wait["p2"], long_wait
                    assert long_wait["elapsed"].endswith("s"), long_wait

                    # 4. ensureBotThread(true) during active thinking must preserve pending optimistic user bubble
                    preserved = page.evaluate("""async () => {
                        await ensureBotThread(true, 'master');
                        const msgs = botState.thread?.messages || [];
                        const last = msgs[msgs.length - 1];
                        return Boolean(last && last.role === 'user' && String(last.id || '').startsWith('pending-'));
                    }""")
                    assert preserved is True, "ensureBotThread wiped out pending optimistic user message!"

                    # 5. Visual screenshots across Dark / Light / Mobile 390x844
                    for w, h, theme, skin, name in (
                        (1440, 900, "dark", "codex", "thinking-dark"),
                        (1440, 900, "light", "auto", "thinking-light"),
                        (390, 844, "dark", "codex", "thinking-mobile"),
                    ):
                        page.set_viewport_size({"width": w, "height": h})
                        page.evaluate("([th, sk]) => { applyTheme(th); applyBubbleSkin(sk); render(); _syncBotThinkingDom(); }", [theme, skin])
                        page.wait_for_timeout(200)
                        expect(row).to_be_visible()
                        geom = page.evaluate("""() => {
                            const r = document.querySelector('.bot-thinking-row')?.getBoundingClientRect();
                            const sc = document.querySelector('.bot-v4-stream-scroll')?.getBoundingClientRect();
                            return {
                                rw: r ? Math.round(r.width) : 0,
                                rh: r ? Math.round(r.height) : 0,
                                overflow: Boolean(r && sc && r.right > sc.right + 2),
                                docOverflow: document.documentElement.scrollWidth > window.innerWidth + 2,
                            };
                        }""")
                        assert geom["rw"] > 80 and not geom["overflow"] and not geom["docOverflow"], f"{name} geom={geom}"
                        if shots_dir:
                            page.screenshot(path=str(shots_dir / f"{name}.png"))

                    # 6. Cross-bot isolation: switching to sub-bot Tiki must NOT show master's thinking row or stop btn
                    page.set_viewport_size({"width": 1440, "height": 900})
                    sub_state = page.evaluate("""() => {
                        const sub = (botState.workspace?.bot_group?.members || []).find(m => !m.is_master);
                        if (!sub) return null;
                        botState.activeBotId = sub.id;
                        render();
                        return {
                            subId: sub.id,
                            hasThinking: Boolean(document.querySelector('.bot-thinking-row')),
                            hasStop: Boolean(document.getElementById('agentStop')),
                        };
                    }""")
                    assert sub_state and not sub_state["hasThinking"] and not sub_state["hasStop"], f"Master thinking leaked to sub-bot: {sub_state}"

                    # 7. Cleanup clears timer & state cleanly
                    page.evaluate("""() => {
                        botState.activeBotId = 'master';
                        isChatSending = false;
                        clearBotThinkingState();
                        render();
                    }""")
                    assert page.locator(".bot-thinking-row").count() == 0
                    assert not console_errors, f"Console/page errors: {console_errors}"
                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
    print("verify_bot_thinking_animation_ui: OK")


if __name__ == "__main__":
    main()
