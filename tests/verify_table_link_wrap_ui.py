#!/usr/bin/env python3
"""E2E + visual regression for Markdown table link/code/file-ref wrapping (zero cross-column overlap)."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workbench.server import handler  # noqa: E402
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now  # noqa: E402


TEST_MARKDOWN = """### 改动说明与真实复检结果

- **改动说明**：验证 Markdown 表格内 `.md-code-link`、`.md-link`、`.md-inline-code`、`.md-file-ref` 与长英文标识符在窄列中自动换行或省略，绝不跨列遮挡右侧内容。

| 检查项 | 实测结果 |
| --- | --- |
| 本地服务监听（`lsof -iTCP:3000`） | PASS（`node` PID `80897` 监听 `[::1]:3000`） |
| `GET http://localhost:3000/tools/live-translator/` | PASS（HTTP 200，`113,158` 字节） |
| `GET http://localhost:3000/api/landing-trial/guest/quota?bucket=live_translation` | PASS（HTTP 200，`code: 0`，`available: true`，`remaining: 3 / 3`，`maxDurationSec: 120`，返回 8 个预置音色） |
| 隔离浏览器打开 `http://localhost:3000/tools/live-translator/` | PASS（`LiveTranslationWorkspace` 正常渲染，配额显示 `3 free trials left`，`0` 个失败请求；仅本地 `::1` 查 `/api/geo/ip` 有已捕获的预期提示） |
| 裸链接 http://localhost:3000/tools/live-translator/session-demo | PASS（裸 URL 在首列内自然折行，不侵占右列） |
| 源文件 `desktop/electron/very_long_embedded_browser_manager.js#L120-L185` | PASS（文件胶囊在首列内省略截断，不侵占右列） |
| 长标识 BidiGenerateContentConstrainedLongIdentifierName | PASS（长英文标识符在首列内换行，不侵占右列） |

| 位次 | 短链接 | 检查说明与长链接 | 状态 |
| :---: | --- | --- | ---: |
| P1-#1 | `grok.com` | 详见 `http://localhost:3000/api/landing-trial/guest/quota?bucket=live_translation&debug=1` | 正常 |
| P1-#2 | `veeco.dev` | 核对 [接口说明](https://example.com/docs/live-translator/session-protocol/v2) 与本地路由 | 通过 |

普通段落里的长代码链接：`https://example.com/api/v1/landing-trial/guest/quota?bucket=live_translation&debug=1&trace=abcdef0123456789`
"""


def check_table_geometry(page, *, label: str, is_mobile: bool = False) -> dict:
    res = page.evaluate(
        """() => {
            const stream = document.querySelector('.session-stream');
            const streamR = stream ? stream.getBoundingClientRect() : null;
            const tables = [...document.querySelectorAll('.session-stream .doc-table')];
            const overlaps = [];
            const cellWidths = [];
            const compactHeights = [];

            tables.forEach((tbl, ti) => {
                tbl.querySelectorAll('tr').forEach((tr, ri) => {
                    const cells = [...tr.children];
                    if (ri > 0 && cells[0]) {
                        cellWidths.push({ tbl: ti, row: ri, col0W: Math.round(cells[0].getBoundingClientRect().width) });
                    }
                    cells.forEach((td, ci) => {
                        const tdR = td.getBoundingClientRect();
                        const nextR = cells[ci + 1] ? cells[ci + 1].getBoundingClientRect() : null;
                        if (td.classList.contains('col-compact') && ri > 0) {
                            const range = document.createRange();
                            range.selectNodeContents(td);
                            const contentH = Math.round(range.getBoundingClientRect().height);
                            compactHeights.push({
                                tbl: ti,
                                row: ri,
                                col: ci,
                                text: (td.innerText || '').trim(),
                                h: contentH,
                                w: Math.round(tdR.width),
                            });
                        }
                        td.querySelectorAll('a, button, code, span').forEach((el) => {
                            const r = el.getBoundingClientRect();
                            if (!r.width || !r.height) return;
                            const overCell = Math.round((r.right - tdR.right) * 10) / 10;
                            const overNext = nextR ? Math.round((r.right - nextR.left) * 10) / 10 : -999;
                            if (overCell > 2 || overNext > 1) {
                                overlaps.push({
                                    tbl: ti,
                                    row: ri,
                                    col: ci,
                                    tag: el.tagName,
                                    cls: el.className,
                                    text: (el.innerText || '').slice(0, 60),
                                    tdW: Math.round(tdR.width),
                                    elW: Math.round(r.width),
                                    overCell,
                                    overNext,
                                });
                            }
                        });
                    });
                });
            });

            const scrollStats = [...document.querySelectorAll('.session-stream .table-scroll')].map((el, i) => ({
                tbl: i,
                scrollW: el.scrollWidth,
                clientW: el.clientWidth,
                overflow: el.scrollWidth - el.clientWidth,
            }));

            const proseOverflow = [];
            if (streamR) {
                document.querySelectorAll('.session-stream .reading > p .md-code-link, .session-stream .reading > p .md-link, .session-stream .cf-prose > p .md-code-link').forEach((el) => {
                    const r = el.getBoundingClientRect();
                    if (r.right - streamR.right > 2) {
                        proseOverflow.push({
                            cls: el.className,
                            elW: Math.round(r.width),
                            streamW: Math.round(streamR.width),
                            over: Math.round(r.right - streamR.right),
                        });
                    }
                });
            }

            const codeLinkStyle = (() => {
                const el = document.querySelector('.session-stream .doc-table.is-two-col .md-code-link');
                if (!el) return null;
                const cs = getComputedStyle(el);
                const r = el.getBoundingClientRect();
                return {
                    display: cs.display,
                    whiteSpace: cs.whiteSpace,
                    overflowWrap: cs.overflowWrap,
                    height: Math.round(r.height),
                    width: Math.round(r.width),
                };
            })();

            return {
                tableCount: tables.length,
                overlaps,
                scrollStats,
                proseOverflow,
                cellWidths,
                compactHeights,
                codeLinkStyle,
                bareSelects: [...document.querySelectorAll('select')].filter((el) => {
                    if (el.classList.contains('sr-only') || el.closest('.ap-picker, .select-pill.is-custom-picker')) return false;
                    const cs = getComputedStyle(el);
                    const r = el.getBoundingClientRect();
                    return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 4 && r.height > 4;
                }).length,
            };
        }"""
    )

    assert res["tableCount"] == 2, f"[{label}] expected 2 tables, got {res['tableCount']}"
    assert not res["overlaps"], f"[{label}] cross-column / cell overflow detected: {res['overlaps']}"
    assert not res["proseOverflow"], f"[{label}] prose link overflow detected: {res['proseOverflow']}"
    assert res["bareSelects"] == 0, f"[{label}] bare <select> found: {res['bareSelects']}"
    assert res["codeLinkStyle"] is not None, f"[{label}] .md-code-link not found in two-col table"
    assert res["codeLinkStyle"]["display"] == "inline", f"[{label}] expected inline .md-code-link: {res['codeLinkStyle']}"
    assert res["codeLinkStyle"]["height"] >= 32, f"[{label}] expected long URL .md-code-link to wrap across >=2 lines: {res['codeLinkStyle']}"

    if not is_mobile:
        for stat in res["scrollStats"]:
            assert stat["overflow"] <= 2, f"[{label}] desktop table overflowed container: {stat}"
        two_col_widths = [c["col0W"] for c in res["cellWidths"] if c["tbl"] == 0]
        assert two_col_widths and min(two_col_widths) >= 120, f"[{label}] two-col first column crushed: {two_col_widths}"
        for ch in res["compactHeights"]:
            assert ch["h"] <= 48, f"[{label}] compact column wrapped into sliver: {ch}"

    return res


def main() -> int:
    shot_dir = Path(os.environ["VEECO_SHOT_DIR"]) if os.environ.get("VEECO_SHOT_DIR") else None
    if shot_dir:
        shot_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="veeco-table-link-wrap-") as td, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_DISABLE_LAN": "1",
            "APLIOT_DISABLE_RELAY": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(td, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(td)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            tid = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "表格长链接换行回归验证",
                    "body": "这里展示有点问题呢",
                    "flow": "brief",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid, "version": 1}])
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": TEST_MARKDOWN})
            j1 = claim(db, {"codex"})
            if j1:
                finish(db, j1, {"pass": True, "output": "ok"})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-tbl"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-tbl"), now() + 900))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        errors: list[str] = []
        try:
            url = f"http://127.0.0.1:{port}"
            browser = p.chromium.launch(headless=True)

            # 1. Desktop Dark (Codex) & Light
            ctx = browser.new_context(viewport={"width": 1440, "height": 960}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
                if ("Content Security Policy" in msg.text or msg.type == "error")
                else None,
            )
            page.goto(url + "/#pair=desk-tbl", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            # Dark (Codex)
            page.evaluate(
                """async (taskId) => {
                    document.documentElement.setAttribute('data-theme', 'dark');
                    localStorage.setItem('apliot_theme', 'dark');
                    localStorage.setItem('apliot_bubble_skin', 'codex');
                    await refresh();
                    await openSession('task', taskId);
                }""",
                tid,
            )
            page.wait_for_selector(".session-stream .theater-msg.is-delivery", timeout=10000)
            if page.locator(".session-stream .a2ui-distill-toggle").count() > 0:
                page.locator(".session-stream .a2ui-distill-toggle").first.click()
            page.wait_for_selector(".session-stream .doc-table.is-two-col .md-code-link", timeout=10000)
            page.wait_for_timeout(250)
            dark_res = check_table_geometry(page, label="desktop-dark-codex")
            if shot_dir:
                page.screenshot(path=str(shot_dir / "table-link-wrap-dark.png"))

            # Light (toggle theme in place while keeping the expanded delivery visible)
            page.evaluate(
                """() => {
                    document.documentElement.setAttribute('data-theme', 'light');
                    localStorage.setItem('apliot_theme', 'light');
                    localStorage.setItem('apliot_bubble_skin', 'default');
                    document.body.classList.remove('skin-codex');
                    document.querySelectorAll('.skin-codex').forEach((el) => el.classList.remove('skin-codex'));
                }"""
            )
            page.wait_for_selector(".session-stream .doc-table.is-two-col .md-code-link", timeout=10000)
            page.wait_for_timeout(200)
            light_res = check_table_geometry(page, label="desktop-light")
            if shot_dir:
                page.screenshot(path=str(shot_dir / "table-link-wrap-light.png"))

            # 2. Mobile 390x844
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mpage = mctx.new_page()
            mpage.on("pageerror", lambda err: errors.append(f"mobile.pageerror: {err}"))
            mpage.on(
                "console",
                lambda msg: errors.append(f"mobile.console.{msg.type}: {msg.text}")
                if ("Content Security Policy" in msg.text or msg.type == "error")
                else None,
            )
            mpage.goto(url + "/#pair=mob-tbl", wait_until="networkidle")
            mpage.wait_for_function(
                "() => typeof openSession === 'function' && Boolean(data && Array.isArray(data.lines) && data.lines.length > 0)",
                timeout=10000,
            )
            mpage.evaluate(
                """async (taskId) => {
                    document.documentElement.setAttribute('data-theme', 'dark');
                    localStorage.setItem('apliot_theme', 'dark');
                    localStorage.setItem('apliot_bubble_skin', 'codex');
                    await refresh();
                    await openSession('task', taskId);
                }""",
                tid,
            )
            mpage.wait_for_selector(".session-stream .theater-msg.is-delivery", timeout=10000)
            if mpage.locator(".session-stream .a2ui-distill-toggle").count() > 0:
                mpage.locator(".session-stream .a2ui-distill-toggle").first.click()
            mpage.wait_for_selector(".session-stream .doc-table.is-two-col .md-code-link", timeout=10000)
            mpage.wait_for_timeout(250)
            mobile_res = check_table_geometry(mpage, label="mobile-390x844", is_mobile=True)
            if shot_dir:
                mpage.screenshot(path=str(shot_dir / "table-link-wrap-mobile-390.png"))

            assert not errors, f"Console/CSP/page errors: {errors}"
            print("PASS desktop-dark :", dark_res["codeLinkStyle"], "scroll:", dark_res["scrollStats"])
            print("PASS desktop-light:", light_res["codeLinkStyle"], "scroll:", light_res["scrollStats"])
            print("PASS mobile-390   :", mobile_res["codeLinkStyle"], "scroll:", mobile_res["scrollStats"])
            browser.close()
        finally:
            srv.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
