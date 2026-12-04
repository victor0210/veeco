"""End-to-end Playwright & visual verification for dynamic follow-up hint placeholder + Tab autofill."""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import followup_hints, providers
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-followup-hint-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)
    followup_hints.reset_runtime_state()

    llm_calls: list[dict] = []

    def fake_resolve_active_provider(db, store_root=None, preferred_id=None):
        return {
            "id": "deepseek",
            "label": "DeepSeek",
            "protocol": "openai",
            "model": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "key_configured": True,
            "manually_configured": True,
            "_secret": "sk-test-hint",
        }

    def fake_call_provider_chat(provider_cfg, payload, *, timeout=90):
        llm_calls.append(payload)
        time.sleep(0.18)
        return {
            "choices": [{
                "message": {
                    "role": "assistant",
                    "content": "帮我微调流式折叠动画，并补一条单测防回归",
                }
            }]
        }

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "auto",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), patch.object(providers, "resolve_active_provider", side_effect=fake_resolve_active_provider), patch.object(
        providers, "call_provider_chat", side_effect=fake_call_provider_chat
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            done_tid = create_candidate(db, {
                "line": "personal",
                "title": "流式输出与收尾样式核对",
                "body": "你持续一个 50 秒的 coding 状态我看看消息回复的样式对不对",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": done_tid, "version": 1}])
            j0 = claim(db, {"codex"})
            finish(db, j0, {
                "output": (
                    "已持续约 54 秒真实只读 coding 流程（未修改任何文件），期间依次覆盖了 Git 变更检查、源码阅读、语法校验与单测执行。\n\n"
                    "顺带核对的本机状态：\n"
                    "- 当前未提交改动均通过语法校验。\n"
                    "- 只读单测 13/13 通过。\n\n"
                    "刚才看下来流式状态、折叠过程或收尾排版有哪块需要调整，直接说就行。"
                )
            })
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-hint"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-hint"), now() + 900))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()

        console_errors: list[str] = []
        page_errors: list[str] = []
        base_url = f"http://127.0.0.1:{port}"

        try:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 860})
            page = ctx.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            page.goto(base_url + "/#pair=desk-hint", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for(timeout=10000)

            # Open the completed task in session view (dark/Codex skin first)
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await refresh();
                await openSession('task', tid);
            }""", done_tid)
            page.wait_for_selector("#sessionFollowupInput", timeout=10000)

            # Wait for async LLM upgrade to populate the upgraded placeholder
            page.wait_for_function(
                """() => {
                    const el = document.getElementById('sessionFollowupInput');
                    return el && el.dataset.tabSuggestion === '帮我微调流式折叠动画，并补一条单测防回归';
                }""",
                timeout=8000,
            )

            ph_dark = page.locator("#sessionFollowupInput").get_attribute("placeholder") or ""
            assert "帮我微调流式折叠动画，并补一条单测防回归" in ph_dark, f"unexpected placeholder: {ph_dark}"
            assert "Tab 填入" in ph_dark, f"missing Tab cue in placeholder: {ph_dark}"
            assert len(llm_calls) == 1, f"expected 1 LLM call, got {len(llm_calls)}"

            # Screenshot 1: desktop dark before Tab fill
            page.screenshot(path=str(out_dir / "01_session_dark_placeholder.png"))

            # Verify placeholder color is softly muted (not bright --ink-3)
            dark_ph_color = page.evaluate("""() => {
                const el = document.getElementById('sessionFollowupInput');
                return getComputedStyle(el, '::placeholder').color;
            }""")
            assert "0.32" in dark_ph_color, f"expected soft dark placeholder rgba(..., 0.32), got {dark_ph_color!r}"

            # Verify alignment & zero naked select
            metrics = page.evaluate("""() => {
                const stream = document.querySelector('#sessionScroll .session-stream');
                const box = document.getElementById('sessionFollowupForm');
                const visibleSelects = Array.from(document.querySelectorAll('select')).filter(s => {
                    const cs = getComputedStyle(s);
                    const r = s.getBoundingClientRect();
                    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2 && !s.classList.contains('sr-only');
                });
                const sr = stream ? stream.getBoundingClientRect() : null;
                const br = box ? box.getBoundingClientRect() : null;
                return {
                    nakedSelects: visibleSelects.length,
                    leftDiff: sr && br ? Math.abs(sr.left - br.left) : 0,
                    rightDiff: sr && br ? Math.abs(sr.right - br.right) : 0,
                };
            }""")
            assert metrics["nakedSelects"] == 0, f"found naked selects: {metrics}"
            assert metrics["leftDiff"] <= 1.5 and metrics["rightDiff"] <= 1.5, f"alignment diff too large: {metrics}"

            # Focus empty textarea and press Tab -> fills suggestion cleanly without submitting
            ta = page.locator("#sessionFollowupInput")
            ta.click()
            page.keyboard.press("Tab")
            filled_val = ta.input_value()
            assert filled_val == "帮我微调流式折叠动画，并补一条单测防回归", f"Tab did not fill expected text: {filled_val!r}"
            assert page.evaluate("() => document.activeElement?.id") == "sessionFollowupInput"

            # Screenshot 2: desktop dark after Tab fill
            page.screenshot(path=str(out_dir / "02_session_dark_after_tab.png"))

            # When textarea already has text, pressing Tab must NOT overwrite text
            ta.fill("手动输入的追问")
            page.keyboard.press("Tab")
            assert ta.input_value() == "手动输入的追问"

            # When slash menu is open, Tab should not trigger followup hint fill
            ta.click()
            ta.fill("/")
            page.wait_for_timeout(120)
            page.keyboard.press("Tab")
            val_after_slash = ta.input_value()
            assert val_after_slash != "帮我微调流式折叠动画，并补一条单测防回归"

            # Clear and test light theme screenshot
            ta.fill("")
            page.evaluate("() => { localStorage.setItem('apliot_theme', 'light'); document.documentElement.dataset.theme = 'light'; }")
            page.wait_for_timeout(120)
            light_ph_color = page.evaluate("""() => {
                const el = document.getElementById('sessionFollowupInput');
                return getComputedStyle(el, '::placeholder').color;
            }""")
            assert light_ph_color == "rgb(161, 161, 170)", f"expected soft light placeholder #A1A1AA, got {light_ph_color!r}"
            page.screenshot(path=str(out_dir / "03_session_light_placeholder.png"))

            # Test Pixel Office briefing reply box (#officeBriefingReplyInput)
            page.evaluate(f"() => {{ page = 'office'; officeState.briefingTaskId = {done_tid!r}; fetchOfficeTaskDetail({done_tid!r}); render(); }}")
            page.wait_for_selector("#officeBriefingReplyInput", timeout=10000)
            page.wait_for_function(
                """() => {
                    const el = document.getElementById('officeBriefingReplyInput');
                    return el && el.dataset.tabSuggestion === '帮我微调流式折叠动画，并补一条单测防回归';
                }""",
                timeout=8000,
            )
            br_ta = page.locator("#officeBriefingReplyInput")
            br_ph_color = page.evaluate("""() => {
                const el = document.getElementById('officeBriefingReplyInput');
                return getComputedStyle(el, '::placeholder').color;
            }""")
            assert br_ph_color == "rgb(161, 161, 170)", f"expected soft office briefing placeholder #A1A1AA, got {br_ph_color!r}"
            page.screenshot(path=str(out_dir / "04_office_briefing_placeholder.png"))
            br_ta.click()
            page.keyboard.press("Tab")
            assert br_ta.input_value() == "帮我微调流式折叠动画，并补一条单测防回归"
            assert page.evaluate("() => officeState.briefingReplyDraft") == "帮我微调流式折叠动画，并补一条单测防回归"
            assert len(llm_calls) == 1, f"cached hint should not call LLM again, got {len(llm_calls)}"

            # Mobile viewport 390x844 check (no Tab suffix on mobile, zero horizontal overflow)
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844})
            mob_page = mob_ctx.new_page()
            mob_page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            mob_page.on("pageerror", lambda err: page_errors.append(str(err)))
            mob_page.goto(base_url + "/#pair=mob-hint", wait_until="networkidle")
            mob_page.wait_for_selector("#root", timeout=10000)
            mob_page.evaluate("""async (tid) => {
                await refresh();
                await openSession('task', tid);
            }""", done_tid)
            mob_page.wait_for_selector("#sessionFollowupInput", timeout=10000)
            mob_page.wait_for_function(
                """() => {
                    const el = document.getElementById('sessionFollowupInput');
                    return el && el.dataset.tabSuggestion === '帮我微调流式折叠动画，并补一条单测防回归';
                }""",
                timeout=8000,
            )
            mob_ph = mob_page.locator("#sessionFollowupInput").get_attribute("placeholder") or ""
            assert mob_ph == "帮我微调流式折叠动画，并补一条单测防回归", f"mobile placeholder should omit Tab suffix: {mob_ph!r}"
            overflow = mob_page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "mobile horizontal overflow detected"
            mob_page.screenshot(path=str(out_dir / "05_mobile_placeholder.png"))

            assert not console_errors, f"console errors: {console_errors}"
            assert not page_errors, f"page errors: {page_errors}"
            print("OK: followup hint UI + Tab autofill verified across desktop dark/light, office briefing, and mobile.")
            browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
