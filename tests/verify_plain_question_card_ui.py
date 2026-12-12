"""Playwright E2E & visual verification for non-JSON / plain-text `[VEECO_QUESTION]`
interactive Question Dock transition AND retroactive `.ap-qa-inline-card` rendering
for historical persisted turns."""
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

from workbench import providers, stream_bus
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, event, finish, now, pack

OUT_DIR = Path(
    os.environ.get("APLIOT_TASK_WORKSPACE")
    or tempfile.mkdtemp(prefix="veeco_plain_qa_ui_")
)
OUT_DIR.mkdir(parents=True, exist_ok=True)

TURN1_RAW = (
    "CubeCloud 已从本次排查排除。\n\n"
    "`vps-003` 在本机没有对应的 SSH 别名，主机名也无法解析，所以目前无法判断它是否在线。"
    "`vps-001`、`vps-002`、`vps-004` 上次实测 SSH 均超时。\n\n"
    "[VEECO_QUESTION]\n\n"
    "`vps-003` 的公网 IP 或域名是什么？如果 SSH 用的不是 22 端口，也请一起发我。\n\n"
    "[/VEECO_QUESTION]"
)

TURN2_PROSE = (
    "22:52 EST 复测，`vps-001`、`vps-002`、`vps-004` 的 SSH 22 端口仍全部超时，Ping 也都无回复。"
    "同一台 Mac 能连通 GitHub 的 22 端口，说明本机出站 22 没有被全局封锁。目前还无法区分线路故障、云防火墙拦截或实例离线。\n\n"
    "有机会恢复。下一步需要从云控制台确认实例电源状态，再通过网页终端检查网络和 SSH 服务。目前这三台都无法通过 SSH 进去修。\n\n"
)
TURN2_TAG = (
    "[VEECO_QUESTION]\n\n"
    "这三台 VPS 是哪家供应商的？发我控制台入口或实例列表截图，我可以继续定位。\n\n"
    "[/VEECO_QUESTION]"
)
TURN2_RAW = TURN2_PROSE + TURN2_TAG


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco_plain_qa_db_") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "NO_PROXY": "127.0.0.1,localhost",
            "no_proxy": "127.0.0.1,localhost",
        },
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ):
        store = Store(Path(tmp))
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)

            # Task A: Live running task that emits Codex plain-text [VEECO_QUESTION]...[/VEECO_QUESTION]
            tid_live = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "看看 001, 002, 004，啥情况，可以搞好吗",
                    "body": "看看 001, 002, 004，啥情况，可以搞好吗",
                    "criteria": "完整回应交办内容",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_live, "version": 1}])
            lease = "lease-plain-qa"
            db.execute(
                "UPDATE tasks SET status='running', lease=?, expires=?, updated=? WHERE id=?",
                (lease, now() + 300, now(), tid_live),
            )

            # Task B: Historical already-done 2-turn task whose SQLite rows contain leaked raw [VEECO_QUESTION]
            tid_hist = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "帮我看下，配置的4台vps全断了，看看啥情况",
                    "body": "帮我看下，配置的4台vps全断了，看看啥情况",
                    "criteria": "完整回应交办内容",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_hist, "version": 1}])
            t0 = now() - 180
            event(db, tid_hist, "turn_user", pack({"round": 1, "prompt": "帮我看下，配置的4台vps全断了，看看啥情况", "agent": "codex", "exec_mode": "full", "at": t0}))
            event(db, tid_hist, "turn_assistant", pack({"round": 1, "text": TURN1_RAW, "agent": "codex", "at": t0 + 18}))
            event(db, tid_hist, "turn_user", pack({"round": 2, "prompt": "看看 001, 002,004，啥情况，可以搞好吗", "agent": "codex", "exec_mode": "full", "at": t0 + 60}))
            event(db, tid_hist, "turn_assistant", pack({"round": 2, "text": TURN2_RAW, "agent": "codex", "at": t0 + 84}))
            db.execute(
                "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                (tid_hist, TURN2_RAW, digest(TURN2_RAW), t0 + 84),
            )
            db.execute(
                "UPDATE tasks SET status='done', stage=1, lease='', reason='', updated=? WHERE id=?",
                (t0 + 84, tid_hist),
            )

        job_live = {"id": tid_live, "line": "personal", "flow": "quick", "lease": lease, "stage": 0, "runner": "codex"}
        stream_bus.start_stage(tid_live, phase="直接回复", runner="codex")
        stream_bus.publish(tid_live, "text_delta", {"delta": TURN2_PROSE + TURN2_TAG[:36]})

        with (
            patch("workbench.server.desktop.owner_browser", return_value=True),
            patch("workbench.server.wake_workers", return_value=None),
        ):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark", device_scale_factor=2)
                    page = ctx.new_page()
                    page_errors: list[str] = []
                    csp_errors: list[str] = []
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda msg: csp_errors.append(msg.text)
                        if ("Content Security Policy" in msg.text or "Refused to apply inline style" in msg.text)
                        else None,
                    )

                    page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                    page.wait_for_function("() => typeof data !== 'undefined' && data && Array.isArray(data.tasks)", timeout=10000)
                    page.evaluate("() => { localStorage.setItem('veeco.theme', 'dark'); document.documentElement.dataset.theme = 'dark'; }")

                    # 1. Verify live plain-text [VEECO_QUESTION] streaming -> automatic Question Dock transition
                    page.evaluate("(id) => openSession('task', id)", tid_live)
                    page.wait_for_selector("#sessionLiveDraft", timeout=8000)
                    live_txt = page.locator("#sessionLiveDraft").inner_text()
                    assert "[VEECO_QUESTION]" not in live_txt, f"Raw streaming tag leaked: {live_txt}"
                    assert "正在生成交互式选项" in live_txt, f"Expected generating hint, got: {live_txt}"

                    stream_bus.publish(tid_live, "text_delta", {"delta": TURN2_TAG[36:]})
                    with store.tx() as db:
                        finish(db, job_live, {"output": TURN2_RAW})

                    qa_dock = page.locator("footer.session-composer .ap-qa-card.ap-qa-dock")
                    qa_dock.wait_for(state="visible", timeout=6000)
                    dock_text = qa_dock.inner_text()
                    assert "这三台 VPS 是哪家供应商的？" in dock_text, f"Missing question in dock: {dock_text}"
                    stream_text = page.locator(".session-stream").inner_text()
                    assert "[VEECO_QUESTION]" not in stream_text and "[/VEECO_QUESTION]" not in stream_text, (
                        f"Raw protocol tag leaked into lead prose: {stream_text}"
                    )
                    page.screenshot(path=str(OUT_DIR / "verify-plain-qa-dock-dark.png"))

                    # Light theme check on Question Dock
                    page.evaluate("() => { localStorage.setItem('veeco.theme', 'light'); document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "verify-plain-qa-dock-light.png"))

                    # Mobile 390x844 check on Question Dock
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(150)
                    assert qa_dock.is_visible(), "Question Dock not visible on 390x844 mobile viewport"
                    page.screenshot(path=str(OUT_DIR / "verify-plain-qa-dock-mobile.png"))

                    # 2. Verify historical persisted 2-turn conversation with raw [VEECO_QUESTION] in SQLite
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.evaluate("() => { localStorage.setItem('veeco.theme', 'dark'); document.documentElement.dataset.theme = 'dark'; }")
                    page.evaluate("(id) => openSession('task', id)", tid_hist)
                    page.wait_for_selector(".ap-qa-inline-card", timeout=6000)
                    inline_cards = page.locator(".ap-qa-inline-card")
                    assert inline_cards.count() == 2, f"Expected 2 retroactive inline QA cards, got {inline_cards.count()}"
                    hist_stream_txt = page.locator(".session-stream").inner_text()
                    assert "[VEECO_QUESTION]" not in hist_stream_txt and "[/VEECO_QUESTION]" not in hist_stream_txt, (
                        f"Historical raw protocol tag leaked: {hist_stream_txt}"
                    )
                    assert "vps-003 的公网 IP 或域名是什么？" in inline_cards.nth(0).inner_text()
                    assert "这三台 VPS 是哪家供应商的？" in inline_cards.nth(1).inner_text()

                    # Clicking "去回复" focuses #sessionFollowupInput
                    inline_cards.nth(1).locator("[data-qa-inline-focus]").click()
                    focused_id = page.evaluate("() => document.activeElement?.id || ''")
                    assert focused_id == "sessionFollowupInput", f"Expected #sessionFollowupInput focus, got {focused_id!r}"
                    page.screenshot(path=str(OUT_DIR / "verify-historical-inline-qa-dark.png"))

                    page.evaluate("() => { localStorage.setItem('veeco.theme', 'light'); document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "verify-historical-inline-qa-light.png"))

                    # 3. Verify Bot embedded task detail view (< 返回 Bot 对话, matching user screenshot layout)
                    page.evaluate("() => { localStorage.setItem('veeco.theme', 'dark'); document.documentElement.dataset.theme = 'dark'; }")
                    page.evaluate("(id) => window.openTaskInBotWorkspace('task', id)", tid_hist)
                    page.wait_for_selector(".session-workspace.is-bot-embedded .ap-qa-inline-card", timeout=6000)
                    bot_cards = page.locator(".session-workspace.is-bot-embedded .ap-qa-inline-card")
                    assert bot_cards.count() == 2, f"Expected 2 inline QA cards in Bot embedded view, got {bot_cards.count()}"
                    bot_cards.nth(1).locator("[data-qa-inline-focus]").click()
                    bot_focused = page.evaluate("() => document.activeElement?.id || ''")
                    assert bot_focused == "sessionFollowupInput", f"Expected Bot embedded #sessionFollowupInput focus, got {bot_focused!r}"
                    page.screenshot(path=str(OUT_DIR / "verify-bot-embedded-historical-qa-dark.png"))

                    assert not page_errors, f"Unexpected JS page errors: {page_errors}"
                    assert not csp_errors, f"CSP violations detected: {csp_errors}"
                    browser.close()
            finally:
                srv.shutdown()
                srv.server_close()

    print(f"OK: plain-text [VEECO_QUESTION] Question Dock + historical inline card verified -> {OUT_DIR}")


if __name__ == "__main__":
    main()
