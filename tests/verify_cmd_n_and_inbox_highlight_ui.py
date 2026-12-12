"""Playwright E2E & visual verification for:
1. Command+N (Meta+n on macOS / Ctrl+n on non-Mac) shortcut to start a new session.
2. High-contrast Inbox active highlight + unmistakable exit bar in Light, Dark, Codex, and Mobile (390x844).
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workbench import bot_group, bot_hub, providers, secretary_store as ss
from workbench.server import handler
from workbench.store import Store, digest, now, uid

OUT_DIR = Path(
    os.environ.get(
        "VEECO_CMD_N_INBOX_SHOTS",
        os.environ.get("APLIOT_TASK_WORKSPACE", "/tmp/veeco-cmd-n-inbox-shots"),
    )
)
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _parse_rgb(css_color: str) -> tuple[float, float, float]:
    s = (css_color or "").strip().lower()
    if s.startswith("rgb"):
        inner = s[s.find("(") + 1 : s.rfind(")")]
        parts = [float(p.strip()) for p in inner.split(",")[:3]]
        return parts[0], parts[1], parts[2]
    return (0.0, 0.0, 0.0)


def _rel_lum(rgb: tuple[float, float, float]) -> float:
    def _ch(v: float) -> float:
        x = v / 255.0
        return x / 12.92 if x <= 0.03928 else math.pow((x + 0.055) / 1.055, 2.4)

    r, g, b = rgb
    return 0.2126 * _ch(r) + 0.7152 * _ch(g) + 0.0722 * _ch(b)


def _contrast_ratio(c1: str, c2: str) -> float:
    l1 = _rel_lum(_parse_rgb(c1))
    l2 = _rel_lum(_parse_rgb(c2))
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _seed_store(store: Store) -> tuple[str, str]:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("cmdn-inbox-ui"), now() + 3600))

        # Seed master bot thread with existing conversation turns
        mth = bot_hub.ensure_bot_thread(db, store_root=store.root)
        ts = now()
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (uid(), str(mth["id"]), "user", "帮我看一下今天的高优任务", "", "", "[]", "[]", ts),
        )
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (uid(), str(mth["id"]), "assistant", "今天有 1 项待拍板和 2 项进行中的任务。", "", "", "[]", "[]", ts + 1),
        )

        # Seed a sub-bot with a conversation message
        sub = bot_group.create_member(
            db,
            {
                "name": "Tiki",
                "shape": "cloud",
                "color": "green",
                "line": "veeco",
                "ctx_mode": "rw",
                "role": "工作线专项助手",
            },
            store_root=store.root,
        )
        sub_tid = str(sub.get("thread_id") or "")
        if sub_tid:
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), sub_tid, "user", "检查一下昨天的构建日志", "", "", "[]", "[]", ts + 2),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), sub_tid, "assistant", "昨日构建全部通过。", "", "", "[]", "[]", ts + 3),
            )

        # Seed matters in both main buckets and inbox
        m1 = ss.upsert_matter(
            db,
            line="personal",
            bucket="todo",
            sub_bucket="decision",
            title="看下这个是啥情况失败的？",
            one_line_meta="待拍板",
            priority_score=95,
        )
        ss.upsert_matter(
            db,
            line="veeco",
            bucket="tracking",
            sub_bucket="running",
            title="主线灰度回归检查",
            one_line_meta="1/2",
            priority_score=80,
        )
        for idx, (title, meta) in enumerate([
            ("邮箱助手 500 报错告警", "3条"),
            ("RequestHeaders 超时汇总", "12条"),
            ("日报同步完成通知", "2h"),
            ("接口异常状态码 405", "5h"),
        ]):
            ss.upsert_matter(
                db,
                line="personal",
                bucket="info",
                sub_bucket="digest",
                title=title,
                one_line_meta=meta,
                priority_score=40 - idx,
            )
        ss.upsert_matter(
            db,
            line="veeco",
            bucket="info",
            sub_bucket="muted",
            title="已静默：日常构建成功通知（18条）",
            one_line_meta="已静默",
            priority_score=10,
        )
        return str(sub["id"]), str(m1["id"])


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "cmdn-inbox-ui", "device": "pw-cmdn-inbox"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _assert_inbox_visual_prominence(page, label: str) -> None:
    metrics = page.evaluate("""() => {
        const rail = document.querySelector('#botTaskPanel');
        const btn = document.querySelector('.bot-v4-inbox-btn');
        const bar = document.querySelector('.bot-v4-inbox-bar');
        const exitBtn = document.querySelector('.bot-v4-inbox-bar .bot-v4-mode-reset');
        const newChatBtn = document.querySelector('.bot-v4-newchat');
        const rs = rail ? getComputedStyle(rail) : null;
        const bs = btn ? getComputedStyle(btn) : null;
        const bars = bar ? getComputedStyle(bar) : null;
        const es = exitBtn ? getComputedStyle(exitBtn) : null;
        return {
            railHasInboxClass: Boolean(rail?.classList.contains('is-inbox-mode')),
            btnActive: Boolean(btn?.classList.contains('is-active')),
            btnPressed: btn?.getAttribute('aria-pressed'),
            railBg: rs?.backgroundColor || '',
            btnBg: bs?.backgroundColor || '',
            btnInk: bs?.color || '',
            barBg: bars?.backgroundColor || '',
            barBorderColor: bars?.borderTopColor || '',
            barBoxShadow: bars?.boxShadow || '',
            barBorderLeftW: parseFloat(bars?.borderLeftWidth || '0'),
            exitBg: es?.backgroundColor || '',
            exitInk: es?.color || '',
            exitBorderW: parseFloat(es?.borderTopWidth || '0'),
            exitText: (exitBtn?.innerText || '').trim(),
            newChatTip: newChatBtn?.getAttribute('data-tip') || '',
            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
            bareSelects: Array.from(document.querySelectorAll('select')).filter(s => {
                if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
                const r = s.getBoundingClientRect();
                return r.width > 2 && r.height > 2;
            }).length,
        };
    }""")
    assert metrics["railHasInboxClass"], f"{label}: rail missing is-inbox-mode: {metrics}"
    assert metrics["btnActive"] and metrics["btnPressed"] == "true", f"{label}: inbox button not active: {metrics}"
    assert metrics["overflow"] <= 1, f"{label}: horizontal overflow: {metrics}"
    assert metrics["bareSelects"] == 0, f"{label}: bare <select> found: {metrics}"
    assert metrics["exitBorderW"] >= 1.0 and "返回任务" in metrics["exitText"], f"{label}: exit button lacks clear outline/label: {metrics}"
    assert ("⌘N" in metrics["newChatTip"]) or ("Ctrl+N" in metrics["newChatTip"]), f"{label}: + tooltip missing shortcut: {metrics}"

    btn_vs_rail = _contrast_ratio(metrics["btnBg"], metrics["railBg"])
    btn_ink_vs_bg = _contrast_ratio(metrics["btnInk"], metrics["btnBg"])
    assert btn_vs_rail >= 8.0, f"{label}: active Inbox button must strongly contrast rail (got {btn_vs_rail:.2f}): {metrics}"
    assert btn_ink_vs_bg >= 10.0, f"{label}: active Inbox icon must strongly contrast button bg (got {btn_ink_vs_bg:.2f}): {metrics}"
    assert metrics["barBg"] != metrics["railBg"], f"{label}: Inbox bar bg must visually separate from rail bg: {metrics}"
    assert metrics["barBoxShadow"] == "none", f"{label}: Inbox bar must not render left inset stripe box-shadow: {metrics}"
    assert metrics["barBorderLeftW"] <= 1.5, f"{label}: Inbox bar left border must stay uniform thin 1px: {metrics}"


def run_verify() -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    shortcut_combo = "Meta+n" if sys.platform == "darwin" else "Control+n"

    with tempfile.TemporaryDirectory(prefix="veeco-cmdn-inbox-") as td, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(td, "skills-home"),
            "NO_PROXY": "127.0.0.1,localhost",
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
        store = Store(Path(td))
        sub_id, matter_id = _seed_store(store)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            cname, cval = _pair_cookie(base)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                try:
                    # 1. Desktop Dark theme: test Cmd+N across states + Inbox highlight + screenshots
                    ctx = browser.new_context(viewport={"width": 1380, "height": 860}, device_scale_factor=2)
                    ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                    page = ctx.new_page()
                    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                    page.on("pageerror", lambda err: page_errors.append(str(err)))

                    page.goto(f"{base}/#bot", wait_until="networkidle")
                    page.wait_for_selector(".bot-v4-shell", timeout=10000)
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_function("() => document.documentElement.dataset.theme === 'dark'", timeout=5000)
                    page.wait_for_function("() => botState.threadLoaded && (botState.thread?.messages?.length || 0) >= 2", timeout=8000)

                    # 1a. Verify on macOS Ctrl+N inside #agentInput does NOT trigger new session
                    initial_tid = page.evaluate("() => String(botState.thread?.id || '')")
                    page.locator("#agentInput").click()
                    if sys.platform == "darwin":
                        page.keyboard.press("Control+n")
                        page.wait_for_timeout(200)
                        assert page.evaluate("() => String(botState.thread?.id || '')") == initial_tid, "Ctrl+N on macOS must not hijack Emacs next-line"

                    # 1b. Press Cmd+N WHILE focused inside #agentInput -> starts fresh Bot thread!
                    page.keyboard.press(shortcut_combo)
                    page.wait_for_function(
                        "prevId => botState.thread && String(botState.thread.id) !== prevId && (botState.thread.messages || []).length === 0",
                        arg=initial_tid,
                        timeout=8000,
                    )
                    assert page.evaluate("() => document.activeElement?.id === 'agentInput'"), "Cmd+N must focus #agentInput"
                    tid_after_1 = page.evaluate("() => String(botState.thread?.id || '')")

                    # 1c. Open a matter detail, press Cmd+N -> returns to chat mode with fresh empty thread & focuses #agentInput
                    page.locator(".bot-matter-row").first.click()
                    page.wait_for_function("() => botState.rightMode !== 'chat' && Boolean(botState.selectedMatterId)", timeout=8000)
                    page.wait_for_timeout(180)
                    page.keyboard.press(shortcut_combo)
                    page.wait_for_function(
                        "prevId => botState.rightMode === 'chat' && !botState.selectedMatterId && String(botState.thread?.id || '') === prevId && (botState.thread?.messages || []).length === 0",
                        arg=tid_after_1,
                        timeout=8000,
                    )
                    assert page.evaluate("() => document.activeElement?.id === 'agentInput'"), "Cmd+N from matter detail must focus #agentInput"

                    # 1d. Switch to sub-bot (Tiki), verify Cmd+N resets that sub-bot's thread & stays on sub-bot
                    page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{sub_id}"]').click()
                    page.wait_for_function(
                        "sid => botState.activeBotId === sid && (botState.thread?.messages?.length || 0) >= 2",
                        arg=sub_id,
                        timeout=8000,
                    )
                    sub_tid_before = page.evaluate("() => String(botState.thread?.id || '')")
                    page.wait_for_timeout(180)
                    page.keyboard.press(shortcut_combo)
                    page.wait_for_function(
                        "([sid, prevId]) => botState.activeBotId === sid && String(botState.thread?.id || '') !== prevId && (botState.thread?.messages?.length || 0) <= 1",
                        arg=[sub_id, sub_tid_before],
                        timeout=8000,
                    )
                    sub_tid_after = page.evaluate("() => String(botState.thread?.id || '')")

                    # 1e. Blocked when modal is open (create-bot modal)
                    page.locator('[data-cmd="botgroupopenmodal"]').click()
                    page.wait_for_selector(".bot-create-modal", timeout=5000)
                    page.wait_for_timeout(180)
                    page.keyboard.press(shortcut_combo)
                    page.wait_for_timeout(200)
                    assert page.locator(".bot-create-modal").is_visible(), "Cmd+N must not fire while create-bot modal is open"
                    assert page.evaluate("() => String(botState.thread?.id || '')") == sub_tid_after
                    page.keyboard.press("Escape")
                    page.wait_for_function("() => !document.querySelector('.bot-create-modal')", timeout=5000)

                    # 1f. From Settings overlay, Cmd+N closes Settings and focuses Bot chat
                    page.evaluate("() => { settingsOpen = true; render(); }")
                    page.wait_for_function("() => settingsOpen === true", timeout=5000)
                    page.wait_for_timeout(180)
                    page.keyboard.press(shortcut_combo)
                    page.wait_for_function(
                        "() => settingsOpen === false && page === 'bot' && botState.rightMode === 'chat'",
                        timeout=8000,
                    )

                    # 1g. From another page (team), Cmd+N returns to Bot chat
                    page.evaluate("() => command('page', 'team')")
                    page.wait_for_function("() => page === 'team'", timeout=5000)
                    page.wait_for_timeout(180)
                    page.keyboard.press(shortcut_combo)
                    page.wait_for_function(
                        "() => page === 'bot' && botState.rightMode === 'chat'",
                        timeout=8000,
                    )

                    # 1h. Native Electron menu IPC hook (__apliotOnNewSession) also triggers new session cleanly
                    page.locator(".bot-matter-row").first.click()
                    page.wait_for_function("() => botState.rightMode !== 'chat' && Boolean(botState.selectedMatterId)", timeout=8000)
                    page.wait_for_timeout(180)
                    page.evaluate("() => window.__apliotOnNewSession({ source: 'menu' })")
                    page.wait_for_function("() => botState.rightMode === 'chat' && !botState.selectedMatterId", timeout=8000)

                    # Switch back to master bot & clear transient toast for clean Inbox screenshots
                    page.locator('.bot-group-rail .bot-avatar-btn[data-key="master"]').click()
                    page.wait_for_function("() => botState.activeBotId === 'master'", timeout=5000)
                    page.evaluate("() => { const t = document.getElementById('toast'); if (t) { t.classList.remove('show'); t.textContent = ''; } }")

                    # 2. Inbox Highlight & Exit verification in Dark theme
                    page.locator(".bot-v4-inbox-btn").click()
                    page.wait_for_selector(".bot-v4-inbox-bar", timeout=8000)
                    page.wait_for_function("() => botState.tab === 'info' && botState.workspace?.tab === 'info' && !_botWsPromise", timeout=8000)
                    page.wait_for_timeout(180)
                    assert _rel_lum(_parse_rgb(page.evaluate("() => getComputedStyle(document.querySelector('#botTaskPanel')).backgroundColor"))) < 0.1, "Dark theme rail must actually be dark"
                    _assert_inbox_visual_prominence(page, "dark")
                    page.screenshot(path=str(OUT_DIR / "inbox-active-dark.png"))

                    # Click the prominent '返回事项' exit button in the bar -> exits cleanly
                    page.locator(".bot-v4-inbox-bar .bot-v4-mode-reset.is-inbox-exit").click()
                    page.wait_for_function("() => botState.tab === 'all' && !document.querySelector('.bot-v4-inbox-bar')", timeout=8000)
                    assert page.locator(".bot-v4-inbox-btn.is-active").count() == 0

                    # 3. Light theme verification
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); else document.documentElement.dataset.theme = 'light'; }")
                    page.locator(".bot-v4-inbox-btn").click()
                    page.wait_for_selector(".bot-v4-inbox-bar", timeout=8000)
                    page.wait_for_function("() => botState.tab === 'info' && !_botWsPromise", timeout=8000)
                    page.wait_for_timeout(180)
                    assert _rel_lum(_parse_rgb(page.evaluate("() => getComputedStyle(document.querySelector('#botTaskPanel')).backgroundColor"))) > 0.7, "Light theme rail must actually be light"
                    _assert_inbox_visual_prominence(page, "light")
                    page.screenshot(path=str(OUT_DIR / "inbox-active-light.png"))

                    # 3b. Codex bubble-skin verification
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); document.documentElement.dataset.bubbleSkin = 'codex'; }")
                    page.wait_for_timeout(120)
                    _assert_inbox_visual_prominence(page, "codex")
                    ctx.close()

                    # 4. Mobile 390x844 Dark verification
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                    mpage = mctx.new_page()
                    mpage.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                    mpage.on("pageerror", lambda err: page_errors.append(str(err)))
                    mpage.goto(f"{base}/", wait_until="networkidle")
                    mpage.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.dataset.theme = 'dark'; if (typeof command === 'function') command('page', 'bot'); }")
                    mpage.wait_for_selector(".bot-v4-shell", timeout=10000)
                    if mpage.locator('[data-cmd="botmobmore"]').first.is_visible():
                        mpage.locator('[data-cmd="botmobmore"]').first.click()
                        mpage.wait_for_selector('.bot-mob-sheet [data-cmd="botmobrail"]', timeout=5000)
                        mpage.locator('.bot-mob-sheet [data-cmd="botmobrail"]').first.click()
                    else:
                        mob_btn = mpage.locator('.bot-mob-rail-btn, [data-cmd="botmobrail"]').first
                        mob_btn.wait_for(state="visible", timeout=5000)
                        mob_btn.click()
                    mpage.wait_for_selector("#botTaskPanel.is-mobile-open", timeout=5000)
                    mpage.locator(".bot-v4-inbox-btn").click()
                    mpage.wait_for_selector(".bot-v4-inbox-bar", timeout=8000)
                    mpage.wait_for_function("() => botState.tab === 'info' && !_botWsPromise", timeout=8000)
                    mpage.wait_for_timeout(180)
                    _assert_inbox_visual_prominence(mpage, "mobile-dark")
                    mpage.screenshot(path=str(OUT_DIR / "inbox-active-mobile-dark.png"))
                    mctx.close()
                finally:
                    browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    assert not console_errors, f"Console errors: {console_errors}"
    assert not page_errors, f"Page errors: {page_errors}"
    print(f"OK: Cmd+N new session + Inbox highlight verified across Dark/Light/Codex/Mobile (shots in {OUT_DIR})")


if __name__ == "__main__":
    run_verify()
