"""Playwright E2E regression test for CLI model & effort persistence + session UX polish (5 items)."""
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_GROKBOT_ADAPTER": "",
            "APLIOT_CUA_DRIVER": "",
            "APLIOT_GROK_ROUTINES": "",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
         sync_playwright() as p:
        providers._CLI_MODEL_CACHE.pop("antigravity", None)
        s = Store(folder)
        with s.tx() as db:
            providers.save_cli_settings(db, s.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "claude", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "antigravity", "enabled": True})
            providers._save_persisted_cli_models(db, "antigravity", [
                {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
                {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
                {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
                {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
            ])
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        screenshots = os.environ.get("APLIOT_UI_SCREENSHOTS")

        def capture(page, name):
            if screenshots:
                path = Path(screenshots)
                path.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(path / (name + ".png")))

        def device(width, code):
            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" or "Content Security Policy" in m.text else None)
            page.goto(url + "/#pair=" + code)
            page.locator(".mc-home-page" if width <= 760 else "#agentInput, #officeCanvas").first.wait_for()
            return page

        def pick_option(page, select_id, value):
            page.locator(f'[data-picker-trigger="{select_id}"]').click()
            pop = page.locator("#apPopover")
            pop.wait_for(state="visible")
            pop.locator(f'.ap-popover-opt[data-value="{value}"]').click()
            pop.wait_for(state="detached")

        def finish_task(tid, reply_text, tag):
            with s.tx() as db:
                db.execute("INSERT OR REPLACE INTO steps(task,stage,output,agent,created) VALUES(?,0,?,'antigravity',?)", (tid, reply_text, now()))
                db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid, reply_text, tag, now()))
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))

        try:
            a, b = device(390, "phone-followup-mp"), device(1440, "desktop-followup-mp")

            # 1. Select Antigravity + Gemini 4 Neon (XHigh) in dark mode -> logo + "Gemini 4 Neon · 超高" (no CLI name prefix)
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)

            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop = b.locator("#apPopover.is-exec-cascade.is-dark")
            pop.wait_for(state="visible")
            pop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
            pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="v:gemini-4-neon"]').hover()
            pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-variant="gemini-4-neon-xhigh"]').click()
            pop.wait_for(state="detached")

            lbl = b.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text().strip()
            assert lbl == "Gemini 4 Neon · 超高", lbl
            assert b.locator('[data-picker-trigger="agentExecAgent"] .ap-opt-logo img[src*="antigravity.svg"]').count() == 1

            # 2. Switching project line while composing draft must preserve execParams
            pick_option(b, "agentLine", "personal")
            lbl_after_line = b.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text().strip()
            assert lbl_after_line == "Gemini 4 Neon · 超高", lbl_after_line

            # 3. Round 1 -> done -> composer has logo + model/effort and NO calendar button
            b.locator("#agentInput").fill("hello")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200) as r1:
                b.locator("#agentSend").click()
            tid = r1.value.json()["id"]

            finish_task(tid, "Hi! I'm ready—what can I help you with?", "smoke-r1")
            b.evaluate("refresh()")
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            f1_lbl = b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-picker-label').inner_text().strip()
            assert f1_lbl == "Gemini 4 Neon · 超高", f1_lbl
            assert b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-opt-logo img[src*="antigravity.svg"]').count() == 1
            assert b.locator('.session-composer-bar [data-cmd="schedfromsession"]').count() == 0

            # 4. Send Round 2 without touching picker -> running state checks:
            #    - single chevron (top summary chevron hidden, bottom live-line chevron visible)
            #    - turn dot rail keeps LATEST (2nd) dot active when short content fits viewport
            #    - expanding thinking details has NO single-stage "直接回复" box (.cf-work-stages)
            #    - collapsing thinking details STILL keeps LATEST (2nd) dot active
            #    - no calendar button in active composer bar
            b.locator("#sessionFollowupInput").fill("hello round 2")
            with b.expect_response(lambda res: res.url.endswith("/api/task/followup") and res.status == 200) as r2:
                b.locator("#sessionFollowupSend").click()
            assert r2.value.json()["agent"] == "antigravity"
            d2 = b.evaluate("async (id) => api('/api/task/' + encodeURIComponent(id))", tid)
            assert d2["model_params"] == {"model": "gemini-4-neon-xhigh"}, d2

            with s.tx() as db:
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (now(), tid))
            b.evaluate("refresh()")
            b.locator(".session-workspace .cf-work-live-line").wait_for(state="visible")
            assert b.locator('.session-composer-bar [data-cmd="schedfromsession"]').count() == 0
            assert not b.locator(".session-workspace .cf-work-summary .cf-work-chev").is_visible()
            assert b.locator(".session-workspace .cf-work-live-line .cf-work-chev").is_visible()
            assert b.locator(".session-workspace .ap-turn-dot.is-active").get_attribute("data-turn-index") == "2"
            capture(b, "running-single-chev-dark")

            # Expand thinking details -> single-stage quick flow must NOT render .cf-work-stages box
            b.locator(".session-workspace .cf-work-live-line").click()
            b.locator(".session-workspace .cf-work-details[open]").wait_for(state="visible")
            assert b.locator(".session-workspace .cf-work-summary .cf-work-chev").is_visible()
            assert b.locator(".session-workspace .cf-work-stages").count() == 0
            capture(b, "running-expanded-clean-dark")

            # Collapse thinking details -> turn dot MUST stay on latest (index 2), NOT jump to top (index 1)
            b.locator(".session-workspace .cf-work-summary").click()
            b.wait_for_timeout(120)
            assert b.locator(".session-workspace .ap-turn-dot.is-active").get_attribute("data-turn-index") == "2"

            # Re-open Round 2 thinking details, finish Round 2, then send Round 3 -> Round 3 MUST start collapsed!
            b.locator(".session-workspace .cf-work-live-line").click()
            b.locator(".session-workspace .cf-work-details[open]").wait_for(state="visible")

            finish_task(tid, "Hey again! Ready for round 2.", "smoke-r2")
            b.evaluate("refresh()")
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            f2_lbl = b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-picker-label').inner_text().strip()
            assert f2_lbl == "Gemini 4 Neon · 超高", f2_lbl
            assert b.locator(".session-workspace .ap-turn-dot.is-active").get_attribute("data-turn-index") == "2"
            capture(b, "followup-persisted-dark")

            # Navigate away & reopen task (resets local followup state), then send Round 3 -> model_params preserved AND thinking starts collapsed
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            b.evaluate("(id) => openSession('task', id)", tid)
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            b.locator("#sessionFollowupInput").fill("hello round 3")
            with b.expect_response(lambda res: res.url.endswith("/api/task/followup") and res.status == 200):
                b.locator("#sessionFollowupSend").click()
            d3 = b.evaluate("async (id) => api('/api/task/' + encodeURIComponent(id))", tid)
            assert d3["model_params"] == {"model": "gemini-4-neon-xhigh"}, d3
            assert b.locator(".session-workspace .cf-work-details[open]").count() == 0

            # 5. Switch model/effort via #sessionActiveAgent while paused -> finishes -> Round 4 keeps Codex High + OpenAI logo
            with s.tx() as db:
                db.execute("UPDATE tasks SET status='paused', updated=? WHERE id=?", (now(), tid))
            b.evaluate("refresh()")
            b.locator('[data-picker-trigger="sessionActiveAgent"]').wait_for(state="visible")
            b.locator('[data-picker-trigger="sessionActiveAgent"]').click()
            pop.wait_for(state="visible")
            pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
            pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="__default__"]').hover()
            pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            with b.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-effort="high"]').click()
            pop.wait_for(state="detached")

            finish_task(tid, "Codex high ready.", "smoke-r3")
            b.evaluate("refresh()")
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            f3_lbl = b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-picker-label').inner_text().strip()
            assert "高" in f3_lbl, f3_lbl
            assert b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-opt-logo img[src*="openai.svg"]').count() == 1

            b.locator("#sessionFollowupInput").fill("hello round 4 codex")
            with b.expect_response(lambda res: res.url.endswith("/api/task/followup") and res.status == 200):
                b.locator("#sessionFollowupSend").click()
            d4 = b.evaluate("async (id) => api('/api/task/' + encodeURIComponent(id))", tid)
            assert d4["agent"] == "codex" and d4["model_params"].get("effort") == "high", d4

            # 6. Light mode visual check & explicit reset back to CLI default clears model_params cleanly
            finish_task(tid, "Round 4 ok.", "smoke-r4")
            b.evaluate("refresh()")
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(b, "followup-persisted-light")

            b.locator('[data-picker-trigger="sessionFollowupAgent"]').click()
            pop_light = b.locator("#apPopover.is-exec-cascade.is-light")
            pop_light.wait_for(state="visible")
            pop_light.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
            pop_light.locator('.ap-cascade-panel.is-level-2 [data-cascade-l2-default="codex"]').wait_for(state="visible")
            with b.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                pop_light.locator('.ap-cascade-panel.is-level-2 [data-cascade-l2-default="codex"]').click()
            pop_light.wait_for(state="detached")
            reset_lbl = b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-picker-label').inner_text().strip()
            assert reset_lbl == "Codex", reset_lbl
            d5 = b.evaluate("async (id) => api('/api/task/' + encodeURIComponent(id))", tid)
            assert d5["model_params"] == {}, d5

            # 7. Mobile 390px view of same session has no horizontal overflow
            a.evaluate("(id) => refresh().then(() => openSession('task', id))", tid)
            a.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "followup-mobile-390")

            assert not errors, errors
            print("多轮追问保参与 5 项会话体验优化 E2E 回归全部通过。")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
