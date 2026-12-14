"""Playwright E2E verification for Multi-Bot async send/switch isolation (zero cross-talk)."""
from __future__ import annotations

import argparse
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

from workbench import agent_core, bot_group, bot_hub, providers
from workbench.server import handler
from workbench.store import Store, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        env_overrides = {
            "CODEX_HOME": str(root),
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
        }
        with (
            patch.dict(os.environ, env_overrides, clear=False),
            patch.object(agent_core, "agent_status", return_value={
                "configured_mode": "auto",
                "preferred_runtime": "local-deterministic",
                "has_enabled_agent": True,
                "default_model": "fixture",
                "any_ai_ready": True,
            }),
        ):
            store = Store(root / "runtime")
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "inline_ready_dismissed": True}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg_tkp', 'vmeg-tkp')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("multibot-async"), now() + 3600))
                master_th = bot_hub.ensure_bot_thread(db, store_root=store.root)
                master_member = bot_group.ensure_master_member(db, store_root=store.root)
                master_name = master_member["name"]
                tiki = bot_group.create_member(
                    db,
                    {"name": "Tiki", "shape": "closeup-otter", "color": "#8eb36e", "line": "", "ctx_mode": "rw"},
                    store_root=store.root,
                )

            release_chat = threading.Event()
            chat_entered = threading.Event()
            fail_next = {"enabled": False}

            def stub_qa_runner(**req):
                chat_entered.set()
                release_chat.wait(timeout=8.0)
                if fail_next["enabled"]:
                    raise RuntimeError("模拟传输中断")
                payload = json.loads(req["user_text"])
                return json.dumps({
                    "intent": "chat",
                    "answer": f"Tiki 专线回复：{payload.get('当前消息', '')}",
                }, ensure_ascii=False)

            with patch.object(agent_core, "chat_turn", wraps=agent_core.chat_turn) as _wrapped:
                orig_chat_turn = agent_core.chat_turn

                def delayed_chat_turn(st, thread_id, user_text, **kwargs):
                    if fail_next["enabled"]:
                        chat_entered.set()
                        release_chat.wait(timeout=8.0)
                        from workbench.store import Problem
                        raise Problem("模拟网络超时失败", 502)
                    kwargs["cli_agent"] = "codex"
                    kwargs["cli_qa_runner_fn"] = stub_qa_runner
                    return orig_chat_turn(st, thread_id, user_text, **kwargs)

                with patch.object(agent_core, "chat_turn", side_effect=delayed_chat_turn):
                    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store))
                    port = srv.server_address[1]
                    base = f"http://127.0.0.1:{port}"
                    th = threading.Thread(target=srv.serve_forever, daemon=True)
                    th.start()
                    try:
                        pair_req = Request(
                            f"{base}/api/pair",
                            data=json.dumps({"code": "multibot-async", "name": "PlaywrightTest"}).encode(),
                            headers={"Content-Type": "application/json"},
                            method="POST",
                        )
                        with urlopen(pair_req, timeout=5) as resp:
                            raw_cookie = resp.headers.get("Set-Cookie") or ""
                        cname, cval = raw_cookie.split(";", 1)[0].split("=", 1)

                        console_errors: list[str] = []
                        page_errors: list[str] = []
                        with sync_playwright() as pw:
                            browser = pw.chromium.launch(headless=True)
                            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                            ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                            page = ctx.new_page()
                            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" and "502" not in m.text else None)
                            page.on("pageerror", lambda e: page_errors.append(str(e)))

                            page.goto(f"{base}/#bot", wait_until="networkidle")
                            page.wait_for_selector(".bot-v4-shell.is-bot-group-layout", timeout=10000)

                            # 1. Switch to `Tiki` and send a message; while in-flight, switch back to `Vixi` (`master`)
                            page.click(f'.bot-group-rail [data-cmd="botselectmember"][data-key="{tiki["id"]}"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text("Tiki")
                            page.fill("#agentInput", "全量切换新版寄样")
                            page.press("#agentInput", "Enter")
                            assert chat_entered.wait(timeout=5.0), "Backend chat_turn was not entered"

                            # Switch to Master Bot while Tiki's `/api/agent/chat` is still in flight
                            page.click('.bot-group-rail [data-cmd="botselectmember"][data-key="master"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text(master_name)
                            page.fill("#agentInput", "主 Bot 草稿内容不该被覆盖")

                            # Release Tiki's HTTP response
                            release_chat.set()
                            page.wait_for_function("() => typeof isChatSending !== 'undefined' && !isChatSending", timeout=8000)
                            page.wait_for_timeout(200)

                            # Assert ZERO cross-talk on Vixi
                            vixi_state = page.evaluate("""(tikiId) => ({
                              activeBotId: botState.activeBotId,
                              activeThreadId: activeThread?.id || '',
                              botThreadId: botState.thread?.id || '',
                              masterCachedId: botState.memberThreads?.master?.id || '',
                              tikiCachedId: botState.memberThreads?.[tikiId]?.id || '',
                              tikiMsgCount: (botState.memberThreads?.[tikiId]?.messages || []).length,
                              inputVal: document.getElementById('agentInput')?.value || '',
                              streamText: document.querySelector('.bot-v4-stream-inner')?.innerText || '',
                            })""", tiki["id"])
                            assert vixi_state["activeBotId"] == "master", vixi_state
                            assert vixi_state["masterCachedId"] == master_th["id"], f"Master cache clobbered: {vixi_state}"
                            assert vixi_state["botThreadId"] == master_th["id"], f"botState.thread clobbered: {vixi_state}"
                            assert vixi_state["activeThreadId"] == master_th["id"], f"activeThread clobbered: {vixi_state}"
                            assert vixi_state["tikiCachedId"] == tiki["thread_id"], vixi_state
                            assert vixi_state["inputVal"] == "主 Bot 草稿内容不该被覆盖", vixi_state
                            assert "全量切换新版寄样" not in vixi_state["streamText"], f"Tiki message leaked into Vixi DOM: {vixi_state}"
                            assert "Tiki 专线回复" not in vixi_state["streamText"], f"Tiki reply leaked into Vixi DOM: {vixi_state}"

                            if out_dir:
                                page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                                page.wait_for_timeout(150)
                                page.screenshot(path=str(out_dir / "multibot_vixi_isolated_dark.png"), scale="css")

                            # Switch back to Tiki and verify Tiki's reply landed cleanly under Tiki
                            page.click(f'.bot-group-rail [data-cmd="botselectmember"][data-key="{tiki["id"]}"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text("Tiki")
                            expect(page.locator(".bot-v4-stream-inner")).to_contain_text("Tiki 专线回复：全量切换新版寄样")
                            sec_names = page.locator(".bot-v4-stream-inner .bot-sec-name").all_inner_texts()
                            assert all(n.strip() == "Tiki" for n in sec_names), f"Wrong sender name in Tiki view: {sec_names}"

                            if out_dir:
                                page.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
                                page.wait_for_timeout(150)
                                page.screenshot(path=str(out_dir / "multibot_tiki_reply_light.png"), scale="css")

                            # 2. Failed request in-flight while switching to Vixi (with empty input) must NOT dump failed text into Vixi's `#agentInput`
                            chat_entered.clear()
                            release_chat.clear()
                            fail_next["enabled"] = True
                            page.fill("#agentInput", "这条失败草稿只属于 Tiki")
                            page.press("#agentInput", "Enter")
                            assert chat_entered.wait(timeout=5.0), "Failed chat_turn did not enter"

                            page.click('.bot-group-rail [data-cmd="botselectmember"][data-key="master"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text(master_name)
                            page.fill("#agentInput", "")

                            release_chat.set()
                            page.wait_for_function("() => typeof isChatSending !== 'undefined' && !isChatSending", timeout=8000)
                            page.wait_for_timeout(200)
                            assert page.locator("#agentInput").input_value() == "", "Failed Tiki draft leaked into Vixi #agentInput via catch/finally!"

                            # Switch back to Tiki -> failed draft was preserved in Tiki's scope bucket!
                            page.click(f'.bot-group-rail [data-cmd="botselectmember"][data-key="{tiki["id"]}"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text("Tiki")
                            assert page.locator("#agentInput").input_value() == "这条失败草稿只属于 Tiki"
                            page.fill("#agentInput", "")

                            # 3. `pendingRouteChoice` open on Tiki -> switch to Vixi -> switch back to Tiki must preserve Tiki's draft (`P1-2 F2`)
                            page.evaluate("""(tikiId) => {
                                const scopeKey = 'bot:member:' + tikiId;
                                const inp = document.getElementById('agentInput');
                                if (inp) {
                                  inp.dataset.draftScope = scopeKey;
                                  inp.value = '';
                                }
                                openBotRouteChoice({
                                  botId: tikiId,
                                  rawText: '选线横幅打开期间切走也不丢草稿',
                                  opts: {},
                                  preview: {
                                    line: 'vmeg_tkp',
                                    line_name: 'vmeg-tkp',
                                    needs_confirmation: true,
                                    candidates: [{ line: 'vmeg_tkp', line_name: 'vmeg-tkp', score: 3.0 }],
                                  },
                                  isBotMatterChat: false,
                                  prevBotThread: botState.memberThreads[tikiId],
                                  prevAgentAtts: [],
                                  prevCtxItems: [],
                                  prevDraftText: '',
                                  agentScopeKey: scopeKey,
                                });
                            }""", tiki["id"])
                            page.click('.bot-group-rail [data-cmd="botselectmember"][data-key="master"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text(master_name)
                            page.click(f'.bot-group-rail [data-cmd="botselectmember"][data-key="{tiki["id"]}"]')
                            expect(page.locator(".bot-tb-pill-name")).to_have_text("Tiki")
                            assert page.locator("#agentInput").input_value() == "选线横幅打开期间切走也不丢草稿", (
                                f"Expected preserved route-choice draft on Tiki, got: {page.locator('#agentInput').input_value()!r}"
                            )
                            page.fill("#agentInput", "")

                            # 4. Same-bot main chat request in flight while user opens a matter detail view must NOT overwrite `activeThread` (`P1-2 F4`)
                            fail_next["enabled"] = False
                            chat_entered.clear()
                            release_chat.clear()
                            page.fill("#agentInput", "主会话在途时打开事项详情")
                            page.press("#agentInput", "Enter")
                            assert chat_entered.wait(timeout=5.0), "In-flight main chat did not enter"
                            page.evaluate("""() => {
                                const fakeDetailThread = { id: 'th_matter_detail_999', isBotThread: true, messages: [] };
                                botState.rightMode = 'matter';
                                botState.selectedMatterId = 'bm_fake_999';
                                botState.activeDetail = { matter: { id: 'bm_fake_999', thread_id: 'th_matter_detail_999' }, thread: fakeDetailThread };
                                activeThread = fakeDetailThread;
                            }""")
                            release_chat.set()
                            page.wait_for_function("() => typeof isChatSending !== 'undefined' && !isChatSending", timeout=8000)
                            page.wait_for_timeout(150)
                            f4_state = page.evaluate("""(tikiId) => ({
                                activeThreadId: activeThread?.id || '',
                                memberThreadMsgCount: botState.memberThreads?.[tikiId]?.messages?.length || 0,
                            })""", tiki["id"])
                            assert f4_state["activeThreadId"] == "th_matter_detail_999", f"Matter detail activeThread overwritten: {f4_state}"
                            assert f4_state["memberThreadMsgCount"] >= 4, f"Main chat thread did not update in memberThreads: {f4_state}"

                            browser.close()

                        assert not page_errors, f"Page errors: {page_errors}"
                        assert not console_errors, f"Console errors: {console_errors}"
                        print("PASS: verify_multibot_async_switch_ui (zero cross-talk on success & error across bot switches)")
                    finally:
                        srv.shutdown()
                        srv.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="")
    args = ap.parse_args()
    run_verify(Path(args.out_dir) if args.out_dir else None)
