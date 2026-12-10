"""Playwright E2E + visual review for accurate token usage & context meter."""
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
        "/tmp/veeco-token-meter-shots",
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
            "DEEPSEEK_API_KEY": "sk-token-meter-dummy",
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
            # Task 1: Multi-tool Antigravity ACP task with huge cumulative cache_read (4.4M) but actual 88.5k / 1M context
            tid_actual = create_candidate(db, {
                "line": "personal",
                "title": "Token 实测上下文窗口核验",
                "body": "核对多轮工具调用后的上下文窗口占用与累计计费消耗是否分离准确。",
                "flow": "quick",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "完整回应",
            })
            confirm(db, [{"id": tid_actual, "version": 1}])
            job_a = claim(db, {"antigravity"})
            acp_u = acp_client._normalize_acp_usage(
                {
                    "inputTokens": 223040,
                    "outputTokens": 37653,
                    "cachedReadTokens": 4442819,
                    "cachedWriteTokens": 0,
                    "totalTokens": 4703512,
                },
                context_tokens=88500,
                context_window=1048576,
            )
            finish(db, job_a, {
                "output": "已完成排查：\n\n- 当前上下文占用采用 ACP `usage_update` 实时窗口值（`88.5k / 1M`）。\n- 累计计费消耗独立统计（含缓存读取 `4.4M`），不再把累计缓存错算进当前窗口。",
                "model": "gemini-4-neon-high",
                "usage": acp_u,
            })

            # Task 2: Fresh task with no usage_records -> estimated (~ prefix)
            tid_est = create_candidate(db, {
                "line": "personal",
                "title": "未上报用量任务的估算回退",
                "body": "你好啊",
                "flow": "quick",
                "agent": "antigravity",
                "reviewer": "antigravity",
                "criteria": "完整回应",
            })
            confirm(db, [{"id": tid_est, "version": 1}])
            job_e = claim(db, {"antigravity"})
            finish(db, job_e, {"output": "你好！这边已经准备好了。"})

            # Task 3: High occupancy (>= 60%) to verify warn state & compact button
            tid_high = create_candidate(db, {
                "line": "personal",
                "title": "高上下文占用与一键压缩验证",
                "body": "长会话已接近窗口阈值，核对 60% 告警与压缩后回落。",
                "flow": "quick",
                "agent": "codex",
                "reviewer": "codex",
                "criteria": "完整回应",
            })
            confirm(db, [{"id": tid_high, "version": 1}])
            job_h = claim(db, {"codex"})
            finish(db, job_h, {
                "output": "已整理长对话阶段结论。",
                "model": "gpt-5",
                "usage": {
                    "input_tokens": 90000,
                    "output_tokens": 12000,
                    "cache_read_tokens": 600000,
                    "cache_reported": True,
                    "context_tokens": 280000,
                    "context_window": 400000,
                },
            })

            # Seed one DeepSeek record (verify non-double-counted cache) + one local Ollama record
            ds_u = usage.extract_usage_from_response({
                "usage": {
                    "prompt_tokens": 10000,
                    "completion_tokens": 1000,
                    "prompt_cache_hit_tokens": 8000,
                    "prompt_cache_miss_tokens": 2000,
                }
            })
            usage.record_usage(
                db,
                task_id="seed-ds",
                line_id="personal",
                stage=0,
                engine="deepseek",
                model="deepseek-chat",
                usage_data=ds_u,
            )
            usage.record_usage(
                db,
                task_id="seed-ollama",
                line_id="personal",
                stage=0,
                engine="model:conn_ollama",
                model="qwen3:4b-instruct-2507-q4_K_M",
                usage_data={"input_tokens": 8000, "output_tokens": 400, "cache_reported": False},
            )

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors: list[str] = []

        def open_paired_page(width: int, height: int, code: str):
            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on(
                "console",
                lambda m: errors.append(m.text)
                if ("Content Security Policy" in m.text or m.type == "error")
                else None,
            )
            page.goto(f"{url}/#pair={code}")
            page.locator(".mc-home-page, #officeCanvas, .agent-workspace").first.wait_for()
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'dark');
              document.documentElement.classList.add('skin-codex');
              localStorage.setItem('apliot.theme.v1', 'dark');
              localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
            }""")
            return page

        try:
            b = open_paired_page(1440, 900, "tok-desktop")

            # 1. Usage dashboard (verify ACP cache_reported included -> high cache hit rate, non-zero saved cost)
            b.evaluate("page = 'usage'; render();")
            b.locator("#usagePage").wait_for()
            _assert_no_bare_selects(b)
            u_txt = b.locator("#usagePage").inner_text()
            assert "缓存命中率" in u_txt and "—" not in u_txt.split("缓存命中率")[1][:12], u_txt
            assert "gemini-4-neon-high" in u_txt and "deepseek-chat" in u_txt, u_txt
            b.screenshot(path=str(OUT_DIR / "01-usage-dashboard-dark.png"))

            # 2. Actual measured context meter in above-composer bar (dark & light, no duplicate in message footer)
            b.evaluate(f"openSession('task', '{tid_actual}')")
            b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").wait_for()
            _assert_no_bare_selects(b)
            assert b.locator(".session-answer-footer .ap-ctx-pill").count() == 0
            pill = b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx")
            ptxt = pill.inner_text()
            ptitle = pill.get_attribute("title") or ""
            assert pill.get_attribute("data-ctx-source") == "actual", ptxt
            assert "88.5K / 1M" in ptxt and not ptxt.startswith("~"), ptxt
            assert "tokens" not in ptxt, ptxt
            assert "当前上下文占用（实测）" in ptitle and "8.4%" in ptitle and "本任务累计消耗" in ptitle and "缓存读取 4.4M" in ptitle, ptitle
            align = b.evaluate("""() => {
              const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
              return {
                l: st && comp ? Math.abs(st.left - comp.left) : 999,
                r: st && comp ? Math.abs(st.right - comp.right) : 999,
              };
            }""")
            assert align["l"] <= 1.5 and align["r"] <= 1.5, align
            b.screenshot(path=str(OUT_DIR / "02-ctx-actual-dark.png"))

            # Light theme visual capture (real light theme + light bubbleSkin)
            b.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'light');
              document.documentElement.classList.remove('skin-codex');
              document.body.classList.remove('skin-codex');
              localStorage.setItem('apliot.theme.v1', 'light');
              localStorage.setItem('apliot.bubbleSkin.v1', 'light');
              if (typeof render === 'function') render();
            }""")
            b.wait_for_timeout(150)
            b.screenshot(path=str(OUT_DIR / "03-ctx-actual-light.png"))
            b.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'dark');
              document.documentElement.classList.add('skin-codex');
              document.body.classList.add('skin-codex');
              localStorage.setItem('apliot.theme.v1', 'dark');
              localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
              if (typeof render === 'function') render();
            }""")
            b.wait_for_timeout(150)

            # 3. Estimated fallback context meter (~ prefix)
            b.evaluate(f"openSession('task', '{tid_est}')")
            b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").wait_for()
            assert b.locator(".session-answer-footer .ap-ctx-pill").count() == 0
            epill = b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx")
            etxt = epill.inner_text()
            etitle = epill.get_attribute("title") or ""
            assert epill.get_attribute("data-ctx-source") == "estimated", etxt
            assert etxt.startswith("~") and "/ 1M" in etxt and "tokens" not in etxt, etxt
            assert "当前上下文占用（估算）" in etitle, etitle

            # 4. High occupancy (>=60%) warn badge + compact drops meter
            b.evaluate(f"openSession('task', '{tid_high}')")
            b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx.is-warn .ap-ctx-compact-btn").wait_for()
            htxt = b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").inner_text()
            assert "280K / 400K" in htxt, htxt
            b.screenshot(path=str(OUT_DIR / "04-ctx-warn-compact-dark.png"))
            b.locator(".session-composer .ap-chat-footbar .ap-ctx-compact-btn").click()
            b.wait_for_function("() => !document.querySelector('.session-composer .ap-chat-footbar .ap-ctx-compact-btn')")
            after_src = b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").get_attribute("data-ctx-source")
            assert after_src == "estimated", after_src

            # 5. Mobile 390x844 responsive check
            m = open_paired_page(390, 844, "tok-mobile")
            m.evaluate(f"openSession('task', '{tid_actual}')")
            m.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").wait_for()
            assert m.locator(".session-answer-footer .ap-ctx-pill").count() == 0
            assert m.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            m_txt = m.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").inner_text()
            assert "88.5K / 1M" in m_txt, m_txt
            m.screenshot(path=str(OUT_DIR / "05-ctx-actual-mobile-390.png"))

            browser.close()
        finally:
            server.shutdown()

    assert not errors, f"Console/CSP/Page errors: {errors}"
    print("OK verify_token_meter_ui passed;", len(list(OUT_DIR.glob("*.png"))), "screenshots saved to", OUT_DIR)


if __name__ == "__main__":
    main()
