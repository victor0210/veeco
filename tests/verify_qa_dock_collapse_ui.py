"""Playwright E2E & visual check for collapsible Plan-Mode Question Dock (.ap-qa-dock):
1. Expanded dock shows collapse button next to close button without height/alignment regression.
2. Clicking collapse shrinks the dock into a compact single-line bar (<=44px) freeing >=100px of viewport.
3. Collapsed state persists across render()/poll & task switches and preserves in-progress answers/drafts.
4. Clicking the collapsed bar or '展开' button restores the full question form; dismissing from collapsed works.
5. Verified across Desktop Dark (Codex), Desktop Light, and Mobile (390x844) with zero CSP violations or overflow.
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
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-qa-collapse-shots"))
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

            other_tid = create_candidate(db, {
                "line": "personal",
                "title": "普通已完成任务（用于切换持久化验证）",
                "body": "查看切换任务回来后提问卡收起态是否保持。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": other_tid, "version": 1}])
            jo = claim(db, {"codex"})
            finish(db, jo, {"output": "已完成基础核对，无待决事项。"})

            qa_tid = create_candidate(db, {
                "line": "personal",
                "title": "团队协同目标立项与流程方案确认",
                "body": "帮我梳理团队场景下的目标立项、拆解改树以及人与人/人与 Agent 协同方案。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": qa_tid, "version": 1}])
            jq = claim(db, {"codex"})
            finish(db, jq, {
                "output": (
                    "### 一、当前版本实查\n"
                    "当前分支里的目标进度树还是单人先行版，组织目标筛选数据仅存在本机 SQLite，尚未同步到共享工作线。\n\n"
                    "- **立项卡编辑**：目前立项卡生成后不支持直接改节点与打回重拆。\n"
                    "- **团队通讯录联动**：自动拆目标时尚未读取团队成员能力清单。\n"
                    "- **飞书卡片闭环**：催办与确认卡尚未回传到目标树节点进度。\n\n"
                    "### 二、两种推进节奏对比\n"
                    "可以先补齐单人立项与改树易用性，再接通团队委派与飞书通知；也可以先沉淀完整改造设计文档再编码。\n\n"
                    '[VEECO_QUESTION]{"questions":['
                    '{"question":"接下来你想先推进哪一部分？","options":['
                    '{"label":"先补齐目标立项与改树易用性","detail":"立项卡可编辑/打回重拆/选引擎 + 树图节点增删改","recommended":true},'
                    '{"label":"先写一份「目标×团队协同」完整改造方案","detail":"先沉淀交互与数据流设计文档，评审后再动代码"},'
                    '{"label":"把目标树直接接通 v0.3.0 团队委派与飞书","detail":"联调跨人委派、飞书催办/确认卡与共享线进度回传"},'
                    '{"label":"先只讨论清楚，暂不改代码","detail":"继续细化某一个具体协同场景"}'
                    ']},'
                    '{"question":"是否顺手补齐移动端目标卡片的紧凑视图？","options":['
                    '{"label":"一并补齐移动端紧凑视图","recommended":true},'
                    '{"label":"先只做桌面端，移动端后续迭代"}'
                    ']}'
                    '],"category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
                )
            })

            qa_dismiss_tid = create_candidate(db, {
                "line": "personal",
                "title": "收起态直接点关闭跳过验证",
                "body": "验证在收起态点击关闭按钮仍能正常跳过。",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": qa_dismiss_tid, "version": 1}])
            jd = claim(db, {"codex"})
            finish(db, jd, {
                "output": (
                    "已完成前置扫描，请确认导出偏好。\n"
                    '[VEECO_QUESTION]{"question":"是否同时导出附带截图？","options":['
                    '{"label":"同时导出截图","recommended":true},'
                    '{"label":"仅导出文本摘要"}'
                    '],"category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
                )
            })

            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-qa-col"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-qa-col"), now() + 900))

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        errors: list[str] = []
        try:
            url = f"http://127.0.0.1:{port}"
            browser = p.chromium.launch(headless=True)

            # 1. Desktop Dark (Codex)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("pageerror", lambda err: errors.append(f"desk pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"desk csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            page.goto(url + "/#pair=desk-qa-col", wait_until="networkidle")
            page.wait_for_function("() => typeof openSession === 'function' && Boolean(typeof data !== 'undefined' && data?.tasks)", timeout=15000)

            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await openSession('task', tid);
            }""", qa_tid)
            page.locator(".ap-qa-dock").wait_for()

            exp_metrics = page.evaluate("""() => {
                const dock = document.querySelector('footer.session-composer .ap-qa-dock');
                const comp = document.querySelector('footer.session-composer .session-composer-box');
                const toggle = dock.querySelector('[data-qa-toggle="1"]');
                const close = dock.querySelector('[data-qa-dismiss="1"]');
                const form = dock.querySelector('.ap-qa-form');
                const dr = dock.getBoundingClientRect();
                const cr = comp.getBoundingClientRect();
                const tr = toggle.getBoundingClientRect();
                const xr = close.getBoundingClientRect();
                return {
                    leftDiff: Math.abs(dr.left - cr.left),
                    rightDiff: Math.abs(dr.right - cr.right),
                    height: dr.height,
                    formHeight: form.getBoundingClientRect().height,
                    toggleBeforeClose: tr.right <= xr.left + 1,
                    sameRow: Math.abs(tr.top - xr.top) <= 3,
                    expandedAttr: toggle.getAttribute('aria-expanded'),
                    collapsed: dock.classList.contains('is-collapsed'),
                    inlineStyles: dock.querySelectorAll('[style]').length,
                };
            }""")
            assert exp_metrics["leftDiff"] <= 1.5 and exp_metrics["rightDiff"] <= 1.5, f"Expanded alignment failed: {exp_metrics}"
            assert exp_metrics["toggleBeforeClose"] and exp_metrics["sameRow"], f"Toggle button placement failed: {exp_metrics}"
            assert exp_metrics["expandedAttr"] == "true" and not exp_metrics["collapsed"], f"Initial expanded state wrong: {exp_metrics}"
            assert exp_metrics["formHeight"] > 80, f"Expanded form should be visible: {exp_metrics}"
            assert exp_metrics["inlineStyles"] == 0, f"CSP inline styles found: {exp_metrics}"
            page.screenshot(path=str(out_dir / "01-desktop-dark-expanded.png"))

            # Select option 1 (advances to 2/2) and type a custom draft before collapsing
            page.locator(".ap-qa-opt-row").first.click()
            assert "2 / 2" in page.locator(".ap-qa-pager-cnt").inner_text()
            page.fill(".ap-qa-custom-inp", "顺手把移动端卡片间距也收紧")

            # Click collapse button -> shrinks into compact bar
            page.locator('[data-qa-toggle="1"]').click()
            page.wait_for_timeout(220)
            col_metrics = page.evaluate("""() => {
                const dock = document.querySelector('footer.session-composer .ap-qa-dock');
                const comp = document.querySelector('footer.session-composer .session-composer-box');
                const toggle = dock.querySelector('[data-qa-toggle="1"]');
                const form = dock.querySelector('.ap-qa-form');
                const meta = dock.querySelector('.ap-qa-collapsed-meta');
                const dr = dock.getBoundingClientRect();
                const cr = comp.getBoundingClientRect();
                return {
                    leftDiff: Math.abs(dr.left - cr.left),
                    rightDiff: Math.abs(dr.right - cr.right),
                    height: dr.height,
                    formHeight: form.getBoundingClientRect().height,
                    collapsed: dock.classList.contains('is-collapsed'),
                    dataCollapsed: dock.dataset.qaCollapsed,
                    expandedAttr: toggle.getAttribute('aria-expanded'),
                    metaText: meta ? meta.textContent.trim() : '',
                    toggleText: toggle.textContent.trim(),
                    inlineStyles: dock.querySelectorAll('[style]').length,
                };
            }""")
            assert col_metrics["collapsed"] and col_metrics["dataCollapsed"] == "1", f"Should be collapsed: {col_metrics}"
            assert col_metrics["expandedAttr"] == "false", f"aria-expanded should be false: {col_metrics}"
            assert col_metrics["formHeight"] == 0, f"Form should be hidden when collapsed: {col_metrics}"
            assert col_metrics["height"] <= 44, f"Collapsed bar too tall: {col_metrics}"
            assert exp_metrics["height"] - col_metrics["height"] >= 100, f"Expected >=100px vertical space reclaimed: {exp_metrics} vs {col_metrics}"
            assert col_metrics["leftDiff"] <= 1.5 and col_metrics["rightDiff"] <= 1.5, f"Collapsed alignment failed: {col_metrics}"
            assert col_metrics["metaText"] == "已答 2/2", f"Expected answered progress meta: {col_metrics}"
            assert "展开" in col_metrics["toggleText"], f"Expected 展开 label when collapsed: {col_metrics}"
            assert col_metrics["inlineStyles"] == 0, f"CSP inline styles found in collapsed state: {col_metrics}"
            page.screenshot(path=str(out_dir / "02-desktop-dark-collapsed.png"))

            # Verify collapsed state persists across render() and switching tasks
            page.evaluate("() => { if (typeof render === 'function') render(); }")
            assert page.locator(".ap-qa-dock.is-collapsed").count() == 1, "Collapsed state lost on render()"
            page.evaluate("async (tid) => { await openSession('task', tid); }", other_tid)
            page.locator(".theater-msg-body.reading").first.wait_for()
            page.evaluate("async (tid) => { await openSession('task', tid); }", qa_tid)
            page.locator(".ap-qa-dock.is-collapsed").wait_for()
            assert "已答 2/2" in page.locator(".ap-qa-collapsed-meta").inner_text()

            # Light theme collapsed visual check
            page.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'light');
                localStorage.setItem('apliot_theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'minimal');
                if (typeof render === 'function') render();
            }""")
            page.locator(".ap-qa-dock.is-collapsed").wait_for()
            page.screenshot(path=str(out_dir / "03-desktop-light-collapsed.png"))

            # Click collapsed question title bar -> expands back with step 2/2 & custom draft intact
            page.locator(".ap-qa-dock.is-collapsed .ap-qa-question").click()
            assert page.locator(".ap-qa-dock.is-collapsed").count() == 0, "Clicking collapsed header should expand dock"
            assert "2 / 2" in page.locator(".ap-qa-pager-cnt").inner_text()
            assert page.locator(".ap-qa-custom-inp").input_value() == "顺手把移动端卡片间距也收紧"

            # Verify Bot Embedded Core view (.bot-v4-main.is-embedded-core) collapse & persistence
            page.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                command('page', 'bot');
            }""")
            page.wait_for_function("() => typeof botState !== 'undefined' && botState.threadLoaded && botState.loaded", timeout=10000)
            matter_btn = page.locator('#botTaskPanel [data-cmd="botselectmatter"]', has_text="团队协同目标立项与流程方案确认").first
            matter_btn.wait_for(timeout=10000)
            matter_btn.click()
            page.locator(".bot-v4-main.is-embedded-core .ap-qa-dock").wait_for(timeout=10000)
            bot_exp_h = page.evaluate("() => document.querySelector('.bot-v4-main.is-embedded-core .ap-qa-dock').getBoundingClientRect().height")
            page.locator('.bot-v4-main.is-embedded-core [data-qa-toggle="1"]').click()
            page.wait_for_timeout(220)
            bot_col = page.evaluate("""() => {
                const dock = document.querySelector('.bot-v4-main.is-embedded-core .ap-qa-dock');
                const comp = document.querySelector('.bot-v4-main.is-embedded-core .session-composer-box');
                const dr = dock.getBoundingClientRect();
                const cr = comp.getBoundingClientRect();
                return {
                    collapsed: dock.classList.contains('is-collapsed'),
                    height: dr.height,
                    leftDiff: Math.abs(dr.left - cr.left),
                    rightDiff: Math.abs(dr.right - cr.right),
                    marginTop: parseFloat(getComputedStyle(dock.closest('.session-composer')).marginTop || '0'),
                };
            }""")
            assert bot_col["collapsed"] and bot_col["height"] <= 44, f"Bot embedded collapse failed: {bot_col}"
            assert bot_exp_h - bot_col["height"] >= 100, f"Bot embedded space reclaim too small: {bot_exp_h} -> {bot_col}"
            assert bot_col["leftDiff"] <= 1.5 and bot_col["rightDiff"] <= 1.5, f"Bot embedded alignment failed: {bot_col}"
            assert bot_col["marginTop"] == 0, f"Bot embedded collapsed footer should not overlap stream: {bot_col}"
            page.evaluate("() => { if (typeof render === 'function') render({ quietPoll: true }); }")
            assert page.locator(".bot-v4-main.is-embedded-core .ap-qa-dock.is-collapsed").count() == 1, "Bot embedded collapsed state lost on quietPoll"
            page.screenshot(path=str(out_dir / "05-bot-embedded-collapsed.png"))

            # Verify dismiss (×) works directly from collapsed state
            page.evaluate("async (tid) => { await openSession('task', tid); }", qa_dismiss_tid)
            page.locator(".ap-qa-dock").wait_for()
            page.locator('[data-qa-toggle="1"]').click()
            assert page.locator(".ap-qa-dock.is-collapsed").count() == 1
            page.locator('[data-qa-dismiss="1"]').click()
            page.wait_for_function("() => !document.querySelector('.ap-qa-dock')")

            # 2. Mobile (390x844)
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
            mpage = mctx.new_page()
            mpage.on("pageerror", lambda err: errors.append(f"mobile pageerror: {err}"))
            mpage.on("console", lambda msg: errors.append(f"mobile csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            mpage.goto(url + "/#pair=mob-qa-col", wait_until="networkidle")
            mpage.wait_for_function("() => typeof openSession === 'function' && Boolean(typeof data !== 'undefined' && data?.tasks)", timeout=15000)
            mpage.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                await openSession('task', tid);
            }""", qa_tid)
            mpage.locator(".ap-qa-dock").wait_for()
            mpage.locator('[data-qa-toggle="1"]').click()
            mpage.locator(".ap-qa-dock.is-collapsed").wait_for()
            mpage.wait_for_timeout(220)
            mob_check = mpage.evaluate("""() => ({
                overflow: document.documentElement.scrollWidth - window.innerWidth,
                height: document.querySelector('.ap-qa-dock').getBoundingClientRect().height,
            })""")
            assert mob_check["overflow"] <= 2, f"Mobile horizontal overflow: {mob_check}"
            assert mob_check["height"] <= 44, f"Mobile collapsed dock too tall: {mob_check}"
            mpage.screenshot(path=str(out_dir / "04-mobile-collapsed.png"))

            browser.close()
        finally:
            srv.shutdown()

        assert not errors, f"UI errors detected: {errors}"
        print(f"OK: QA dock collapse/expand UI verification passed ({out_dir})")


if __name__ == "__main__":
    main()
