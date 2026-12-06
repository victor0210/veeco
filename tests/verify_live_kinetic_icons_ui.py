"""Playwright E2E & visual verification for multi-act kinetic live executing icons."""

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
from workbench.store import Store, claim, confirm, create_candidate, digest, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-live-kinetic-icons"))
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
            tid = create_candidate(db, {
                "line": "personal",
                "title": "执行中动态图标多变灵动回归",
                "body": "验证全部 8 类实时执行动效与 4 幕 organize 编排",
                "flow": "quick",
                "agent": "antigravity",
            })
            confirm(db, [{"id": tid, "version": 1}])
            _ = claim(db, {"antigravity"})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-kinetic"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-kinetic"), now() + 900))

        stream_bus.start_stage(tid, phase="执行中", runner="antigravity", model="gemini-4-neon")
        stream_bus.publish(tid, "tool_start", {"call_id": "k1", "name": "read_file", "label": "查看 static/a2ui.js", "path": "static/a2ui.js"})
        stream_bus.publish(tid, "tool_end", {"call_id": "k1", "name": "read_file", "label": "查看 static/a2ui.js", "ok": True, "output": "ok"})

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

            page.goto(base_url + "/#pair=desk-kinetic", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for(timeout=10000)

            # Open live task in Dark theme
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_theme', 'dark');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            page.locator("#sessionLiveDraft .a2ui-live-tail").wait_for(state="visible", timeout=10000)

            # 1) Verify bilingual semantic routing (CN + EN including user's exact screenshot phrase)
            routing = page.evaluate("""() => {
                const cases = [
                    ['Native value assignments break native undo history', 'edit'],
                    ['Running pytest unit tests for live stream', 'code'],
                    ['Searching codebase for glyph references', 'search'],
                    ['Inspecting SKILL.md guide before editing', 'book'],
                    ['Navigating browser viewport to verify layout', 'browser'],
                    ['Connecting MCP plugin for dispatch', 'tool'],
                    ['Summarizing final verification results', 'organize'],
                    ['结合查阅结果推进下一步', 'think'],
                ];
                return cases.map(([txt, exp]) => ({
                    txt,
                    exp,
                    got: a2uiResolveLiveActivityKind('thinking', txt, [], false),
                }));
            }""")
            for row in routing:
                assert row["got"] == row["exp"], f"routing mismatch: {row}"

            # 2) Verify only active liveKind runs animations while inactive 7 glyphs stay paused
            play_check = page.evaluate("""(tid) => {
                const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                tail.dataset.liveKind = 'organize';
                tail.dataset.liveMotif = '0';
                const activeState = getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).animationPlayState;
                const inactiveCode = getComputedStyle(tail.querySelector('.a2ui-code-glyph .cg-s1')).animationPlayState;
                const inactiveSearch = getComputedStyle(tail.querySelector('.a2ui-search-glyph .sr-s1')).animationPlayState;
                const motif0Delay = getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).animationDelay;
                tail.dataset.liveMotif = '1';
                const motif1Delay = getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).animationDelay;
                tail.dataset.liveMotif = '2';
                const motif2Delay = getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).animationDelay;
                tail.dataset.liveMotif = '3';
                const motif3Delay = getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).animationDelay;
                return { activeState, inactiveCode, inactiveSearch, motif0Delay, motif1Delay, motif2Delay, motif3Delay };
            }""", tid)
            assert play_check["activeState"] == "running", play_check
            assert play_check["inactiveCode"] == "paused", play_check
            assert play_check["inactiveSearch"] == "paused", play_check
            assert play_check["motif0Delay"] == "0s", play_check
            assert play_check["motif1Delay"] == "-2.4s", play_check
            assert play_check["motif2Delay"] == "-4.8s", play_check
            assert play_check["motif3Delay"] == "-7.2s", play_check

            # 3) Verify alignment <= 1.5px in Dark session
            align_dark = page.evaluate("""() => {
                const st = document.querySelector('.session-stream')?.getBoundingClientRect();
                const comp = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
                const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                const slot = tail?.querySelector('.a2ui-live-glyph-slot')?.getBoundingClientRect();
                return {
                    leftDiff: st && comp ? Math.abs(st.left - comp.left) : 999,
                    rightDiff: st && comp ? Math.abs(st.right - comp.right) : 999,
                    slotW: slot ? slot.width : 0,
                    slotH: slot ? slot.height : 0,
                };
            }""")
            assert align_dark["leftDiff"] <= 1.5 and align_dark["rightDiff"] <= 1.5, align_dark
            assert 15.5 <= align_dark["slotW"] <= 16.5 and 15.5 <= align_dark["slotH"] <= 16.5, align_dark

            # Set motif 0 (Tile Dance) and screenshot Dark full session
            page.evaluate("""() => {
                const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                tail.dataset.liveKind = 'organize';
                tail.dataset.livePhase = 'advancing';
                tail.dataset.liveMotif = '0';
            }""")
            page.wait_for_timeout(380)
            page.screenshot(path=str(out_dir / "01_dark_session_live.png"))

            # Verify zero blank frames across all 4 organize handoff boundaries (0%, 24%, 49%, 74%, 98%)
            handoff_check = page.evaluate("""() => {
                const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                tail.dataset.liveKind = 'organize';
                tail.dataset.liveMotif = '0';
                const stages = ['.og-s1', '.og-s2', '.og-s3', '.og-s4'].map(s => tail.querySelector('.a2ui-organize-glyph ' + s));
                const probeTimesMs = [0, 2300, 2400, 4700, 4800, 7100, 7200, 9400, 9550];
                const minSums = [];
                for (const t of probeTimesMs) {
                  for (const el of stages) {
                    for (const anim of el.getAnimations()) {
                      anim.currentTime = t;
                    }
                  }
                  const sumOp = stages.reduce((acc, el) => acc + parseFloat(getComputedStyle(el).opacity || '0'), 0);
                  minSums.push({ t, sumOp: Number(sumOp.toFixed(2)) });
                }
                return minSums;
            }""")
            for pt in handoff_check:
                assert pt["sumOp"] >= 0.75, f"blank dip detected during organize handoff: {handoff_check}"

            # Render an in-stream real-CSS contact sheet directly inside #sessionLiveDraft (100% CSP-compliant, zero inline styles)
            page.evaluate("""() => {
                const draft = document.getElementById('sessionLiveDraft');
                const makeTail = (phase, pill, kind, motif, label, step) => {
                  const isThink = phase === 'thinking';
                  return `<details class="a2ui-live-tail is-${isThink ? 'thinking' : 'working'} is-static" data-live-phase="${phase}" data-live-kind="${kind}" data-live-motif="${motif}">
                    <summary class="a2ui-live-tail-sum">
                      <span class="a2ui-live-glyph-slot">${A2UI_ALL_LIVE_GLYPHS_HTML}</span>
                      <span class="a2ui-live-phase-pill" data-phase="${phase}">${pill}</span>
                      <span class="a2ui-live-tail-text is-shimmer">${label}</span>
                      <span class="a2ui-live-step-meta">${step}</span>
                    </summary>
                  </details>`;
                };
                const rows = [
                  makeTail('advancing', '执行中', 'organize', '0', 'Organize Act 1 · 魔方四格洗牌与菱形汇聚', '已完成 18 步'),
                  makeTail('advancing', '执行中', 'organize', '1', 'Organize Act 2 · 三节点脉络星座编织', '已完成 18 步'),
                  makeTail('advancing', '执行中', 'organize', '2', 'Organize Act 3 · 四柱灵动声波律动', '已完成 18 步'),
                  makeTail('responding', '回复中', 'organize', '3', 'Organize Act 4 · 流式条目与旋转闪星', '已完成 18 步'),
                  makeTail('thinking', '思考中', 'think', '0', 'Think · 灵感星芒 + 环绕光点与脉冲光环', ''),
                  makeTail('executing', '执行中', 'code', '0', 'Code · 终端提示符 / 代码符号 / 打字行', '第 12 步'),
                  makeTail('executing', '执行中', 'search', '0', 'Search · 放大镜寻迹锁定 / 雷达波纹扫描', '第 4 步'),
                  makeTail('executing', '执行中', 'edit', '0', 'Edit · Native value assignments break native undo', '第 9 步'),
                  makeTail('executing', '执行中', 'book', '0', 'Book · 双页流畅翻阅 / 书页光束扫读', '第 2 步'),
                  makeTail('executing', '执行中', 'tool', '0', 'Tool · 扳手旋拧火花 / 精密齿轮咬合', '第 6 步'),
                  makeTail('executing', '执行中', 'browser', '0', 'Browser · 光标点击波纹 / 网页流式渲染', '第 15 步'),
                ];
                draft.innerHTML = rows.join('');
            }""")
            page.wait_for_timeout(1200)
            page.screenshot(path=str(out_dir / "02_dark_gallery_frameA.png"))
            page.wait_for_timeout(2800)
            page.screenshot(path=str(out_dir / "03_dark_gallery_frameB.png"))

            # Switch to Light theme and inspect gallery + real session
            page.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'light');
                localStorage.setItem('apliot_theme', 'light');
            }""")
            page.wait_for_timeout(300)
            page.screenshot(path=str(out_dir / "04_light_gallery.png"))
            page.evaluate("""async (tid) => {
                await openSession('task', tid);
                const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                if (tail) {
                  tail.dataset.liveKind = 'organize';
                  tail.dataset.livePhase = 'advancing';
                  tail.dataset.liveMotif = '1';
                }
            }""", tid)
            page.wait_for_timeout(320)
            page.screenshot(path=str(out_dir / "05_light_session_live.png"))

            # Reduced motion check
            page.emulate_media(reduced_motion="reduce")
            rm_check = page.evaluate("""() => {
                const tail = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                tail.dataset.liveKind = 'organize';
                return {
                    s1Anim: getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).animationName,
                    s1Op: parseFloat(getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s1')).opacity),
                    s2Op: parseFloat(getComputedStyle(tail.querySelector('.a2ui-organize-glyph .og-s2')).opacity),
                };
            }""")
            assert rm_check["s1Anim"] == "none" and rm_check["s1Op"] == 1.0 and rm_check["s2Op"] == 0.0, rm_check

            # Mobile 390x844 check
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mpage = mctx.new_page()
            mpage.on("console", lambda m: errors.append(f"mob console: {m.text}") if m.type == "error" else None)
            mpage.on("pageerror", lambda e: errors.append(f"mob pageerror: {e}"))
            mpage.goto(base_url + "/#pair=mob-kinetic", wait_until="networkidle")
            mpage.locator(".mc-home-page, #officeCanvas, .agent-workspace").first.wait_for(timeout=10000)
            mpage.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                await refresh();
                await openSession('task', tid);
            }""", tid)
            mpage.locator("#sessionLiveDraft .a2ui-live-tail").wait_for(state="visible", timeout=10000)
            mpage.wait_for_timeout(450)
            mob_overflow = mpage.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
            assert mob_overflow, "mobile horizontal overflow detected"
            mpage.screenshot(path=str(out_dir / "06_mobile_390_dark_live.png"))

            assert not errors, f"console/page errors: {errors}"
            print(f"OK verify_live_kinetic_icons_ui passed; 6 screenshots saved to {out_dir}")
        finally:
            srv.shutdown()


if __name__ == "__main__":
    main()
