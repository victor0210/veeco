"""Focused Playwright E2E + visual screenshot verification for:
1) Running task session: todolist & live work stream render BEFORE collapsed intermediate stage drafts.
2) Independent Developer Debug Panel: KPI, diagnostics, SVG waterfall, richPicker filters, dark/light/mobile 390px.
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from http.server import ThreadingHTTPServer

from playwright.sync_api import sync_playwright

from workbench import knowledge, perf_trace, server, store, task_todolist


def main():
    shot_dir = Path(os.environ.get("APLIOT_DEBUG_SHOTS") or "/tmp/veeco-debug-shots")
    shot_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        st = store.Store(Path(tmp))
        with st.tx() as db:
            # Seed a business KB on personal line to verify on-demand badge + smart skip trace
            kb_id = knowledge.configure(db, "add", {
                "line": "personal", "provider": "local", "name": "PixRipple Wiki",
                "locator": "wiki.md", "writable": False, "trigger_mode": "on_demand",
            })["id"]
            db.execute(
                "UPDATE knowledge_sources SET fingerprint='h-wiki', content='PixRipple 退款风控规范与发布检查项' WHERE id=?",
                (kb_id,),
            )
            knowledge.bind_sources(db, "line", "personal", [kb_id])

            # 1) Seed a RUNNING task whose Stage 0 finished and Stage 1 (验收) is currently running
            run_id = store.create_candidate(db, {
                "line": "personal",
                "title": "现在有哪些mcp可以接入？",
                "body": "现在有哪些mcp可以接入？",
                "flow": "brief",
                "agent": "auto",
            })
            store.confirm(db, [{"id": run_id, "version": 1}])
            t0 = store.now() - 160
            db.execute(
                "INSERT INTO steps(task,stage,output,agent,created) VALUES(?,0,?,'antigravity',?)",
                (run_id, "**核心结论**：Veeco MCP Hub 已发现 17 个 MCP，其中 11 个可直接启用。\n\n- `demo_gateway`\n- `stitch`\n", t0 + 130),
            )
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,'start','交付草稿 · antigravity',?)", (run_id, t0))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,'start','验收 · antigravity',?)", (run_id, t0 + 135))
            db.execute(
                "UPDATE tasks SET status='running', stage=1, lease='l1', expires=?, updated=? WHERE id=?",
                (store.now() + 90, t0 + 135, run_id),
            )
            task_todolist.seed_heuristic_todolist(
                db, run_id, title="现在有哪些mcp可以接入？", body="现在有哪些mcp可以接入？",
                flow="brief", agent="auto", phases=["交付草稿", "验收"],
            )
            task_todolist.on_stage_finished(db, run_id, stage=0, phases=["交付草稿", "验收"], runner="antigravity")
            task_todolist.on_stage_claimed(
                db, run_id, stage=1, phase_name="验收", runner="antigravity", phases=["交付草稿", "验收"],
                candidate_row={"title": "现在有哪些mcp可以接入？", "body": "现在有哪些mcp可以接入？", "flow": "brief", "agent": "auto", "line": "personal"},
            )
            perf_trace.record_stage_claim(
                db, run_id, stage=0, phase="交付草稿", runner="antigravity", flow="brief",
                agent_spec="auto", reviewer_spec="auto", exec_mode="full", phases=["交付草稿", "验收"],
                round_no=1, claim_prep_ms=38,
                kb_trace={"matched": [], "skipped": [{"id": kb_id, "name": "PixRipple Wiki", "score": 0.0, "reason": "low_relevance"}]},
            )
            perf_trace.record_stage_exec(
                db, run_id, stage=0, round_no=1, phase="交付草稿", runner="antigravity",
                prompt_chars=2850, context_breakdown={"body": 13, "notes_kb": 0, "project": 420, "todolist": 310},
                ttfo_ms=14200, runner_wall_ms=135000, finish_ms=95,
                mcp_isolated=False, output_chars=2314, status="done",
            )
            perf_trace.record_stage_claim(
                db, run_id, stage=1, phase="验收", runner="antigravity", flow="brief",
                agent_spec="auto", reviewer_spec="auto", exec_mode="full", phases=["交付草稿", "验收"],
                round_no=1, claim_prep_ms=26,
            )

            # 2) Seed a DONE task with same-engine self-review for rich Debug Panel waterfall
            done_id = store.create_candidate(db, {
                "line": "personal",
                "title": "盘点本机 MCP 接入清单",
                "body": "现在有哪些mcp可以接入？",
                "flow": "brief",
                "agent": "auto",
            })
            store.confirm(db, [{"id": done_id, "version": 1}])
            perf_trace.record_stage_claim(
                db, done_id, stage=0, phase="交付草稿", runner="antigravity", flow="brief",
                agent_spec="auto", reviewer_spec="auto", exec_mode="full", phases=["交付草稿", "验收"],
                round_no=1, claim_prep_ms=42,
                kb_trace={"matched": [], "skipped": [{"id": kb_id, "name": "PixRipple Wiki", "score": 0.0, "reason": "low_relevance"}]},
            )
            perf_trace.record_stage_exec(
                db, done_id, stage=0, round_no=1, phase="交付草稿", runner="antigravity",
                prompt_chars=3180, context_breakdown={"body": 13, "project": 420, "todolist": 310},
                ttfo_ms=15600, runner_wall_ms=135000, finish_ms=110,
                mcp_isolated=False, output_chars=2314, status="done",
            )
            perf_trace.record_stage_claim(
                db, done_id, stage=1, phase="验收", runner="antigravity", flow="brief",
                agent_spec="auto", reviewer_spec="auto", exec_mode="full", phases=["交付草稿", "验收"],
                round_no=1, claim_prep_ms=30,
            )
            perf_trace.record_stage_exec(
                db, done_id, stage=1, round_no=1, phase="验收", runner="antigravity",
                prompt_chars=5540, context_breakdown={"body": 13, "previous": 2314, "todolist": 310},
                ttfo_ms=11800, runner_wall_ms=110000, finish_ms=85,
                mcp_isolated=False, output_chars=2072, status="done",
            )
            db.execute("INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (done_id, "x" * 2314, "sha-demo", store.now()))
            db.execute("UPDATE tasks SET status='done', stage=2 WHERE id=?", (done_id,))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + store.digest("debug-smoke-code"), store.now() + 900))

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(st))
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        base_url = f"http://127.0.0.1:{port}"
        console_errs = []
        page_errs = []

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                ctx = browser.new_context(viewport={"width": 1360, "height": 860})
                page = ctx.new_page()
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))
                page.goto(base_url + "/#pair=debug-smoke-code", wait_until="networkidle")
                page.wait_for_selector("#appTitlebar", state="visible", timeout=10000)

                # Open the RUNNING task session directly
                page.evaluate("(tid) => openSession('task', tid)", run_id)
                page.wait_for_selector(".session-stream .ap-todo-card", timeout=8000)
                page.wait_for_selector(".session-stream .cf-work-stream", timeout=8000)
                page.wait_for_selector(".session-stream .session-stage-drafts", timeout=8000)

                # Assert 1: Draft is COLLAPSED by default, and Todolist + Work Stream render ABOVE draft!
                order = page.evaluate("""() => {
                    const todo = document.querySelector('.session-stream .ap-todo-card').getBoundingClientRect();
                    const work = document.querySelector('.session-stream .cf-work-stream').getBoundingClientRect();
                    const draft = document.querySelector('.session-stream .session-stage-drafts');
                    const dr = draft.getBoundingClientRect();
                    const stream = document.querySelector('.session-stream').getBoundingClientRect();
                    const comp = document.querySelector('.session-composer-box').getBoundingClientRect();
                    const rawSel = document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length;
                    const kbChipCount = document.querySelectorAll('.kb-ref-chip').length;
                    const sumChev = document.querySelector('.cf-work-summary .cf-work-chev');
                    const sumChevVis = sumChev ? getComputedStyle(sumChev).display !== 'none' : false;
                    const lineChevCnt = document.querySelectorAll('.cf-work-live-line .cf-work-chev').length;
                    const prevDefault = data.providers?.default_engine;
                    const prevOrder = data.providers?.agent_order;
                    if (data.providers) {
                        data.providers.default_engine = { agent: 'antigravity', label: 'Antigravity' };
                        data.providers.agent_order = ['antigravity', 'codex', 'claude'];
                    }
                    const testAvail = { codex: true, claude: true, antigravity: true };
                    const engQuickExplicit = resolveTaskEngine({ flow: 'quick', status: 'queued', stage: 0, agent: 'antigravity', reviewer: 'auto' }, testAvail);
                    const engQuickAuto = resolveTaskEngine({ flow: 'quick', status: 'queued', stage: 0, agent: 'auto', reviewer: 'auto' }, testAvail);
                    const draftResolved = resolveThreadExecState({ isDraft: true, execAgent: '' }, data.agent_core || {}, true).agent;
                    if (data.providers) {
                        data.providers.default_engine = prevDefault;
                        data.providers.agent_order = prevOrder;
                    }
                    return {
                        todoTop: todo.top,
                        workTop: work.top,
                        draftTop: dr.top,
                        draftOpen: draft.open,
                        leftDiff: Math.abs(stream.left - comp.left),
                        rightDiff: Math.abs(stream.right - comp.right),
                        rawSel,
                        kbChipCount,
                        sumChevVis,
                        lineChevCnt,
                        engQuickExplicit,
                        engQuickAuto,
                        draftResolved,
                    };
                }""")
                assert order["draftOpen"] is False, f"Draft must start collapsed: {order}"
                assert order["todoTop"] < order["workTop"] < order["draftTop"], f"Order wrong: {order}"
                assert order["leftDiff"] <= 1.5 and order["rightDiff"] <= 1.5, f"Alignment > 1.5px: {order}"
                assert order["rawSel"] == 0, f"Bare <select> found: {order}"
                assert order["sumChevVis"] is True and order["lineChevCnt"] == 0, f"Chevron must stay on top summary row: {order}"
                assert order["kbChipCount"] == 0, f"Passive line KB chip should stay hidden above composer: {order}"
                assert order["engQuickExplicit"] == "antigravity", f"Quick explicit engine wrong: {order}"
                assert order["engQuickAuto"] == "antigravity", f"Quick auto engine fell back to codex: {order}"
                assert order["draftResolved"] == "antigravity", f"Draft default engine wrong: {order}"

                page.screenshot(path=str(shot_dir / "01-running-session-light.png"))

                # Toggle Dark theme & screenshot
                page.locator("#themeToggle").click()
                page.wait_for_timeout(200)
                page.screenshot(path=str(shot_dir / "02-running-session-dark.png"))

                # Verify real-time SSE token streaming updates #sessionLiveDraft in place without waiting for poll
                from workbench import stream_bus
                stream_bus.start_stage(run_id, phase="直接回复", runner="model:deepseek", model="deepseek-flash", transport="native_stream")
                stream_bus.publish(run_id, "text_delta", {"delta": "SSE 实时吐字验证："})
                stream_bus.publish(run_id, "text_delta", {"delta": "首字毫秒级直出。\n\n| 板块 | 核心要点 |\n| --- | --- |\n| 定位与主流程 | 面向英语授课场景的个人学生，主链路覆盖录课、双语讲义与复习导出。 |\n| 三端职责与协同（A–F） | 三端均可独立完成录课、保存、回看、复习与导出，跨端回放需显式上传授权。 |\n| 技术与异常恢复（G、J、M） | 媒体落盘优先于 AI，断网或字幕断流不中断本地录课，恢复后按分片补录补译。 |"})
                page.wait_for_function(
                    "() => (document.getElementById('sessionLiveDraft')?.innerText || '').includes('技术与异常恢复')",
                    timeout=6000,
                )
                tbl_trace_check = page.evaluate("""() => {
                    const firstTd = document.querySelector('#sessionLiveDraft .doc-table td:first-child')?.getBoundingClientRect();
                    const memFmt = formatTraceEvent({ kind: 'memory', body: JSON.stringify({ stage: 0, items: [{ summary: '历史核对' }] }) });
                    const kbFmt = formatTraceEvent({ kind: 'knowledge', body: '本阶段知识版本：[{"source":"1","name":"PixRipple Wiki"}]' });
                    return {
                        col0Width: firstTd ? Math.round(firstTd.width) : 0,
                        memFmt,
                        kbFmt,
                    };
                }""")
                assert tbl_trace_check["col0Width"] >= 120, f"Table col 0 crushed: {tbl_trace_check}"
                assert tbl_trace_check["memFmt"]["label"] == "记忆" and "{" not in tbl_trace_check["memFmt"]["text"], tbl_trace_check
                assert tbl_trace_check["kbFmt"]["text"] == "引用知识库：PixRipple Wiki", tbl_trace_check
                page.screenshot(path=str(shot_dir / "02c-sse-live-stream-dark.png"))
                stream_bus.clear(run_id)

                # Open Titlebar ... menu -> 耗时诊断 (Debug)
                # First verify queued quick task with antigravity default renders "正在派给 Antigravity" (never Codex) and 0 passive KB chips on mobile
                queued_check = page.evaluate("""() => {
                    const prevDefault = data.providers?.default_engine;
                    const prevOrder = data.providers?.agent_order;
                    const prevAgents = data.agents;
                    if (data.providers) {
                        data.providers.default_engine = { agent: 'antigravity', label: 'Antigravity' };
                        data.providers.agent_order = ['antigravity', 'codex', 'claude'];
                    }
                    data.agents = ['codex', 'claude', 'antigravity', 'local'];
                    const html = renderInlineWorkStream(
                        { id: 'q-test', flow: 'quick', status: 'queued', stage: 0, agent: 'auto', reviewer: 'auto', updated: Math.floor(Date.now() / 1000) },
                        null,
                        { engOk: true }
                    );
                    if (data.providers) {
                        data.providers.default_engine = prevDefault;
                        data.providers.agent_order = prevOrder;
                    }
                    data.agents = prevAgents;
                    return { html };
                }""")
                assert "正在派给 Antigravity" in queued_check["html"], queued_check
                assert "Codex" not in queued_check["html"], queued_check

                # Mobile 390x844 session view check (no passive KB chip, no overflow)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                mob_ses = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth, kbChips: document.querySelectorAll('.kb-ref-chip').length })")
                assert mob_ses["sw"] <= mob_ses["iw"], f"Mobile session overflow: {mob_ses}"
                assert mob_ses["kbChips"] == 0, f"Mobile session should not show passive line KB chip: {mob_ses}"
                page.screenshot(path=str(shot_dir / "02b-running-session-mobile-390.png"))
                page.set_viewport_size({"width": 1360, "height": 860})
                page.wait_for_timeout(150)

                page.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
                page.locator('#apSessionMenu [data-cmd="opendebug"]').first.click()
                page.wait_for_selector(".dbg-shell .dbg-kpi-grid", timeout=8000)
                page.wait_for_selector(".dbg-wf-svg", timeout=8000)

                # Switch to the done task to view full 2-stage same-engine self-review diagnosis
                page.locator(f'.dbg-task-row[data-key="{done_id}"]').click()
                page.wait_for_selector(".dbg-diag-item.is-high", timeout=8000)
                dbg_check = page.evaluate("""() => {
                    const diagTxt = document.querySelector('.dbg-diag-list')?.innerText || '';
                    const kbTxt = document.querySelector('.dbg-detail-pane')?.innerText || '';
                    const rawSel = document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length;
                    const inlineStyles = document.querySelectorAll('.dbg-shell [style]').length;
                    return { diagTxt, kbTxt, rawSel, inlineStyles };
                }""")
                assert "同引擎自审" in dbg_check["diagTxt"], dbg_check
                assert "KB 跳过：PixRipple Wiki" in dbg_check["kbTxt"], dbg_check
                assert dbg_check["rawSel"] == 0, f"Bare <select> in debug panel: {dbg_check}"
                assert dbg_check["inlineStyles"] == 0, f"Inline style found in debug panel: {dbg_check}"

                # Open richPicker popover in Dark mode and wait for open animation to finish
                page.locator('#dbgFlowFilter').locator('..').locator('button').click()
                page.wait_for_selector("#apPopover", state="visible", timeout=5000)
                page.wait_for_timeout(220)
                page.screenshot(path=str(shot_dir / "03-debug-dark-popover.png"))
                page.keyboard.press("Escape")
                page.wait_for_timeout(150)

                # Switch to Light mode & screenshot
                page.locator("#themeToggle").click()
                page.wait_for_timeout(200)
                page.screenshot(path=str(shot_dir / "04-debug-light.png"))

                # Mobile 390x844 check
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(250)
                mob = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
                assert mob["sw"] <= mob["iw"], f"Mobile horizontal overflow: {mob}"
                page.screenshot(path=str(shot_dir / "05-debug-mobile-390.png"))

                # Direct URL ?debug=1 boot check
                page.set_viewport_size({"width": 1360, "height": 860})
                page.goto(f"{base_url}/?debug=1&task={done_id}", wait_until="networkidle")
                page.wait_for_selector(".dbg-diag-item.is-high", timeout=8000)

                # Verify approval-gate vs unread-notice UX:
                # 1) Normal delivered tasks do NOT inflate the Inbox badge or clutter 全部待办; they live under 消息提醒
                page.evaluate("() => { command('page', 'today'); }")
                page.wait_for_selector('.todo-filter-bar', timeout=8000)
                todo_gate_check = page.evaluate("""() => {
                    const navBadge = document.querySelector('#nav [data-cmd="page"][data-key="today"] .rail-badge')?.innerText?.trim() || '0';
                    const allCards = document.querySelectorAll('.todo-card.is-review').length;
                    const pills = Array.from(document.querySelectorAll('.todo-filter-pill')).map(p => p.innerText.replace(/\\s+/g, ' ').trim());
                    return { navBadge, allCards, pills };
                }""")
                assert todo_gate_check["navBadge"] == "0", f"Normal done delivery must NOT inflate Inbox badge: {todo_gate_check}"
                assert todo_gate_check["allCards"] == 0, f"Normal done delivery must NOT appear in 全部待办: {todo_gate_check}"
                assert any("待审批" in p for p in todo_gate_check["pills"]) and any("消息提醒" in p for p in todo_gate_check["pills"]), todo_gate_check

                # Switch to 消息提醒 tab -> lightweight [标为已读, 查看] notice card (no 待验收 / 验收通过)
                page.locator('.todo-filter-pill[data-key="review"]').click()
                page.wait_for_selector('.todo-card.is-review', timeout=8000)
                todo_check = page.evaluate("""() => {
                    const card = document.querySelector('.todo-card.is-review');
                    const btns = Array.from(card.querySelectorAll('.todo-card-acts button')).map(b => b.innerText.trim());
                    return { btns, text: card.innerText };
                }""")
                assert todo_check["btns"] == ["标为已读", "查看"], f"Expected lightweight notice buttons: {todo_check}"
                assert "验收通过" not in todo_check["text"] and "待验收" not in todo_check["text"], todo_check
                page.locator("#themeToggle").click()
                page.wait_for_timeout(180)
                page.screenshot(path=str(shot_dir / "06-todo-notice-dark.png"))

                # Click 查看 -> opens sessionView WITHOUT forced 待验收 bar and auto-clears unread notice!
                page.locator('.todo-card.is-review .todo-card-acts button', has_text="查看").click()
                page.wait_for_selector('#sessionFollowupForm', timeout=8000)
                page.wait_for_function("(tid) => Number((data?.tasks || []).find(x => x.id === tid)?.acked_at || 0) > 0", arg=done_id, timeout=8000)
                session_clean = page.evaluate("""(tid) => {
                    const t = (data?.tasks || []).find(x => x.id === tid);
                    const stream = document.querySelector('.session-stream')?.getBoundingClientRect();
                    const comp = document.querySelector('.session-composer-box')?.getBoundingClientRect();
                    return {
                        ackedAt: Number(t?.acked_at || 0),
                        hasReviewBar: Boolean(document.querySelector('[data-session-review="1"]')),
                        hasAckBtn: Boolean(document.querySelector('[data-cmd="acktask"]')),
                        leftDiff: stream && comp ? Math.abs(stream.left - comp.left) : 99,
                        rightDiff: stream && comp ? Math.abs(stream.right - comp.right) : 99,
                    };
                }""", done_id)
                assert session_clean["ackedAt"] > 0, f"Opening delivered session should auto-mark read: {session_clean}"
                assert session_clean["hasReviewBar"] is False and session_clean["hasAckBtn"] is False, session_clean
                assert session_clean["leftDiff"] <= 1.5 and session_clean["rightDiff"] <= 1.5, session_clean
                page.screenshot(path=str(shot_dir / "07-session-delivered-clean-dark.png"))

                # Light theme & Mobile 390px screenshots of clean delivered session
                page.locator("#themeToggle").click()
                page.wait_for_timeout(180)
                page.screenshot(path=str(shot_dir / "08-session-delivered-clean-light.png"))
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                mob_del = page.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
                assert mob_del["sw"] <= mob_del["iw"], f"Mobile delivered overflow: {mob_del}"
                page.screenshot(path=str(shot_dir / "09-session-delivered-mobile-390.png"))
                page.set_viewport_size({"width": 1360, "height": 860})
                page.wait_for_timeout(150)

                # Switch back to dark and inspect polished 独立阅读视图 (clean 已交付, no 验收通过 button)
                page.locator("#themeToggle").click()
                page.wait_for_timeout(180)
                page.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
                page.locator('#apSessionMenu [data-cmd="task"]').click()
                page.wait_for_selector(".reader-paper", timeout=8000)
                reader_check = page.evaluate("""() => ({
                    hasFocusStage: Boolean(document.querySelector('.reader-paper.focus-stage')),
                    hasReceipt: Boolean(document.querySelector('.reader-paper .receipt')),
                    hasLoopFooter: Boolean(document.querySelector('.reader-paper .loop-footer')),
                    hasAckBtn: Boolean(document.querySelector('#appTitlebar [data-cmd="acktask"]')),
                })""")
                assert reader_check["hasFocusStage"] is False, reader_check
                assert reader_check["hasReceipt"] is False, reader_check
                assert reader_check["hasLoopFooter"] is False, reader_check
                assert reader_check["hasAckBtn"] is False, reader_check
                page.screenshot(path=str(shot_dir / "10-reader-clean-dark.png"))

                browser.close()
        finally:
            httpd.shutdown()

        assert not console_errs, f"Console errors: {console_errs}"
        assert not page_errs, f"Page errors: {page_errs}"
        print(f"OK: all assertions passed! Screenshots saved to {shot_dir}")


if __name__ == "__main__":
    main()
