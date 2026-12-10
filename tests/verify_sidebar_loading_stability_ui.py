"""End-to-end Playwright & visual verification for sidebar loading stability
and live status stream DOM preservation across polls & in-place updates.
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import agent_core, agents, stream_bus
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


OUT_DIR = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-sb-loading-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-sb-stab-") as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        s = Store(folder)
        ts_now = int(time.time())
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-secret"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-secret"), now() + 900))
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("acme_core", "acme-core"))

            running_tid = create_candidate(db, {
                "line": "acme_core",
                "title": "排查侧边栏加载闪烁问题",
                "body": "持续输出执行状态并验证左侧加载态不闪烁不重置",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": running_tid, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts_now - 20, running_tid))

            done_tid = create_candidate(db, {
                "line": "acme_core",
                "title": "核对登录态隔离回归",
                "body": "核对多组织线隔离用例",
                "flow": "brief",
                "agent": "codex",
            })
            confirm(db, [{"id": done_tid, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts_now - 3600, done_tid))
            db.execute(
                "INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                (done_tid, "多组织线隔离回归已全部通过。", "h-done", ts_now - 3500),
            )
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{done_tid}", str(ts_now - 3400)))

            th = agent_core.create_thread(db, "acme_core", title="状态流性能优化讨论")
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_1", th["id"], "user", "帮我梳理下实时流渲染策略", "", "", "[]", "[]", ts_now - 1800),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_2", th["id"], "assistant", "已整理完成：采用局部就地 diff 更新实时流。", "codex", "gpt-5", "[]", "[]", ts_now - 1700),
            )
            db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (ts_now - 1700, th["id"]))

        agents.set_live_activity(running_tid, phase="执行中", runner="codex", current="正在初始化分析任务")
        stream_bus.start_stage(running_tid, phase="执行中", runner="codex", model="gpt-5.4")
        stream_bus.publish(running_tid, "text_delta", {"delta": "正在检查侧边栏状态与实时流节点。\n\n"})
        stream_bus.publish(running_tid, "tool_start", {
            "call_id": "t_1",
            "name": "search_grep",
            "label": "检索 static/views.js 渲染路径",
        })

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors: list[str] = []
        try:
            ctx = browser.new_context(viewport={"width": 1360, "height": 860}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_default_timeout(12000)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on(
                "console",
                lambda m: errors.append(f"console.{m.type}: {m.text}")
                if ("Content Security Policy" in m.text or m.type == "error")
                else None,
            )

            page.goto(url + "/#pair=desk-secret", wait_until="domcontentloaded")
            page.locator(f'#orgs .sb-feed-item[data-key="task:{running_tid}"]').wait_for(state="visible")

            # 1) Open running task session with active SSE stream + live tail
            page.locator(f'#orgs .sb-feed-item[data-key="task:{running_tid}"]').click()
            page.mouse.move(700, 400)
            page.locator("#sessionLiveDraft .a2ui-live-tail").wait_for(state="visible")
            page.wait_for_timeout(120)

            # Verify unified 2x2 dot-matrix spinner in flat feed mode (matches project tree loader)
            spin_meta = page.evaluate("""(tid) => {
              const spin = document.querySelector('#orgs .sb-feed-item[data-key="task:' + tid + '"] .sb-feed-trail .sb-st-spin');
              const dots = spin ? [...spin.querySelectorAll('i')] : [];
              const cs = spin ? getComputedStyle(spin) : null;
              const dotCs = dots[0] ? getComputedStyle(dots[0]) : null;
              return {
                found: Boolean(spin),
                display: cs?.display || '',
                borderRadius: cs?.borderRadius || '',
                dotCount: dots.length,
                dotAnimName: dotCs?.animationName || '',
              };
            }""", running_tid)
            assert (
                spin_meta["found"]
                and spin_meta["display"] == "grid"
                and spin_meta["borderRadius"] == "0px"
                and spin_meta["dotCount"] == 4
                and "sb-dot-matrix" in spin_meta["dotAnimName"]
            ), spin_meta

            # Capture DOM refs & initial animation timestamp in Codex Recent Feed
            t0 = page.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:' + tid + '"])');
              const item = row?.querySelector('.sb-feed-item');
              const trail = row?.querySelector('.sb-feed-trail');
              const spin = trail?.querySelector('.sb-st-spin');
              const dot = spin?.querySelector('i');
              const draft = document.getElementById('sessionLiveDraft');
              const tail = draft?.querySelector('.a2ui-live-tail');
              const shimmer = tail?.querySelector('.a2ui-live-tail-text');
              window.__stabFlat = { row, trail, spin, dot, draft, tail, shimmer };
              const anim = dot?.getAnimations?.()[0];
              const tailAnim = shimmer?.getAnimations?.()[0];
              return {
                hasAll: Boolean(row && trail && spin && dot && draft && tail && shimmer),
                snippet: item?.dataset?.tipSnippet || '',
                dotTime: anim ? Number(anim.currentTime || 0) : -1,
                tailTime: tailAnim ? Number(tailAnim.currentTime || 0) : -1,
              };
            }""", running_tid)
            assert t0["hasAll"] and t0["dotTime"] >= 0 and t0["tailTime"] >= 0, t0

            # Mutate live_activity #1 + poll + explicit render
            agents.set_live_activity(running_tid, phase="执行中", runner="codex", current="Read static/views.js")
            page.wait_for_timeout(250)
            page.evaluate("async () => { await refresh(true); render({ quietPoll: true }); }")
            t1 = page.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:' + tid + '"])');
              const item = row?.querySelector('.sb-feed-item');
              const trail = row?.querySelector('.sb-feed-trail');
              const spin = trail?.querySelector('.sb-st-spin');
              const dot = spin?.querySelector('i');
              const draft = document.getElementById('sessionLiveDraft');
              const tail = draft?.querySelector('.a2ui-live-tail');
              const shimmer = tail?.querySelector('.a2ui-live-tail-text');
              const anim = dot?.getAnimations?.()[0];
              const tailAnim = shimmer?.getAnimations?.()[0];
              return {
                sameRow: row === window.__stabFlat.row,
                sameTrail: trail === window.__stabFlat.trail,
                sameSpin: spin === window.__stabFlat.spin && dot === window.__stabFlat.dot,
                sameDraft: draft === window.__stabFlat.draft,
                sameTail: tail === window.__stabFlat.tail,
                sameShimmer: shimmer === window.__stabFlat.shimmer,
                snippet: item?.dataset?.tipSnippet || '',
                dotTime: anim ? Number(anim.currentTime || 0) : -1,
                tailTime: tailAnim ? Number(tailAnim.currentTime || 0) : -1,
              };
            }""", running_tid)
            assert t1["sameRow"] and t1["sameTrail"] and t1["sameSpin"], t1
            assert t1["sameDraft"] and t1["sameTail"] and t1["sameShimmer"], t1
            assert "views.js" in t1["snippet"], t1
            assert t1["dotTime"] > t0["dotTime"], f"Spinner animation reset! t0={t0['dotTime']} t1={t1['dotTime']}"
            assert t1["tailTime"] > t0["tailTime"], f"Tail animation reset! t0={t0['tailTime']} t1={t1['tailTime']}"

            # Mutate live_activity #2 + poll + render
            agents.set_live_activity(running_tid, phase="执行中", runner="codex", current="Edit static/app.css")
            page.wait_for_timeout(250)
            page.evaluate("async () => { await refresh(true); render({ quietPoll: true }); }")
            t2 = page.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:' + tid + '"])');
              const item = row?.querySelector('.sb-feed-item');
              const trail = row?.querySelector('.sb-feed-trail');
              const spin = trail?.querySelector('.sb-st-spin');
              const dot = spin?.querySelector('i');
              const draft = document.getElementById('sessionLiveDraft');
              const tail = draft?.querySelector('.a2ui-live-tail');
              const shimmer = tail?.querySelector('.a2ui-live-tail-text');
              const anim = dot?.getAnimations?.()[0];
              const tailAnim = shimmer?.getAnimations?.()[0];
              return {
                sameRow: row === window.__stabFlat.row,
                sameTrail: trail === window.__stabFlat.trail,
                sameSpin: spin === window.__stabFlat.spin && dot === window.__stabFlat.dot,
                sameDraft: draft === window.__stabFlat.draft,
                sameTail: tail === window.__stabFlat.tail,
                sameShimmer: shimmer === window.__stabFlat.shimmer,
                snippet: item?.dataset?.tipSnippet || '',
                dotTime: anim ? Number(anim.currentTime || 0) : -1,
                tailTime: tailAnim ? Number(tailAnim.currentTime || 0) : -1,
              };
            }""", running_tid)
            assert t2["sameRow"] and t2["sameTrail"] and t2["sameSpin"], t2
            assert t2["sameDraft"] and t2["sameTail"] and t2["sameShimmer"], t2
            assert "app.css" in t2["snippet"], t2
            assert t2["dotTime"] > t1["dotTime"], f"Dot animation reset! t1={t1['dotTime']} t2={t2['dotTime']}"
            assert t2["tailTime"] > t1["tailTime"], f"Tail animation reset! t1={t1['tailTime']} t2={t2['tailTime']}"

            # Desktop Light & Dark screenshots on running session
            page.screenshot(path=str(OUT_DIR / "01-desktop-light-running.png"))
            page.locator("#themeToggle").click()
            page.wait_for_timeout(160)
            page.screenshot(path=str(OUT_DIR / "02-desktop-dark-running.png"))
            page.locator("#themeToggle").click()
            page.wait_for_timeout(120)

            # Verify open sidebar row menu (`is-menu-open`) survives live status poll
            feed_row = page.locator(f'#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:{running_tid}"])')
            feed_row.hover()
            feed_row.locator('[data-cmd="itemmenu"]').click()
            page.locator("#apItemMenu").wait_for(state="visible")
            agents.set_live_activity(running_tid, phase="执行中", runner="codex", current="Read static/office.js")
            page.wait_for_timeout(200)
            page.evaluate("async () => { await refresh(true); }")
            menu_survives = page.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:' + tid + '"])');
              return {
                hasMenuOpen: Boolean(row?.classList.contains('is-menu-open')),
                menuVisible: Boolean(document.getElementById('apItemMenu')),
                sameRow: row === window.__stabFlat.row,
              };
            }""", running_tid)
            assert menu_survives["hasMenuOpen"] and menu_survives["menuVisible"] and menu_survives["sameRow"], menu_survives
            page.screenshot(path=str(OUT_DIR / "03-desktop-popover-open.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)

            # 2) Project Tree mode + Pinned + Recents
            with s.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"pin:task:{running_tid}", str(ts_now)))
            page.evaluate("async () => { await refresh(true); }")
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            page.locator('#sbPinned .sb-pin-items .sb-tree-row').first.wait_for(state="visible")
            page.locator('#orgs .sb-org-group .sb-tree-row').first.wait_for(state="visible")
            page.locator('#sbThreads .sb-nav .sb-tree-row').first.wait_for(state="visible")
            page.wait_for_timeout(120)

            p0 = page.evaluate("""(tid) => {
              const sel = '.sb-tree-row:has(.sb-tree-item[data-key="task:' + tid + '"])';
              const pinRow = document.querySelector('#sbPinned .sb-pin-items ' + sel);
              const orgRow = document.querySelector('#orgs .sb-org-group ' + sel);
              const recRow = document.querySelector('#sbThreads .sb-nav ' + sel);
              const pick = (r) => {
                const spin = r?.querySelector('.sb-st-spin');
                const dot = spin?.querySelector('i');
                const anim = dot?.getAnimations?.()[0];
                return { spin, dot, time: anim ? Number(anim.currentTime || 0) : -1 };
              };
              const P = pick(pinRow), O = pick(orgRow), R = pick(recRow);
              window.__stabTree = { pinSpin: P.spin, pinDot: P.dot, orgSpin: O.spin, orgDot: O.dot, recSpin: R.spin, recDot: R.dot };
              return { pinTime: P.time, orgTime: O.time, recTime: R.time };
            }""", running_tid)
            assert p0["pinTime"] >= 0 and p0["orgTime"] >= 0 and p0["recTime"] >= 0, p0

            agents.set_live_activity(running_tid, phase="执行中", runner="codex", current="Read static/agent.js")
            page.wait_for_timeout(250)
            page.evaluate("async () => { await refresh(true); render({ quietPoll: true }); }")
            p1 = page.evaluate("""(tid) => {
              const sel = '.sb-tree-row:has(.sb-tree-item[data-key="task:' + tid + '"])';
              const pick = (rootSel) => {
                const r = document.querySelector(rootSel + ' ' + sel);
                const spin = r?.querySelector('.sb-st-spin');
                const dot = spin?.querySelector('i');
                const anim = dot?.getAnimations?.()[0];
                return { spin, dot, time: anim ? Number(anim.currentTime || 0) : -1 };
              };
              const P = pick('#sbPinned .sb-pin-items');
              const O = pick('#orgs .sb-org-group');
              const R = pick('#sbThreads .sb-nav');
              return {
                samePin: P.spin === window.__stabTree.pinSpin && P.dot === window.__stabTree.pinDot,
                sameOrg: O.spin === window.__stabTree.orgSpin && O.dot === window.__stabTree.orgDot,
                sameRec: R.spin === window.__stabTree.recSpin && R.dot === window.__stabTree.recDot,
                pinTime: P.time,
                orgTime: O.time,
                recTime: R.time,
              };
            }""", running_tid)
            assert p1["samePin"] and p1["sameOrg"] and p1["sameRec"], p1
            assert p1["pinTime"] > p0["pinTime"] and p1["orgTime"] > p0["orgTime"] and p1["recTime"] > p0["recTime"], (p0, p1)

            # Switch back to default flat mode
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            page.locator('#orgs .sb-feed').wait_for(state="visible")

            # 3) Pixel Office Briefing Bubble + patchOfficeInPlace
            page.locator('#officeNav [data-key="office"]').click()
            page.locator("#officeCanvas").wait_for(state="visible")
            page.evaluate("(tid) => { officeState.briefingTaskId = tid; officeState.selected = { kind: 'task', id: tid }; render(); }", running_tid)
            page.locator("#officeBriefingBubble #officeBriefingLiveDraft .a2ui-live-tail").wait_for(state="visible")
            page.wait_for_timeout(120)

            o0 = page.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:' + tid + '"])');
              const spin = row?.querySelector('.sb-feed-trail .sb-st-spin');
              const dot = spin?.querySelector('i');
              const draft = document.getElementById('officeBriefingLiveDraft');
              const tail = draft?.querySelector('.a2ui-live-tail');
              const shimmer = tail?.querySelector('.a2ui-live-tail-text');
              window.__stabOffice = { row, spin, dot, draft, tail, shimmer };
              return {
                hasAll: Boolean(row && spin && dot && draft && tail && shimmer),
                dotTime: Number(dot?.getAnimations?.()[0]?.currentTime || -1),
                tailTime: Number(shimmer?.getAnimations?.()[0]?.currentTime || -1),
              };
            }""", running_tid)
            assert o0["hasAll"] and o0["dotTime"] >= 0 and o0["tailTime"] >= 0, o0

            agents.set_live_activity(running_tid, phase="执行中", runner="codex", current="Edit static/views.js")
            page.wait_for_timeout(250)
            page.evaluate("async () => { await refresh(true); }")
            o1 = page.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-feed-row:has(.sb-feed-item[data-key="task:' + tid + '"])');
              const spin = row?.querySelector('.sb-feed-trail .sb-st-spin');
              const dot = spin?.querySelector('i');
              const draft = document.getElementById('officeBriefingLiveDraft');
              const tail = draft?.querySelector('.a2ui-live-tail');
              const shimmer = tail?.querySelector('.a2ui-live-tail-text');
              return {
                sameRow: row === window.__stabOffice.row,
                sameSpin: spin === window.__stabOffice.spin && dot === window.__stabOffice.dot,
                sameDraft: draft === window.__stabOffice.draft,
                sameTail: tail === window.__stabOffice.tail,
                sameShimmer: shimmer === window.__stabOffice.shimmer,
                dotTime: Number(dot?.getAnimations?.()[0]?.currentTime || -1),
                tailTime: Number(shimmer?.getAnimations?.()[0]?.currentTime || -1),
              };
            }""", running_tid)
            assert o1["sameRow"] and o1["sameSpin"] and o1["sameDraft"] and o1["sameTail"] and o1["sameShimmer"], o1
            assert o1["dotTime"] > o0["dotTime"] and o1["tailTime"] > o0["tailTime"], (o0, o1)

            # Close briefing bubble before status transitions so done doesn't auto-ack immediately
            page.locator('#officeBriefingBubble [data-office-briefing="close"]').click()
            page.wait_for_timeout(220)

            # 4) Status transitions: running -> paused -> done (unacked) -> blocked
            with s.tx() as db:
                db.execute("UPDATE tasks SET status='paused', reason='已手动停止', updated=? WHERE id=?", (ts_now + 10, running_tid))
            page.evaluate("async () => { await refresh(true); }")
            assert page.locator(f'#orgs .sb-feed-item[data-key="task:{running_tid}"][data-tip-tone="paused"]').count() == 1
            assert page.locator(f'#orgs .sb-feed-item[data-key="task:{running_tid}"] .sb-st').count() == 0

            with s.tx() as db:
                db.execute("UPDATE tasks SET status='done', reason='', updated=? WHERE id=?", (ts_now + 20, running_tid))
                db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (running_tid, "已完成稳定验证。", "h-run-done", ts_now + 20))
            page.evaluate("async () => { await refresh(true); }")
            assert page.locator(f'#orgs .sb-feed-item[data-key="task:{running_tid}"] .sb-st-review').count() == 1

            with s.tx() as db:
                db.execute("UPDATE tasks SET status='blocked', reason='需要人工补充参数', updated=? WHERE id=?", (ts_now + 30, running_tid))
            page.evaluate("async () => { await refresh(true); }")
            assert page.locator(f'#orgs .sb-feed-item[data-key="task:{running_tid}"] .sb-st-warn svg').count() == 1

            # Restore running state for mobile check & UI assertions
            with s.tx() as db:
                db.execute("UPDATE tasks SET status='running', reason='', updated=? WHERE id=?", (ts_now + 40, running_tid))
                db.execute("DELETE FROM deliveries WHERE task=?", (running_tid,))
            page.evaluate("async () => { await refresh(true); }")

            # Verify zero bare <select>
            visible_selects = page.evaluate("""() => [...document.querySelectorAll('select')].filter(el => {
              const cs = getComputedStyle(el);
              const r = el.getBoundingClientRect();
              return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2 && !el.classList.contains('sr-only');
            }).length""")
            assert visible_selects == 0, f"Visible bare selects found: {visible_selects}"

            # 5) Mobile 390x844 check & screenshot
            mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
            mpage = mctx.new_page()
            mpage.set_default_timeout(12000)
            mpage.on("pageerror", lambda e: errors.append(f"mobile pageerror: {e}"))
            mpage.on(
                "console",
                lambda m: errors.append(f"mobile console.{m.type}: {m.text}")
                if ("Content Security Policy" in m.text or m.type == "error")
                else None,
            )
            mpage.goto(url + "/#pair=mob-secret", wait_until="domcontentloaded")
            mpage.evaluate("(tid) => openSession('task', tid)", running_tid)
            mpage.locator("#sessionLiveDraft .a2ui-live-tail").wait_for(state="visible")
            mpage.wait_for_timeout(180)
            assert mpage.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile horizontal overflow detected"
            mpage.screenshot(path=str(OUT_DIR / "04-mobile-running.png"))
            mctx.close()

            assert not errors, f"Console/page/CSP errors: {errors}"
            print(
                f"verify_sidebar_loading_stability_ui PASSED "
                f"(flat dotTime: {t0['dotTime']:.1f}->{t1['dotTime']:.1f}->{t2['dotTime']:.1f}, "
                f"tree dotTime: {p0['orgTime']:.1f}->{p1['orgTime']:.1f}, "
                f"office dotTime: {o0['dotTime']:.1f}->{o1['dotTime']:.1f})"
            )
        finally:
            browser.close()
            httpd.shutdown()


if __name__ == "__main__":
    run()
