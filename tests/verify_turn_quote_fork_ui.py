"""End-to-end Playwright & visual verification for:
1. Per-turn quote button + text-selection floating quote bar + clickable jump-back badge on sent turns
2. @ mention menu "本会话轮次" group attaching quote chips cleanly
3. Fork / branch new session from historical round node with origin banner & context isolation
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import (
    Store,
    claim,
    confirm,
    continue_task,
    create_candidate,
    digest,
    finish,
    now,
)


def _complete_round(db, output: str) -> None:
    j0 = claim(db, {"codex"})
    assert j0 is not None
    finish(db, j0, {"output": output})
    j1 = claim(db, {"codex"})
    if j1:
        finish(db, j1, {"pass": True, "output": "ok"})


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-turn-quote-fork-review"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            tid = create_candidate(db, {
                "line": "personal",
                "title": "这个token是怎么计算的，准吗？",
                "body": "这个token是怎么计算的，准吗？",
                "flow": "brief",
                "agent": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])
            _complete_round(
                db,
                "结论：**不准，会明显低估真实上下文占用**。\n\n"
                "### 三、如果要改准，建议怎么做\n\n"
                "1. 分子优先取真实上报值 `input_tokens + cache_read_tokens + output_tokens`。\n"
                "2. 分母按具体模型窗口映射，兜底 `200k` / `128k`。\n",
            )
            continue_task(db, tid, {"prompt": "插播一个B问题：帮我看下右侧预览样式为什么暗", "agent": "codex"})
            _complete_round(db, "已提亮右侧代码预览主题色，并修复分栏拖拽手把光标。")

            # Add Round 3 with an explicit persisted quote pointing back to Round 1 so we verify jump-back badge rendering
            continue_task(db, tid, {
                "prompt": "回到最初的 token 方案，先按第 1 条改分子吧",
                "agent": "codex",
                "quotes": [{
                    "round": 1,
                    "role": "assistant",
                    "title": "第 1 轮 · 这个token是怎么计算的，准吗？",
                    "excerpt": "分子优先取真实上报值 input_tokens + cache_read_tokens + output_tokens。",
                    "anchor": "ses-r-1",
                }],
            })
            _complete_round(db, "明白，已围绕第 1 轮的分子口径调整上下文估算逻辑。")

            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-qf"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-qf"), now() + 900))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        errors: list[str] = []
        try:
            url = f"http://127.0.0.1:{port}"
            browser = p.chromium.launch(headless=True)

            # 1. Desktop Dark (Codex skin)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            page.goto(url + "/#pair=desk-qf", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            page.wait_for_selector(".session-stream .cf-quote-ref", timeout=8000)
            page.wait_for_timeout(250)

            # Verify persisted jump-back badge on Round 3 and click jump -> flashes Round 1
            assert page.locator('.cf-quote-ref[data-turn-jump="ses-r-1"]').count() == 1
            page.locator('.cf-quote-ref[data-turn-jump="ses-r-1"]').first.click()
            page.wait_for_timeout(200)
            assert page.locator('[data-turn-anchor="ses-r-1"] .is-turn-flash').count() == 1

            # Verify Feature 1a: click per-turn Quote button on Round 1
            page.locator('.cf-round[data-turn-round="1"] [data-cmd="quoteturn"]').first.click()
            page.wait_for_selector('#sessionFollowupForm .composer-ctx-chip.is-quote', timeout=5000)
            assert "第 1 轮" in page.locator('#sessionFollowupForm .composer-ctx-chip.is-quote').first.inner_text()

            # Verify Feature 1b: text-selection floating quote bar on Round 1 prose
            page.evaluate("""() => {
                const p = document.querySelector('.cf-round[data-turn-round="1"] .cf-prose li');
                if (!p || !p.firstChild) return;
                const range = document.createRange();
                range.selectNodeContents(p);
                const sel = window.getSelection();
                sel.removeAllRanges();
                sel.addRange(range);
                document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }));
            }""")
            page.wait_for_selector('#apQuoteSelectionBar.is-open', timeout=5000)
            page.screenshot(path=str(out_dir / "01_desktop_dark_selection_quote.png"))
            page.locator('#apQuoteSelectionBar [data-quote-sel-act]').click()
            page.wait_for_timeout(150)
            assert page.locator('#sessionFollowupForm .composer-ctx-chip.is-quote').count() == 2

            # Verify Feature 2: @ menu shows "本会话轮次" and attaches Round 2 quote chip
            inp = page.locator('#sessionFollowupInput')
            inp.click()
            inp.fill("@")
            page.wait_for_selector('#apAtPopover .ap-at-head:has-text("本会话轮次")', timeout=5000)
            page.screenshot(path=str(out_dir / "02_desktop_dark_at_turns.png"))
            page.locator('#apAtPopover .ap-at-item', has_text="第 2 轮").first.click()
            page.wait_for_timeout(150)
            assert page.locator('#sessionFollowupForm .composer-ctx-chip.is-quote').count() == 3
            assert inp.input_value() == ""

            # Verify alignment <= 1.5px with quote chips visible
            align = page.evaluate("""() => {
                const s = document.querySelector('.session-stream')?.getBoundingClientRect();
                const c = document.querySelector('.session-composer-box')?.getBoundingClientRect();
                if (!s || !c) return { dl: 0, dr: 0 };
                return { dl: Math.abs(s.left - c.left), dr: Math.abs(s.right - c.right) };
            }""")
            assert align["dl"] <= 1.5 and align["dr"] <= 1.5, f"Alignment drift: {align}"

            # Verify Feature 3: Fork from Round 1 -> opens clean branched session with origin banner & zero Round 2/3 noise
            page.locator('.cf-round[data-turn-round="1"] [data-cmd="forkturn"]').first.click()
            page.wait_for_selector('.session-stream .cf-fork-origin', timeout=8000)
            page.wait_for_timeout(250)
            fork_text = page.locator('.session-stream').inner_text()
            assert "分支自" in fork_text and "第 1 轮" in fork_text
            assert "分子优先取真实上报值" in fork_text
            assert "插播一个B问题" not in fork_text, "Forked session leaked Round 2!"
            page.screenshot(path=str(out_dir / "03_desktop_dark_forked_session.png"))

            # 2. Desktop Light theme on original multi-turn task with quote ref
            page.evaluate("""async (tid) => {
                localStorage.setItem('apliot_theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'default');
                document.documentElement.setAttribute('data-theme', 'light');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            page.wait_for_selector(".session-stream .cf-quote-ref", timeout=8000)
            page.locator('.cf-round[data-turn-round="1"] [data-cmd="quoteturn"]').first.click()
            page.wait_for_selector('#sessionFollowupForm .composer-ctx-chip.is-quote', timeout=5000)
            page.wait_for_timeout(200)
            page.screenshot(path=str(out_dir / "04_desktop_light_quote_chips.png"))
            ctx.close()

            # 3. Mobile 390x844 viewport
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mpage = mctx.new_page()
            mpage.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mpage.on("console", lambda msg: errors.append(f"mob-csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            mpage.goto(url + "/#pair=mob-qf", wait_until="networkidle")
            mpage.wait_for_function("() => typeof openSession === 'function' && Boolean(data && Array.isArray(data.tasks) && data.tasks.length > 0)", timeout=10000)
            mpage.evaluate("""async (tid) => {
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                document.documentElement.setAttribute('data-theme', 'dark');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            mpage.wait_for_selector(".session-stream .cf-quote-ref", timeout=8000)
            mpage.wait_for_timeout(200)
            overflow = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
            mpage.screenshot(path=str(out_dir / "05_mobile_dark_quote_ref.png"))
            mctx.close()
            browser.close()
            assert not errors, f"Console/CSP/page errors: {errors}"
            print(f"OK verify_turn_quote_fork_ui passed; 5 screenshots saved to {out_dir}")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    main()
