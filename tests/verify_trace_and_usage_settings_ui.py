"""Playwright E2E + visual review for:
1) Removing the redundant bottom trace row (`依据与校验` / `执行与验收过程`) from delivered
   multi-stage sessions while keeping on-demand modal access from message/session menus.
2) Folding the left-rail Usage icon into Settings -> 用量与额度 (`#set-sec-usage`).
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import acp_client, usage
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now

OUT_DIR = Path(
    os.environ.get(
        "APLIOT_UI_SCREENSHOTS",
        "/tmp/veeco-trace-usage-shots",
    )
)


def _assert_no_bare_selects(page) -> None:
    bad = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.closest('.select-pill.is-custom-picker')) return false;
        const r = s.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    }).length""")
    assert bad == 0, f"Found {bad} bare <select> element(s)"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-trace-usage-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        s = Store(folder)
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "step": 2})),
            )
            # Multi-stage 'research' task that previously rendered `.session-trace-row`
            tid = create_candidate(db, {
                "line": "personal",
                "title": "验证会话底部简洁排版与用量收拢至设置",
                "body": "核查新版批注与会话底部结果行是否干爽简洁。",
                "flow": "research",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "附真实构建验证与改动说明",
            })
            confirm(db, [{"id": tid, "version": 1}])
            # Complete all stages of research flow until done
            for idx in range(4):
                job = claim(db, {"antigravity"})
                if not job:
                    break
                if idx == 0:
                    out = (
                        "收到，新版结构化批注与截图都已完整送达：\n\n"
                        "- **结构化数据**：JSON 解析清晰，准确指向目标元素。\n"
                        "- **截图效果**：选框紧贴目标元素，编号徽章已外移不再遮挡正文。"
                    )
                else:
                    out = "验收通过：信息完整准确，依据 Open-Meteo 实时日志与代码核验无误。"
                acp_u = acp_client._normalize_acp_usage(
                    {
                        "inputTokens": 42000,
                        "outputTokens": 6500,
                        "cachedReadTokens": 120000,
                        "cachedWriteTokens": 0,
                        "totalTokens": 168500,
                    },
                    context_tokens=38700,
                    context_window=1048576,
                )
                finish(db, job, {
                    "pass": True,
                    "output": out,
                    "model": "gemini-4-neon-high",
                    "usage": acp_u,
                })
            # Record another usage sample so model/line breakdown looks rich
            usage.record_usage(
                db,
                task_id=tid,
                line_id="personal",
                stage=0,
                engine="codex",
                model="gpt-5.4",
                usage_data={
                    "input_tokens": 18000,
                    "output_tokens": 4200,
                    "cache_read_tokens": 9000,
                },
                created=now() - 3600,
            )

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"

        browser = p.chromium.launch(channel="chrome", headless=True)
        errors: list[str] = []

        def open_paired_page(width: int, height: int, code: str):
            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(f"{code}:pageerror:{e}"))
            page.on(
                "console",
                lambda m: errors.append(f"{code}:console:{m.text}")
                if ("Content Security Policy" in m.text or m.type == "error")
                else None,
            )
            page.goto(f"{base}/#pair={code}", wait_until="domcontentloaded")
            page.locator(".mc-home-page, #officeCanvas, .agent-workspace").first.wait_for()
            return page

        try:
            # 1. Desktop Dark (1440x900)
            b = open_paired_page(1440, 900, "tu-desktop")
            b.evaluate("""() => {
              applyTheme('dark', true);
              applyBubbleSkin('codex', true);
              render();
            }""")
            # Verify left rail no longer has Usage icon
            assert b.locator('#nav [data-key="usage"]').count() == 0, "Left rail must not contain usage icon"
            # Open delivered multi-stage session
            b.evaluate(f"openSession('task', '{tid}')")
            b.locator(".session-workspace .theater-msg.is-delivery").wait_for()
            b.wait_for_timeout(120)
            _assert_no_bare_selects(b)

            # Assert redundant trace row is gone from session stream
            assert b.locator(".session-stream .session-trace-row").count() == 0
            assert b.locator(".session-stream .theater-audit-box").count() == 0
            assert b.locator(".session-stream #sessionProcessDetails").count() == 0
            stream_txt = b.locator(".session-stream").inner_text()
            assert "依据与校验" not in stream_txt, stream_txt
            assert "执行与验收过程" not in stream_txt, stream_txt

            # Assert pixel alignment between stream and composer
            align = b.evaluate("""() => {
              const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
              return {
                l: st && comp ? Math.abs(st.left - comp.left) : 999,
                r: st && comp ? Math.abs(st.right - comp.right) : 999,
              };
            }""")
            assert align["l"] <= 1.5 and align["r"] <= 1.5, align
            b.screenshot(path=str(OUT_DIR / "01-session-clean-dark.png"))

            # Click message '...' menu -> open trace modal
            b.locator('.session-msg-actions [data-cmd="msgmoremenu"]').click()
            b.locator('#apMsgActionsMenu [data-cmd="sessiontrace"]').wait_for(state="visible")
            b.screenshot(path=str(OUT_DIR / "02-session-msgmenu-dark.png"))
            b.locator('#apMsgActionsMenu [data-cmd="sessiontrace"]').click()
            b.locator("#modal.session-trace-dialog .session-trace-modal").wait_for(state="visible")
            modal_txt = b.locator("#modal .session-trace-modal").inner_text()
            assert "依据与校验" in modal_txt and "SHA-256:" in modal_txt and "执行与验收过程" in modal_txt, modal_txt
            b.screenshot(path=str(OUT_DIR / "03-session-trace-modal-dark.png"))
            b.locator("#modal #close").click()
            b.wait_for_function("() => !document.getElementById('modal').open")

            # Desktop Light session capture
            b.evaluate("""() => {
              applyTheme('light', true);
              applyBubbleSkin('auto', true);
              render();
            }""")
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "04-session-clean-light.png"))

            # 2. Open Settings -> 用量与额度 (Dark & Light + RichPicker Popover)
            b.evaluate("""() => {
              applyTheme('dark', true);
              applyBubbleSkin('codex', true);
              render();
            }""")
            b.locator('#settingsNav [data-cmd="page"][data-key="settings"]').click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-usage"]').click()
            b.locator("#settingsModalRoot #set-sec-usage #usagePage").wait_for(state="visible")
            b.wait_for_timeout(200)
            _assert_no_bare_selects(b)
            u_txt = b.locator("#settingsModalRoot #usagePage").inner_text()
            assert "总 Token" in u_txt and "按模型消耗" in u_txt and "gemini-4-neon-high" in u_txt, u_txt
            assert b.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            # Check horizontal overflow inside settings scroll pane
            pane_overflow = b.evaluate("""() => {
              const sc = document.querySelector('#settingsModalRoot .set-pane-scroll');
              return sc ? (sc.scrollWidth - sc.clientWidth) : 999;
            }""")
            assert pane_overflow <= 2, f"Settings usage pane overflowed by {pane_overflow}px"
            b.screenshot(path=str(OUT_DIR / "05-settings-usage-dark.png"))

            # Open line filter richPicker inside settings modal -> verify popover visible above modal
            b.locator('#settingsModalRoot [data-picker-trigger="usageLinePicker"]').click()
            b.locator("#apPopover .ap-popover-opt").first.wait_for(state="visible")
            b.wait_for_timeout(200)
            b.screenshot(path=str(OUT_DIR / "06-settings-usage-picker-dark.png"))
            b.keyboard.press("Escape")

            # Light theme Settings -> 用量与额度
            b.evaluate("applyTheme('light', true); render();")
            b.wait_for_timeout(140)
            b.screenshot(path=str(OUT_DIR / "07-settings-usage-light.png"))

            # Verify legacy command('page', 'usage') seamlessly routes into Settings -> set-sec-usage
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.wait_for_function("() => document.getElementById('settingsModalRoot').hidden")
            b.evaluate("command('page', 'usage')")
            b.locator("#settingsModalRoot #set-sec-usage #usagePage").wait_for(state="visible")
            b.locator('#settingsModalRoot .set-modal-close').click()

            # 3. Mobile 390x844
            a = open_paired_page(390, 844, "tu-mobile")
            a.evaluate("applyTheme('dark', true); applyBubbleSkin('codex', true); render();")
            # Verify mobile drawer does NOT contain standalone Usage item
            a.locator('[data-cmd="mopendrawer"]:visible').first.click()
            a.locator(".mc-drawer-panel").wait_for(state="visible")
            assert a.locator('.mc-drawer-panel [data-cmd="page"][data-key="usage"]').count() == 0
            a.locator('.mc-drawer-nav-item[data-cmd="page"][data-key="settings"]').click()
            a.locator(".mc-drawer-panel").wait_for(state="detached")
            a.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-usage"]').click()
            a.locator("#set-sec-usage #usagePage").wait_for(state="visible")
            a.wait_for_timeout(160)
            _assert_no_bare_selects(a)
            assert a.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            a.screenshot(path=str(OUT_DIR / "08-mobile-settings-usage-390.png"))

            # Mobile session view clean bottom + session menu trace modal
            a.evaluate(f"openSession('task', '{tid}')")
            a.locator(".session-workspace .theater-msg.is-delivery").wait_for()
            a.wait_for_timeout(120)
            assert a.locator(".session-stream .session-trace-row").count() == 0
            assert a.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            a.screenshot(path=str(OUT_DIR / "09-mobile-session-clean-390.png"))
            a.locator('[data-cmd="msessionmenu"]:visible').first.click()
            a.locator('.mc-pop-item[data-cmd="sessiontrace"]').click()
            a.locator("#modal.session-trace-dialog .session-trace-modal").wait_for(state="visible")
            a.locator("#modal #close").click()
            a.wait_for_function("() => !document.getElementById('modal').open")

            browser.close()
        finally:
            server.shutdown()

    assert not errors, f"Console/CSP/Page errors: {errors}"
    print("TRACE_AND_USAGE_SETTINGS_UI_OK", len(list(OUT_DIR.glob("*.png"))), "screenshots saved")


if __name__ == "__main__":
    main()
