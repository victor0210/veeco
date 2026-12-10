"""Playwright E2E & visual verification for smooth scroll-to-composer edge fade masks."""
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


LONG_MD = """**结论：别点「1 键解阻放行」或「重试」，直接点右上角「打开完整会话」看报告即可。**

这不是任务真的卡死，而是 Veeco 的验收解析误判导致的「假受阻」—— `01 调研` 早就跑完了完整 7,548 字报告。

### 发生了什么

1. 截图现象：`01 调研` 标红显示 `受阻`，但报错栏和日志里只露出一句正常结论，下游 `02 独立验收` 停在等待。
2. 实库根因（任务 `19f6f5c64ce092d3add9ae37`）：
   - `01 调研` 已正常落盘完整报告（`steps stage 0`，7,548 字）。
   - `02 独立验收` 连续 3 次返回了纯 Markdown 复述，未带 `pass: true` 判定字段。
   - `store.py:3202-3241` 命中 3 次打回上限，强行把任务置为 `blocked`，并截断验收正文前段塞进 `tasks.reason`。

### 现在该怎么操作

1. 看结果：点右上角「打开完整会话」，直接读完整调研结论。
2. 别点「1 键解阻放行」/「重试」：按 `secretary_graph.py:2827-2845`，这两个按钮都会把 `tasks.status` 改回 `queued` 并重跑。
3. 继续推进或收尾（二选一）：
   - 只看结论：看完后在完整会话里直接结案/归档，清掉右侧红点。
   - 准备按报告动手改造：在完整会话里回复报告末尾的 3 个待定项，直接让它进入实现阶段。
   - 根治假受阻：单开修复任务，排查 `独立验收` 未输出 `pass: true` 的 prompt 约束与 `store.py:3202-3241` 的受阻截断兜底逻辑，补齐容错与回归单测。

### 补充排查明细

- 第一项排查：检查 `events` 表中最近三轮验收回包结构，确认 JSON envelope 是否缺失或被 Markdown 代码块包裹。
- 第二项排查：检查 `secretary_graph.py` 验收解析器的 fallback 逻辑，验证隐式通过条件是否覆盖纯 Markdown 复述。
- 第三项排查：检查前端任务受阻卡片展示，避免将长段正常结论截断后以红色错误样式渲染。
- 第四项排查：补充回归测试 `tests/test_implicit_pass.py`，覆盖纯文本结论 + 零待修项的自动放行路径。
- 第五项排查：验证重启服务后的会话恢复，确保页面滚动到底部时最后一行文字保持 100% 清晰可见。
"""


def _inspect_scroll(page, selector: str) -> dict:
    return page.evaluate(
        """(sel) => {
          const el = document.querySelector(sel);
          if (!el) return null;
          const cs = getComputedStyle(el);
          return {
            scrollHeight: el.scrollHeight,
            clientHeight: el.clientHeight,
            scrollTop: Math.round(el.scrollTop),
            paddingTop: parseFloat(cs.paddingTop) || 0,
            paddingBottom: parseFloat(cs.paddingBottom) || 0,
            maskImage: cs.maskImage || cs.webkitMaskImage || 'none',
            overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
          };
        }""",
        selector,
    )


def _assert_alignment(page, stream_sel: str, composer_sel: str) -> None:
    diff = page.evaluate(
        """([sSel, cSel]) => {
          const s = document.querySelector(sSel);
          const c = document.querySelector(cSel);
          if (!s || !c) return null;
          const sr = s.getBoundingClientRect();
          const cr = c.getBoundingClientRect();
          return {
            leftDiff: Math.abs(sr.left - cr.left),
            rightDiff: Math.abs(sr.right - cr.right),
            overflowX: document.documentElement.scrollWidth > window.innerWidth + 2,
          };
        }""",
        [stream_sel, composer_sel],
    )
    assert diff is not None, f"Missing {stream_sel} or {composer_sel}"
    assert diff["leftDiff"] <= 1.5 and diff["rightDiff"] <= 1.5, f"Alignment drift: {diff}"
    assert not diff["overflowX"], f"Horizontal overflow detected: {diff}"


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_SCROLL_FADE_SHOTS", "/tmp/veeco-scroll-fade-shots"))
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
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
                ts0 = now() - 600

                done_tid = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="这种情况我该干嘛啊",
                        body="这种情况我该干嘛啊",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=done_tid, version=1)])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts0 + 120, done_tid))
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (done_tid, "turn_user", pack({"round": 1, "prompt": "这种情况我该干嘛啊", "at": ts0 + 80}), ts0 + 80),
                )
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (done_tid, "turn_assistant", pack({"round": 1, "text": LONG_MD, "at": ts0 + 120}), ts0 + 120),
                )
                db.execute(
                    "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                    (done_tid, LONG_MD, "h_done", ts0 + 120),
                )

                # Direct chat thread with long conversation
                th = agent_core.create_thread(db, line="personal", title="直接对话长文测试", store_root=store.root)
                tid_chat = th["id"]
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    ("msg_u1", tid_chat, "user", "帮我梳理一遍当前排查结论", "direct", "codex", "[]", "[]", ts0 + 90),
                )
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    ("msg_a1", tid_chat, "assistant", LONG_MD, "codex", "codex", "[]", "[]", ts0 + 110),
                )

                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("scroll-fade-code"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{srv.server_port}"

            page_errors: list[str] = []
            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1360, "height": 840}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda m: page_errors.append(f"console.{m.type}: {m.text}")
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    page.goto(base_url + "/#pair=scroll-fade-code", wait_until="domcontentloaded")
                    page.wait_for_selector("#sidebar:not([hidden])", timeout=10000)

                    # 1. Task session — dark mid-scroll, bottom-scroll, light mid-scroll
                    page.evaluate(
                        """(tid) => {
                          document.documentElement.dataset.theme = 'dark';
                          localStorage.setItem('apliot_theme', 'dark');
                          openSession('task', tid);
                        }""",
                        done_tid,
                    )
                    page.wait_for_selector("#sessionScroll", timeout=10000)
                    page.wait_for_timeout(220)
                    page.evaluate("() => { document.querySelector('#sessionScroll').scrollTop = 90; }")
                    page.wait_for_timeout(120)

                    s_dark = _inspect_scroll(page, "#sessionScroll")
                    assert s_dark and "linear-gradient" in s_dark["maskImage"], f"Missing fade mask on .session-scroll: {s_dark}"
                    assert s_dark["paddingBottom"] >= 42, f"paddingBottom must cover 42px bottom fade: {s_dark}"
                    assert s_dark["paddingTop"] >= 18, f"paddingTop must cover 18px top fade: {s_dark}"
                    assert s_dark["scrollHeight"] > s_dark["clientHeight"] + 80, f"Expected scrollable content: {s_dark}"
                    _assert_alignment(page, ".session-stream", ".session-composer-box")
                    page.screenshot(path=str(out_dir / "session-dark-mid.png"))

                    page.evaluate("() => { const el = document.querySelector('#sessionScroll'); el.scrollTop = el.scrollHeight; }")
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(out_dir / "session-dark-bottom.png"))

                    page.evaluate(
                        """() => {
                          document.documentElement.dataset.theme = 'light';
                          localStorage.setItem('apliot_theme', 'light');
                          document.querySelector('#sessionScroll').scrollTop = 90;
                        }"""
                    )
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(out_dir / "session-light-mid.png"))

                    # 2. Direct agent chat (.chat-scroll): blank has NO mask, non-blank HAS mask
                    page.evaluate("() => command('newthread', 'direct')")
                    page.wait_for_selector(".agent-stage.is-blank .chat-scroll", timeout=10000)
                    blank_info = _inspect_scroll(page, ".chat-scroll")
                    assert blank_info and blank_info["maskImage"] == "none", f"Blank .chat-scroll should disable mask: {blank_info}"

                    page.evaluate(
                        """(tid) => {
                          document.documentElement.dataset.theme = 'dark';
                          localStorage.setItem('apliot_theme', 'dark');
                          openSession('thread', tid);
                        }""",
                        tid_chat,
                    )
                    page.wait_for_selector(".agent-stage:not(.is-blank) .chat-scroll", timeout=10000)
                    page.wait_for_timeout(200)
                    page.evaluate("() => { document.querySelector('.chat-scroll').scrollTop = 90; }")
                    page.wait_for_timeout(120)
                    c_dark = _inspect_scroll(page, ".chat-scroll")
                    assert c_dark and "linear-gradient" in c_dark["maskImage"], f"Missing fade mask on .chat-scroll: {c_dark}"
                    assert c_dark["paddingBottom"] >= 42 and c_dark["paddingTop"] >= 18, f"Unexpected .chat-scroll padding: {c_dark}"
                    page.screenshot(path=str(out_dir / "chat-dark-mid.png"))

                    # 3. Mobile 390x844 session view
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate(
                        """(tid) => {
                          document.documentElement.dataset.theme = 'dark';
                          openSession('task', tid);
                        }""",
                        done_tid,
                    )
                    page.wait_for_selector("#sessionScroll", timeout=10000)
                    page.wait_for_timeout(220)
                    page.evaluate("() => { document.querySelector('#sessionScroll').scrollTop = 100; }")
                    page.wait_for_timeout(120)
                    m_dark = _inspect_scroll(page, "#sessionScroll")
                    assert m_dark and "linear-gradient" in m_dark["maskImage"], f"Missing mobile fade mask: {m_dark}"
                    assert m_dark["paddingBottom"] >= 28 and m_dark["paddingTop"] >= 14, f"Mobile padding too small: {m_dark}"
                    assert not m_dark["overflowX"], f"Mobile horizontal overflow: {m_dark}"
                    page.screenshot(path=str(out_dir / "session-mobile-dark-mid.png"))

                    browser.close()
            finally:
                srv.shutdown()
                srv.server_close()

    assert not page_errors, f"Uncaught page errors: {page_errors}"
    print("OK scroll fade mask verified:", out_dir)


if __name__ == "__main__":
    run()
