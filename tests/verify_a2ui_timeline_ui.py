"""End-to-end Playwright & visual verification for VEECO-UI-007 (AG-UI interleaved
blocks[] timeline, semantic tool groups, prototype preview strip, and A2UI catalog).
"""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import struct
import tempfile
import threading
from unittest.mock import patch
import zlib

from playwright.sync_api import sync_playwright

from workbench import artifacts, stream_bus
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now, pack, uid


def _make_preview_png(w: int = 440, h: int = 230) -> bytes:
    """Create a clean light-UI mockup PNG without external PIL dependency."""
    rows = []
    for y in range(h):
        row = bytearray([0])
        for x in range(w):
            if y < 28:
                rgb = (244, 245, 248)
            elif x < 84:
                rgb = (248, 249, 251)
            elif 96 <= x <= 296 and 42 <= y <= 76:
                rgb = (220, 252, 231) if x > 246 else (241, 245, 249)
            elif 96 <= x <= 296 and y in range(92, 198) and ((y - 92) % 34 < 24):
                rgb = (244, 246, 250)
            elif 310 <= x <= 424 and 42 <= y <= 204:
                rgb = (248, 250, 252) if y < 176 else (24, 24, 27)
            else:
                rgb = (255, 255, 255)
            row.extend(rgb)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-a2ui-review"))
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
        proto_bytes = b"<!doctype html><html><body><h1>LecturePilot Pricing Prototype</h1></body></html>"
        png_bytes = _make_preview_png()

        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            done_tid = create_candidate(db, {
                "line": "personal",
                "title": "调研 LecturePilot 付费设计与竞品",
                "body": "同事研究一下付费设计，看看怎么做，顺便看看别的产品是怎么做的",
                "flow": "brief",
                "agent": "codex",
            })
            confirm(db, [{"id": done_tid, "version": 1}])
            j0 = claim(db, {"codex"})

        stream_bus.start_stage(done_tid, phase="起草初稿", runner="codex", model="gpt-5.4")
        stream_bus.publish(done_tid, "text_delta", {
            "delta": "我会用 market-research 技能做一轮对标。先核对 LecturePilot 已有的付费流程，再看同类怎么设免费额度、何时提示升级，以及录音、翻译和 Agent 分别怎么收费。"
        })
        stream_bus.publish(done_tid, "tool_start", {
            "call_id": "c1",
            "name": "search_web",
            "label": "调研 LecturePilot 付费设计与竞品",
        })
        stream_bus.publish(done_tid, "tool_end", {"call_id": "c1", "name": "search_web", "ok": True})
        stream_bus.publish(done_tid, "tool_start", {
            "call_id": "c2",
            "name": "read_file",
            "path": "docs/pricing_flow.md",
            "range": "L1-L88",
        })
        stream_bus.publish(done_tid, "tool_end", {"call_id": "c2", "name": "read_file", "ok": True})

        final_md = (
            "现有方案已经把「录音和已保存资料可继续使用」写清楚了。对标后，我倾向保留这个规则，重点测试学生是否愿意为每周持续的双语课堂处理和课后 Agent 付费。\n\n"
            "```a2ui\n"
            '{"component":"veeco.metric_grid","title":"候选订阅档位基线","items":['
            '{"label":"免费额度","value":"120 分钟/月","delta":"永久回看已存课堂","tone":"ok"},'
            '{"label":"学期周卡","value":"$4.9 / 周","delta":"双语同传 + 课后 Quiz","tone":"ok"},'
            '{"label":"升级触点","value":"第 3 节大课","delta":"转化峰值窗口","tone":"warn"}'
            ']}\n'
            "```\n\n"
            "**核心结论**：保留录音与历史笔记免费回看，将实时双语字幕与课后 Agent 组卷收敛为学期周卡订阅。"
        )
        stream_bus.publish(done_tid, "text_delta", {"delta": final_md})
        with st.tx() as db:
            finish(db, j0, {"output": final_md})
            j1 = claim(db, {"codex"})
            if j1:
                finish(db, j1, {"pass": True, "output": "已核对免费回看承诺、竞品价格区间与可交互原型链接。"})
            artifacts.save_user_artifact(db, Path(st.root), done_tid, "pricing-prototype.html", proto_bytes)
            artifacts.save_user_artifact(db, Path(st.root), done_tid, "lecturepilot-preview.png", png_bytes)

            # Seed live running task
            live_tid = create_candidate(db, {
                "line": "personal",
                "title": "验证课堂升级触点交互稿",
                "body": "同事研究一下付费设计，看看怎么做，顺便看看别的产品是怎么做的",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": live_tid, "version": 1}])
            _ = claim(db, {"codex"})

            # Seed pre-tool text-only running task (zero tool_group blocks yet, reproducing 15c8d6de.png)
            pretool_tid = create_candidate(db, {
                "line": "personal",
                "title": "你想聊啥？？",
                "body": "你想聊啥？？",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": pretool_tid, "version": 1}])
            _ = claim(db, {"codex"})

        stream_bus.start_stage(pretool_tid, phase="执行中", runner="codex", model="gpt-5.4")
        stream_bus.publish(pretool_tid, "text_delta", {"delta": "我用 caveman 技能，简短回。"})

        # Publish real mid-flight interleaved events to stream_bus for live_tid
        stream_bus.publish(live_tid, "text_delta", {
            "delta": "我会用 market-research 技能做一轮对标。先核对 LecturePilot 已有的付费流程，再看同类怎么设免费额度、何时提示升级，以及录音、翻译和 Agent 分别怎么收费。"
        })
        stream_bus.publish(live_tid, "tool_start", {
            "call_id": "l1",
            "name": "search_web",
            "label": "调研 LecturePilot 付费设计与竞品",
        })
        stream_bus.publish(live_tid, "tool_end", {"call_id": "l1", "name": "search_web", "ok": True})
        stream_bus.publish(live_tid, "text_delta", {
            "delta": "现有方案已经把「录音和已保存资料可继续使用」写清楚了。对标后，我倾向保留这个规则，重点测试学生是否愿意为每周持续的双语课堂处理和课后 Agent 付费。我会把候选价格、额度和购买触点补成一份评审稿。"
        })
        stream_bus.publish(live_tid, "tool_start", {
            "call_id": "l2",
            "name": "run_command",
            "cmd": "python3 scripts/pricing_sim.py",
            "label": "调研 LecturePilot 付费设计与竞品",
        })

        with st.tx() as db:

            # Seed an Agent Chat thread with MCP tool trace + A2UI card
            cand_prop_id = create_candidate(db, {
                "line": "personal",
                "title": "补充双语课堂学期周卡灰度实验",
                "body": "针对大二双语课样本开启 7 天周卡转化测试",
                "flow": "brief",
                "agent": "codex",
            })
            th_id = uid()
            ts_now = now()
            db.execute(
                "INSERT INTO agent_threads(id,line,title,model,created,updated) VALUES(?,?,?,?,?,?)",
                (th_id, "personal", "梳理付费调研进展与下一步派工", "deepseek-chat", ts_now - 60, ts_now),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), th_id, "user", "帮我看下当前付费调研进展，并起草下一步灰度实验待确认任务", "user", "", "[]", "[]", ts_now - 30),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    uid(),
                    th_id,
                    "assistant",
                    "已核对当前调研结论：免费回看历史录音规则已对齐，建议下一步开启双语课样本的学期周卡灰度实验。请确认下方任务卡片后派工：",
                    "deepseek",
                    "deepseek-chat",
                    pack([
                        {"name": "list_tasks", "summary": "当前任务队列与交付"},
                        {"name": "draft_candidate_task", "summary": "待确认灰度实验任务"},
                    ]),
                    pack([{"kind": "candidate", "id": cand_prop_id, "note": "须本人按钮确认"}]),
                    ts_now,
                ),
            )

            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)

            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"csp: {msg.text}") if "Content Security Policy" in msg.text else None)
            page.goto(base_url + "/#pair=desk-code")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            # 1) Codex Dark Skin Delivered Session View
            page.evaluate("""async (tid) => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot_bubble_skin', 'codex');
              await refresh();
              await openSession('task', tid);
            }""", done_tid)
            page.locator(".session-workspace .theater-msg.is-delivery").wait_for()
            page.wait_for_timeout(200)

            metrics_dark = page.evaluate("""() => {
              const ws = document.querySelector('.session-workspace');
              const stream = ws.querySelector('.session-stream').getBoundingClientRect();
              const comp = ws.querySelector('.session-composer-box').getBoundingClientRect();
              const workedFold = ws.querySelector('.a2ui-worked-fold');
              const workedLabel = workedFold?.querySelector('.a2ui-worked-label')?.innerText?.trim() || '';
              const toolRows = [...ws.querySelectorAll('.a2ui-tool-row')];
              const metricGrids = ws.querySelectorAll('.a2ui-metric-grid');
              const metricGrid = metricGrids[0] || null;
              const protoLink = ws.querySelector('.a2ui-proto-link');
              const thumbImg = ws.querySelector('.cf-art-thumb-card img');
              const streamText = ws.querySelector('.session-stream')?.innerText || '';
              const visibleSelects = [...document.querySelectorAll('select')].filter(el => {
                const cs = getComputedStyle(el);
                const r = el.getBoundingClientRect();
                return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2 && !el.classList.contains('sr-only');
              });
              return {
                diffL: Math.abs(stream.left - comp.left),
                diffR: Math.abs(stream.right - comp.right),
                workedFoldExists: Boolean(workedFold),
                workedFoldOpen: Boolean(workedFold?.open),
                workedLabel,
                preSkillHiddenInResult: !streamText.includes('我会用 market-research 技能做一轮对标'),
                toolCount: toolRows.length,
                toolSummary: toolRows[0]?.querySelector('.a2ui-tool-text')?.textContent?.trim() || '',
                metricGridCount: metricGrids.length,
                metricCells: metricGrid?.querySelectorAll('.a2ui-metric-cell').length || 0,
                paraCount: streamText.split('现有方案已经把').length - 1,
                protoText: protoLink?.innerText || '',
                hasThumb: Boolean(thumbImg && thumbImg.complete && thumbImg.naturalWidth > 0),
                bareSelects: visibleSelects.length,
                inlineStyles: document.querySelectorAll('.a2ui-turn-flow [style]').length,
              };
            }""")
            assert metrics_dark["diffL"] <= 1.5 and metrics_dark["diffR"] <= 1.5, metrics_dark
            assert metrics_dark["workedFoldExists"] and not metrics_dark["workedFoldOpen"], metrics_dark
            assert metrics_dark["workedLabel"].startswith("已工作 "), metrics_dark
            assert metrics_dark["preSkillHiddenInResult"] is True, f"Skill preamble must be folded out of final result: {metrics_dark}"
            assert metrics_dark["toolCount"] >= 1, metrics_dark
            assert "已调研 LecturePilot 付费设计与竞品" in metrics_dark["toolSummary"], metrics_dark
            assert metrics_dark["metricGridCount"] == 1 and metrics_dark["metricCells"] == 3, metrics_dark
            assert metrics_dark["paraCount"] == 1, metrics_dark
            assert "打开可点击原型" in metrics_dark["protoText"], metrics_dark
            assert metrics_dark["hasThumb"], metrics_dark
            assert metrics_dark["bareSelects"] == 0, metrics_dark
            assert metrics_dark["inlineStyles"] == 0, metrics_dark
            page.screenshot(path=str(out_dir / "01-desktop-codex-dark-session.png"))

            # 2) Expand "已工作 Xs ›" Fold -> Expanded Tool Group Drawer + Popover Open State
            page.locator(".session-workspace .a2ui-worked-fold > summary").first.click()
            page.wait_for_timeout(120)
            assert "我会用 market-research 技能做一轮对标" in page.locator(".session-workspace .a2ui-worked-body").inner_text()
            page.locator(".session-workspace .a2ui-tool-row summary").first.click()
            page.wait_for_timeout(150)
            assert page.locator(".session-workspace .a2ui-tool-row[open] .a2ui-tool-item").count() == 2
            page.locator('[data-picker-trigger="sessionFollowupMode"]').click()
            page.wait_for_timeout(150)
            page.screenshot(path=str(out_dir / "02-desktop-codex-tool-and-popover.png"))
            page.keyboard.press("Escape")
            page.wait_for_timeout(100)
            page.locator(".session-workspace .a2ui-worked-fold > summary").first.click()
            page.wait_for_timeout(80)

            # 3) Desktop Light Skin Session View (collapsed Worked-for state)
            page.evaluate("document.documentElement.setAttribute('data-theme', 'light'); localStorage.setItem('apliot_bubble_skin', 'auto'); render();")
            page.wait_for_timeout(180)
            page.screenshot(path=str(out_dir / "03-desktop-light-session.png"))

            # 4) Pixel Office Briefing Bubble
            page.evaluate("""async (tid) => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot_bubble_skin', 'codex');
              page = 'office';
              officeState.briefingTaskId = tid;
              officeState.taskDetail = sessionTaskDetail;
              render();
            }""", done_tid)
            page.locator("#officeBriefingBubble .briefing-main").wait_for()
            page.wait_for_timeout(200)
            brief_align = page.evaluate("""() => {
              const st = document.querySelector('#officeBriefingBubble .cf-stream').getBoundingClientRect();
              const cp = document.querySelector('#officeBriefingBubble .briefing-composer-card').getBoundingClientRect();
              const wf = document.querySelector('#officeBriefingBubble .a2ui-worked-fold');
              return {
                diffL: Math.abs(st.left - cp.left),
                diffR: Math.abs(st.right - cp.right),
                wfCollapsed: Boolean(wf && !wf.open),
                toolSummary: document.querySelector('#officeBriefingBubble .a2ui-tool-text')?.textContent?.trim() || '',
              };
            }""")
            assert brief_align["diffL"] <= 1.5 and brief_align["diffR"] <= 1.5, brief_align
            assert brief_align["wfCollapsed"] is True, brief_align
            assert "已调研 LecturePilot 付费设计与竞品" in brief_align["toolSummary"], brief_align
            page.screenshot(path=str(out_dir / "04-office-briefing-bubble-dark.png"))

            # 5) Live Interleaved Stream via real /api/task/<tid>/stream SSE!
            #    5a) First verify text-only pre-tool streaming (zero tool_group blocks yet):
            #        caret MUST sit inline inside `<p>` on the exact same line right after `。` (never wrapped below `<p>`),
            #        redundant `Codex 回复中 Xs ›` header MUST be hidden, and `segment_break` MUST immediately clear caret.
            page.evaluate("""() => {
              if (Array.isArray(data?.agents) && !data.agents.includes('codex')) data.agents.push('codex');
            }""")
            page.evaluate("async (tid) => { await openSession('task', tid); }", pretool_tid)
            page.locator("#sessionLiveDraft .a2ui-prose-seg p .live-stream-caret").wait_for()
            page.wait_for_timeout(160)
            pretool_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const p = draft?.querySelector('.a2ui-prose-seg p');
              const caret = draft?.querySelector('.live-stream-caret');
              const workCard = document.querySelector('.session-stream .cf-work-stream');
              const dupHeaderHidden = !workCard || getComputedStyle(workCard).display === 'none';
              const pr = p?.getBoundingClientRect();
              const cr = caret?.getBoundingClientRect();
              return {
                caretParentTag: caret?.parentElement?.tagName || '',
                dupHeaderHidden,
                caretRightOfTextStart: Boolean(pr && cr && cr.left > pr.left + 80),
                sameLine: Boolean(pr && cr && Math.abs((cr.top + cr.height / 2) - (pr.top + pr.height / 2)) <= 6),
                pr: pr ? { left: pr.left, top: pr.top, height: pr.height } : null,
                cr: cr ? { left: cr.left, top: cr.top, height: cr.height } : null,
              };
            }""")
            assert pretool_check["caretParentTag"] == "P", pretool_check
            assert pretool_check["dupHeaderHidden"] is True, pretool_check
            assert pretool_check["caretRightOfTextStart"] is True, f"Caret did not sit at end of line: {pretool_check}"
            assert pretool_check["sameLine"] is True, f"Pre-tool caret wrapped onto new line below <p>: {pretool_check}"
            page.screenshot(path=str(out_dir / "05a-live-pretool-inline-caret-dark.png"))

            stream_bus.publish(pretool_tid, "segment_break", {})
            page.wait_for_timeout(150)
            assert page.locator("#sessionLiveDraft .live-stream-caret").count() == 0, "Caret must disappear immediately on segment_break"
            assert "我用 caveman 技能，简短回。" in page.locator("#sessionLiveDraft").inner_text()

            #    5b) During interleaved tool execution, commentary ("我会用 market-research 技能...") IS visible live, with zero duplicate top header!
            page.evaluate("async (tid) => { await openSession('task', tid); }", live_tid)
            page.locator("#sessionLiveDraft.is-interleaved .a2ui-tool-row").first.wait_for()
            page.wait_for_timeout(180)
            live_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const rows = [...draft.querySelectorAll('.a2ui-tool-row')].map(r => r.innerText.trim());
              const workCard = document.querySelector('.session-stream .cf-work-stream');
              const dupHeaderHidden = !workCard || getComputedStyle(workCard).display === 'none';
              const caretsWhileToolTail = draft.querySelectorAll('.live-stream-caret').length;
              const hasLiveSkillAnnouncement = draft.innerText.includes('我会用 market-research 技能做一轮对标');
              return { rows, dupHeaderHidden, caretsWhileToolTail, hasLiveSkillAnnouncement };
            }""")
            assert len(live_check["rows"]) == 2, live_check
            assert live_check["dupHeaderHidden"] is True, live_check
            assert live_check["hasLiveSkillAnnouncement"] is True, live_check
            assert live_check["caretsWhileToolTail"] == 0, f"Caret must NOT appear on closed commentary above tools: {live_check}"
            page.screenshot(path=str(out_dir / "05-live-interleaved-codex-redbox.png"))

            # 5b) Skill read (`cat .../caveman/SKILL.md`) renders as `正在阅读 Caveman 技能` -> `已阅读 Caveman 技能` (book icon),
            #     still zero orphan caret above tool row, then active final text has inline caret!
            stream_bus.publish(live_tid, "tool_end", {
                "call_id": "l2",
                "name": "run_shell",
                "kind": "command",
                "cmd": "cat /Users/humengtao/.agents/skills/caveman/SKILL.md",
                "label": "运行命令: cat /Users/humengtao/.agents/skills/caveman/SKILL.md",
                "ok": True,
            })
            page.wait_for_timeout(160)
            post_tool_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              return {
                carets: draft.querySelectorAll('.live-stream-caret').length,
                lastToolRow: [...draft.querySelectorAll('.a2ui-tool-text')].pop()?.innerText.trim() || '',
              };
            }""")
            assert post_tool_check["carets"] == 0, f"Orphan caret leaked above finished tool row: {post_tool_check}"
            assert post_tool_check["lastToolRow"] == "已阅读 Caveman 技能", post_tool_check

            stream_bus.publish(live_tid, "text_delta", {"delta": "哈哈，打个招呼也挺好。"})
            page.wait_for_timeout(200)
            inline_caret_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const segs = [...draft.querySelectorAll('.a2ui-prose-seg')];
              const lastSeg = segs[segs.length - 1];
              const p = lastSeg?.querySelector('p:last-of-type');
              const caret = lastSeg?.querySelector('.live-stream-caret');
              const pr = p?.getBoundingClientRect();
              const cr = caret?.getBoundingClientRect();
              return {
                caretCount: draft.querySelectorAll('.live-stream-caret').length,
                sameLine: Boolean(pr && cr && Math.abs((cr.top + cr.height / 2) - (pr.bottom - 12)) <= 14),
              };
            }""")
            assert inline_caret_check["caretCount"] == 1, inline_caret_check
            assert inline_caret_check["sameLine"] is True, f"Caret wrapped onto new line: {inline_caret_check}"
            page.screenshot(path=str(out_dir / "05b-live-final-inline-caret-dark.png"))

            # 6) Agent Chat View (collapsed Worked-for fold + borderless message + A2UI candidate card)
            page.evaluate("""async (thId) => {
              activeThread = await api('/api/agent/thread/' + encodeURIComponent(thId));
              sessionTarget = null;
              page = 'agent';
              render();
            }""", th_id)
            page.locator(".chat-stream .msg-assistant.a2ui-turn-flow").wait_for()
            page.wait_for_timeout(180)
            chat_check = page.evaluate("""() => ({
              headCount: document.querySelectorAll('.chat-stream .msg-assistant .msg-head').length,
              wfCollapsed: Boolean(document.querySelector('.chat-stream .msg-assistant .a2ui-worked-fold') && !document.querySelector('.chat-stream .msg-assistant .a2ui-worked-fold').open),
              toolText: document.querySelector('.chat-stream .msg-assistant .a2ui-tool-text')?.textContent?.trim() || '',
              hasCard: Boolean(document.querySelector('.chat-stream .msg-assistant .inline-cards')),
            })""")
            assert chat_check["headCount"] == 0, chat_check
            assert chat_check["wfCollapsed"] is True, chat_check
            assert "已核对" in chat_check["toolText"] or "已完成" in chat_check["toolText"], chat_check
            assert chat_check["hasCard"], chat_check
            page.screenshot(path=str(out_dir / "06-agent-chat-view-dark.png"))

            # 7) Mobile 390x844 Narrow Viewport
            m_page = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            m_page.on("pageerror", lambda err: errors.append(f"mobile pageerror: {err}"))
            m_page.goto(base_url + "/#pair=mob-code")
            m_page.locator(".mc-home-page").wait_for()
            m_page.evaluate("""async (tid) => {
              document.documentElement.setAttribute('data-theme', 'dark');
              await refresh();
              await openSession('task', tid);
            }""", done_tid)
            m_page.locator(".session-workspace .theater-msg.is-delivery").wait_for()
            m_page.wait_for_timeout(200)
            mob_ok = m_page.evaluate("() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })")
            assert mob_ok["sw"] <= mob_ok["iw"], mob_ok
            m_page.screenshot(path=str(out_dir / "07-mobile-390x844-session.png"))

            browser.close()
            assert not errors, f"Unexpected browser/CSP errors: {errors}"
            print("OK verify_a2ui_timeline_ui passed; 7 screenshots saved to", out_dir)
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
