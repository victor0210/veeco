"""Playwright E2E & visual verification for Veeco Bot global `Cmd + digit` switcher shortcut.

Verifies:
1. Hover card shows `⌘` / `Ctrl` + `N` shortcut hint (never legacy `#`).
2. Legacy `# + digit` no longer arms the rail or switches bots.
3. Holding `Meta` (macOS) / `Control` (non-macOS) reveals `1..N` badges on `.bot-group-rail.is-shortcut-armed` and hides on release or non-digit key.
4. `Cmd + 1..9` switches bots in rail order (master = 1, sub-bots = 2..9), including consecutive switches while holding `Meta`, repeat guard, and overview sub-view switching.
5. Works seamlessly even when focus is inside `#agentInput` (preserving per-bot draft and focus), while normal typing (`#1`, `123`), search input typing, IME composition, `Cmd+Shift+3`, modals, and Settings are cleanly respected/blocked.
6. Out-of-range digits (`Cmd + 9`) show toast without switching; zero console/page errors; light & dark visual screenshots captured for inspection.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from playwright.sync_api import sync_playwright

from workbench import bot_group, providers, secretary_store as ss
from workbench.server import handler
from workbench.store import Store, digest, now

MOD_KEY = "Meta" if sys.platform == "darwin" else "Control"
MOD_LABEL = "⌘" if sys.platform == "darwin" else "Ctrl"


def _seed_store(store: Store) -> tuple[str, str]:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "vmeg"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('heardraft', 'HearDraft')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-shortcut-ui"), now() + 3600))
        ss.upsert_matter(
            db,
            line="vmeg",
            bucket="tracking",
            sub_bucket="running",
            title="主线灰度回归检查",
            digest_md="正在执行回归校验。",
        )
        b1 = bot_group.create_member(
            db,
            {
                "name": "VMEG 客诉",
                "shape": "cloud",
                "color": "green",
                "line": "vmeg",
                "ctx_mode": "rw",
                "role": "跟进退款与争议",
            },
            store_root=store.root,
        )
        b2 = bot_group.create_member(
            db,
            {
                "name": "音频架构",
                "shape": "star4",
                "color": "blue",
                "line": "heardraft",
                "ctx_mode": "rw",
                "role": "转写性能优化",
            },
            store_root=store.root,
        )
        return str(b1["id"]), str(b2["id"])


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "bot-shortcut-ui", "device": "pw-bot-shortcut"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def run_verify(out_dir: Path | None = None) -> None:
    console_errors: list[str] = []
    page_errors: list[str] = []
    with tempfile.TemporaryDirectory(prefix="veeco-bot-shortcut-") as td, patch.dict(
        os.environ, {"APLIOT_AGENT_MODE": "local", "NO_PROXY": "127.0.0.1,localhost"}
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ):
        root = Path(td)
        store = Store(root)
        b1_id, b2_id = _seed_store(store)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            cname, cval = _pair_cookie(base)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1380, "height": 860}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                page.goto(f"{base}/#bot", wait_until="networkidle")
                page.wait_for_selector(".bot-v4-shell.is-bot-group-layout", timeout=10000)
                page.wait_for_selector(".bot-group-rail .bot-avatar-btn", timeout=8000)

                page.locator(".bot-v4-stream-scroll").click(position={"x": 40, "y": 40})
                page.evaluate("() => document.activeElement?.blur?.()")

                # 1. Idle state: badges exist with data-bot-shortcut 1..3 but hidden
                idle_info = page.evaluate("""() => {
                    const rail = document.querySelector('.bot-group-rail');
                    const btns = Array.from(document.querySelectorAll('.bot-group-rail .bot-avatar-btn'));
                    return {
                        armed: rail?.classList.contains('is-shortcut-armed') || false,
                        shortcuts: btns.map(b => b.dataset.botShortcut || ''),
                        keys: btns.map(b => b.dataset.key || ''),
                        badgeOpacities: btns.map(b => getComputedStyle(b.querySelector('.bot-shortcut-badge')).opacity),
                    };
                }""")
                assert idle_info["armed"] is False, f"Rail should not be armed initially: {idle_info}"
                assert idle_info["shortcuts"] == ["1", "2", "3"], f"Unexpected shortcut order: {idle_info}"
                assert idle_info["keys"][0] == "master" and set(idle_info["keys"][1:]) == {b1_id, b2_id}, (
                    f"Unexpected rail bot keys: {idle_info}"
                )
                slot2_id, slot3_id = idle_info["keys"][1], idle_info["keys"][2]
                assert all(op == "0" for op in idle_info["badgeOpacities"]), f"Badges must stay hidden at rest: {idle_info}"

                # 2. Hover card shows ⌘/Ctrl + 2 shortcut hint (not '#')
                page.locator(".bot-group-list .bot-avatar-btn").first.hover()
                page.wait_for_selector("#apBotHoverCard.is-open", timeout=3000)
                hc_text = page.locator("#apBotHoverCard .bot-hc-shortcut").inner_text()
                assert MOD_LABEL in hc_text and "2" in hc_text and "#" not in hc_text, (
                    f"Expected {MOD_LABEL} 2 hint without '#', got: {hc_text!r}"
                )
                if out_dir:
                    out_dir.mkdir(parents=True, exist_ok=True)
                    page.wait_for_timeout(160)
                    page.screenshot(path=str(out_dir / "bot-shortcut-hover-light.png"))
                page.mouse.move(400, 400)
                page.wait_for_function("() => !document.querySelector('#apBotHoverCard.is-open')", timeout=3000)

                # 3. Legacy '#' + '2' must NOT arm or switch bots
                page.keyboard.press("#")
                page.wait_for_timeout(100)
                assert not page.evaluate("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')")
                page.keyboard.press("2")
                assert page.evaluate("() => botState.activeBotId") == "master", "Legacy '# + 2' must not switch bots"

                # 4. Holding Command/Ctrl reveals badges after hold delay, and hides on keyup
                page.keyboard.down(MOD_KEY)
                page.wait_for_function("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                if out_dir:
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(out_dir / "bot-shortcut-hold-light.png"))

                # 5. Consecutive switches while holding Command: 2 -> repeat guard -> 3 -> 1
                page.keyboard.press("Digit2")
                page.wait_for_function(f"() => botState.activeBotId === {slot2_id!r}", timeout=3000)
                # Repeat event while holding Cmd+3 must not switch
                page.evaluate(
                    """(isMac) => window.dispatchEvent(new KeyboardEvent('keydown', {
                        key: '3', code: 'Digit3', metaKey: isMac, ctrlKey: !isMac, repeat: true, bubbles: true
                    }))""",
                    sys.platform == "darwin",
                )
                assert page.evaluate("() => botState.activeBotId") == slot2_id, "Key repeat must not switch bots"
                page.keyboard.press("Digit3")
                page.wait_for_function(f"() => botState.activeBotId === {slot3_id!r}", timeout=3000)
                page.keyboard.press("Digit1")
                page.wait_for_function("() => botState.activeBotId === 'master'", timeout=3000)
                page.keyboard.up(MOD_KEY)
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)

                # Non-input switch should not steal focus into #agentInput
                active_tag = page.evaluate("() => document.activeElement?.id || document.activeElement?.tagName || ''")
                assert active_tag != "agentInput", "Non-input Cmd+digit switch should not trap focus in #agentInput"

                # 6. Works from overview sub-view inside Veeco Bot
                page.locator('[data-cmd="botgrouptoggleoverview"]').click()
                page.wait_for_function("() => botState.rightMode === 'overview'", timeout=3000)
                page.evaluate("() => document.activeElement?.blur?.()")
                page.keyboard.press(f"{MOD_KEY}+Digit2")
                page.wait_for_function(
                    f"() => botState.rightMode === 'chat' && botState.activeBotId === {slot2_id!r}",
                    timeout=3000,
                )

                # 7. Inside #agentInput: typing '#1 hello' works normally; Cmd+1 switches and preserves draft + focus
                inp = page.locator("#agentInput")
                inp.click()
                page.keyboard.type("#1 hello")
                assert inp.input_value() == "#1 hello", f"Input text corrupted: {inp.input_value()!r}"
                assert page.evaluate("() => botState.activeBotId") == slot2_id, "Typing #1 in #agentInput must not switch bots"

                page.keyboard.press(f"{MOD_KEY}+Digit1")
                page.wait_for_function("() => botState.activeBotId === 'master'", timeout=3000)
                page.wait_for_timeout(60)
                assert page.evaluate("() => document.activeElement?.id") == "agentInput", (
                    "Cmd+digit from #agentInput should keep focus in #agentInput"
                )
                page.keyboard.press(f"{MOD_KEY}+Digit2")
                page.wait_for_function(f"() => botState.activeBotId === {slot2_id!r}", timeout=3000)
                page.wait_for_timeout(80)
                assert page.locator("#agentInput").input_value() == "#1 hello", (
                    f"Bot 2 draft should be preserved after Cmd switch roundtrip, got: {page.locator('#agentInput').input_value()!r}"
                )
                page.locator("#agentInput").fill("")
                page.locator("#agentInput").evaluate("el => el.blur()")

                # 8. Typing inside right-panel search <input> is unaffected
                page.locator('[data-cmd="botv4togglesearch"]').click()
                search_inp = page.locator("#botV4SearchInput")
                search_inp.wait_for(state="visible", timeout=3000)
                search_inp.click()
                page.keyboard.type("#3 123")
                assert search_inp.input_value() == "#3 123", f"Search input text corrupted: {search_inp.input_value()!r}"
                assert page.evaluate("() => botState.activeBotId") == slot2_id
                page.keyboard.press("Escape")
                page.evaluate("() => document.activeElement?.blur?.()")

                # 9. Guards: Shift+Cmd+3, Alt+Cmd+1, IME composing, blocking modal, and Settings overlay must NOT switch
                page.keyboard.press(f"{MOD_KEY}+Shift+Digit3")
                page.keyboard.press(f"{MOD_KEY}+Alt+Digit1")
                page.evaluate(
                    """(isMac) => document.dispatchEvent(new KeyboardEvent('keydown', {
                        key: '1', code: 'Digit1', metaKey: isMac, ctrlKey: !isMac, isComposing: true, bubbles: true
                    }))""",
                    sys.platform == "darwin",
                )
                assert page.evaluate("() => botState.activeBotId") == slot2_id, "Modifier/IME guarded combos must not switch"

                # Blocking modal (.bot-create-modal)
                page.locator('[data-cmd="botgroupopenmodal"]').click()
                page.wait_for_selector(".bot-create-modal", timeout=3000)
                page.keyboard.press(f"{MOD_KEY}+Digit1")
                page.wait_for_timeout(120)
                assert page.evaluate("() => botState.activeBotId") == slot2_id, "Cmd+1 must be blocked while create modal is open"
                page.locator(".bot-create-modal [data-cmd='botgroupclosemodal']").first.click()
                page.wait_for_function("() => !document.querySelector('.bot-create-modal')", timeout=3000)

                # Settings overlay
                page.evaluate("() => { settingsOpen = true; render(); }")
                page.keyboard.press(f"{MOD_KEY}+Digit1")
                page.wait_for_timeout(100)
                assert page.evaluate("() => botState.activeBotId") == slot2_id, "Cmd+1 must be blocked while Settings is open"
                page.evaluate("() => { settingsOpen = false; render(); }")
                page.wait_for_selector(".bot-group-rail", timeout=3000)

                # 10. Out-of-range digit shows hint toast and does not switch; non-digit key dismisses hold badges
                page.keyboard.down(MOD_KEY)
                page.wait_for_function("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                page.keyboard.press("KeyC")
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                page.keyboard.up(MOD_KEY)

                page.keyboard.press(f"{MOD_KEY}+Digit9")
                page.wait_for_timeout(100)
                assert page.evaluate("() => botState.activeBotId") == slot2_id
                toast_text = page.evaluate("() => document.querySelector('#toast')?.textContent || ''")
                assert MOD_LABEL in toast_text and "3" in toast_text, f"Expected out-of-range toast with {MOD_LABEL}, got: {toast_text!r}"

                # 10b. Works seamlessly after entering 定时任务 (schedules) — including same-bot re-entry,
                #      cross-bot switch, schedules composer focus/draft preservation, dialog guard, and cold /#schedules load
                page.keyboard.press(f"{MOD_KEY}+Digit1")
                page.wait_for_function("() => page === 'bot' && botState.activeBotId === 'master'", timeout=3000)

                page.locator("#railSchedulesBtn").click()
                page.wait_for_selector(".sched-shell", timeout=5000)
                assert page.evaluate("() => page") == "schedules"

                # Hovering Bot 1 while on 定时任务 shows both shortcut hint AND "切换会话" action
                page.locator(".bot-group-pinned .bot-avatar-btn").first.hover()
                page.wait_for_selector("#apBotHoverCard.is-open", timeout=3000)
                sched_hc_text = page.locator("#apBotHoverCard").inner_text()
                assert MOD_LABEL in sched_hc_text and "切换会话" in sched_hc_text, (
                    f"Hover card on schedules should offer 切换会话 for master bot, got: {sched_hc_text!r}"
                )
                page.mouse.move(500, 300)
                page.wait_for_function("() => !document.querySelector('#apBotHoverCard.is-open')", timeout=3000)

                # Holding Cmd on 定时任务 reveals 1..3 shortcut badges
                page.keyboard.down(MOD_KEY)
                page.wait_for_function("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                page.keyboard.up(MOD_KEY)
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)

                # Open "新建定时任务" dialog -> Cmd+2 must be blocked while modal is open
                page.locator('.sched-new-row[data-cmd="schednew"]').click()
                page.wait_for_selector("dialog#modal[open]", timeout=3000)
                page.keyboard.press(f"{MOD_KEY}+Digit2")
                page.wait_for_timeout(100)
                assert page.evaluate("() => page") == "schedules", "Cmd+2 must be blocked while schedule modal is open"
                page.locator("dialog#modal #close").click()
                page.wait_for_function("() => !document.querySelector('dialog#modal[open]')", timeout=3000)

                # Same-bot re-entry: Bot 1 ('master') was active before entering 定时任务 -> Cmd+1 must return to Bot 1
                page.keyboard.press(f"{MOD_KEY}+Digit1")
                page.wait_for_function(
                    "() => page === 'bot' && botState.rightMode === 'chat' && botState.activeBotId === 'master'",
                    timeout=3000,
                )

                # Cross-bot switch from 定时任务 -> Cmd+3 jumps directly to Bot 3
                page.locator("#railSchedulesBtn").click()
                page.wait_for_selector(".sched-shell", timeout=5000)
                page.keyboard.press(f"{MOD_KEY}+Digit3")
                page.wait_for_function(
                    f"() => page === 'bot' && botState.rightMode === 'chat' && botState.activeBotId === {slot3_id!r}",
                    timeout=3000,
                )

                # Composer focus & draft preservation from 定时任务 bottom composer (#ctxAgentInput_schedules) -> Cmd+2
                page.locator("#railSchedulesBtn").click()
                page.wait_for_selector("#ctxAgentInput_schedules", timeout=5000)
                sched_inp = page.locator("#ctxAgentInput_schedules")
                sched_inp.click()
                page.keyboard.type("每天早 9 点巡检")
                assert sched_inp.input_value() == "每天早 9 点巡检"
                page.keyboard.press(f"{MOD_KEY}+Digit2")
                page.wait_for_function(
                    f"() => page === 'bot' && botState.rightMode === 'chat' && botState.activeBotId === {slot2_id!r}",
                    timeout=3000,
                )
                page.wait_for_timeout(60)
                assert page.evaluate("() => document.activeElement?.id") == "agentInput", (
                    "Cmd+digit from schedules composer should transfer focus to Bot #agentInput"
                )
                page.locator("#railSchedulesBtn").click()
                page.wait_for_selector("#ctxAgentInput_schedules", timeout=5000)
                assert page.locator("#ctxAgentInput_schedules").input_value() == "每天早 9 点巡检", (
                    "Schedules composer draft should remain intact when returning to schedules"
                )

                # Cold reload directly onto persisted schedules view (without ever visiting #bot in that page lifecycle)
                cold_page = ctx.new_page()
                cold_page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                cold_page.on("pageerror", lambda err: page_errors.append(str(err)))
                cold_page.goto(base, wait_until="networkidle")
                cold_page.wait_for_selector(".sched-shell", timeout=10000)
                cold_page.wait_for_function(
                    "() => document.querySelectorAll('.bot-group-rail .bot-avatar-btn').length === 3",
                    timeout=8000,
                )
                cold_page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                cold_page.wait_for_timeout(160)
                cold_page.keyboard.down(MOD_KEY)
                cold_page.wait_for_function(
                    "() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')",
                    timeout=2000,
                )
                if out_dir:
                    cold_page.wait_for_timeout(180)
                    cold_page.screenshot(path=str(out_dir / "bot-shortcut-schedules-dark.png"))
                cold_page.keyboard.press("Digit2")
                cold_page.wait_for_function(
                    f"() => page === 'bot' && botState.activeBotId === {slot2_id!r}",
                    timeout=4000,
                )
                cold_page.keyboard.up(MOD_KEY)
                cold_page.close()

                # Return main page back to Bot 2 for subsequent visual assertions
                page.evaluate("() => document.activeElement?.blur?.()")
                page.keyboard.press(f"{MOD_KEY}+Digit2")
                page.wait_for_function(f"() => page === 'bot' && botState.activeBotId === {slot2_id!r}", timeout=3000)

                # 11. Visual & geometry assertions across Light / Dark / Codex / Mobile
                def _assert_badge_geometry(label: str, *, expect_dark: bool) -> None:
                    info = page.evaluate("""() => {
                        const rail = document.querySelector('.bot-group-rail');
                        const railRect = rail.getBoundingClientRect();
                        const badges = Array.from(rail.querySelectorAll('.bot-shortcut-badge'));
                        return badges.map((el) => {
                            const r = el.getBoundingClientRect();
                            const cs = getComputedStyle(el);
                            return {
                                text: el.textContent,
                                leftInRail: r.left >= railRect.left - 1,
                                rightInRail: r.right <= railRect.right + 1,
                                topInRail: r.top >= railRect.top - 1,
                                width: r.width,
                                height: r.height,
                                opacity: cs.opacity,
                                bgImage: cs.backgroundImage,
                                boxShadow: cs.boxShadow,
                                color: cs.color,
                            };
                        });
                    }""")
                    assert len(info) == 3, f"[{label}] Expected 3 shortcut badges, got {info}"
                    for b in info:
                        assert b["opacity"] == "1", f"[{label}] Badge not visible: {b}"
                        assert b["leftInRail"] and b["rightInRail"] and b["topInRail"], (
                            f"[{label}] Badge clipped outside rail: {b}"
                        )
                        assert "linear-gradient" in b["bgImage"], f"[{label}] Expected keycap gradient: {b}"
                        assert b["boxShadow"] != "none", f"[{label}] Expected keycap elevation shadow: {b}"
                        if expect_dark:
                            assert b["color"] == "rgb(244, 244, 245)", f"[{label}] Expected crisp light keycap ink: {b}"
                        else:
                            assert b["color"] == "rgb(23, 23, 23)", f"[{label}] Expected crisp dark keycap ink: {b}"

                # Light theme assertion
                page.keyboard.down(MOD_KEY)
                page.wait_for_function("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                page.wait_for_timeout(160)
                _assert_badge_geometry("light", expect_dark=False)
                page.keyboard.up(MOD_KEY)
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)

                # Dark theme (active sub-bot + master)
                page.evaluate("() => document.documentElement.setAttribute('data-theme', 'dark')")
                page.wait_for_timeout(240)
                page.keyboard.down(MOD_KEY)
                page.wait_for_function("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                page.wait_for_timeout(180)
                _assert_badge_geometry("dark", expect_dark=True)
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot-shortcut-hold-dark.png"))
                page.keyboard.up(MOD_KEY)
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)

                # Light + Codex skin (real skin class on .agent-workspace / body)
                page.evaluate("""() => {
                    document.documentElement.setAttribute('data-theme', 'light');
                    document.documentElement.setAttribute('data-bubble-skin', 'codex');
                    const ws = document.querySelector('.agent-workspace') || document.body;
                    ws.classList.add('skin-codex');
                }""")
                page.wait_for_timeout(220)
                page.keyboard.press(f"{MOD_KEY}+Digit1")
                page.wait_for_function("() => botState.activeBotId === 'master'", timeout=3000)
                page.keyboard.down(MOD_KEY)
                page.wait_for_function("() => document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)
                page.wait_for_timeout(180)
                _assert_badge_geometry("codex", expect_dark=True)
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot-shortcut-hold-codex.png"))
                page.keyboard.up(MOD_KEY)
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')?.classList.contains('is-shortcut-armed')", timeout=2000)

                # Mobile viewport (390x844): Grok full-screen Bot hides left rail; Cmd+digit safely no-ops
                page.evaluate("""() => {
                    document.documentElement.removeAttribute('data-bubble-skin');
                    document.querySelectorAll('.skin-codex').forEach(el => el.classList.remove('skin-codex'));
                    document.documentElement.setAttribute('data-theme', 'dark');
                }""")
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_function("() => !document.querySelector('.bot-group-rail')", timeout=3000)
                page.keyboard.press(f"{MOD_KEY}+Digit2")
                page.wait_for_timeout(120)
                assert page.evaluate("() => botState.activeBotId") == "master", (
                    "Mobile full-screen view without left rail must not switch bots via desktop rail shortcut"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot-shortcut-mobile-grok.png"))

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    assert not console_errors, f"Console errors: {console_errors}"
    assert not page_errors, f"Page errors: {page_errors}"
    print(f"OK: bot {MOD_LABEL} + digit global switcher shortcut verified")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="", help="Optional screenshot output directory")
    args = ap.parse_args()
    run_verify(Path(args.out) if args.out else None)
