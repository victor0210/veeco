"""Playwright E2E & visual verification for multi-line composer auto-grow."""
from __future__ import annotations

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

from workbench import agent_core, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, pack


SAMPLE_11_LINES = "\n".join([
    "3. 统一产品事实",
    "后续六个页面需要统一以下产品口径，避免出现互相矛盾的描述：",
    "- 支持的语言数量",
    "- 实时转写和翻译的延迟",
    "- 音频输入方式",
    "- 免费体验政策及计费方式",
    "- 单次实时任务时长",
    "- 多说话人及混合语言识别",
    "- 支持的导出格式",
    "- 术语表及专业词汇识别",
    "- 多目标语言并行翻译",
])

SAMPLE_18_LINES = SAMPLE_11_LINES + "\n" + "\n".join(
    f"- 补充验收项 {i}：确保前后端文案、价格口径与帮助文档完全一致" for i in range(1, 8)
)


def _measure_ta(page, selector: str) -> dict:
    return page.evaluate(
        """(sel) => {
          const el = document.querySelector(sel);
          if (!el) return null;
          const r = el.getBoundingClientRect();
          const cs = getComputedStyle(el);
          const host = el.closest('.kb-mention-wrap') || el;
          return {
            height: Math.round(r.height),
            scrollHeight: el.scrollHeight,
            scrollTop: Math.round(el.scrollTop),
            overflowY: cs.overflowY,
            maxHeight: Math.round(parseFloat(cs.maxHeight) || 0),
            minHeight: Math.round(parseFloat(cs.minHeight) || 0),
            hasTopFade: host.classList.contains('ap-ta-scroll-top'),
            hasBottomFade: host.classList.contains('ap-ta-scroll-bottom'),
          };
        }""",
        selector,
    )


def _assert_composer_alignment(page) -> None:
    diff = page.evaluate(
        """() => {
          const stream = document.querySelector('.session-stream');
          const box = document.querySelector('.session-composer-box');
          if (!stream || !box) return null;
          const sr = stream.getBoundingClientRect();
          const br = box.getBoundingClientRect();
          return {
            leftDiff: Math.abs(sr.left - br.left),
            rightDiff: Math.abs(sr.right - br.right),
            overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
          };
        }"""
    )
    assert diff is not None, "Missing .session-stream or .session-composer-box"
    assert diff["leftDiff"] <= 1.5 and diff["rightDiff"] <= 1.5, f"Alignment drift: {diff}"
    assert not diff["overflowX"], f"Horizontal overflow detected: {diff}"


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_COMPOSER_AUTOGROW_SHOTS", "/tmp/veeco-composer-autogrow-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
        },
    ):
        store = Store(Path(tmp))
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', 'veeco')")

                ts0 = now() - 600
                # 1. Running task -> #officeComposerInput (exact composer from user screenshot)
                running_tid = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="live translation",
                        body="整理统一产品事实与六个页面的产品口径",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=running_tid, version=1)])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts0 + 60, running_tid))
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (running_tid, "turn_user", pack({"round": 1, "prompt": SAMPLE_11_LINES, "at": ts0 + 20}), ts0 + 20),
                )

                # 2. Completed task -> #sessionFollowupInput
                done_tid = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="统一产品口径核对",
                        body="核对实时翻译页面口径",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=done_tid, version=1)])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts0 + 120, done_tid))
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (done_tid, "turn_user", pack({"round": 1, "prompt": "核对实时翻译页面口径", "at": ts0 + 80}), ts0 + 80),
                )
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (done_tid, "turn_assistant", pack({"round": 1, "text": "已整理完成六个页面的基础口径，下面可以继续补充修改意见。", "at": ts0 + 120}), ts0 + 120),
                )
                db.execute(
                    "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                    (done_tid, "已整理完成六个页面的基础口径，下面可以继续补充修改意见。", "h_done", ts0 + 120),
                )

                # 3. Thread for #agentInput
                agent_core.create_thread(db, line="personal", title="新对话草稿", store_root=store.root)

                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("composer-desk-code"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{srv.server_port}"

            page_errors: list[str] = []
            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1360, "height": 880}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda m: page_errors.append(f"console.{m.type}: {m.text}")
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    page.goto(base_url + "/#pair=composer-desk-code", wait_until="domcontentloaded")
                    page.wait_for_selector("#sidebar:not([hidden])", timeout=10000)

                    # 0. Test #botDispatchInput on default Bot entry if active
                    if page.locator("#botDispatchInput").count():
                        b0 = _measure_ta(page, "#botDispatchInput")
                        assert b0 and b0["height"] <= 60, f"Initial #botDispatchInput too tall: {b0}"
                        page.fill("#botDispatchInput", "你")
                        b1 = _measure_ta(page, "#botDispatchInput")
                        assert b1 and b1["height"] == b0["height"], f"#botDispatchInput shrank/jumped on 1st char: empty={b0} one_char={b1}"
                        page.fill("#botDispatchInput", SAMPLE_11_LINES)
                        b11 = _measure_ta(page, "#botDispatchInput")
                        assert b11 and b11["height"] >= 180 and b11["height"] <= 245, f"#botDispatchInput 11-line height unexpected: {b11}"
                        page.fill("#botDispatchInput", "")
                        b_clr = _measure_ta(page, "#botDispatchInput")
                        assert b_clr and b_clr["height"] == b0["height"] and b_clr["overflowY"] == "hidden", f"#botDispatchInput clear failed: {b_clr}"

                    page.evaluate("() => command('newthread', 'direct')")
                    page.wait_for_selector("#agentInput", timeout=10000)

                    # A. Test #agentInput single-char stability + multi-line auto-grow beyond old 170px cap
                    m0 = _measure_ta(page, "#agentInput")
                    assert m0 and m0["height"] <= 60, f"Initial #agentInput too tall: {m0}"
                    page.fill("#agentInput", "你")
                    m1 = _measure_ta(page, "#agentInput")
                    assert m1 and m1["height"] == m0["height"], f"#agentInput shrank/jumped on 1st char: empty={m0} one_char={m1}"
                    page.fill("#agentInput", "第一行\n第二行")
                    m2 = _measure_ta(page, "#agentInput")
                    assert m2 and m2["height"] == m0["height"], f"#agentInput 2-line height drifted: empty={m0} two_lines={m2}"
                    page.fill("#agentInput", SAMPLE_11_LINES)
                    m11 = _measure_ta(page, "#agentInput")
                    assert m11 and m11["height"] >= 230 and m11["height"] <= 272 and m11["overflowY"] == "hidden", f"#agentInput 11-line height unexpected: {m11}"
                    page.fill("#agentInput", SAMPLE_18_LINES)
                    m18 = _measure_ta(page, "#agentInput")
                    assert m18 and m18["height"] >= 260 and m18["height"] <= 272 and m18["overflowY"] == "auto", f"#agentInput overflow state unexpected: {m18}"
                    assert m18["hasTopFade"] or m18["hasBottomFade"], f"#agentInput scroll fade missing on overflow: {m18}"
                    page.fill("#agentInput", "")
                    m_reset = _measure_ta(page, "#agentInput")
                    assert m_reset and m_reset["height"] == m0["height"] and m_reset["overflowY"] == "hidden" and not m_reset["hasTopFade"] and not m_reset["hasBottomFade"], f"#agentInput reset failed: {m_reset}"

                    # B. Running task in Dark mode -> #officeComposerInput (exact red-box scenario)
                    page.evaluate(
                        """(tid) => {
                          document.documentElement.dataset.theme = 'dark';
                          localStorage.setItem('apliot_theme', 'dark');
                          openSession('task', tid);
                        }""",
                        running_tid,
                    )
                    page.wait_for_selector("#officeComposerInput", timeout=10000)
                    r0 = _measure_ta(page, "#officeComposerInput")
                    assert r0 and r0["height"] <= 60, f"Initial #officeComposerInput too tall: {r0}"
                    page.fill("#officeComposerInput", "你")
                    r1 = _measure_ta(page, "#officeComposerInput")
                    assert r1 and r1["height"] == r0["height"], f"#officeComposerInput shrank/jumped on 1st char: empty={r0} one_char={r1}"
                    page.fill("#officeComposerInput", "第一行\n第二行")
                    r2 = _measure_ta(page, "#officeComposerInput")
                    assert r2 and r2["height"] == r0["height"], f"#officeComposerInput 2-line height drifted: empty={r0} two_lines={r2}"
                    page.fill("#officeComposerInput", SAMPLE_11_LINES)
                    r11 = _measure_ta(page, "#officeComposerInput")
                    assert r11 and r11["height"] >= 230 and r11["height"] <= 272 and r11["overflowY"] == "hidden", f"#officeComposerInput 11-line height unexpected: {r11}"
                    _assert_composer_alignment(page)
                    page.screenshot(path=str(out_dir / "dark-session-active-expanded.png"))

                    # Verify draft height survives full render()
                    page.evaluate("() => render()")
                    page.wait_for_selector("#officeComposerInput", timeout=5000)
                    r_after_render = _measure_ta(page, "#officeComposerInput")
                    assert r_after_render and r_after_render["height"] >= 230, f"Height lost after render(): {r_after_render}"

                    # Overflow state + scroll fade + clear collapse
                    page.fill("#officeComposerInput", SAMPLE_18_LINES)
                    page.evaluate("() => { const el = document.querySelector('#officeComposerInput'); el.scrollTop = el.scrollHeight; el.dispatchEvent(new Event('scroll')); }")
                    r18 = _measure_ta(page, "#officeComposerInput")
                    assert r18 and r18["overflowY"] == "auto" and r18["height"] <= 272 and r18["hasTopFade"], f"#officeComposerInput overflow unexpected: {r18}"
                    page.screenshot(path=str(out_dir / "dark-session-active-overflow.png"))
                    page.fill("#officeComposerInput", "")
                    r_clr = _measure_ta(page, "#officeComposerInput")
                    assert r_clr and r_clr["height"] == r0["height"] and r_clr["overflowY"] == "hidden" and not r_clr["hasTopFade"], f"#officeComposerInput clear failed: {r_clr}"

                    # C. Completed task in Light mode -> #sessionFollowupInput
                    page.evaluate(
                        """(tid) => {
                          document.documentElement.dataset.theme = 'light';
                          localStorage.setItem('apliot_theme', 'light');
                          openSession('task', tid);
                        }""",
                        done_tid,
                    )
                    page.wait_for_selector("#sessionFollowupInput", timeout=10000)
                    f0 = _measure_ta(page, "#sessionFollowupInput")
                    assert f0 and f0["height"] <= 60, f"Initial #sessionFollowupInput too tall: {f0}"
                    page.fill("#sessionFollowupInput", "你")
                    f1 = _measure_ta(page, "#sessionFollowupInput")
                    assert f1 and f1["height"] == f0["height"], f"#sessionFollowupInput shrank/jumped on 1st char: empty={f0} one_char={f1}"
                    page.fill("#sessionFollowupInput", SAMPLE_11_LINES)
                    f11 = _measure_ta(page, "#sessionFollowupInput")
                    assert f11 and f11["height"] >= 230 and f11["height"] <= 272 and f11["overflowY"] == "hidden", f"#sessionFollowupInput 11-line height unexpected: {f11}"
                    _assert_composer_alignment(page)
                    page.screenshot(path=str(out_dir / "light-session-followup-expanded.png"))

                    # D. Mobile viewport 390x844 -> single-char stability & respects tighter mobile cap min(180px, 28vh)
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(180)
                    fm = _measure_ta(page, "#sessionFollowupInput")
                    assert fm and fm["height"] >= 150 and fm["height"] <= 185 and fm["overflowY"] == "auto", f"Mobile cap unexpected: {fm}"
                    page.screenshot(path=str(out_dir / "mobile-session-expanded.png"))
                    page.fill("#sessionFollowupInput", "")
                    fm0 = _measure_ta(page, "#sessionFollowupInput")
                    page.fill("#sessionFollowupInput", "你")
                    fm1 = _measure_ta(page, "#sessionFollowupInput")
                    assert fm0 and fm1 and fm1["height"] == fm0["height"], f"Mobile #sessionFollowupInput shrank on 1st char: empty={fm0} one_char={fm1}"

                    browser.close()
            finally:
                srv.shutdown()
                srv.server_close()

    assert not page_errors, f"Uncaught page errors: {page_errors}"
    print("OK composer auto-grow verified:", out_dir)


if __name__ == "__main__":
    run()
