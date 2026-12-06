"""Playwright E2E & visual check for Codex-grade Light theme + hairline bounded .a2ui-tool-drawer."""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import stream_bus
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-light-codex-shots"))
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
            live_tid = create_candidate(db, {
                "line": "personal",
                "title": "继续给我搞一下 token 的计算问题？",
                "body": "继续给我搞一下 token 的计算问题？",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": live_tid, "version": 1}])
            _ = claim(db, {"codex"})

            done_tid = create_candidate(db, {
                "line": "personal",
                "title": "发送按钮的 icon 也换一下？用这个",
                "body": "发送按钮的 icon 也换一下？用这个",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": done_tid, "version": 1}])
            j_done = claim(db, {"codex"})

        stream_bus.start_stage(done_tid, phase="执行中", runner="codex", model="gpt-5.4")
        for i in range(1, 9):
            stream_bus.publish(done_tid, "text_delta", {"delta": f"第 {i} 步过程说明：检查模块 {i} 的布局、边距与滚动条行为。\n"})
            stream_bus.publish(done_tid, "tool_start", {"call_id": f"d{i}", "name": "read_file", "label": f"查看 static/module_{i}.js", "path": f"static/module_{i}.js"})
            stream_bus.publish(done_tid, "tool_end", {"call_id": f"d{i}", "name": "read_file", "ok": True, "output": f"Showing lines 1-40 of static/module_{i}.js"})
        final_md = (
            "已将全站 Light 主题升级为纯白画布 + 纯中性灰阶，浅色代码块与 Diff 块同步切为浅灰底。\n\n"
            "### 改动要点\n"
            "1. 主画布纯白 `#FFFFFF`，侧栏统一 `#F7F7F8`，去蓝灰后台感。\n"
            "2. 用户消息气泡切为 `#0D0D0D` 黑底白字，快速拉开对话节拍。\n\n"
            "```diff\n"
            "--- a/static/views.js\n"
            "+++ b/static/views.js\n"
            "@@ -41,3 +41,3 @@\n"
            "-  send: '<svg>old</svg>',\n"
            "+  send: '<svg>new-wave-sparkle</svg>',\n"
            "```\n\n"
            "```js\n"
            "export function renderLightTheme(root) {\n"
            "  const theme = 'codex-light';\n"
            "  return { theme, contrast: 18.2 };\n"
            "}\n"
            "```"
        )
        stream_bus.publish(done_tid, "text_delta", {"delta": final_md})
        with st.tx() as db:
            finish(db, j_done, {"output": final_md})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-light"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-light"), now() + 900))

        # Populate live task with 12 tool steps (each with output, should stay collapsed 1-liners in hairline scroll list)
        stream_bus.start_stage(live_tid, phase="执行中", runner="codex", model="gpt-5.4")
        sample_tools = [
            ("c1", "read_file", "查看 uploads/6bb7a8f6.png", "", "Showing binary file of type image/png"),
            ("c2", "read_file", "查看 static/views.js #L1-120", "", "Showing lines 1-120 of 8631"),
            ("c3", "grep_search", "检索 token 统计口径", "", "workbench/handoff.py:124 estimate_context_meter"),
            ("c4", "read_file", "查看 workbench/handoff.py #L110-190", "", "def estimate_context_meter(db, tid): ..."),
            ("c5", "read_file", "查看 workbench/usage.py #L40-120", "", "def record_usage(db, ...): ..."),
            ("c6", "run_command", "核对 Git 变更状态", "git status -s", "M static/app.css\nM static/a2ui.js"),
            ("c7", "edit_file", "更新 workbench/handoff.py", "", "Updated cached token calculation."),
            ("c8", "edit_file", "更新 static/app.css", "", "Updated light theme tokens and hairline drawer."),
            ("c9", "read_file", "查看 tests/verify_waves_ui.py #L295-315", "", "assert b.locator('.cf-user-pill').count() > 0"),
            ("c10", "run_command", "运行单测验证", "PYTHONPATH=. python3 -m unittest tests/test_wave1_usage_queue_handoff.py", "Ran 8 tests in 0.4s\nOK"),
            ("c11", "browser_navigate", "打开工作台核对浅色主题", "", "Captured screenshot cleanly."),
        ]
        for cid, name, label, cmd, out in sample_tools:
            stream_bus.publish(live_tid, "tool_start", {"call_id": cid, "name": name, "label": label, "cmd": cmd})
            stream_bus.publish(live_tid, "tool_end", {"call_id": cid, "name": name, "label": label, "cmd": cmd, "ok": True, "output": out})
        stream_bus.publish(live_tid, "tool_start", {
            "call_id": "c12",
            "name": "run_command",
            "kind": "execute",
            "label": "自动化测试验证",
            "cmd": "PYTHONPATH=. python3 tests/verify_live_drawer_scroll_ui.py",
        })

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{port}"
        errors: list[str] = []

        try:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 860}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

            page.goto(base_url + "/#pair=desk-light", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for(timeout=10000)

            # 1) Light theme completed session: pure white canvas, obsidian black user bubble, light diff & code cards
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'light');
                localStorage.setItem('apliot_theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'default');
                await refresh();
                await openSession('task', tid);
            }""", done_tid)
            page.locator(".md-code-card").wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(160)

            light_checks = page.evaluate("""() => {
                const root = document.getElementById('root');
                const sb = document.querySelector('.sidebar');
                const rail = document.querySelector('.sb-rail');
                const bubble = document.querySelector('.cf-user-pill');
                const diffCount = document.querySelectorAll('.session-stream .md-diff-card').length;
                const codeCard = document.querySelector('.md-code-card');
                return {
                    rootBg: root ? getComputedStyle(root).backgroundColor : '',
                    sbBg: sb ? getComputedStyle(sb).backgroundColor : '',
                    railBg: rail ? getComputedStyle(rail).backgroundColor : '',
                    bubbleBg: bubble ? getComputedStyle(bubble).backgroundColor : '',
                    bubbleInk: bubble ? getComputedStyle(bubble).color : '',
                    diffCount,
                    codeBg: codeCard ? getComputedStyle(codeCard).backgroundColor : '',
                };
            }""")
            assert light_checks["rootBg"] == "rgb(255, 255, 255)", light_checks
            assert light_checks["sbBg"] == "rgb(247, 247, 248)", light_checks
            assert light_checks["railBg"] == "rgb(247, 247, 248)", light_checks
            assert light_checks["bubbleBg"] == "rgb(13, 13, 13)", light_checks
            assert light_checks["bubbleInk"] == "rgb(255, 255, 255)", light_checks
            assert light_checks["diffCount"] == 0, light_checks
            assert light_checks["codeBg"] == "rgb(247, 247, 248)", light_checks

            page.screenshot(path=str(out_dir / "01_light_session_done.png"))

            # 2) Light theme live running trajectory: OPEN BY DEFAULT, clean Codex hairline 1-line list,
            #    bounded height, auto-scrolled to bottom, checkmarks on done steps, live dot on running step, NO raw <pre> open by default
            page.evaluate("""async (tid) => {
                await openSession('task', tid);
            }""", live_tid)
            page.locator("#sessionLiveDraft .a2ui-live-tail[open] .a2ui-tool-drawer.is-live-steps").wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(180)

            drawer_metrics = page.evaluate("""() => {
                const det = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                const dr = det?.querySelector('.a2ui-tool-drawer');
                const r = dr?.getBoundingClientRect();
                const cs = dr ? getComputedStyle(dr) : null;
                const openItems = dr ? dr.querySelectorAll('details.a2ui-tool-item[open]').length : -1;
                const doneIcos = dr ? dr.querySelectorAll('.a2ui-tool-item-ico.is-done').length : 0;
                const runDots = dr ? dr.querySelectorAll('.a2ui-tool-item-ico.is-running .a2ui-tool-live-dot').length : 0;
                const stepMeta = det?.querySelector('.a2ui-live-step-meta')?.textContent?.trim() || '';
                const phasePill = det?.querySelector('.a2ui-live-phase-pill')?.textContent?.trim() || '';
                const livePhase = det?.dataset?.livePhase || '';
                return {
                    open: Boolean(det?.open),
                    height: r ? r.height : 0,
                    scrollHeight: dr ? dr.scrollHeight : 0,
                    clientHeight: dr ? dr.clientHeight : 0,
                    scrollTop: dr ? dr.scrollTop : 0,
                    overflowY: cs ? cs.overflowY : '',
                    bg: cs ? cs.backgroundColor : '',
                    itemCount: dr ? dr.querySelectorAll('.a2ui-tool-item').length : 0,
                    openItems,
                    doneIcos,
                    runDots,
                    stepMeta,
                    phasePill,
                    livePhase,
                };
            }""")
            assert drawer_metrics["open"], drawer_metrics
            assert drawer_metrics["itemCount"] >= 12, drawer_metrics
            assert drawer_metrics["doneIcos"] == 11 and drawer_metrics["runDots"] == 1, drawer_metrics
            assert drawer_metrics["stepMeta"] == "第 12 步", drawer_metrics
            assert drawer_metrics["livePhase"] == "executing" and drawer_metrics["phasePill"] == "执行中", drawer_metrics
            assert drawer_metrics["openItems"] == 0, f"tool raw outputs must stay collapsed by default: {drawer_metrics}"
            assert 160 <= drawer_metrics["height"] <= 210, f"drawer height not bounded: {drawer_metrics}"
            assert drawer_metrics["scrollHeight"] > drawer_metrics["clientHeight"] + 40, f"drawer not scrollable: {drawer_metrics}"
            assert drawer_metrics["overflowY"] == "auto", drawer_metrics
            assert drawer_metrics["bg"] == "rgba(0, 0, 0, 0)", drawer_metrics
            assert drawer_metrics["scrollTop"] > 0, drawer_metrics

            page.screenshot(path=str(out_dir / "02_light_live_drawer_hairline.png"))

            # Click one tool row to verify on-demand output expand works cleanly
            page.locator("#sessionLiveDraft .a2ui-tool-drawer details.a2ui-tool-item summary").last.click()
            page.wait_for_timeout(120)
            assert page.locator("#sessionLiveDraft .a2ui-tool-drawer details.a2ui-tool-item[open]").count() == 1

            # Verify inter-step advancing gap after tool_end: stays in "执行中" (NOT reverting to "思考中"!) + extracted hint + "已完成 12 步"
            stream_bus.publish(live_tid, "tool_end", {
                "call_id": "c12",
                "name": "run_command",
                "label": "自动化测试验证",
                "ok": True,
                "output": "OK",
            })
            stream_bus.publish(live_tid, "thinking_delta", {
                "delta": "现在核对浅色与暗色皮肤下的滚动边距和对比度表现，准备汇总最终结论。\n"
            })
            page.wait_for_timeout(520)
            gap_metrics = page.evaluate("""() => {
                const det = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                return {
                    open: Boolean(det?.open),
                    isWorking: Boolean(det?.classList.contains('is-working')),
                    isAdvancing: Boolean(det?.classList.contains('is-advancing')),
                    isThinking: Boolean(det?.classList.contains('is-thinking')),
                    livePhase: det?.dataset?.livePhase || '',
                    liveKind: det?.dataset?.liveKind || '',
                    phasePill: det?.querySelector('.a2ui-live-phase-pill')?.textContent?.trim() || '',
                    label: det?.querySelector('.a2ui-live-tail-text')?.textContent?.trim() || '',
                    stepMeta: det?.querySelector('.a2ui-live-step-meta')?.textContent?.trim() || '',
                    doneIcos: det ? det.querySelectorAll('.a2ui-tool-item-ico.is-done').length : 0,
                };
            }""")
            assert gap_metrics["open"] and gap_metrics["isWorking"] and gap_metrics["isAdvancing"] and not gap_metrics["isThinking"], gap_metrics
            assert gap_metrics["livePhase"] == "advancing" and gap_metrics["phasePill"] == "执行中", gap_metrics
            assert gap_metrics["liveKind"] == "organize", gap_metrics
            assert "思考中" not in gap_metrics["label"] and "核对浅色与暗色皮肤下的滚动边距和对比度表现" in gap_metrics["label"], gap_metrics
            assert gap_metrics["stepMeta"] == "已完成 12 步", gap_metrics
            assert gap_metrics["doneIcos"] == 12, gap_metrics

            # Switch to Dark/Codex on live running task to visually verify dark live step trajectory
            page.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
            }""")
            page.wait_for_timeout(140)
            page.screenshot(path=str(out_dir / "02b_dark_live_steps_thinking_gap.png"))

            # Verify user manual collapse is respected across subsequent SSE updates, then re-expand cleanly
            page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-tail-sum").click()
            page.wait_for_timeout(120)
            assert not page.evaluate("() => Boolean(document.querySelector('#sessionLiveDraft .a2ui-live-tail')?.open)")
            stream_bus.publish(live_tid, "thinking_delta", {"delta": "补充确认移动端 390px 不溢出。\n"})
            page.wait_for_timeout(160)
            assert not page.evaluate("() => Boolean(document.querySelector('#sessionLiveDraft .a2ui-live-tail')?.open)"), "manual collapse must not auto-reopen"
            page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-tail-sum").click()
            page.wait_for_timeout(120)
            assert page.evaluate("() => Boolean(document.querySelector('#sessionLiveDraft .a2ui-live-tail')?.open)")

            # 3) Dark/Codex mode regression check (dark code/diff cards + typography + neutral charcoal popovers!)
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await openSession('task', tid);
            }""", done_tid)
            page.locator(".md-code-card").wait_for(state="visible", timeout=10000)
            page.wait_for_timeout(140)
            typo_and_dark = page.evaluate("""() => {
                const codeCard = document.querySelector('.md-code-card');
                const diffCount = document.querySelectorAll('.session-stream .md-diff-card').length;
                const prose = document.querySelector('.theater-msg-body.reading');
                const h3 = document.querySelector('.theater-msg-body.reading .md-h3');
                const ic = document.querySelector('.theater-msg-body.reading .md-inline-code');
                const stream = document.querySelector('#sessionScroll .session-stream');
                const comp = document.getElementById('sessionFollowupForm');
                const sr = stream ? stream.getBoundingClientRect() : null;
                const cr = comp ? comp.getBoundingClientRect() : null;
                return {
                    darkCodeBg: codeCard ? getComputedStyle(codeCard).backgroundColor : '',
                    diffCount,
                    proseColor: prose ? getComputedStyle(prose).color : '',
                    proseLh: prose ? parseFloat(getComputedStyle(prose).lineHeight) : 0,
                    h3Size: h3 ? parseFloat(getComputedStyle(h3).fontSize) : 0,
                    h3MarginTop: h3 ? parseFloat(getComputedStyle(h3).marginTop) : 0,
                    icBorder: ic ? getComputedStyle(ic).borderTopWidth : '',
                    streamW: sr ? sr.width : 0,
                    alignDiff: sr && cr ? Math.max(Math.abs(sr.left - cr.left), Math.abs(sr.right - cr.right)) : 99,
                };
            }""")
            assert typo_and_dark["darkCodeBg"] == "rgb(21, 21, 21)", typo_and_dark
            assert typo_and_dark["diffCount"] == 0, typo_and_dark
            assert typo_and_dark["proseColor"] == "rgb(230, 230, 234)", typo_and_dark
            assert 22.0 <= typo_and_dark["proseLh"] <= 25.0, typo_and_dark
            assert typo_and_dark["h3Size"] >= 15.5 and typo_and_dark["h3MarginTop"] >= 20, typo_and_dark
            assert typo_and_dark["icBorder"] == "0px", typo_and_dark
            assert typo_and_dark["streamW"] <= 804, typo_and_dark
            assert typo_and_dark["alignDiff"] <= 1.5, typo_and_dark
            page.screenshot(path=str(out_dir / "03_dark_session_preserved.png"))

            # Verify dark exec cascade popover uses pure neutral charcoal (zero blue cast!)
            page.locator('#sessionFollowupForm .select-pill-exec .ap-picker-btn').first.click()
            page.locator('#apPopover .ap-cascade-panel').first.wait_for(state="visible", timeout=5000)
            page.wait_for_timeout(120)
            pop_bg = page.evaluate("() => getComputedStyle(document.querySelector('#apPopover .ap-cascade-panel')).backgroundColor")
            assert pop_bg == "rgb(37, 37, 37)", f"expected neutral #252525 popover, got {pop_bg}"
            page.screenshot(path=str(out_dir / "03b_dark_popover_neutral.png"))
            page.keyboard.press("Escape")

            # 4) Mobile 390x844 Light theme check
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mob_page = mob_ctx.new_page()
            mob_page.on("console", lambda m: errors.append(f"mob console: {m.text}") if m.type == "error" else None)
            mob_page.on("pageerror", lambda e: errors.append(f"mob pageerror: {e}"))
            mob_page.goto(base_url + "/#pair=mob-light", wait_until="networkidle")
            mob_page.wait_for_selector("#root", timeout=10000)
            mob_page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'light');
                await refresh();
                await openSession('task', tid);
            }""", done_tid)
            mob_page.locator(".md-code-card").wait_for(state="visible", timeout=10000)
            mob_overflow = mob_page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            assert not mob_overflow, "mobile horizontal overflow detected"
            mob_page.screenshot(path=str(out_dir / "04_mobile_light_session.png"))

            # 4b) Mobile 390x844 Dark live step trajectory check (zero overflow + open by default)
            mob_page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                await openSession('task', tid);
            }""", live_tid)
            mob_page.locator("#sessionLiveDraft .a2ui-live-tail[open] .a2ui-tool-drawer.is-live-steps").wait_for(state="visible", timeout=10000)
            mob_page.wait_for_timeout(160)
            mob_live_overflow = mob_page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
            assert not mob_live_overflow, "mobile live steps horizontal overflow detected"
            mob_page.screenshot(path=str(out_dir / "05_mobile_dark_live_steps.png"))

            assert not errors, errors
            print("OK: Codex-grade Light theme + hairline bounded tool drawer verified across desktop light/dark and mobile.")
            browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
