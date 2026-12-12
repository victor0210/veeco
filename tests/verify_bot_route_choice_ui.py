"""Headless Playwright E2E + visual verification for the Bot 10s project route choice dock."""
from __future__ import annotations

import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, line_context, line_routing, providers
from workbench.server import handler
from workbench.store import Store, digest, now


def main() -> None:
    shots_dir = Path(os.environ.get("VEECO_ROUTE_UI_SHOTS") or "") if os.environ.get("VEECO_ROUTE_UI_SHOTS") else None
    if shots_dir:
        shots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        store = Store(root)
        with store.tx() as db:
            db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_alpha', 'veeco')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_beta', 'vmeg-tkp')")
            db.execute("INSERT INTO lines(id, name) VALUES('line_gamma', 'vmeg-core')")
            for dname in ("veeco", "tkp", "core"):
                (root / dname).mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "line_alpha", "root_path": str(root / "veeco")})
            line_context.save_line_context(db, {"line": "line_beta", "root_path": str(root / "tkp")})
            line_context.save_line_context(db, {"line": "line_gamma", "root_path": str(root / "core")})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("route-choice-ui"), now() + 900))
            bot_hub.ensure_bot_thread(db, store_root=root)

        line_routing.invalidate_cache()
        fake_cli = [
            {"id": "codex", "label": "Codex", "enabled": True, "installed": True, "available": True, "models": [], "default_model": ""},
        ]
        with patch.object(providers, "list_cli_agents", return_value=fake_cli), \
             patch("workbench.server.wake_workers", lambda: None):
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
                    resp = page.request.post(f"{url}/api/pair", data={"code": "route-choice-ui", "device": "pw-test"})
                    assert resp.ok, resp.status
                    page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
                    page.on("console", lambda msg: console_errors.append(f"console.{msg.type}: {msg.text}") if msg.type == "error" else None)
                    page.reload()
                    page.wait_for_function("() => Boolean(data)")
                    page.evaluate("() => command('page', 'bot')")
                    page.wait_for_function("() => Boolean(botState && botState.threadLoaded && botState.loaded)")

                    # 1. Submit an ambiguous task prompt -> 10s route choice dock appears above #agentForm
                    prompt_text = "把这一组页面卡片的排序逻辑统一调整一下"
                    page.fill("#agentInput", prompt_text)
                    page.locator("#agentSend").click()
                    dock = page.locator(".bot-route-choice-dock")
                    expect(dock).to_be_visible(timeout=5000)
                    expect(dock.locator("[data-bot-rt-countdown]")).to_contain_text("后默认「个人工作」")
                    expect(dock.locator(".bot-rt-opt")).to_have_count(4)

                    # Pause countdown cleanly via click so visual captures are deterministic
                    dock.locator("[data-bot-rt-countdown]").click()
                    expect(dock.locator("[data-bot-rt-countdown]")).to_contain_text("已暂停")

                    # Verify Dark / Light / Mobile 390x844 geometry & screenshots
                    for w, h, theme, skin, name in (
                        (1440, 900, "dark", "codex", "route-choice-dark"),
                        (1440, 900, "light", "auto", "route-choice-light"),
                        (390, 844, "dark", "codex", "route-choice-mobile"),
                    ):
                        page.set_viewport_size({"width": w, "height": h})
                        page.evaluate("([th, sk]) => { applyTheme(th); applyBubbleSkin(sk); render(); }", [theme, skin])
                        page.wait_for_timeout(240)
                        expect(dock).to_be_visible()
                        geom = page.evaluate("""() => {
                            const d = document.querySelector('.bot-route-choice-dock').getBoundingClientRect();
                            const f = document.querySelector('#agentForm').getBoundingClientRect();
                            const docOverflow = document.documentElement.scrollWidth > window.innerWidth + 1;
                            return {
                                leftDiff: Math.abs(d.left - f.left),
                                rightDiff: Math.abs(d.right - f.right),
                                aboveForm: d.bottom <= f.top + 1,
                                inViewport: d.left >= 0 && d.right <= window.innerWidth + 1,
                                docOverflow,
                            };
                        }""")
                        assert geom["aboveForm"] and geom["inViewport"] and not geom["docOverflow"], (name, geom)
                        assert geom["leftDiff"] <= 1.5 and geom["rightDiff"] <= 1.5, (name, geom)
                        if shots_dir:
                            page.screenshot(path=shots_dir / f"{name}.png")

                    # 2. Cancel restores draft text into #agentInput and dismisses dock
                    page.set_viewport_size({"width": 1440, "height": 900})
                    dock.locator('[data-cmd="botroutecancel"]').click()
                    expect(dock).to_have_count(0)
                    expect(page.locator("#agentInput")).to_have_value(prompt_text)

                    # 3. Re-submit and click non-default candidate `vmeg-core` -> dispatches to `line_gamma`
                    page.locator("#agentSend").click()
                    expect(dock).to_be_visible(timeout=5000)
                    dock.locator('[data-cmd="botroutechoose"][data-key="line_gamma"]').click()
                    expect(dock).to_have_count(0, timeout=5000)
                    page.wait_for_function("() => !isChatSending && (data?.tasks || []).some(t => t.line === 'line_gamma')", timeout=8000)

                    # Verify learning was recorded on backend
                    with store.read() as db:
                        learned = line_routing.analyze_line_routing(db, "这一组页面卡片排序逻辑再微调一下")
                    assert learned["line"] == "line_gamma", learned

                    # 3b. Open "切换所属项目" popover on a task with high-score routing candidates & reasons:
                    # must show a clean project-name list with zero "建议" badges and zero reason descriptions.
                    page.evaluate("""() => {
                        const t = (data?.tasks || []).find(x => x && x.line === 'line_gamma');
                        if (!t) throw new Error('missing dispatched task');
                        t.line_routing = {
                            line: 'line_gamma',
                            level: 'high',
                            reason: '图中文字命中项目名「vmeg-core」',
                            candidates: [
                                { line: 'line_gamma', score: 6.0, reason: '图中文字命中项目名「vmeg-core」' },
                                { line: 'line_alpha', score: 4.2, reason: '图中文字命中项目名「veeco」' },
                                { line: 'line_beta', score: 3.5, reason: '图中文字命中仓库文件 `skill.md`' },
                            ],
                        };
                    }""")
                    line_btn = page.locator('[data-cmd="botreassignlinepicker"]').first
                    expect(line_btn).to_be_visible(timeout=5000)
                    line_btn.click()
                    pop = page.locator("#apPopover")
                    expect(pop).to_be_visible(timeout=3000)
                    pop_check = page.evaluate("""() => {
                        const p = document.getElementById('apPopover');
                        const titles = [...p.querySelectorAll('.ap-opt-title')].map(el => el.textContent.trim());
                        return {
                            ariaLabel: p.getAttribute('aria-label'),
                            badges: p.querySelectorAll('.ap-opt-badge').length,
                            descs: p.querySelectorAll('.ap-opt-desc').length,
                            titles,
                        };
                    }""")
                    assert pop_check["ariaLabel"] == "切换所属项目", pop_check
                    assert pop_check["badges"] == 0, pop_check
                    assert pop_check["descs"] == 0, pop_check
                    assert pop_check["titles"][-1] == "个人工作", pop_check
                    assert set(pop_check["titles"]) == {"veeco", "vmeg-core", "vmeg-tkp", "个人工作"}, pop_check
                    if shots_dir:
                        for w, h, theme, skin, name in (
                            (1440, 900, "dark", "codex", "reassign-picker-dark"),
                            (1440, 900, "light", "auto", "reassign-picker-light"),
                            (390, 844, "dark", "codex", "reassign-picker-mobile"),
                        ):
                            page.set_viewport_size({"width": w, "height": h})
                            page.evaluate("([th, sk]) => { if (typeof closeApPicker === 'function') closeApPicker(); applyTheme(th); applyBubbleSkin(sk); render(); }", [theme, skin])
                            page.wait_for_timeout(160)
                            page.locator('[data-cmd="botreassignlinepicker"]').first.click()
                            expect(page.locator("#apPopover")).to_be_visible(timeout=3000)
                            page.wait_for_timeout(180)
                            page.screenshot(path=shots_dir / f"{name}.png")
                        page.set_viewport_size({"width": 1440, "height": 900})
                        page.evaluate("() => { if (typeof closeApPicker === 'function') closeApPicker(); applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                        page.wait_for_timeout(120)
                        page.locator('[data-cmd="botreassignlinepicker"]').first.click()
                        expect(page.locator("#apPopover")).to_be_visible(timeout=3000)

                    # Clicking another project reassigns cleanly
                    page.locator('#apPopover .ap-popover-opt[data-value="line_alpha"]').click()
                    expect(page.locator("#apPopover")).to_have_count(0, timeout=3000)
                    page.wait_for_function("() => (data?.tasks || []).some(t => t.line === 'line_alpha')", timeout=5000)

                    # 4. Move pointer away from dock area, then verify 3s countdown auto-dispatches to default
                    page.mouse.move(12, 12)
                    page.evaluate("""() => {
                        openBotRouteChoice({
                            rawText: '整理下周工作清单并输出摘要',
                            opts: { isBot: true, attachments: [] },
                            preview: {
                                line: 'personal',
                                line_name: '个人工作',
                                default_line: 'personal',
                                default_line_name: '个人工作',
                                level: 'low',
                                needs_confirmation: true,
                                auto_confirm_sec: 3,
                                reason: '未识别到明确项目特征',
                                candidates: [
                                    { line: 'personal', line_name: '个人工作', is_default: true, reason: '默认兜底' },
                                    { line: 'line_alpha', line_name: 'veeco', is_default: false, reason: '图中文字命中项目名「veeco」' },
                                ],
                            },
                            isBotMatterChat: false,
                            prevBotThread: botState.thread,
                            prevAgentAtts: [],
                            prevCtxItems: [],
                            prevDraftText: '',
                            agentScopeKey: 'bot:global',
                        });
                    }""")
                    expect(dock).to_be_visible(timeout=3000)
                    # Open "更多…" popover on route choice dock -> must also omit .ap-opt-desc hit reasons
                    more_btn = dock.locator('[data-cmd="botroutemore"]')
                    expect(more_btn).to_be_visible(timeout=2000)
                    more_btn.click()
                    expect(page.locator("#apPopover")).to_be_visible(timeout=2000)
                    more_descs = page.evaluate("() => document.querySelectorAll('#apPopover .ap-opt-desc').length")
                    assert more_descs == 0, more_descs
                    page.mouse.move(12, 12)
                    page.evaluate("() => { if (typeof closeApPicker === 'function') closeApPicker(); if (botState?.pendingRouteChoice) { botState.pendingRouteChoice._manualPause = false; pauseBotRouteChoice(false); } }")
                    # Wait ~3.5s for 3s countdown to auto-confirm
                    page.wait_for_function("() => !botState?.pendingRouteChoice", timeout=6000)
                    page.wait_for_function(
                        "() => (data?.tasks || []).some(t => t.line === 'personal' && String(t.title || '').includes('整理下周工作清单'))",
                        timeout=8000,
                    )
                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()
            assert not console_errors, console_errors
    print("verify_bot_route_choice_ui: OK")


if __name__ == "__main__":
    main()
