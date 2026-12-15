"""Playwright E2E + visual verification for per-project default models & session isolation."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import line_context, providers
from workbench.server import handler, mutate, set_ui_prefs
from workbench.store import Store


def _assert_no_naked_selects(page) -> None:
    naked = page.evaluate(
        """() => Array.from(document.querySelectorAll('select')).filter(el => {
            if (el.classList.contains('sr-only') || el.closest('.select-pill')) return false;
            const r = el.getBoundingClientRect();
            const cs = getComputedStyle(el);
            return r.width > 1 && r.height > 1 && cs.display !== 'none' && cs.visibility !== 'hidden';
        }).map(el => el.id || el.name || el.outerHTML.slice(0, 80))"""
    )
    assert not naked, f"Found naked <select>: {naked}"


def _assert_no_horizontal_overflow(page) -> None:
    overflow = page.evaluate(
        "() => document.documentElement.scrollWidth - document.documentElement.clientWidth"
    )
    assert overflow <= 2, f"Unexpected horizontal overflow: {overflow}px"


def _assert_cascade_no_horizontal_overflow(page, popover_selector: str = "#apPopover.is-exec-cascade") -> None:
    report = page.evaluate(
        """(sel) => {
            const pop = document.querySelector(sel);
            if (!pop) return { ok: false, reason: 'popover not found' };
            const lists = Array.from(pop.querySelectorAll('.ap-cascade-list'));
            const issues = [];
            for (const list of lists) {
                const cs = getComputedStyle(list);
                if (list.scrollWidth > list.clientWidth + 1) {
                    issues.push(`list horizontal overflow: scrollWidth=${list.scrollWidth} > clientWidth=${list.clientWidth}, overflowX=${cs.overflowX}`);
                }
                const lr = list.getBoundingClientRect();
                for (const item of list.querySelectorAll('.ap-cascade-row-wrap, .ap-cascade-foot-btn')) {
                    const r = item.getBoundingClientRect();
                    if (r.width === 0 || r.height === 0) continue;
                    if (r.left < lr.left - 1.5 || r.right > lr.right + 1.5) {
                        issues.push(`item clipped: text=${item.innerText.trim().slice(0, 40)} item=[${r.left.toFixed(1)},${r.right.toFixed(1)}] list=[${lr.left.toFixed(1)},${lr.right.toFixed(1)}]`);
                    }
                }
            }
            return { ok: issues.length === 0, count: lists.length, issues };
        }""",
        popover_selector,
    )
    assert report.get("ok"), f"Cascade popover horizontal overflow/clipping: {report}"


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOTS_DIR", "/tmp/veeco-project-default-model-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        store = Store(tmp_path / "store")

        with patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe, custom_override="": f"/usr/local/bin/{exe}" if exe in ("codex", "claude", "agy") else None,
        ), patch(
            "workbench.server.available",
            return_value={"codex", "claude", "antigravity"},
        ):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "claude", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                # orgnewthread must open the independent project composer in this test.
                from workbench import bot_hub
                bot_hub.update_config(db, {"single_entry": False})
                set_ui_prefs(db, {"preferred_exec_agent": "antigravity", "line": ""})

                ops = mutate(
                    db,
                    "/api/line",
                    {
                        "name": "veeco-operations",
                        "default_agent": "codex",
                        "default_model_params": {"model": "gpt-5.4", "effort": "high"},
                    },
                )
                fe = mutate(
                    db,
                    "/api/line",
                    {
                        "name": "veeco-frontend",
                        "default_agent": "claude",
                        "default_model_params": {"model": "claude-sonnet-4-6", "effort": "medium"},
                    },
                )
                ops_id = ops["id"]
                fe_id = fe["id"]

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1280, "height": 820}, device_scale_factor=2)
                    page = ctx.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on(
                        "console",
                        lambda m: errors.append(f"console.{m.type}: {m.text}")
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    page.goto(base, wait_until="networkidle")
                    page.wait_for_selector("#agentInput", timeout=15000)
                    _assert_no_naked_selects(page)

                    # 1. Switch to dark theme and open Project Settings for veeco-operations
                    page.evaluate("() => { localStorage.setItem('apliot-theme', 'dark'); applyTheme('dark'); }")
                    page.evaluate(f"() => command('linecfg', {json.dumps(ops_id)})")
                    page.wait_for_selector("dialog#modal[open] #lineform", timeout=8000)
                    _assert_no_naked_selects(page)

                    profile = page.locator('#lineform [name="routing_brief"]')
                    profile.fill("内容运营、渠道分析与用户增长")
                    def_wrap = page.locator("#lineform .line-default-model-picker")
                    assert def_wrap.get_attribute("data-cascade-agent") == "codex"
                    def_params = json.loads(def_wrap.get_attribute("data-cascade-params") or "{}")
                    assert def_params.get("model") == "gpt-5.4"
                    assert def_params.get("effort") == "high"
                    assert not page.locator("#lineDefaultClearBtn").is_hidden()
                    page.screenshot(path=str(out_dir / "01-settings-dark.png"))

                    # Open cascade popover inside dialog#modal and verify top '跟随全局（未指定）' option
                    page.locator('[data-picker-trigger="lineDefaultExec"]').click()
                    pop = page.locator("dialog#modal[open] #apPopover.is-exec-cascade")
                    pop.wait_for(timeout=5000)
                    pop_txt = pop.inner_text()
                    assert "跟随全局（未指定）" in pop_txt, f"Missing follow-global option: {pop_txt}"
                    page.screenshot(path=str(out_dir / "02-settings-popover-dark.png"))

                    # Close popover, test light theme modal too
                    page.keyboard.press("Escape")
                    page.evaluate("() => { localStorage.setItem('apliot-theme', 'light'); applyTheme('light'); }")
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(out_dir / "03-settings-light.png"))

                    # Clear default via button, verify UI switches to 'none' and hides clear button, then re-save codex
                    page.locator("#lineDefaultClearBtn").click()
                    assert def_wrap.get_attribute("data-cascade-agent") == "none"
                    assert page.locator("#lineDefaultClearBtn").is_hidden()

                    # Save cleared state and verify backend cleared default_agent
                    page.locator('#lineform button[type="submit"]').click()
                    page.wait_for_selector("dialog#modal[open]", state="hidden", timeout=8000)
                    page.wait_for_function("() => !isLoading", timeout=8000)
                    with store.read() as db:
                        ctx_cleared = line_context.get_line_context(db, ops_id)
                        assert ctx_cleared["routing_brief"] == "内容运营、渠道分析与用户增长"
                        assert ctx_cleared["default_agent"] == "", ctx_cleared
                        assert ctx_cleared["default_model_params"] == {}, ctx_cleared

                    # Restore ops default back to codex gpt-5.4 high via API & refresh
                    with store.tx() as db:
                        line_context.save_line_context(
                            db,
                            {"line": ops_id, "default_agent": "codex", "default_model_params": {"model": "gpt-5.4", "effort": "high"}},
                        )
                    page.evaluate("() => refresh(false, { forceRender: true })")
                    page.wait_for_function("() => !isLoading", timeout=8000)
                    page.wait_for_function(
                        f"() => (data?.lines || []).find(l => l.id === {json.dumps(ops_id)})?.context?.default_agent === 'codex'",
                        timeout=8000,
                    )

                    # 2. New session on veeco-operations loads its project default
                    page.evaluate("() => { localStorage.setItem('apliot-theme', 'dark'); applyTheme('dark'); }")
                    page.evaluate(f"() => command('orgnewthread', {json.dumps(ops_id)})")
                    page.wait_for_selector("#agentInput", timeout=8000)
                    exec_wrap = page.locator("#agentForm .select-pill.is-exec-cascade")
                    assert exec_wrap.get_attribute("data-cascade-agent") == "codex", exec_wrap.get_attribute("data-cascade-agent")
                    exec_params = json.loads(exec_wrap.get_attribute("data-cascade-params") or "{}")
                    assert exec_params.get("model") == "gpt-5.4"
                    assert exec_params.get("effort") == "high"
                    page.screenshot(path=str(out_dir / "04-new-session-ops-default.png"))

                    # 3. Switching project dropdown (#agentLine) without touching model auto-switches to veeco-frontend default
                    page.evaluate(
                        f"""() => {{
                            const sel = document.getElementById('agentLine');
                            sel.value = {json.dumps(fe_id)};
                            sel.dispatchEvent(new Event('change', {{ bubbles: true }}));
                        }}"""
                    )
                    page.wait_for_timeout(150)
                    assert exec_wrap.get_attribute("data-cascade-agent") == "claude"
                    fe_params = json.loads(exec_wrap.get_attribute("data-cascade-params") or "{}")
                    assert fe_params.get("model") == "claude-sonnet-4-6"
                    assert fe_params.get("effort") == "medium"

                    # 4. Temporary switch inside veeco-operations stays session-only and never pollutes global or other projects
                    page.evaluate(f"() => command('orgnewthread', {json.dumps(ops_id)})")
                    page.wait_for_timeout(120)
                    assert exec_wrap.get_attribute("data-cascade-agent") == "codex"
                    page.evaluate(
                        """() => commitExecCascadeSelection({
                            scope: 'agent',
                            agent: 'antigravity',
                            modelParams: {},
                            triggerEl: document.querySelector('[data-picker-trigger="agentExecAgent"]'),
                        })"""
                    )
                    page.wait_for_timeout(120)
                    assert exec_wrap.get_attribute("data-cascade-agent") == "antigravity"
                    assert page.locator('[data-picker-trigger="agentExecAgent"]').evaluate("el => el.classList.contains('is-temp-override')")

                    # Open composer cascade popover: should show '恢复项目默认' & '设为「veeco-operations」默认模型'
                    page.locator('[data-picker-trigger="agentExecAgent"]').click()
                    cpop = page.locator("#apPopover.is-exec-cascade")
                    cpop.wait_for(timeout=5000)
                    cpop_txt = cpop.inner_text()
                    assert "恢复项目默认" in cpop_txt, cpop_txt
                    assert "设为「veeco-operations」默认模型" in cpop_txt, cpop_txt
                    _assert_cascade_no_horizontal_overflow(page)
                    page.screenshot(path=str(out_dir / "05-temp-override-popover.png"))

                    # Verify long default model label (e.g. Orchestrator (Neon) high) truncates cleanly with zero horizontal scrollbar
                    page.keyboard.press("Escape")
                    with store.tx() as db:
                        line_context.save_line_context(
                            db,
                            {
                                "line": ops_id,
                                "default_agent": "antigravity",
                                "default_model_params": {"model": "orchestrator-neon-high-preview", "effort": "high"},
                            },
                        )
                    page.evaluate("() => refresh(false, { forceRender: true })")
                    page.wait_for_function("() => !isLoading", timeout=8000)
                    page.evaluate(
                        """() => commitExecCascadeSelection({
                            scope: 'agent',
                            agent: 'codex',
                            modelParams: { model: 'gpt-5.4', effort: 'high' },
                            triggerEl: document.querySelector('[data-picker-trigger="agentExecAgent"]'),
                        })"""
                    )
                    page.wait_for_timeout(120)
                    page.locator('[data-picker-trigger="agentExecAgent"]').click()
                    cpop.wait_for(timeout=5000)
                    page.wait_for_timeout(200)
                    _assert_cascade_no_horizontal_overflow(page)
                    page.screenshot(path=str(out_dir / "05b-long-default-popover-dark.png"))
                    page.keyboard.press("Escape")
                    page.evaluate("() => { localStorage.setItem('apliot-theme', 'light'); applyTheme('light'); }")
                    page.wait_for_timeout(120)
                    page.locator('[data-picker-trigger="agentExecAgent"]').click()
                    cpop.wait_for(timeout=5000)
                    page.wait_for_timeout(200)
                    _assert_cascade_no_horizontal_overflow(page)
                    page.screenshot(path=str(out_dir / "05c-long-default-popover-light.png"))
                    page.evaluate("() => { localStorage.setItem('apliot-theme', 'dark'); applyTheme('dark'); }")
                    page.keyboard.press("Escape")
                    with store.tx() as db:
                        line_context.save_line_context(
                            db,
                            {"line": ops_id, "default_agent": "codex", "default_model_params": {"model": "gpt-5.4", "effort": "high"}},
                        )
                    page.evaluate("() => refresh(false, { forceRender: true })")
                    page.wait_for_function("() => !isLoading", timeout=8000)
                    page.evaluate(
                        """() => commitExecCascadeSelection({
                            scope: 'agent',
                            agent: 'antigravity',
                            modelParams: {},
                            triggerEl: document.querySelector('[data-picker-trigger="agentExecAgent"]'),
                        })"""
                    )
                    page.wait_for_timeout(120)
                    page.locator('[data-picker-trigger="agentExecAgent"]').click()
                    cpop.wait_for(timeout=5000)

                    # Click '恢复项目默认' -> immediately restores codex gpt-5.4 high
                    cpop.locator("[data-cascade-reset-line-default]").click()
                    page.wait_for_timeout(120)
                    assert exec_wrap.get_attribute("data-cascade-agent") == "codex"

                    # Temporary switch again, then switch away & open fresh new session on ops -> resets to project default!
                    page.evaluate(
                        """() => commitExecCascadeSelection({
                            scope: 'agent',
                            agent: 'antigravity',
                            modelParams: {},
                            triggerEl: document.querySelector('[data-picker-trigger="agentExecAgent"]'),
                        })"""
                    )
                    page.wait_for_timeout(80)
                    page.evaluate(f"() => command('orgnewthread', {json.dumps(fe_id)})")
                    page.wait_for_timeout(100)
                    assert exec_wrap.get_attribute("data-cascade-agent") == "claude"
                    page.evaluate(f"() => command('orgnewthread', {json.dumps(ops_id)})")
                    page.wait_for_timeout(100)
                    assert exec_wrap.get_attribute("data-cascade-agent") == "codex"
                    restored_p = json.loads(exec_wrap.get_attribute("data-cascade-params") or "{}")
                    assert restored_p.get("model") == "gpt-5.4"

                    # 5. Unconfigured project ('personal') switch writes ONLY byLine['personal'], NOT global
                    page.evaluate("() => { localStorage.setItem('apliot.lastExec.v1', JSON.stringify({ global: { agent: 'antigravity', params: {}, updatedAt: 1 }, byLine: {} })); }")
                    page.evaluate("() => command('orgnewthread', 'personal')")
                    page.wait_for_timeout(100)
                    page.evaluate(
                        """() => commitExecCascadeSelection({
                            scope: 'agent',
                            agent: 'claude',
                            modelParams: { model: 'claude-opus-4-6' },
                            triggerEl: document.querySelector('[data-picker-trigger="agentExecAgent"]'),
                        })"""
                    )
                    page.wait_for_timeout(120)
                    stored = page.evaluate("() => JSON.parse(localStorage.getItem('apliot.lastExec.v1') || '{}')")
                    assert stored.get("global", {}).get("agent") == "antigravity", f"Global polluted: {stored}"
                    assert stored.get("byLine", {}).get("personal", {}).get("agent") == "claude", f"Line not recorded: {stored}"

                    # 6. Mobile viewport (390x844) verification
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mpage = mctx.new_page()
                    mpage.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
                    mpage.goto(base, wait_until="networkidle")
                    mpage.wait_for_timeout(300)
                    mpage.evaluate(
                        f"""() => {{
                            line = {json.dumps(ops_id)};
                            mobileCodexState.compose.line = {json.dumps(ops_id)};
                            mobileCodexState.compose._agentTouched = false;
                            page = 'mcompose';
                            render();
                        }}"""
                    )
                    mpage.wait_for_selector("#mcCtxAgent", state="attached", timeout=8000)
                    _assert_no_naked_selects(mpage)
                    _assert_no_horizontal_overflow(mpage)
                    m_wrap = mpage.locator(".select-pill.is-exec-cascade").first
                    assert m_wrap.get_attribute("data-cascade-agent") == "codex"
                    mpage.screenshot(path=str(out_dir / "06-mobile-compose.png"))

                    assert not errors, f"Browser console/page errors: {errors}"
                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print(f"ALL PROJECT DEFAULT MODEL UI CHECKS PASSED ({out_dir})")


if __name__ == "__main__":
    run()
