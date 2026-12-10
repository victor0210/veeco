"""Playwright E2E & visual check for:
1. Direct model Markdown prose rendering (no forced .a2ui-distill-card collapse),
2. Codex Plan-Mode multi-question Question Dock anchored above composer (Light, Dark/Codex, Mobile 390x844),
3. Composer per-task draft persistence across re-renders & task switches.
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
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-chat-distill-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")

            # Task 1: Long completed delivery with preflight auto-resolved implementation choice
            done_tid = create_candidate(db, {
                "line": "personal",
                "title": "直接输出模型 Markdown 与中枢预检回归",
                "body": "去掉强制结构化摘要卡片，直接清晰呈现模型原生 Markdown。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": done_tid, "version": 1}])
            j1 = claim(db, {"codex"})
            finish(db, j1, {
                "output": (
                    "我分析了两种低风险可逆实现方案。\n"
                    '[VEECO_QUESTION]{"question":"本地缓存存储方案选哪种？","category":"implementation","risk":"low","cost":"low","reversible":true,'
                    '"options":[{"label":"零依赖内存缓存","recommended":true},{"label":"外接独立缓存表"}]}[/VEECO_QUESTION]'
                )
            })
            j2 = claim(db, {"codex"})
            assert j2 is not None and j2["id"] == done_tid, "Preflight should auto-requeue implementation question"
            long_md = (
                "已完成普通回复回归 **直接呈现模型原生 Markdown**，不再强制折成结构化摘要/TODO 卡片，同时保留低风险实现决策的轻量预检提示。\n\n"
                "### 一、为什么直接呈现模型输出更清晰\n"
                "- 模型原生 Markdown 的层次、小标题、代码块与表格不会被二次切碎或丢失上下文。\n"
                "- 仍会在服务端剥离历史或残留协议标签，绝不向界面泄漏原始 JSON。\n\n"
                "### 二、验证与兼容性\n"
                "- 全量 Python 单测、前端语法校验与亮/暗/移动端视觉回归均已通过。\n"
            )
            finish(db, j2, {"output": long_md})

            # Task 2: Waiting multi-question Codex Plan-Mode Question Dock (3 questions)
            qa_tid = create_candidate(db, {
                "line": "personal",
                "title": "实现任务列表 CSV 导出（Plan Mode 多题交互）",
                "body": "帮我设计并实现任务列表导出 CSV 功能，不确定的口径先用交互卡片一次确认。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": qa_tid, "version": 1}])
            jq = claim(db, {"codex"})
            finish(db, jq, {
                "output": (
                    "### 现状核对\n"
                    "当前任务列表支持按状态筛选，结果按页加载。动手实现前，有 **3 个产品口径**需要你一次拍板确认：\n\n"
                    "- **导出范围**：全量匹配还是仅当前页\n"
                    "- **周报字段**：默认核心列还是完整字段\n"
                    "- **空结果处理**：禁用按钮还是允许下载表头\n\n"
                    '[VEECO_QUESTION]{"questions":['
                    '{"question":"第 1 步 · CSV 要包含哪些任务？","options":['
                    '{"label":"全部符合筛选条件的任务","detail":"跨页导出所有命中任务，适合做周报统计","recommended":true},'
                    '{"label":"仅当前页的任务","detail":"只导出当前屏幕已加载的记录"}'
                    ']},'
                    '{"question":"第 2 步 · 周报 CSV 需要哪些字段？","options":['
                    '{"label":"任务名、状态、负责人、完成时间","recommended":true},'
                    '{"label":"导出全部完整字段"}'
                    ']},'
                    '{"question":"第 3 步 · 筛选结果为空时，点击导出应该怎样处理？","options":['
                    '{"label":"禁用导出按钮并提示原因","recommended":true},'
                    '{"label":"允许下载一份只有表头的 CSV"}'
                    ']}'
                    '],"category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
                )
            })

            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-distill"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-distill"), now() + 900))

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
            page.on("pageerror", lambda err: errors.append(f"desk-dark pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"desk-dark csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            page.goto(url + "/#pair=desk-distill", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            # 1a. Completed reply renders direct Markdown prose (zero .a2ui-distill-card collapse)
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await openSession('task', tid);
            }""", done_tid)
            page.locator(".theater-msg-body.reading").first.wait_for()
            assert page.locator(".a2ui-distill-card").count() == 0, "Direct Markdown mode must not collapse reply into .a2ui-distill-card"
            assert "为什么直接呈现模型输出更清晰" in page.locator(".theater-msg-body.reading").first.inner_text()
            assert "中枢预检已自动按最优方案推进" in page.locator(".a2ui-preflight-strip").inner_text()
            assert "改用「外接独立缓存表」" in page.locator(".a2ui-quick-opts").inner_text()

            # Verify per-task composer draft persists across task switch and full render
            page.fill("#sessionFollowupInput", "这条长草稿切走再切回来也不能丢！")
            page.evaluate("async (tid) => { await openSession('task', tid); }", qa_tid)
            page.locator(".ap-qa-dock").wait_for()
            page.evaluate("async (tid) => { await openSession('task', tid); }", done_tid)
            page.locator("#sessionFollowupInput").wait_for()
            restored = page.locator("#sessionFollowupInput").input_value()
            assert restored == "这条长草稿切走再切回来也不能丢！", f"Task draft lost on switch: {restored!r}"
            page.fill("#sessionFollowupInput", "")
            page.screenshot(path=str(out_dir / "01-desktop-dark-direct-prose.png"))

            # 1b. Codex Plan-Mode Question Dock in Dark (Codex) mode
            page.evaluate("async (tid) => { await openSession('task', tid); }", qa_tid)
            page.locator(".ap-qa-dock").wait_for()
            assert "1 / 3" in page.locator(".ap-qa-pager-cnt").inner_text()
            assert "现状核对" in page.locator(".ap-qa-lead-prose").inner_text()
            align = page.evaluate("""() => {
                const dock = document.querySelector('footer.session-composer .ap-qa-dock');
                const comp = document.querySelector('footer.session-composer .session-composer-box');
                const qEl = dock.querySelector('.ap-qa-question');
                const pEl = dock.querySelector('.ap-qa-pager');
                const dr = dock.getBoundingClientRect();
                const cr = comp.getBoundingClientRect();
                const qr = qEl.getBoundingClientRect();
                const pr = pEl.getBoundingClientRect();
                const cs = getComputedStyle(dock);
                return {
                    leftDiff: Math.abs(dr.left - cr.left),
                    rightDiff: Math.abs(dr.right - cr.right),
                    aboveComposer: dr.bottom <= cr.top + 1,
                    dockHeight: dr.height,
                    headerSameRow: Math.abs(qr.top - pr.top) <= 6,
                    backdrop: cs.backdropFilter || cs.webkitBackdropFilter || '',
                    bgImg: cs.backgroundImage || '',
                    inlineStyles: dock.querySelectorAll('[style]').length,
                };
            }""")
            assert align["leftDiff"] <= 1.5 and align["rightDiff"] <= 1.5, f"Question Dock not aligned with composer: {align}"
            assert align["aboveComposer"], f"Question Dock must sit directly above composer: {align}"
            assert align["dockHeight"] <= 170, f"Question Dock should remain compact & high-density (<=170px): {align}"
            assert align["headerSameRow"], f"Question title and pager should share one compact top row: {align}"
            assert "blur(" in align["backdrop"], f"Question Dock should have subtle frosted glass backdrop-filter: {align}"
            assert "gradient" not in align["bgImg"], f"Question Dock must not use colored gradients: {align}"
            assert align["inlineStyles"] == 0, f"CSP violation: inline styles inside Question Dock: {align}"
            opt_layout = page.evaluate("""() => {
                const row = document.querySelector('.ap-qa-opt-row.is-rec');
                const rec = row.querySelector('.ap-qa-opt-rec');
                const lbl = row.querySelector('.ap-qa-opt-lbl');
                const det = row.querySelector('.ap-qa-opt-detail');
                const rr = rec.getBoundingClientRect();
                const lr = lbl.getBoundingClientRect();
                const dr = det.getBoundingClientRect();
                return {
                    recText: rec.textContent.trim(),
                    lblText: lbl.textContent.trim(),
                    recBeforeLbl: rr.right <= lr.left + 2,
                    singleLine: Math.abs(lr.top - dr.top) <= 4 && Math.abs(rr.top - lr.top) <= 4,
                };
            }""")
            assert opt_layout["recText"] == "推荐", f"Expected clean front rec badge: {opt_layout}"
            assert "推荐" not in opt_layout["lblText"], f"Redundant rec text in label: {opt_layout}"
            assert opt_layout["recBeforeLbl"], f"Rec badge must sit before option label: {opt_layout}"
            assert opt_layout["singleLine"], f"Desktop option should flow on single line without forced break: {opt_layout}"
            page.screenshot(path=str(out_dir / "02-desktop-dark-qa-dock.png"))

            # Step 1 -> click option 1 -> auto-advances to 2 / 3
            page.locator(".ap-qa-opt-row").first.click()
            assert "2 / 3" in page.locator(".ap-qa-pager-cnt").inner_text()
            # Step 2 -> type custom response + Enter -> advances to 3 / 3
            page.fill(".ap-qa-custom-inp", "任务名、状态、负责人、耗时")
            page.locator(".ap-qa-custom-inp").press("Enter")
            assert "3 / 3" in page.locator(".ap-qa-pager-cnt").inner_text()
            assert "发送" in page.locator(".ap-qa-send-btn").inner_text()
            # Go back to 1 / 3 to screenshot Light mode cleanly
            page.locator('[data-qa-step="-1"]').click()
            page.locator('[data-qa-step="-1"]').click()
            assert "1 / 3" in page.locator(".ap-qa-pager-cnt").inner_text()

            # 2. Desktop Light theme
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'light');
                localStorage.setItem('apliot_theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'minimal');
                await openSession('task', tid);
            }""", done_tid)
            page.locator(".theater-msg-body.reading").first.wait_for()
            page.screenshot(path=str(out_dir / "03-desktop-light-direct-prose.png"))

            page.evaluate("async (tid) => { await openSession('task', tid); }", qa_tid)
            page.locator(".ap-qa-dock").wait_for()
            page.screenshot(path=str(out_dir / "04-desktop-light-qa-dock.png"))

            # 3. Mobile (390x844) Light & Dark
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
            mpage = mctx.new_page()
            mpage.on("pageerror", lambda err: errors.append(f"mobile pageerror: {err}"))
            mpage.on("console", lambda msg: errors.append(f"mobile csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            mpage.goto(url + "/#pair=mob-distill", wait_until="networkidle")
            mpage.wait_for_timeout(400)

            mpage.evaluate("async (tid) => { await openSession('task', tid); }", done_tid)
            mpage.locator(".theater-msg-body.reading").first.wait_for()
            ovf_done = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            assert ovf_done <= 2, f"Mobile direct prose horizontal overflow: {ovf_done}px"
            mpage.screenshot(path=str(out_dir / "05-mobile-direct-prose.png"))

            mpage.evaluate("async (tid) => { await openSession('task', tid); }", qa_tid)
            mpage.locator(".ap-qa-dock").wait_for()
            ovf_qa = mpage.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
            assert ovf_qa <= 2, f"Mobile QA dock horizontal overflow: {ovf_qa}px"
            mpage.screenshot(path=str(out_dir / "06-mobile-qa-dock.png"))

            # Complete all 3 steps on mobile and submit batch answers -> clears QA dock
            mpage.locator(".ap-qa-opt-row").first.click()
            assert "2 / 3" in mpage.locator(".ap-qa-pager-cnt").inner_text()
            mpage.locator(".ap-qa-opt-row").first.click()
            assert "3 / 3" in mpage.locator(".ap-qa-pager-cnt").inner_text()
            mpage.locator(".ap-qa-opt-row").nth(1).click()
            mpage.locator(".ap-qa-send-btn").click()
            mpage.wait_for_function("() => !document.querySelector('.ap-qa-dock')")

            browser.close()
        finally:
            srv.shutdown()

        assert not errors, f"UI errors detected: {errors}"
        print(f"OK: direct prose & Codex Question Dock UI verification passed ({out_dir})")


if __name__ == "__main__":
    main()
