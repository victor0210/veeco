"""Playwright E2E & visual verification: Vixi / Bot status updates never clear active composer typing."""
from __future__ import annotations

import base64
import json
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("VEECO_COMPOSER_PRESERVE_SHOTS", "/tmp/veeco-composer-preserve-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAFElEQVR42mNk+M9QzwAEjDAGNgAA8V4IAe3s1m8AAAAASUVORK5CYII="
)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-composer-preserve-") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ):
        store = Store(Path(tmp))
        with patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude") else None,
        ):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "claude", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("comp-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("comp-mob"), now() + 900))

            server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base_url = f"http://127.0.0.1:{port}"
            errors: list[str] = []

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch()

                    # ── 1. Desktop 1440x900 Dark & Light verification ──
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda exc: errors.append(f"pageerror: {exc}"))
                    page.on(
                        "console",
                        lambda msg: errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None,
                    )

                    page.goto(base_url + "/#pair=comp-desk", wait_until="domcontentloaded")
                    page.locator("#agentInput").wait_for(state="visible", timeout=15000)
                    page.evaluate(
                        """() => {
                          if (typeof applyTheme === 'function') applyTheme('dark');
                          const origFetch = window.fetch.bind(window);
                          window.__routeHold = false;
                          window.__routeRelease = null;
                          window.__routeNeedsConfirm = false;
                          window.__dispatchHold = false;
                          window.__dispatchRelease = null;
                          window.fetch = async (input, init) => {
                            const url = typeof input === 'string' ? input : (input && input.url) || '';
                            if (url.includes('/api/line/route-preview')) {
                              if (window.__routeHold) {
                                await new Promise(r => { window.__routeRelease = r; });
                              }
                              const body = window.__routeNeedsConfirm
                                ? {
                                    ok: true,
                                    line: 'personal',
                                    line_name: '个人工作',
                                    default_line: 'personal',
                                    default_line_name: '个人工作',
                                    level: 'low',
                                    needs_confirmation: true,
                                    auto_confirm_sec: 10,
                                    confirm_reason: '截图可能归属多个项目，请确认',
                                    vision_used: true,
                                    candidates: [
                                      { line: 'personal', line_name: '个人工作', is_default: true, reason: '默认工作线' },
                                    ],
                                  }
                                : {
                                    ok: true,
                                    line: 'personal',
                                    line_name: '个人工作',
                                    level: 'high',
                                    needs_confirmation: false,
                                    vision_used: true,
                                    reason: '命中工作台截图特征',
                                  };
                              return new Response(JSON.stringify(body), {
                                status: 200,
                                headers: { 'Content-Type': 'application/json' },
                              });
                            }
                            if (url.includes('/api/candidate/run')) {
                              if (window.__dispatchHold) {
                                await new Promise(r => { window.__dispatchRelease = r; });
                              }
                            }
                            return origFetch(input, init);
                          };
                        }"""
                    )
                    page.wait_for_timeout(200)

                    # Upload a synthetic image attachment and submit first message so Vixi enters '正在看你发的截图，判断对应项目'
                    att_info = page.evaluate(
                        """async (b64) => {
                          const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0));
                          const file = new File([bin], 'shot.png', { type: 'image/png' });
                          const up = await uploadOfficeBinaryFile(file, 'personal', 'image');
                          return up;
                        }""",
                        base64.b64encode(TINY_PNG).decode("ascii"),
                    )
                    assert att_info and att_info.get("id"), f"Upload failed: {att_info}"

                    page.evaluate(
                        """(att) => {
                          window.__routeHold = true;
                          window.__dispatchHold = true;
                          window.__routeNeedsConfirm = false;
                          window.__dispatchDone = false;
                          dispatchNewSessionTask('这里的设计是怎么考虑的？？我现在一直还没用上', {
                            isBot: true,
                            attachments: [att],
                            scopeKey: 'bot:global',
                          }).then(() => { window.__dispatchDone = true; });
                        }""",
                        att_info,
                    )

                    # Wait for Vixi's thinking indicator ('正在看你发的截图，判断对应项目') & Stop button
                    page.locator(".bot-chat-msg.is-thinking .bot-thinking-phrase").wait_for(state="visible", timeout=5000)
                    thinking_txt = page.locator(".bot-chat-msg.is-thinking .bot-thinking-phrase").inner_text()
                    assert "正在看你发的截图，判断对应项目" in thinking_txt, f"Unexpected thinking text: {thinking_txt}"
                    assert page.locator("#agentStop").is_visible(), "Expected #agentStop while Vixi is routing screenshot"

                    # User immediately types next message in #agentInput while status above is active!
                    typed_msg = "123231 打字打着打着绝不能被上面的状态更新清空"
                    page.click("#agentInput")
                    page.keyboard.type(typed_msg)
                    page.evaluate(
                        """() => {
                          const el = document.getElementById('agentInput');
                          window.__origComposerTa = el;
                          el.setSelectionRange(6, 6);
                        }"""
                    )

                    # Capture dark screenshot matching user's exact red-box scenario
                    page.screenshot(path=str(OUT_DIR / "01-desktop-dark-typing-during-thinking.png"))

                    # Trigger background workspace poll while Vixi is still in route_vision
                    page.evaluate("() => loadBotWorkspace(true, { quiet: false })")
                    page.wait_for_timeout(150)
                    assert page.locator("#agentInput").input_value() == typed_msg, "Cleared during workspace refresh!"

                    # Release route-preview -> transitions to 'dispatch' ('正在为你安排并启动任务')
                    page.evaluate("() => { window.__routeHold = false; if (window.__routeRelease) window.__routeRelease(); }")
                    page.wait_for_timeout(150)
                    assert page.locator("#agentInput").input_value() == typed_msg, "Cleared after route-preview transition!"

                    # Release candidate/run -> transitions to 'record' -> finishes & renders Vixi reply + task pill + #agentSend
                    page.evaluate("() => { window.__dispatchHold = false; if (window.__dispatchRelease) window.__dispatchRelease(); }")
                    page.wait_for_function("() => window.__dispatchDone === true", timeout=10000)
                    page.wait_for_timeout(200)

                    after_state = page.evaluate(
                        """() => {
                          const el = document.getElementById('agentInput');
                          return {
                            val: el ? el.value : null,
                            sameDomNode: el === window.__origComposerTa,
                            focusedId: document.activeElement ? document.activeElement.id : '',
                            selStart: el ? el.selectionStart : -1,
                            selEnd: el ? el.selectionEnd : -1,
                            savedDraft: typeof loadAgentScopeDraft === 'function' ? loadAgentScopeDraft('bot:global') : '',
                            hasSendBtn: Boolean(document.getElementById('agentSend')),
                            hasStopBtn: Boolean(document.getElementById('agentStop')),
                          };
                        }"""
                    )
                    assert after_state["val"] == typed_msg, f"Input cleared after status completed! {after_state}"
                    assert after_state["sameDomNode"] is True, f"Textarea DOM node was recreated! {after_state}"
                    assert after_state["focusedId"] == "agentInput", f"Focus lost! {after_state}"
                    assert after_state["selStart"] == 6 and after_state["selEnd"] == 6, f"Cursor jumped! {after_state}"
                    assert after_state["savedDraft"] == typed_msg, f"localStorage draft wiped! {after_state}"
                    assert after_state["hasSendBtn"] and not after_state["hasStopBtn"], f"Send button not restored! {after_state}"

                    page.screenshot(path=str(OUT_DIR / "02-desktop-dark-after-status-complete.png"))

                    # ── 2. Route-choice confirmation dock open & countdown auto-confirm while typing ──
                    page.evaluate(
                        """(att) => {
                          const el = document.getElementById('agentInput');
                          el.value = '';
                          clearAgentScopeDraft('bot:global');
                          window.__routeHold = false;
                          window.__dispatchHold = true;
                          window.__routeNeedsConfirm = true;
                          dispatchNewSessionTask('测试路由确认倒计时期间继续打字', {
                            isBot: true,
                            attachments: [att],
                            scopeKey: 'bot:global',
                          });
                        }""",
                        att_info,
                    )
                    page.locator(".bot-route-choice-dock").wait_for(state="visible", timeout=5000)

                    # Type new message while route-choice confirmation dock is open above #agentInput
                    rt_typed = "确认所属项目浮层弹出与倒计时结束时保留这段输入"
                    page.click("#agentInput")
                    page.keyboard.type(rt_typed)
                    page.evaluate("() => { window.__rtTa = document.getElementById('agentInput'); }")

                    # Switch to Light theme and capture screenshot with route-choice dock + active input
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); }")
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(OUT_DIR / "03-desktop-light-route-choice-typing.png"))

                    # Resolve route choice (simulating countdown or click) and complete dispatch
                    page.evaluate(
                        """() => {
                          window.__dispatchHold = false;
                          if (window.__dispatchRelease) window.__dispatchRelease();
                          resolveBotRouteChoice('personal', { byCountdown: true });
                        }"""
                    )
                    page.locator(".bot-route-choice-dock").wait_for(state="detached", timeout=5000)
                    page.wait_for_function("() => !isChatSending && Boolean(document.getElementById('agentSend'))", timeout=10000)
                    page.wait_for_timeout(150)

                    rt_state = page.evaluate(
                        """() => {
                          const el = document.getElementById('agentInput');
                          return {
                            val: el ? el.value : null,
                            sameDomNode: el === window.__rtTa,
                            savedDraft: loadAgentScopeDraft('bot:global'),
                          };
                        }"""
                    )
                    assert rt_state["val"] == rt_typed, f"Route-choice confirm cleared input! {rt_state}"
                    assert rt_state["sameDomNode"] is True, f"Route-choice confirm replaced textarea node! {rt_state}"
                    assert rt_state["savedDraft"] == rt_typed, f"Route-choice confirm wiped saved draft! {rt_state}"

                    # ── 3. Stop / abort while user already typed new draft must NOT overwrite new draft ──
                    page.evaluate(
                        """(att) => {
                          const el = document.getElementById('agentInput');
                          el.value = '';
                          clearAgentScopeDraft('bot:global');
                          window.__routeHold = true;
                          window.__routeNeedsConfirm = false;
                          dispatchNewSessionTask('这条旧消息点停止后不该覆盖新草稿', {
                            isBot: true,
                            attachments: [att],
                            scopeKey: 'bot:global',
                          });
                        }""",
                        att_info,
                    )
                    page.locator("#agentStop").wait_for(state="visible", timeout=5000)
                    stop_typed = "点停止前已经新打的字必须保留"
                    page.click("#agentInput")
                    page.keyboard.type(stop_typed)
                    page.click("#agentStop")
                    page.evaluate("() => { window.__routeHold = false; if (window.__routeRelease) window.__routeRelease(); }")
                    page.wait_for_timeout(200)
                    assert page.locator("#agentInput").input_value() == stop_typed, (
                        f"Stop button overwrote newly typed draft: {page.locator('#agentInput').input_value()!r}"
                    )

                    # Codex skin visual check while draft remains intact in #agentInput
                    page.evaluate(
                        """() => {
                          if (typeof applyTheme === 'function') applyTheme('dark');
                          if (data && data.ui_prefs) data.ui_prefs.skin = 'codex';
                          render();
                        }"""
                    )
                    page.wait_for_timeout(120)
                    assert page.locator("#agentInput").input_value() == stop_typed
                    page.screenshot(path=str(OUT_DIR / "04-desktop-codex-composer-preserved.png"))

                    # Alignment & bare-<select> invariant check on desktop
                    metrics = page.evaluate(
                        """() => {
                          const stream = document.querySelector('.bot-v4-stream-inner');
                          const comp = document.querySelector('.bot-v4-composer-dock .composer-inner');
                          const sr = stream.getBoundingClientRect();
                          const cr = comp.getBoundingClientRect();
                          const bareSelects = Array.from(document.querySelectorAll('select')).filter(s => {
                            const st = window.getComputedStyle(s);
                            return !s.classList.contains('sr-only') && st.display !== 'none' && st.visibility !== 'hidden' && s.offsetWidth > 2;
                          }).length;
                          return {
                            leftDiff: Math.abs(sr.left - cr.left),
                            rightDiff: Math.abs(sr.right - cr.right),
                            bareSelects,
                          };
                        }"""
                    )
                    assert metrics["leftDiff"] <= 1.5 and metrics["rightDiff"] <= 1.5, f"Alignment drift: {metrics}"
                    assert metrics["bareSelects"] == 0, f"Bare <select> detected: {metrics}"
                    ctx.close()

                    # ── 4. Mobile 390x844 viewport verification ──
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mpage = mctx.new_page()
                    mpage.on("pageerror", lambda exc: errors.append(f"mobile.pageerror: {exc}"))
                    mpage.goto(base_url + "/#pair=comp-mob", wait_until="domcontentloaded")
                    mpage.wait_for_timeout(350)
                    mpage.evaluate("() => { page = 'bot'; render(); }")
                    mpage.locator("#agentInput").wait_for(state="visible", timeout=10000)
                    mpage.click("#agentInput")
                    mpage.keyboard.type("移动端输入保持验证")
                    mpage.evaluate("() => render({ quietPoll: false })")
                    assert mpage.locator("#agentInput").input_value() == "移动端输入保持验证"
                    mpage.screenshot(path=str(OUT_DIR / "05-mobile-390x844-bot-composer.png"))
                    mctx.close()

                    browser.close()
            finally:
                server.shutdown()
                server.server_close()

            assert not errors, f"Console/Page errors encountered: {errors}"
            print(f"[OK] Composer typing preservation verified across all status transitions. Shots: {OUT_DIR}")


if __name__ == "__main__":
    run()
