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

            # Seed pre-tool text-only running task (zero tool_group blocks yet, with consecutive user supplement + scratch logs)
            pretool_tid = create_candidate(db, {
                "line": "personal",
                "title": "你想聊啥？？",
                "body": "你想聊啥？？",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": pretool_tid, "version": 1}])
            _ = claim(db, {"codex"})
            ts_sup = now()
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (pretool_tid, "material", "顺便确认一下这个点", ts_sup),
            )
            ws_pre = artifacts.task_workspace(Path(st.root), "personal", pretool_tid)
            (ws_pre / "ime-check").mkdir(parents=True, exist_ok=True)
            (ws_pre / "ime-check" / "ui-smoke.log").write_bytes(b"")
            (ws_pre / "ime-check" / "unit.log").write_bytes(b"ok 1\n")
            artifacts.scan_and_sync_artifacts(db, Path(st.root), "personal", pretool_tid)

            # Add a consecutive user supplement + real CSV deliverable to live_tid to verify placement below live draft (never between user turns)
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (live_tid, "material", "顺便输出对比表 CSV", ts_sup),
            )
            artifacts.save_user_artifact(db, Path(st.root), live_tid, "pricing_compare.csv", b"tier,price\nfree,0\nweekly,4.9\n")

            # Seed a multi-round task reproducing 95873e68.jpg:
            # Round 1 delivered screenshots at t0 - 120 (even with legacy overwritten round=2);
            # Round 2 ("你好你好") just started at t0 and is currently running with zero new artifacts.
            multi_tid = create_candidate(db, {
                "line": "personal",
                "title": "验证多轮产物归属",
                "body": "把回车保护缩短到 1 毫秒并截图验证",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": multi_tid, "version": 1}])
            _ = claim(db, {"codex"})
            t_r1 = ts_sup - 120
            db.execute("DELETE FROM events WHERE task=? AND kind IN ('turn_user','turn_assistant')", (multi_tid,))
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (multi_tid, "turn_user", pack({"round": 1, "prompt": "把回车保护缩短到 1 毫秒并截图验证", "agent": "codex"}), t_r1),
            )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (multi_tid, "turn_assistant", pack({"round": 1, "text": "已缩短并完成截图验证，见下方 0666543。", "agent": "codex"}), t_r1 + 25),
            )
            db.execute(
                "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                (multi_tid, "turn_user", pack({"round": 2, "prompt": "你好你好", "agent": "codex"}), ts_sup),
            )
            ws_multi = artifacts.task_workspace(Path(st.root), "personal", multi_tid)
            (ws_multi / "desktop-dark.png").write_bytes(png_bytes)
            (ws_multi / "desktop-light.png").write_bytes(png_bytes)
            (ws_multi / "desktop-popover.png").write_bytes(png_bytes)
            (ws_multi / "mobile-dark.png").write_bytes(png_bytes)
            artifacts.scan_and_sync_artifacts(db, Path(st.root), "personal", multi_tid, round_no=1)
            # Simulate legacy overwritten round=2 while updated timestamp still belongs to Round 1 (t_r1 + 25)
            db.execute("UPDATE task_artifacts SET round=2, created=?, updated=? WHERE task=?", (t_r1 + 25, t_r1 + 25, multi_tid))

            # Bind `personal` line to a sample project directory so the right-hand Workspace file tree can be verified
            proj_dir = Path(tmp) / "apliot-sample"
            (proj_dir / "docs").mkdir(parents=True, exist_ok=True)
            (proj_dir / "docs" / "产品工程记录.md").write_text("# 产品工程记录\n\n- 工作区文件树预览就绪\n", encoding="utf-8")
            (proj_dir / "static").mkdir(parents=True, exist_ok=True)
            (proj_dir / "static" / "views.js").write_text("function hello() { return 1; }\n", encoding="utf-8")
            (proj_dir / "static" / "app.css").write_text("body { margin: 0; }\n", encoding="utf-8")
            (proj_dir / "static" / "index.html").write_text("<!doctype html><html></html>\n", encoding="utf-8")
            (proj_dir / "app.py").write_text("print('ok')\n", encoding="utf-8")
            (proj_dir / "package.json").write_text('{"name":"veeco"}\n', encoding="utf-8")
            (proj_dir / "logo.png").write_bytes(png_bytes)
            (proj_dir / "README.md").write_text("# Veeco Sample Workspace\n", encoding="utf-8")
            from workbench import line_context as _lc
            _lc.save_line_context(db, {"line": "personal", "root_path": str(proj_dir)})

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
              const delivBody = ws.querySelector('.theater-msg-body.reading');
              const delivColor = delivBody ? getComputedStyle(delivBody).color : '';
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
                delivColor,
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
            assert metrics_dark["delivColor"] == "rgb(230, 230, 234)", f"Reply body text should be calm editorial #E6E6EA: {metrics_dark}"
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
            #    5a) Pre-tool text-only streaming: bright #FAFAFA text, redundant `Codex 回复中 Xs ›` hidden, ZERO blinking caret!
            page.evaluate("""() => {
              if (Array.isArray(data?.agents) && !data.agents.includes('codex')) data.agents.push('codex');
            }""")
            page.evaluate("async (tid) => { await openSession('task', tid); }", pretool_tid)
            page.locator("#sessionLiveDraft .a2ui-prose-seg p").wait_for()
            page.wait_for_timeout(160)
            pretool_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const seg = draft?.querySelector('.a2ui-prose-seg');
              const workCard = document.querySelector('.session-stream .cf-work-stream');
              const dupHeaderHidden = !workCard || getComputedStyle(workCard).display === 'none';
              return {
                carets: draft?.querySelectorAll('.live-stream-caret').length || 0,
                dupHeaderHidden,
                liveTextColor: seg ? getComputedStyle(seg).color : '',
                text: draft?.innerText?.trim() || '',
                artifactStrips: document.querySelectorAll('.session-stream .cf-artifact-strip').length,
                supCount: document.querySelectorAll('.session-stream [data-cf-supplement="1"]').length,
              };
            }""")
            assert pretool_check["carets"] == 0, pretool_check
            assert pretool_check["dupHeaderHidden"] is True, pretool_check
            assert pretool_check["liveTextColor"] == "rgb(230, 230, 234)", pretool_check
            assert "我用 caveman 技能，简短回。" in pretool_check["text"], pretool_check
            assert pretool_check["supCount"] == 1, pretool_check
            assert pretool_check["artifactStrips"] == 0, f"Scratch .log / 0B files must NOT appear in chat stream: {pretool_check}"
            page.screenshot(path=str(out_dir / "05a-live-pretool-no-caret-dark.png"))

            #    5b) During interleaved tool execution, commentary ("我会用 market-research 技能...") IS visible live, zero carets, zero duplicate top header,
            #        and real CSV deliverables appear AFTER both consecutive user messages and #sessionLiveDraft (never between user messages)!
            page.evaluate("async (tid) => { await openSession('task', tid); }", live_tid)
            page.locator("#sessionLiveDraft.is-interleaved .a2ui-tool-row").first.wait_for()
            page.wait_for_timeout(180)
            live_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const rows = [...draft.querySelectorAll('.a2ui-tool-row')].map(r => r.innerText.trim());
              const liveTail = draft.querySelector('.a2ui-live-tail.is-working .a2ui-live-tail-text')?.innerText?.trim() || '';
              const workCard = document.querySelector('.session-stream .cf-work-stream');
              const dupHeaderHidden = !workCard || getComputedStyle(workCard).display === 'none';
              const carets = draft.querySelectorAll('.live-stream-caret').length;
              const hasLiveSkillAnnouncement = draft.innerText.includes('我会用 market-research 技能做一轮对标');
              const sup = document.querySelector('.session-stream [data-cf-supplement="1"]');
              const strip = document.querySelector('.session-stream .cf-artifact-strip');
              const stripBelowDraft = Boolean(
                strip && draft && sup
                && (sup.compareDocumentPosition(draft) & Node.DOCUMENT_POSITION_FOLLOWING)
                && (draft.compareDocumentPosition(strip) & Node.DOCUMENT_POSITION_FOLLOWING)
              );
              return { rows, liveTail, dupHeaderHidden, carets, hasLiveSkillAnnouncement, stripBelowDraft, stripText: strip?.innerText?.trim() || '' };
            }""")
            assert len(live_check["rows"]) == 1 and "已调研" in live_check["rows"][0], live_check
            assert "正在检索" in live_check["liveTail"], live_check
            assert live_check["dupHeaderHidden"] is True, live_check
            assert live_check["hasLiveSkillAnnouncement"] is True, live_check
            assert live_check["carets"] == 0, live_check
            assert live_check["stripBelowDraft"] is True, f"Artifact strip must render below user messages & live draft: {live_check}"
            assert "pricing_compare.csv" in live_check["stripText"], live_check
            page.screenshot(path=str(out_dir / "05-live-interleaved-codex-redbox.png"))

            #    5c) Skill read (`cat .../caveman/SKILL.md`) renders as `已阅读 Caveman 技能` (book icon), followed by bright final streaming prose without caret!
            stream_bus.publish(live_tid, "tool_end", {
                "call_id": "l2",
                "name": "run_shell",
                "kind": "command",
                "cmd": "cat /Users/humengtao/.agents/skills/caveman/SKILL.md",
                "label": "运行命令: cat /Users/humengtao/.agents/skills/caveman/SKILL.md",
                "ok": True,
            })
            stream_bus.publish(live_tid, "text_delta", {"delta": "哈哈，打个招呼也挺好。"})
            page.wait_for_timeout(200)
            final_stream_check = page.evaluate("""() => {
              const draft = document.getElementById('sessionLiveDraft');
              const segs = [...draft.querySelectorAll('.a2ui-prose-seg')];
              const lastSeg = segs[segs.length - 1];
              return {
                caretCount: draft.querySelectorAll('.live-stream-caret').length,
                lastToolRow: [...draft.querySelectorAll('.a2ui-tool-text')].pop()?.innerText.trim() || '',
                finalColor: lastSeg ? getComputedStyle(lastSeg).color : '',
                finalText: lastSeg?.innerText?.trim() || '',
              };
            }""")
            assert final_stream_check["caretCount"] == 0, final_stream_check
            assert final_stream_check["lastToolRow"] == "已阅读 Caveman 技能", final_stream_check
            assert final_stream_check["finalColor"] == "rgb(230, 230, 234)", final_stream_check
            assert "哈哈，打个招呼" in final_stream_check["finalText"], final_stream_check
            page.screenshot(path=str(out_dir / "05b-live-final-no-caret-dark.png"))

            #    5c+) Streaming markdown stability: settled diff card & earlier <li> nodes stay untouched in DOM
            #         while trailing bullet streams, and unclosed link/backtick/bold never flash raw markup!
            stream_stability = page.evaluate("""(tid) => {
              const st = liveTaskStreams.get(tid);
              const baseMd = [
                '```diff',
                '--- a/static/app.css',
                '+++ b/static/app.css',
                '@@ -1,2 +1,2 @@',
                '-.old { width: 16px; }',
                '+.new { width: 20px; }',
                '```',
                '',
                '### 验证与实机状态',
                '- **离线回归**：`node --check static/*.js` 全通。',
                '- **工程记录**：已追加至 [产品工程记录.md:2497-2500](file:///Users/humengtao/Documents/ChatGPT/apliot/docs/产品工程',
              ].join('\\n');
              st.blocks = [{ type: 'text', role: 'final', text: baseMd }];
              st.text = baseMd;
              st.shownLen = baseMd.length;
              st._textClosed = false;
              patchLiveTaskStreamDom(tid);
              const draft = document.getElementById('sessionLiveDraft');
              const diffBefore = draft.querySelector('.md-diff-card');
              const li0Before = draft.querySelector('ul > li');
              const partialText = draft.innerText || '';
              // Advance trailing bullet with closed link + unclosed backtick
              const nextMd = baseMd + '记录.md#L2497-L2500)，本地提交 `8b6aafb';
              st.blocks[0].text = nextMd;
              st.text = nextMd;
              st.shownLen = nextMd.length;
              patchLiveTaskStreamDom(tid);
              const diffAfter = draft.querySelector('.md-diff-card');
              const li0After = draft.querySelector('ul > li');
              const codeInTail = [...draft.querySelectorAll('ul > li:last-child code.md-inline-code')].pop()?.textContent?.trim() || '';
              // Verify _advanceStreamShownLen never slices inside an already-complete [label](url)
              const sampleFull = '见 [产品工程记录.md](file:///Users/humengtao/docs/产品工程记录.md) 完毕';
              const advanced = _advanceStreamShownLen(sampleFull, 0);
              const sliced = sampleFull.slice(0, advanced);
              return {
                hasDiff: Boolean(diffBefore),
                sameDiffCard: diffBefore === diffAfter,
                sameFirstLi: li0Before === li0After,
                rawUrlLeaked: partialText.includes('file:///'),
                codeInTail,
                snappedCompleteLink: sliced.includes(')') || !sliced.includes(']('),
              };
            }""", live_tid)
            assert stream_stability["hasDiff"] and stream_stability["sameDiffCard"], stream_stability
            assert stream_stability["sameFirstLi"], stream_stability
            assert not stream_stability["rawUrlLeaked"], stream_stability
            assert stream_stability["codeInTail"] == "8b6aafb", stream_stability
            assert stream_stability["snappedCompleteLink"], stream_stability

            #    5d) Multi-round task: Round 1's screenshots MUST stay attached to Round 1 in `.turn-history-thread`
            #        ABOVE Round 2's user bubble ("你好你好"), NEVER leaked below Round 2's "Codex 思考中"!
            page.evaluate("async (tid) => { await openSession('task', tid); }", multi_tid)
            page.locator(".session-stream .turn-history-thread .cf-artifact-strip").wait_for()
            page.wait_for_timeout(160)
            multi_check = page.evaluate("""() => {
              const priorStrip = document.querySelector('.session-stream .turn-history-thread .cf-agent.is-prior .cf-artifact-strip');
              const curUser = document.querySelector('.session-stream [data-cf-latest="1"]');
              const allStrips = [...document.querySelectorAll('.session-stream .cf-artifact-strip')];
              const priorStripAboveCurUser = Boolean(
                priorStrip && curUser && (priorStrip.compareDocumentPosition(curUser) & Node.DOCUMENT_POSITION_FOLLOWING)
              );
              return {
                totalStrips: allStrips.length,
                priorHasImgs: priorStrip ? priorStrip.querySelectorAll('img').length : 0,
                bulkyListCount: priorStrip ? priorStrip.querySelectorAll('.cf-art-inline-list').length : 0,
                drawerLinkText: priorStrip?.querySelector('.cf-art-drawer-link')?.innerText?.trim() || '',
                curUserText: curUser?.innerText?.trim() || '',
                priorStripAboveCurUser,
              };
            }""")
            assert multi_check["totalStrips"] == 1, f"Round 1 artifacts leaked into Round 2: {multi_check}"
            assert multi_check["priorHasImgs"] == 2, multi_check
            assert multi_check["bulkyListCount"] == 0, f"Desktop chat stream must NOT render bulky file list box: {multi_check}"
            assert "其余 2 个产物文件" in multi_check["drawerLinkText"], multi_check
            assert "你好你好" in multi_check["curUserText"], multi_check
            assert multi_check["priorStripAboveCurUser"] is True, f"Round 2 message ended up above Round 1 artifacts: {multi_check}"
            page.screenshot(path=str(out_dir / "05c-multiround-artifact-scoped-dark.png"))

            #    5e) Click quiet "其余 2 个产物文件 · 右侧查看 ›" -> opens right drawer to type-grouped Artifacts tab:
            #        2-column image gallery, clean borderless doc/CSV rows, prototype card, and collapsed logs fold!
            page.locator(".session-stream .cf-art-drawer-link").click()
            page.locator("#contextSidePanel:not([hidden]) #ctxSecFiles .ctx-art-img-grid .is-img-card").first.wait_for()
            page.wait_for_timeout(180)
            art_drawer_check = page.evaluate("""() => {
              const sec = document.getElementById('ctxSecFiles');
              const imgCards = sec?.querySelectorAll('.ctx-art-img-grid .is-img-card').length || 0;
              const protoCards = sec?.querySelectorAll('.ctx-art-row.is-proto').length || 0;
              const cleanRows = sec?.querySelectorAll('.ctx-art-row.is-clean').length || 0;
              const logsFold = sec?.querySelector('.ctx-art-logs-fold');
              return {
                imgCards,
                protoCards,
                cleanRows,
                logsFoldExists: Boolean(logsFold),
                logsFoldCollapsed: Boolean(logsFold && !logsFold.open),
              };
            }""")
            assert art_drawer_check["imgCards"] >= 4, art_drawer_check
            assert art_drawer_check["protoCards"] >= 1, art_drawer_check
            assert art_drawer_check["cleanRows"] >= 1, art_drawer_check
            assert art_drawer_check["logsFoldExists"] and art_drawer_check["logsFoldCollapsed"], art_drawer_check
            page.screenshot(path=str(out_dir / "05d-artifacts-drawer-typed-dark.png"))

            # Verify zero-flicker DOM stability: same-task render() MUST keep .session-shell,
            # prior-turn chat <img>, and right-drawer #ctxSecFiles <img> as the exact same DOM nodes,
            # and /api/artifact/<id>/raw image responses MUST send Cache-Control: private, max-age=300!
            stability = page.evaluate("""async () => {
              const shell = document.querySelector('.session-shell');
              const priorImg = document.querySelector('.session-stream .turn-history-thread img');
              const drawerImg = document.querySelector('#ctxSecFiles .ctx-art-img-grid img');
              const imgUrl = drawerImg?.getAttribute('src') || '';
              const resp = imgUrl ? await fetch(imgUrl) : null;
              const cacheCtrl = resp ? (resp.headers.get('cache-control') || '') : '';
              render();
              return {
                sameShell: Boolean(shell && document.querySelector('.session-shell') === shell),
                samePriorImg: Boolean(priorImg && document.querySelector('.session-stream .turn-history-thread img') === priorImg),
                sameDrawerImg: Boolean(drawerImg && document.querySelector('#ctxSecFiles .ctx-art-img-grid img') === drawerImg),
                cacheCtrl,
              };
            }""")
            assert stability["sameShell"] is True, stability
            assert stability["samePriorImg"] is True, f"Prior chat <img> was torn down on render: {stability}"
            assert stability["sameDrawerImg"] is True, f"Right-drawer <img> was torn down on render: {stability}"
            assert "private" in stability["cacheCtrl"] and "max-age=" in stability["cacheCtrl"], stability

            #    5f) Switch to "工作区" (Workspace file tree) -> verify semantic colored file icons + expand `docs/` & `static/` -> preview Markdown + Preview/Raw!
            page.locator('#contextSidePanel [data-ctx-files-tab="workspace"]').click()
            page.locator('#contextSidePanel .ctx-tree-row.is-dir', has_text="docs").wait_for()
            page.locator('#contextSidePanel .ctx-tree-row.is-dir', has_text="docs").click()
            page.locator('#contextSidePanel .ctx-tree-row.is-file', has_text="产品工程记录.md").wait_for()
            page.locator('#contextSidePanel .ctx-tree-row.is-dir', has_text="static").click()
            page.locator('#contextSidePanel .ctx-tree-row.is-file', has_text="views.js").wait_for()
            page.wait_for_timeout(140)
            ico_colors = page.evaluate("""() => {
              const pick = cls => {
                const el = document.querySelector('#contextSidePanel .ft-ico.' + cls);
                return el ? getComputedStyle(el).color : '';
              };
              return {
                md: pick('is-md'),
                js: pick('is-js'),
                py: pick('is-py'),
                html: pick('is-html'),
                css: pick('is-css'),
                img: pick('is-img'),
              };
            }""")
            assert len(set(v for v in ico_colors.values() if v)) >= 5, f"File icons must have distinct semantic colors: {ico_colors}"
            page.screenshot(path=str(out_dir / "05e-workspace-file-tree-colors-dark.png"))

            page.locator('#contextSidePanel .ctx-tree-row.is-file', has_text="产品工程记录.md").click()
            page.locator('#ctxPaneFile .ctx-file-body').wait_for()
            page.wait_for_timeout(150)
            assert "工作区文件树预览就绪" in page.locator('#ctxPaneFile .ctx-file-body').inner_text()
            assert page.locator('#ctxPaneFile [data-ctx-file-mode="raw"]').count() == 1
            page.screenshot(path=str(out_dir / "05f-workspace-file-preview-dark.png"))
            page.locator('#ctxPaneFile [data-ctx-file-mode="raw"]').click()
            page.wait_for_timeout(100)
            assert "# 产品工程记录" in page.locator('#ctxPaneFile pre code').inner_text()
            # Close right panel cleanly before remaining checks
            page.locator('#contextSidePanel [data-cmd="tbrightpanel"]').click()
            page.wait_for_timeout(100)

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
