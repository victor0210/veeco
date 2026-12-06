"""Playwright E2E & visual verification for /queue & /steer commands, redesigned queue bar, and animated live indicator."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_QUEUE_LIVE_SHOTS", "/tmp/veeco-queue-live-shots"))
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
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            tid = create_candidate(db, {
                "line": "personal",
                "title": "核对输出关键字高亮与快捷链接",
                "body": "这些输出内容中的关键字可以优化一下吗？区分展示然后加一下快捷链接。",
                "flow": "quick",
                "agent": "antigravity",
            })
            confirm(db, [{"id": tid, "version": 1}])
            claim(db, {"antigravity"})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console-err: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )
            page.goto(base_url + "/#pair=desk-code")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            page.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                  await refresh();
                  await openSession('task', tid);
                }""",
                tid,
            )
            page.locator("#officeComposerForm").wait_for()

            # 1) Verify "+ 排队" button is completely gone
            assert page.locator('[data-cmd="queuecompose"]').count() == 0
            assert "＋ 排队" not in page.locator("#officeComposerForm").inner_text()

            # 2) Verify /queue and /steer appear in built-in slash command popover
            page.locator("#officeComposerInput").click()
            page.locator("#officeComposerInput").fill("/q")
            page.locator("#apSlashPopover").wait_for(state="visible")
            pop_q = page.locator("#apSlashPopover").inner_text()
            assert "/queue" in pop_q and "排队" in pop_q, pop_q
            page.locator("#officeComposerInput").fill("/s")
            page.wait_for_timeout(80)
            pop_s = page.locator("#apSlashPopover").inner_text()
            assert "/steer" in pop_s and "立即插话" in pop_s, pop_s
            page.screenshot(path=str(out_dir / "02_dark_slash_queue_steer.png"))

            # 3) Submit /queue command -> creates sleek queued bar (aligned <= 1.5px)
            page.locator("#officeComposerInput").fill("/queue 排队测试一：顺便核对亮色主题下按钮对比度")
            page.locator("#officeComposerInput").press("Enter")
            page.locator(".ap-queue-bar .ap-queue-item").wait_for(state="visible")
            qbar_txt = page.locator(".ap-queue-bar").inner_text()
            assert "1 条排队中" in qbar_txt and "立即插话" in qbar_txt and "排队测试一" in qbar_txt, qbar_txt

            # Add second queued item so multi-row layout is verified
            page.locator("#officeComposerInput").fill("/queue 排队测试二：补充移动端 390px 回归检查")
            page.locator("#officeComposerInput").press("Enter")
            page.wait_for_function("() => document.querySelectorAll('.ap-queue-bar .ap-queue-item').length === 2")

            # 4a) Pure initial Thinking state (0 completed tools yet) -> shows "思考中" pill + sparkle think glyph + wave dots
            page.evaluate(
                """(tid) => {
                  const st = a2uiResetClientStreamState('execute', 'antigravity');
                  st.blocks = [{ type: 'text', text: '先理清一下前端状态切换路径。', role: 'commentary' }];
                  st.text = '先理清一下前端状态切换路径。';
                  st.shownLen = st.text.length;
                  st._textClosed = true;
                  st.thinkingHint = '梳理实时流与状态徽标区分方案';
                  liveTaskStreams.set(tid, st);
                  patchLiveTaskStreamDom(tid);
                }""",
                tid,
            )
            page.locator("#sessionLiveDraft .a2ui-live-tail.is-thinking").wait_for(state="visible")
            pure_think_metrics = page.evaluate("""() => {
              const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
              const thinkGlyph = tail?.querySelector('.a2ui-think-glyph');
              const thinkMain = thinkGlyph?.querySelector('.tg-main');
              const glyph = tail?.querySelector('.a2ui-code-glyph');
              const dots = tail?.querySelector('.a2ui-live-dots');
              const dot1 = dots?.querySelector('span');
              const pill = tail?.querySelector('.a2ui-live-phase-pill');
              const txt = tail?.querySelector('.a2ui-live-tail-text.is-shimmer');
              const thinkCs = thinkGlyph ? getComputedStyle(thinkGlyph) : null;
              const thinkMainCs = thinkMain ? getComputedStyle(thinkMain) : null;
              const codeCs = glyph ? getComputedStyle(glyph) : null;
              const dotsCs = dots ? getComputedStyle(dots) : null;
              const dot1Cs = dot1 ? getComputedStyle(dot1) : null;
              return {
                isThinking: Boolean(tail?.classList.contains('is-thinking')),
                livePhase: tail?.dataset?.livePhase || '',
                liveKind: tail?.dataset?.liveKind || '',
                phasePill: pill?.textContent?.trim() || '',
                tailText: txt?.textContent?.trim() || '',
                thinkVisible: Boolean(thinkCs && parseFloat(thinkCs.opacity) > 0.9),
                codeHidden: Boolean(codeCs && parseFloat(codeCs.opacity) === 0),
                thinkAnim: thinkMainCs?.animationName || '',
                dotsVisible: Boolean(dotsCs && dotsCs.display !== 'none' && dots.querySelectorAll('span').length === 3),
                dotsAnim: dot1Cs?.animationName || '',
              };
            }""")
            assert pure_think_metrics["isThinking"] and pure_think_metrics["livePhase"] == "thinking", pure_think_metrics
            assert pure_think_metrics["liveKind"] == "think" and pure_think_metrics["phasePill"] == "思考中", pure_think_metrics
            assert "梳理实时流与状态徽标区分方案" in pure_think_metrics["tailText"], pure_think_metrics
            assert pure_think_metrics["thinkVisible"] and pure_think_metrics["codeHidden"], pure_think_metrics
            assert pure_think_metrics["thinkAnim"] == "tg-breathe", pure_think_metrics
            assert pure_think_metrics["dotsVisible"] and pure_think_metrics["dotsAnim"] == "a2ui-dot-wave", pure_think_metrics
            page.wait_for_timeout(240)
            page.screenshot(path=str(out_dir / "00_dark_pure_thinking_phase.png"))

            # 4b) Simulate 26 completed tool calls (status=ok) while task is STILL running -> Advancing phase (stays "执行中", NOT "思考中"!)
            page.evaluate(
                """(tid) => {
                  const st = a2uiResetClientStreamState('execute', 'antigravity');
                  const tools = Array.from({ length: 26 }, (_, i) => ({
                    call_id: 'c-' + i,
                    name: 'view_file',
                    kind: 'read',
                    label: i === 0 ? 'uploads/57b0efffaad868cc236a4490.png' : ('static/file_' + i + '.js'),
                    status: 'ok',
                  }));
                  st.tools = tools.map(t => ({ ...t }));
                  st.blocks = [{
                    type: 'tool_group',
                    tools,
                    summary: '已查看 uploads/57b0efffaad868cc236a4490.png 等 26 步操作',
                    status: 'ok',
                    icon: 'wrench',
                  }];
                  liveTaskStreams.set(tid, st);
                  patchLiveTaskStreamDom(tid);
                }""",
                tid,
            )
            page.locator("#sessionLiveDraft .a2ui-live-tail.is-advancing").wait_for(state="visible")
            page.wait_for_timeout(240)
            live_tail_metrics = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const tail = draft?.querySelector('.a2ui-live-tail');
              const slot = tail?.querySelector('.a2ui-live-glyph-slot');
              const orgGlyph = tail?.querySelector('.a2ui-organize-glyph');
              const thinkGlyph = tail?.querySelector('.a2ui-think-glyph');
              const glyph = tail?.querySelector('.a2ui-code-glyph');
              const s1 = glyph?.querySelector('.cg-s1');
              const s1c = glyph?.querySelector('.cg-s1-c');
              const pill = tail?.querySelector('.a2ui-live-phase-pill');
              const txt = tail?.querySelector('.a2ui-live-tail-text.is-shimmer');
              const dots = tail?.querySelector('.a2ui-live-dots');
              const dot1 = dots?.querySelector('span');
              const clk = tail?.querySelector('.a2ui-live-clock');
              const st = document.querySelector('.session-stream')?.getBoundingClientRect();
              const qb = document.querySelector('.ap-queue-bar')?.getBoundingClientRect();
              const comp = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
              const s1Cs = s1 ? getComputedStyle(s1) : null;
              const cCs = s1c ? getComputedStyle(s1c) : null;
              const txtCs = txt ? getComputedStyle(txt) : null;
              const slotCs = slot ? getComputedStyle(slot) : null;
              const orgCs = orgGlyph ? getComputedStyle(orgGlyph) : null;
              const thinkCs = thinkGlyph ? getComputedStyle(thinkGlyph) : null;
              const codeCs = glyph ? getComputedStyle(glyph) : null;
              const dotsCs = dots ? getComputedStyle(dots) : null;
              const dot1Cs = dot1 ? getComputedStyle(dot1) : null;
              const editBtn = document.querySelector('.ap-queue-icon-btn');
              const editCs = editBtn ? getComputedStyle(editBtn) : null;
              return {
                childCount: draft?.children?.length || 0,
                toolRowCount: draft?.querySelectorAll('.a2ui-tool-row').length || 0,
                isWorking: Boolean(tail?.classList.contains('is-working')),
                isAdvancing: Boolean(tail?.classList.contains('is-advancing')),
                isThinking: Boolean(tail?.classList.contains('is-thinking')),
                livePhase: tail?.dataset?.livePhase || '',
                phasePill: pill?.textContent?.trim() || '',
                slotWidth: slotCs ? parseFloat(slotCs.width) : 0,
                orgVisibleInAdvancing: Boolean(orgCs && parseFloat(orgCs.opacity) > 0.9),
                thinkHiddenInAdvancing: Boolean(thinkCs && parseFloat(thinkCs.opacity) === 0),
                codeHiddenInAdvancing: Boolean(codeCs && parseFloat(codeCs.opacity) === 0),
                dotsHiddenInAdvancing: Boolean(dotsCs && dotsCs.display === 'none'),
                dotsAnim: dot1Cs?.animationName || '',
                hasGlyph: Boolean(glyph && glyph.querySelector('.cg-s2') && glyph.querySelector('.cg-s3')),
                stageAnim: s1Cs?.animationName || '',
                cursorAnim: cCs?.animationName || '',
                txtAnim: txtCs?.animationName || '',
                hasClock: Boolean(clk && clk.dataset.liveElapsed && /^\\d+s$|^\\d+m \\d{2}s$/.test(clk.textContent.trim())),
                clockText: clk?.textContent?.trim() || '',
                liveKind: tail?.dataset?.liveKind || '',
                tailText: txt?.textContent?.trim() || '',
                qbLeftDiff: qb && comp ? Math.abs(qb.left - comp.left) : 999,
                qbRightDiff: qb && comp ? Math.abs(qb.right - comp.right) : 999,
                stLeftDiff: st && comp ? Math.abs(st.left - comp.left) : 999,
                editBorder: editCs?.borderTopWidth || '',
              };
            }""")
            assert live_tail_metrics["childCount"] == 1 and live_tail_metrics["toolRowCount"] == 0, live_tail_metrics
            assert live_tail_metrics["isWorking"] and live_tail_metrics["isAdvancing"] and not live_tail_metrics["isThinking"], live_tail_metrics
            assert live_tail_metrics["livePhase"] == "advancing" and live_tail_metrics["phasePill"] == "执行中", live_tail_metrics
            assert live_tail_metrics["slotWidth"] >= 14, live_tail_metrics
            assert live_tail_metrics["liveKind"] == "organize", live_tail_metrics
            assert live_tail_metrics["orgVisibleInAdvancing"] and live_tail_metrics["thinkHiddenInAdvancing"] and live_tail_metrics["codeHiddenInAdvancing"], live_tail_metrics
            assert live_tail_metrics["dotsHiddenInAdvancing"], live_tail_metrics
            assert "思考中" not in live_tail_metrics["tailText"] and "查阅结果" in live_tail_metrics["tailText"], live_tail_metrics
            assert live_tail_metrics["hasGlyph"], live_tail_metrics
            assert live_tail_metrics["stageAnim"] == "cg-s1-vis", live_tail_metrics
            assert live_tail_metrics["cursorAnim"] == "cg-s1-cursor", live_tail_metrics
            assert live_tail_metrics["txtAnim"] == "cf-shimmer", live_tail_metrics
            assert live_tail_metrics["hasClock"], live_tail_metrics
            assert live_tail_metrics["qbLeftDiff"] <= 1.5 and live_tail_metrics["qbRightDiff"] <= 1.5, live_tail_metrics
            assert live_tail_metrics["stLeftDiff"] <= 1.5, live_tail_metrics
            assert live_tail_metrics["editBorder"] == "0px", live_tail_metrics
            # Verify Thinking <-> Working in-place zero-jitter transition (always 1 row, same DOM node, 0px vertical drift)
            jitter_check = page.evaluate(
                """(tid) => {
                  const draft = document.getElementById('sessionLiveDraft');
                  const tailBefore = draft.querySelector('.a2ui-live-tail');
                  const glyphBefore = tailBefore?.querySelector('.a2ui-code-glyph');
                  const tailRectBefore = tailBefore?.getBoundingClientRect();
                  const st = liveTaskStreams.get(tid);
                  // 1) Past-tense completed command must never echo in active live tail
                  st.statusLine = '已完成: rg -n "coding|live-feed" static/views.js | head -n 60';
                  patchLiveTaskStreamDom(tid);
                  const textAfterCompleted = tailBefore.querySelector('.a2ui-live-tail-text')?.textContent?.trim() || '';
                  // 2) Switch Thinking -> Working via new running tool in trailing group (must stay 1 row, same DOM node!)
                  st.blocks[0].tools.push({
                    call_id: 'live-rg',
                    name: 'run_command',
                    kind: 'execute',
                    cmd: 'rg -n "coding|live-feed" static/views.js | head -n 60',
                    label: 'rg -n "coding|live-feed" static/views.js | head -n 60',
                    status: 'running',
                  });
                  st.blocks[0].status = 'running';
                  st.blocks[0].summary = '';
                  patchLiveTaskStreamDom(tid);
                  const tailWorking = draft.querySelector('.a2ui-live-tail');
                  const glyphWorking = tailWorking?.querySelector('.a2ui-code-glyph');
                  const workingRect = tailWorking?.getBoundingClientRect();
                  const workingMode = tailWorking?.classList.contains('is-working');
                  const workingText = tailWorking?.querySelector('.a2ui-live-tail-text')?.textContent?.trim() || '';
                  const workingKind = tailWorking?.dataset?.liveKind || '';
                  const workingChildren = draft.children.length;
                  // 3) Switch Working -> Thinking (tool completes) — still 1 row, same DOM node, 0px vertical drift!
                  st.blocks[0].tools[st.blocks[0].tools.length - 1].status = 'ok';
                  st.blocks[0].status = 'ok';
                  st.statusLine = '正在整理验证结论并组织最终回复';
                  patchLiveTaskStreamDom(tid);
                  const tailFinal = draft.querySelector('.a2ui-live-tail');
                  const finalRect = tailFinal?.getBoundingClientRect();
                  const finalKind = tailFinal?.dataset?.liveKind || '';
                  const finalPhase = tailFinal?.dataset?.livePhase || '';
                  // 4) Spot-check semantic live activity kinds across skill/book, tool, edit, code, browser
                  const kindChecks = {};
                  for (const [k, sample] of [
                    ['book', { name: 'read_file', kind: 'read', path: '.agents/skills/veeco-skill/SKILL.md', label: '阅读 veeco-skill/SKILL.md', status: 'running' }],
                    ['tool', { name: 'mcp__veeco__list_schedules', kind: 'action', label: '加载工具', status: 'running' }],
                    ['edit', { name: 'edit_file', kind: 'edit', path: 'static/a2ui.js', label: '更新 static/a2ui.js', status: 'running' }],
                    ['code', { name: 'run_command', kind: 'execute', cmd: 'PYTHONPATH=. python3 tests/verify_queue_steer_and_live_ui.py', label: 'PYTHONPATH=. python3 tests/verify_queue_steer_and_live_ui.py', status: 'running' }],
                    ['browser', { name: 'browser_navigate', kind: 'browser', label: '打开页面核对视觉', status: 'running' }],
                  ]) {
                    st.blocks[0].tools = [sample];
                    st.blocks[0].status = 'running';
                    st.blocks[0].summary = '';
                    patchLiveTaskStreamDom(tid);
                    kindChecks[k] = {
                      liveKind: tailFinal?.dataset?.liveKind || '',
                      text: tailFinal?.querySelector('.a2ui-live-tail-text')?.textContent?.trim() || '',
                    };
                  }
                  // Restore organize advancing state for screenshot
                  st.blocks[0].tools[0].status = 'ok';
                  st.blocks[0].status = 'ok';
                  st.statusLine = '正在整理验证结论并组织最终回复';
                  patchLiveTaskStreamDom(tid);
                  return {
                    sameTailNode: tailBefore === tailWorking && tailBefore === tailFinal,
                    sameGlyphNode: glyphBefore === glyphWorking,
                    alwaysSingleRow: workingChildren === 1 && draft.children.length === 1,
                    workingMode: Boolean(workingMode),
                    workingKind,
                    finalKind,
                    finalPhase,
                    kindChecks,
                    advancingFinal: Boolean(tailFinal?.classList.contains('is-advancing')),
                    deltaTop: (tailRectBefore && workingRect && finalRect) ? Math.max(Math.abs(workingRect.top - tailRectBefore.top), Math.abs(finalRect.top - tailRectBefore.top)) : 999,
                    deltaHeight: (tailRectBefore && workingRect && finalRect) ? Math.max(Math.abs(workingRect.height - tailRectBefore.height), Math.abs(finalRect.height - tailRectBefore.height)) : 999,
                    textAfterCompleted,
                    workingText,
                  };
                }""",
                tid,
            )
            assert jitter_check["sameTailNode"], jitter_check
            assert jitter_check["sameGlyphNode"], jitter_check
            assert jitter_check["alwaysSingleRow"], jitter_check
            assert jitter_check["workingMode"] and jitter_check["advancingFinal"] and jitter_check["finalPhase"] == "advancing", jitter_check
            assert jitter_check["workingKind"] == "search", jitter_check
            assert jitter_check["finalKind"] == "organize", jitter_check
            for exp_k in ("book", "tool", "edit", "code", "browser"):
                assert jitter_check["kindChecks"][exp_k]["liveKind"] == exp_k, jitter_check["kindChecks"]
            assert "自动化测试验证" in jitter_check["kindChecks"]["code"]["text"], jitter_check["kindChecks"]["code"]
            assert jitter_check["deltaTop"] <= 0.5 and jitter_check["deltaHeight"] <= 0.5, jitter_check
            assert "已完成" not in jitter_check["textAfterCompleted"] and "rg -n" not in jitter_check["textAfterCompleted"], jitter_check
            assert "rg -n" not in jitter_check["workingText"] and "检索" in jitter_check["workingText"], jitter_check
            page.wait_for_timeout(200)
            page.screenshot(path=str(out_dir / "01_dark_queue_and_live_tail.png"))

            # Light mode check of queue bar + live tail
            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'light');
              localStorage.setItem('apliot.theme.v1', 'light');
              localStorage.setItem('apliot.bubbleSkin.v1', 'light');
              render();
            }""")
            page.locator(".ap-queue-bar .ap-queue-item").first.wait_for(state="visible")
            page.locator("#sessionLiveDraft .a2ui-live-tail").wait_for(state="visible")
            page.wait_for_timeout(140)
            page.screenshot(path=str(out_dir / "04_light_queue_and_live_tail.png"))

            # Back to dark: test collapse -> pill -> expand + active Working state inside single fixed status slot
            page.evaluate("""(tid) => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot.theme.v1', 'dark');
              localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
              const st = a2uiResetClientStreamState('execute', 'antigravity');
              st.blocks = [{
                type: 'tool_group',
                tools: [{ call_id: 'r-1', name: 'grep_search', kind: 'search', label: '检索 renderMarkdown 与文件链接逻辑', status: 'running' }],
                summary: '正在检索 renderMarkdown 与文件链接逻辑',
                status: 'running',
                icon: 'search',
              }];
              liveTaskStreams.set(tid, st);
              render();
            }""", tid)
            page.locator('#sessionLiveDraft .a2ui-live-tail.is-working[data-live-kind="search"] .a2ui-search-glyph').wait_for(state="visible")
            assert page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-clock").is_visible()
            assert page.locator("#sessionLiveDraft .a2ui-tool-row").count() == 0
            assert "正在检索 renderMarkdown 与文件链接逻辑" in page.locator("#sessionLiveDraft .a2ui-live-tail-text").inner_text()
            # Collapse queue bar into compact pill
            page.locator('.ap-queue-bar [data-cmd="queuetoggle"]').click()
            page.locator(".ap-queue-collapsed .ap-queue-pill").wait_for(state="visible")
            assert "排队中" in page.locator(".ap-queue-pill").inner_text() and "2" in page.locator(".ap-queue-pill").inner_text()
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "03_dark_queue_collapsed_and_running_tool.png"))

            # Expand back, edit #1, steer #2 immediately, delete #1, then test /steer command
            page.locator('.ap-queue-collapsed [data-cmd="queuetoggle"]').click()
            page.locator(".ap-queue-bar .ap-queue-item").first.wait_for(state="visible")
            page.locator('.ap-queue-bar [data-cmd="queueedit"]').first.click()
            page.locator("#modal #queueeditform textarea").fill("排队测试一（已修改）")
            page.locator('#modal #queueeditform button[type="submit"]').click()
            page.wait_for_function("() => !document.getElementById('modal').open")
            page.locator(".ap-queue-bar", has_text="排队测试一（已修改）").wait_for()

            # Promote second queued item via 立即插话 (queuesteer)
            page.locator('.ap-queue-bar [data-cmd="queuesteer"]').nth(1).click()
            page.locator('[data-cf-supplement="1"]', has_text="排队测试二：补充移动端 390px 回归检查").wait_for()
            page.wait_for_function("() => document.querySelectorAll('.ap-queue-bar .ap-queue-item').length === 1")

            # Test explicit /steer command
            page.locator("#officeComposerInput").fill("/steer 显式插话指令：优先修复暗色图标动效")
            page.locator("#officeComposerInput").press("Enter")
            page.locator('[data-cf-supplement="1"]', has_text="显式插话指令：优先修复暗色图标动效").wait_for()
            assert page.locator(".ap-queue-bar .ap-queue-item").count() == 1

            # Mobile 390x844 check (queue bar + live tail + zero overflow)
            mob = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            mob.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mob.goto(base_url + "/#pair=mob-code")
            mob.locator(".mc-home-page").wait_for()
            mob.evaluate(
                """async (tid) => {
                  document.documentElement.setAttribute('data-theme', 'dark');
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  await refresh();
                  await openSession('task', tid);
                }""",
                tid,
            )
            mob.locator(".ap-queue-bar .ap-queue-item").wait_for(state="visible")
            mob_overflow = mob.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not mob_overflow, "mobile horizontal overflow"
            mob.wait_for_timeout(140)
            mob.screenshot(path=str(out_dir / "05_mobile_390_queue_live.png"))

            assert not errors, errors
            print("OK verify_queue_steer_and_live_ui passed; 5 screenshots saved to", out_dir)
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
