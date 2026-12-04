"""End-to-end Playwright & visual verification for inline semantic source-reference
chips (.md-file-ref), code/diff card quick links, syntax highlighting, and
line-windowed right-drawer / mobile modal code preview.
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import line_context
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-source-refs-review"))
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
        proj = Path(tmp) / "demo_repo"
        (proj / "workbench").mkdir(parents=True)
        (proj / "static").mkdir(parents=True)
        (proj / "docs").mkdir(parents=True)

        # Create a large > 140 KB workbench/server.py so L2922-L2929 exercises windowed preview.
        server_lines = [f"# padding line {i:04d} — {'x' * 42}\n" for i in range(1, 2922)]
        server_lines.extend([
            "def _attach_context_meter(db, task, turns):\n",
            "    # L2923: compute current task context meter\n",
            "    meter = handoff.estimate_context_meter(db, task, turns)\n",
            "    task['context_meter'] = meter\n",
            "    return meter\n",
            "def _serialize_session_detail(db, tid):\n",
            "    detail = load_detail(db, tid)\n",
            "    return _attach_context_meter(db, detail, detail.get('turns', []))\n",
        ])
        server_lines.extend([f"# tail line {i:04d}\n" for i in range(2930, 3040)])
        server_path = proj / "workbench" / "server.py"
        server_path.write_text("".join(server_lines), encoding="utf-8")

        handoff_path = proj / "workbench" / "handoff.py"
        handoff_path.write_text(
            "\n".join([
                '"""Context window estimation helpers."""',
                "import math",
                "",
                "def _engine_context_limit(engine: str) -> int:",
                "    if engine.startswith('model:'):",
                "        return 128_000",
                "    return 200_000",
                "",
                "def estimate_context_meter(title: str, body: str, turns: list[dict]) -> dict:",
                "    # workbench/handoff.py",
                '    sql = """SELECT id, title',
                '    FROM tasks WHERE status = \'done\'"""',
                '    total_chars = len(title) + len(body) + sum(len(tr["text"]) for tr in turns)',
                "    used_tokens = max(1, math.ceil(total_chars / 2.2))",
                "    max_tokens = _engine_context_limit('antigravity')",
                "    pct = round(min(100.0, used_tokens / max_tokens * 100), 1)",
                "    return {'used_tokens': used_tokens, 'max_tokens': max_tokens, 'pct': pct}",
            ]) + "\n",
            encoding="utf-8",
        )
        slash_path = proj / "static" / "slash_plan.js"
        slash_path.write_text(
            "\n".join([
                "'use strict';",
                "const ICONS = {",
                "  logo: '<svg width=\"16\" height=\"16\" viewBox=\"0 0 24 24\" fill=\"currentColor\"><path d=\"M3.8 6.2H7.9L12.4 13.7L15.4 9.2V4.5L21.3 6.1L16.0 19.8H9.7Z\"/></svg>',",
                "  spark: '<svg class=\"icon\" viewBox=\"0 0 24 24\"><path d=\"M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z\"/></svg>',",
                "};",
                "function renderContextMeter(m) {",
                "  if (!m) return '0 / 0';",
                "  const clean = String(m.label || '').replace(/[&<>'\"]/g, '');",
                "  return `${clean} ${m.used_tokens} / ${m.max_tokens}`;",
                "}",
            ]) + "\n",
            encoding="utf-8",
        )
        (proj / "docs" / "设计规范.md").write_text("# Veeco 设计规范\n\n- 克制中性配色与语义图标。\n", encoding="utf-8")

        proj_resolved = proj.resolve()
        final_md = (
            "结论：**不准，而且在真实任务里通常会严重低估**（只适合当作「纯对话文本长度」的粗略参考）。\n\n"
            "### 一、这个数字是怎么算出来的\n\n"
            f"入口在 [server.py](file://{proj_resolved}/workbench/server.py#L2922-L2929) 调用 "
            f"`handoff.estimate_context_meter()`，计算逻辑在 [handoff.py](file://{proj_resolved}/workbench/handoff.py#L9-L15) "
            f"与前端 [slash_plan.js](file://{proj_resolved}/static/slash_plan.js#L1-L3)，界面规范见 `docs/设计规范.md`。\n\n"
            "1. **分子（`used_tokens`）：按字符数硬除以 `2.2` 向上取整**\n"
            "   - 把任务表的 `title`、`body` 以及每轮可见对话 `turns[].text` 的字符数直接相加。\n"
            "   - 验证命令：`python3 -m py_compile`、`node --check static/*.js`；接口 `/api/state`、`file://`；运行库 `.runtime/workbench.sqlite3` 只读 `PRAGMA integrity_check = ok`。\n"
            "```python\n"
            "# workbench/handoff.py\n"
            'total_chars = len(title) + len(body) + sum(len(tr["text"]) for tr in turns)\n'
            "used_tokens = max(1, math.ceil(total_chars / 2.2))\n"
            "```\n\n"
            "```diff\n"
            "--- a/workbench/handoff.py\n"
            "+++ b/workbench/handoff.py\n"
            "@@ -11,2 +11,2 @@\n"
            "-    used_tokens = max(1, math.ceil(total_chars / 2.2))\n"
            "+    used_tokens = max(1, math.ceil(total_chars / 2.0))\n"
            "```\n"
        )

        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            line_context.save_line_context(db, {"line": "personal", "root_path": str(proj_resolved)})
            tid = create_candidate(db, {
                "line": "personal",
                "title": "这个token是怎么计算的，准吗？",
                "body": "这个token是怎么计算的，准吗？",
                "flow": "brief",
                "agent": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": final_md})
            j1 = claim(db, {"codex"})
            if j1:
                finish(db, j1, {"pass": True, "output": "ok"})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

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
            page.goto(url + "/#pair=desk-code", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            page.wait_for_selector(".session-stream .md-file-ref", timeout=8000)
            page.wait_for_timeout(300)

            # Hard assertions on inline chips & code/diff headers
            deliv = page.locator(".session-stream .theater-msg.is-delivery").first
            prose_txt = deliv.locator(".theater-msg-body.reading").first.inner_text()
            assert "file:///" not in prose_txt, f"Raw file:/// leaked into prose: {prose_txt}"
            assert deliv.locator(".md-file-ref .ft-ico.is-py").count() == 2
            assert deliv.locator(".md-file-ref .ft-ico.is-js").count() == 1
            assert deliv.locator(".md-file-ref .ft-ico.is-md").count() == 1
            assert deliv.locator('a[href^="file:"]').count() == 0
            assert deliv.locator('.md-code-card .md-code-file-btn[data-src-path="workbench/handoff.py"]').count() == 1
            assert deliv.locator(".md-code-card .tok-fn").count() >= 3
            assert deliv.locator('.md-diff-card .md-diff-file-btn[data-src-path="workbench/handoff.py"]').count() == 1

            sem_colors = page.evaluate("""() => {
                const pick = sel => {
                    const el = document.querySelector('.session-stream .theater-msg.is-delivery ' + sel);
                    return el ? getComputedStyle(el).color : '';
                };
                return {
                    cmd: pick('.md-inline-code.is-cmd'),
                    route: pick('.md-inline-code.is-route'),
                    path: pick('.md-inline-code.is-path'),
                    ok: pick('.md-inline-code.is-ok'),
                    plain: pick('.md-inline-code:not(.is-cmd):not(.is-route):not(.is-path):not(.is-ok)'),
                    fileRefBg: (() => {
                        const el = document.querySelector('.session-stream .theater-msg.is-delivery .md-file-ref');
                        return el ? getComputedStyle(el).borderColor : '';
                    })(),
                };
            }""")
            assert all(sem_colors.values()), f"Missing semantic inline code tokens: {sem_colors}"
            assert len({sem_colors["cmd"], sem_colors["route"], sem_colors["path"], sem_colors["ok"], sem_colors["plain"]}) == 5, sem_colors

            # Verify content vs composer alignment <= 1.5px
            align = page.evaluate("""() => {
                const s = document.querySelector('.session-stream')?.getBoundingClientRect();
                const c = document.querySelector('.session-composer-box')?.getBoundingClientRect();
                if (!s || !c) return { ok: true, dl: 0, dr: 0 };
                return { dl: Math.abs(s.left - c.left), dr: Math.abs(s.right - c.right) };
            }""")
            assert align["dl"] <= 1.5 and align["dr"] <= 1.5, f"Alignment drift: {align}"

            page.screenshot(path=str(out_dir / "01_desktop_dark_chips.png"))

            # Click server.py:2922-2929 -> opens right preview pane with windowed lines 2922..2929 highlighted
            page.locator('.session-stream .md-file-ref', has_text="server.py").first.click()
            page.wait_for_selector('#ctxPaneFile .code-line.is-hl[data-ln="2922"]', timeout=8000)
            page.wait_for_timeout(250)
            assert page.locator('#ctxPaneFile .code-line.is-hl').count() == 8
            assert page.locator('#ctxPaneFile .art-code-focus-pill', has_text="L2922-2929").count() == 1
            assert page.locator('#ctxPaneFile .tok-kw').count() >= 1
            assert page.locator('#ctxPaneFile .ctx-code-viewer').count() == 1
            assert page.locator('#ctxPaneFile .md-code-card').count() == 0, "Inline code preview must be full-bleed without nested card"
            assert page.locator('#ctxPaneFile .ctx-code-pre.is-wrap').count() == 1
            assert page.locator('#ctxPaneFile .ctx-file-meta[data-rel-path="workbench/server.py"] .ctx-crumb-name', has_text="server.py").count() == 1
            assert page.locator('#ctxPaneFile [data-cmd="nativequicklook"]').count() == 0, "Code preview must not show QuickLook button"
            resize_cs = page.evaluate("""() => {
                const h = document.getElementById('ctxResizeHandle');
                const cs = h ? getComputedStyle(h) : null;
                return cs ? { cursor: cs.cursor, bg: cs.backgroundColor } : null;
            }""")
            assert resize_cs and resize_cs["cursor"] == "ew-resize", f"Unexpected resize cursor: {resize_cs}"
            page.screenshot(path=str(out_dir / "02_desktop_dark_preview_lines.png"))

            # Toggle word-wrap off and back on cleanly
            page.locator('#ctxPaneFile [data-cmd="ctxfilewrap"]').click()
            assert page.locator('#ctxPaneFile .ctx-code-pre.is-wrap').count() == 0
            page.locator('#ctxPaneFile [data-cmd="ctxfilewrap"]').click()
            assert page.locator('#ctxPaneFile .ctx-code-pre.is-wrap').count() == 1

            # Click slash_plan.js chip -> verify JS property/keyword/regex/string/wrap rendering in dark IDE pane
            page.locator('.session-stream .md-file-ref', has_text="slash_plan.js").first.click()
            page.wait_for_selector('#ctxPaneFile .ctx-file-meta[data-rel-path="static/slash_plan.js"]', timeout=8000)
            page.wait_for_timeout(200)
            assert page.locator('#ctxPaneFile .tok-prop').count() >= 2
            assert page.locator('#ctxPaneFile .tok-ctrl').count() >= 1
            assert page.locator('#ctxPaneFile .tok-regex').count() >= 1
            page.screenshot(path=str(out_dir / "02b_desktop_dark_js_wrap.png"))

            # Click code-block header quick-link -> switches right pane to workbench/handoff.py (verify multiline docstring/SQL string)
            page.locator('.session-stream .md-code-file-btn[data-src-path="workbench/handoff.py"]').first.click()
            page.wait_for_selector('#ctxPaneFile .ctx-file-meta[data-rel-path="workbench/handoff.py"]', timeout=8000)
            page.wait_for_timeout(250)
            assert page.locator('#ctxPaneFile .code-line[data-ln="11"] .tok-str').count() >= 1
            assert page.locator('#ctxPaneFile .code-line[data-ln="12"] .tok-str').count() >= 1
            page.screenshot(path=str(out_dir / "03_desktop_dark_code_jump.png"))

            # 2. Desktop Light theme
            page.evaluate("""async (tid) => {
                localStorage.setItem('apliot_theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'default');
                document.documentElement.setAttribute('data-theme', 'light');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            page.wait_for_selector(".session-stream .md-file-ref", timeout=8000)
            page.locator('.session-stream .md-file-ref', has_text="server.py").first.click()
            page.wait_for_selector('#ctxPaneFile .code-line.is-hl[data-ln="2922"]', timeout=8000)
            page.wait_for_timeout(250)
            page.screenshot(path=str(out_dir / "04_desktop_light_preview.png"))
            ctx.close()

            # 3. Mobile 390x844 viewport
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mpage = mctx.new_page()
            mpage.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mpage.on("console", lambda msg: errors.append(f"mob-csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            mpage.goto(url + "/#pair=mob-code", wait_until="networkidle")
            mpage.wait_for_function("() => typeof openSession === 'function' && Boolean(data && Array.isArray(data.lines) && data.lines.length > 0)", timeout=10000)
            mpage.evaluate("""async (tid) => {
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                document.documentElement.setAttribute('data-theme', 'dark');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            mpage.wait_for_selector(".session-stream .md-file-ref", timeout=8000)
            mpage.wait_for_timeout(250)
            overflow = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
            mpage.screenshot(path=str(out_dir / "05_mobile_dark_chips.png"))

            # Tap handoff.py chip on mobile -> opens modal preview with highlighted lines
            mpage.locator('.session-stream .md-file-ref', has_text="handoff.py").first.click()
            mpage.wait_for_selector('dialog[open] .code-line.is-hl[data-ln="9"]', timeout=8000)
            mpage.wait_for_timeout(250)
            mpage.screenshot(path=str(out_dir / "06_mobile_dark_modal_preview.png"))
            mctx.close()
            browser.close()
            assert not errors, f"Console/CSP/page errors: {errors}"
            print(f"OK verify_source_refs_ui passed; 6 screenshots saved to {out_dir}")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    main()
