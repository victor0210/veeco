"""Playwright E2E & visual verification: live streaming -> `[VEECO_QUESTION]` interactive card
transition without requiring manual page refresh, plus raw protocol tag suppression."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import agent_core, providers, stream_bus
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, finish, now

OUT_DIR = Path(
    os.environ.get("APLIOT_TASK_WORKSPACE")
    or tempfile.mkdtemp(prefix="veeco_qa_live_ui_")
)
OUT_DIR.mkdir(parents=True, exist_ok=True)

PROSE_PART = (
    "### 智能调度改造方案\n\n"
    "已核对规则路由与图文多模态链路，确认只需增加轻量级多模态预判层即可覆盖截图与模糊输入。\n\n"
    "如果你希望按这个方向推进，请先拍板下面两个体验取舍：\n"
)
QUESTION_TAG = (
    '[VEECO_QUESTION]{"questions":['
    '{"question":"轻量化图文调度层的触发策略倾向哪一种？","options":['
    '{"label":"硬信号秒过 + 模糊/含图走图文模型调度","detail":"手动锁项目 0ms 跳过","recommended":true},'
    '{"label":"未锁项目全部统一走图文模型调度","detail":"语义判断最统一"}'
    ']},'
    '{"question":"当当前选中引擎是 CLI 时，调度层怎么兼顾速度？","options":['
    '{"label":"有同家直连 API 时优先 API 低思考直连","recommended":true},'
    '{"label":"严格只用当前选中的同一引擎"}'
    ']}'
    '],"context":"涉及调度触发范围与 CLI 延迟取舍。","category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
)


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco_qa_ui_") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
        },
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ):
        store = Store(Path(tmp))
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "现在的智能调度逻辑是怎么样的？",
                    "body": "调研并给出交互式方案选项",
                    "criteria": "完整回应交办内容",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            lease = "lease-live-qa"
            db.execute(
                "UPDATE tasks SET status='running', lease=?, expires=?, updated=? WHERE id=?",
                (lease, now() + 300, now(), tid),
            )
        job = {"id": tid, "line": "personal", "flow": "quick", "lease": lease, "stage": 0, "runner": "codex"}

        stream_bus.start_stage(tid, phase="直接回复", runner="codex")
        stream_bus.publish(tid, "text_delta", {"delta": PROSE_PART})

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
                    console_errors: list[str] = []
                    page.on("pageerror", lambda err: console_errors.append(str(err)))
                    page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                    page.wait_for_function("() => typeof data !== 'undefined' && data && Array.isArray(data.tasks)", timeout=10000)
                    page.evaluate("() => { localStorage.setItem('veeco.theme', 'dark'); document.documentElement.dataset.theme = 'dark'; }")

                    # Open the running task session directly
                    page.evaluate("(id) => openSession('task', id)", tid)
                    page.wait_for_selector("#sessionLiveDraft", timeout=8000)
                    page.wait_for_selector(".composer-stop-btn", timeout=5000)

                    # Stream partial + complete [VEECO_QUESTION] protocol tag while still running
                    stream_bus.publish(tid, "text_delta", {"delta": QUESTION_TAG[:85]})
                    page.wait_for_timeout(350)
                    live_text_partial = page.locator("#sessionLiveDraft").inner_text()
                    assert "[VEECO_QUESTION]" not in live_text_partial, f"Raw partial protocol tag leaked: {live_text_partial}"
                    assert "正在生成交互式选项" in live_text_partial, f"Expected live tail hint, got: {live_text_partial}"

                    stream_bus.publish(tid, "text_delta", {"delta": QUESTION_TAG[85:]})
                    page.wait_for_timeout(350)
                    live_text_full = page.locator("#sessionLiveDraft").inner_text()
                    assert "[VEECO_QUESTION]" not in live_text_full, f"Raw complete protocol tag leaked: {live_text_full}"
                    assert '"questions"' not in live_text_full, f"Raw JSON leaked: {live_text_full}"

                    # Now finish the turn on backend -> transitions to waiting/agent_question + emits post-commit SSE done
                    with store.tx() as db:
                        finish(db, job, {"output": PROSE_PART + QUESTION_TAG})

                    # MUST transition automatically WITHOUT any manual reload!
                    qa_loc = page.locator("footer.session-composer .ap-qa-card")
                    qa_loc.wait_for(state="visible", timeout=6000)
                    assert page.locator("#sessionLiveDraft").count() == 0, "Stale #sessionLiveDraft still mounted!"
                    assert page.locator(".composer-stop-btn").count() == 0, "Stale stop button still mounted!"
                    qa_text = qa_loc.inner_text()
                    assert "轻量化图文调度层的触发策略倾向哪一种" in qa_text, f"Unexpected QA card: {qa_text}"
                    assert "1 / 2" in qa_text, f"Expected multi-question pager 1 / 2, got: {qa_text}"

                    # Verify DOM drift self-healing: even if a stale #sessionLiveDraft were left behind, refresh(true) heals it
                    page.evaluate(
                        """() => {
                          const sc = document.getElementById('sessionScroll');
                          sc.dataset.taskStatus = 'running';
                          const card = document.querySelector('footer.session-composer .ap-qa-card');
                          if (card) card.remove();
                        }"""
                    )
                    assert page.locator("footer.session-composer .ap-qa-card").count() == 0
                    page.evaluate("() => refresh(true)")
                    qa_loc.wait_for(state="visible", timeout=5000)

                    # Capture dark screenshot
                    page.screenshot(path=str(OUT_DIR / "qa_live_transition_dark.png"))

                    # Light theme + mobile 390x844 check
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; localStorage.setItem('veeco.theme', 'light'); }")
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "qa_live_transition_light.png"))

                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(200)
                    overflow_x = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
                    assert not overflow_x, "Mobile 390x844 horizontal overflow detected"
                    page.screenshot(path=str(OUT_DIR / "qa_live_transition_mobile.png"))

                    assert not console_errors, f"Uncaught page errors: {console_errors}"
                    browser.close()
                print(f"PASS: live QA transition E2E verified. Screenshots in {OUT_DIR}")
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    main()
