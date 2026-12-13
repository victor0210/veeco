"""Playwright E2E & visual verification for Vixi Instant Workspace Pulse Kernel & A2UI Micro-Views."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import expect, sync_playwright
from workbench import bot_hub, line_context, providers, secretary_prep
from workbench.server import handler, mutate
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> dict:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    metrics: dict = {}
    with tempfile.TemporaryDirectory(prefix="veeco-vixi-pulse-ui-") as td, patch.dict(os.environ, {
        "APLIOT_AGENT_MODE": "auto",
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
        "CODEX_HOME": td,
    }), patch.object(
        providers,
        "_find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("agy", "antigravity", "codex") else None,
    ), patch("workbench.secretary_pulse.run_cli_light_qa_turn") as model:
        store = Store(td)
        ts = now()
        start_early = (datetime.now() - timedelta(days=14)).strftime("%Y-%m-%d")
        due_soon = (datetime.now() + timedelta(days=3)).strftime("%Y-%m-%d")
        due_later = (datetime.now() + timedelta(days=18)).strftime("%Y-%m-%d")

        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            # Reproduce user screenshot setup: Bot default composer engine bound to CLI agent (`antigravity`)
            bot_hub.update_config(db, {"default_agent": "antigravity"})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("vixi-pulse-ui"), ts + 900))
            for lid, lname in (("veeco", "veeco"), ("vmeg-tkp", "vmeg-tkp"), ("growth", "增长实验")):
                db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", (lid, lname))
                pdir = Path(td) / "projects" / lid
                pdir.mkdir(parents=True, exist_ok=True)
                line_context.save_line_context(db, {"line": lid, "root_path": str(pdir), "name": lname})

            # 1. Risk goal (lagging + blocked milestone)
            mutate(db, "/api/goal/launch", {
                "line": "vmeg-tkp",
                "scope": "org",
                "title": "音视频翻译 V2 商业化上线",
                "start_date": start_early,
                "due": due_soon,
                "launch_first": False,
                "phases": [{"id": "p1", "title": "阶段 1 · 支付与灰度"}],
                "milestones": [
                    {"id": "mr1", "phase_id": "p1", "title": "支付网关回调联调", "owner_type": "agent", "status": "blocked", "progress": 20},
                    {"id": "mr2", "phase_id": "p1", "title": "多语种灰度放量", "owner_type": "agent", "status": "pending", "progress": 0, "deps": ["mr1"]},
                ],
                "request_id": "seed-pulse-risk",
            })

            # 2. In-progress goal
            mutate(db, "/api/goal/launch", {
                "line": "veeco",
                "scope": "org",
                "title": "Veeco v0.3.0 秘书与目标树体验打磨",
                "start_date": start_early,
                "due": due_later,
                "launch_first": False,
                "phases": [{"id": "p1", "title": "阶段 1 · 核心迭代"}],
                "milestones": [
                    {"id": "mp1", "phase_id": "p1", "title": "目标卡片进度条配色优化", "owner_type": "agent", "status": "done", "progress": 100},
                    {"id": "mp2", "phase_id": "p1", "title": "简单问答秒回与微视图联调", "owner_type": "agent", "status": "running", "progress": 50},
                    {"id": "mp3", "phase_id": "p1", "title": "全量多端回归签收", "owner_type": "me", "status": "pending", "progress": 0},
                ],
                "request_id": "seed-pulse-prog",
            })

            # 3. Unstarted (0%) goal
            mutate(db, "/api/goal/launch", {
                "line": "growth",
                "scope": "personal",
                "title": "海外创作者增长渠道冷启动摸底",
                "due": due_later,
                "launch_first": False,
                "phases": [{"id": "p1", "title": "阶段 1 · 摸底"}],
                "milestones": [
                    {"id": "mu1", "phase_id": "p1", "title": "高转化样本池初筛", "owner_type": "agent", "status": "pending", "progress": 0},
                    {"id": "mu2", "phase_id": "p1", "title": "首轮建联转化评估", "owner_type": "me", "status": "pending", "progress": 0},
                ],
                "request_id": "seed-pulse-unstarted",
            })

            # 4. Done goal (should stay collapsed/counted, not cluttering active pulse rows)
            g_done = mutate(db, "/api/goal/launch", {
                "line": "personal",
                "scope": "personal",
                "title": "整理年度技术复盘提纲",
                "launch_first": False,
                "milestones": [{"id": "md1", "title": "完成提纲终稿", "owner_type": "me", "status": "done", "progress": 100}],
                "request_id": "seed-pulse-done",
            })
            mutate(db, "/api/goal/action", {"id": g_done["id"], "action": "complete", "revision": g_done["goal"]["revision"]})

            # Pending verify matter + running matter
            c_ver = create_candidate(db, {
                "line": "personal",
                "title": "调研并体验10个音视频翻译相关的竞品",
                "body": "输出结构化对比结论，完成后等我亲自验收",
                "flow": "research",
            })
            c_run = create_candidate(db, {
                "line": "veeco",
                "title": "美化目标卡片进度条与外部验收入口",
                "body": "UI 细节优化",
                "flow": "build",
            })
            confirm(db, [{"id": c_ver, "version": 1}])
            confirm(db, [{"id": c_run, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts - 40, c_ver))
            db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (c_ver, "竞品调研已完成。", "sha1", ts - 40))
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 10, c_run))

            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}"
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                api_hits: list[str] = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))
                page.on("request", lambda req: api_hits.append(req.url) if "/api/" in req.url else None)

                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "vixi-pulse-ui", "device": "verify-vixi-pulse"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                console_errs.clear()
                page_errs.clear()

                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector("#agentInput", timeout=10000)

                # Verify welcome quick-pulse chips exist & composer is genuinely bound to CLI agent `antigravity`
                expect(page.locator(".bot-pulse-chip")).to_have_count(3)
                active_bot_agent = page.evaluate("() => resolveBotComposerExec().agent")
                assert active_bot_agent == "antigravity", f"Expected composer bound to antigravity, got {active_bot_agent!r}"
                initial_task_count = page.evaluate("() => (data?.tasks || []).length")

                def submit_turn(text, *decisions, button=None):
                    model.reset_mock()
                    model.side_effect = [
                        (d if isinstance(d, str) else json.dumps(d), "cli-light:antigravity", "demo")
                        for d in decisions
                    ]
                    api_hits.clear()
                    if button is None:
                        page.fill("#agentInput", text)
                    with page.expect_response(lambda res: res.url.endswith("/api/agent/chat"), timeout=6000) as response:
                        if button is None:
                            page.press("#agentInput", "Enter")
                        else:
                            button.click()
                    assert response.value.ok, response.value.status
                    page.wait_for_function("() => !isChatSending", timeout=5000)
                    assert model.call_count == len(decisions), (text, model.call_count)
                    context = json.loads(model.call_args_list[0].kwargs["user_text"])
                    assert context["当前消息"] == text
                    if isinstance(decisions[0], dict) and decisions[0].get("intent") in ("select", "execute"):
                        check = json.loads(model.call_args_list[1].kwargs["user_text"])
                        assert check["阶段"] == "独立复核" and check["当前消息"] == text
                        assert "只读结果" not in check and "仅供参考的经验" not in check
                    if button is None:
                        assert not context.get("快捷操作")
                    else:
                        assert context["快捷操作"] == "pulse"
                    assert not any("/api/candidate" in u or "/api/line/route-preview" in u for u in api_hits)
                    return response.value.json()["assistant_message"]

                # A shortcut carries a hint and preserves the user's unsent draft.
                button = page.locator('.bot-pulse-chip[data-workspace-action="pulse"]')
                button_text = button.get_attribute("data-pulse")
                page.fill("#agentInput", "还没发出的文字")
                t0 = time.perf_counter()
                composite = {"intent": "workspace", "slots": ["goals", "today"]}
                submit_turn(button_text, composite, button=button)
                expect(page.locator("#agentInput")).to_have_value("还没发出的文字")
                page.wait_for_selector(".a2ui-goal-pulse", timeout=5000)
                page.wait_for_selector(".a2ui-today-agenda", timeout=5000)
                ui_roundtrip_ms = round((time.perf_counter() - t0) * 1000.0, 1)
                metrics["composite_pulse_ui_ms"] = ui_roundtrip_ms

                # Hard assertions: ZERO project route-preview, ZERO candidate/task creation!
                assert not any("/api/line/route-preview" in u for u in api_hits), f"Unexpected route-preview hit: {api_hits}"
                assert not any("/api/candidate" in u for u in api_hits), f"Unexpected candidate creation hit: {api_hits}"
                assert ui_roundtrip_ms < 1500, f"Expected sub-second pulse UI render, got {ui_roundtrip_ms}ms"
                after_task_count = page.evaluate("() => (data?.tasks || []).length")
                assert after_task_count == initial_task_count, "Pulse query must not create background tasks"

                # Verify priority ordering in Goal Pulse card: risk -> in_progress -> not_started
                row_classes = page.evaluate(
                    "() => [...document.querySelectorAll('.a2ui-goal-pulse .a2ui-gp-row')].map(el => el.className)"
                )
                assert len(row_classes) == 3, f"Expected 3 active goal rows, got {row_classes}"
                assert "is-risk" in row_classes[0], row_classes
                assert "is-in_progress" in row_classes[1], row_classes
                assert "is-not_started" in row_classes[2], row_classes
                expect(page.locator('.a2ui-goal-pulse [data-cmd="botgoalnodelaunch"]')).to_have_count(1)

                # Verify CSP-safe dynamic progress bar widths applied via JS DOM API (not zero width on active goals)
                prog_width = page.evaluate(
                    "() => document.querySelector('.a2ui-goal-pulse .a2ui-gp-row.is-in_progress .a2ui-gp-fill')?.style?.width || ''"
                )
                assert prog_width and prog_width != "0%", f"Expected non-zero progress fill width, got {prog_width!r}"

                # 2. Submit natural-language project radar query to verify `veeco.project_radar` micro-view card
                page.wait_for_function("() => !isChatSending", timeout=5000)
                t1 = time.perf_counter()
                submit_turn("看看各个项目什么情况，尤其是未开始和进行中的项目和风险",
                            {"intent": "workspace", "slots": ["projects"]})
                page.wait_for_selector(".a2ui-project-radar", timeout=5000)
                metrics["project_radar_ui_ms"] = round((time.perf_counter() - t1) * 1000.0, 1)
                expect(page.locator(".a2ui-project-radar .a2ui-pr-row")).to_have_count(4)

                # Scroll to show both composite cards & project radar cleanly for Light mode screenshot
                page.evaluate("() => { const s = document.querySelector('.bot-v4-stream-scroll'); if (s) s.scrollTop = 0; }")
                page.wait_for_timeout(180)
                if out_dir:
                    page.screenshot(path=str(out_dir / "vixi-pulse-light.png"))

                # 2b. Verify colloquial noun-omitted introspection AND pure conversational `light_qa` while CLI engine (`antigravity`) is bound!
                page.wait_for_function("() => !isChatSending", timeout=5000)
                api_hits.clear()
                t_col = time.perf_counter()
                submit_turn("目前有什么风险或者卡点？", composite)
                page.wait_for_function("() => document.querySelectorAll('.a2ui-goal-pulse').length >= 2", timeout=5000)
                metrics["colloquial_risk_ui_ms"] = round((time.perf_counter() - t_col) * 1000.0, 1)
                assert not any("/api/line/route-preview" in u for u in api_hits), f"Colloquial risk query hit route-preview: {api_hits}"
                assert not any("/api/candidate" in u for u in api_hits), f"Colloquial risk query created candidate: {api_hits}"

                page.wait_for_function("() => !isChatSending", timeout=5000)
                api_hits.clear()
                t_lqa = time.perf_counter()
                submit_turn("解释一下什么是 MCP 协议？", "MCP 协议可连接助手与外部工具。")
                page.wait_for_selector('.bot-lqa-escalate-row [data-cmd="botpulseescalate"]', timeout=5000)
                metrics["light_qa_ui_ms"] = round((time.perf_counter() - t_lqa) * 1000.0, 1)
                assert not any("/api/line/route-preview" in u for u in api_hits), f"Light QA query hit route-preview: {api_hits}"
                assert not any("/api/candidate" in u for u in api_hits), f"Light QA query created candidate: {api_hits}"

                page.wait_for_function("() => !isChatSending", timeout=5000)
                api_hits.clear()
                submit_turn("帮我润色一下这句话：下周二发版", "我们计划下周二发布新版本。")
                page.wait_for_function("() => document.querySelectorAll('.bot-lqa-escalate-row').length >= 2", timeout=5000)
                page.wait_for_function("() => !isChatSending", timeout=5000)
                assert not any("/api/line/route-preview" in u for u in api_hits), f"Polish Light QA query hit route-preview: {api_hits}"
                assert not any("/api/candidate" in u for u in api_hits), f"Polish Light QA query created candidate: {api_hits}"
                assert page.evaluate("() => (data?.tasks || []).length") == initial_task_count, "Light QA must never spawn background tasks"
                for question in ("什么是重构？", "先别创建任务，只想听听你的看法。", "刚才第二点展开说说",
                                 button_text, "/today", "/goal 解释这条指令", "/schedule 只讨论定时安排"):
                    reply = submit_turn(question, {"intent": "chat", "answer": "仅讨论这条消息。"})
                    assert reply["content"] == "仅讨论这条消息。" and not reply["cards"]
                    with store.read() as db:
                        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == initial_task_count
                page.evaluate("() => { const s = document.querySelector('.bot-v4-stream-scroll'); if (s) s.scrollTop = s.scrollHeight; }")
                page.wait_for_timeout(150)
                if out_dir:
                    page.screenshot(path=str(out_dir / "vixi-light-qa.png"))
                page.evaluate("() => { const s = document.querySelector('.bot-v4-stream-scroll'); if (s) s.scrollTop = 0; }")
                page.wait_for_timeout(120)

                # 3. Verify stream/composer horizontal alignment (`<= 1.5px`) & zero bare <select>
                layout_chk = page.evaluate("""() => {
                    const inner = document.querySelector('.bot-v4-stream-inner');
                    const comp = document.querySelector('.bot-v4-composer-dock .composer-inner');
                    const bareSelects = [...document.querySelectorAll('select')].filter(s => {
                      const st = getComputedStyle(s);
                      return !s.classList.contains('sr-only') && st.display !== 'none' && st.visibility !== 'hidden' && s.offsetWidth > 2;
                    });
                    const r1 = inner ? inner.getBoundingClientRect() : null;
                    const r2 = comp ? comp.getBoundingClientRect() : null;
                    return {
                      bareSelectCount: bareSelects.length,
                      overflowPx: document.documentElement.scrollWidth - window.innerWidth,
                      leftDelta: (r1 && r2) ? Math.abs(r1.left - r2.left) : 0,
                      rightDelta: (r1 && r2) ? Math.abs(r1.right - r2.right) : 0,
                    };
                }""")
                assert layout_chk["bareSelectCount"] == 0, layout_chk
                assert layout_chk["overflowPx"] <= 1, layout_chk
                assert layout_chk["leftDelta"] <= 1.5 and layout_chk["rightDelta"] <= 1.5, layout_chk
                metrics["desktop_alignment_delta_px"] = max(layout_chk["leftDelta"], layout_chk["rightDelta"])

                # 4. Switch to Dark mode -> check primary button hover contrast & capture Dark screenshot
                page.evaluate("() => { applyTheme('dark'); }")
                page.wait_for_timeout(180)
                primary_btn = page.locator(".a2ui-pv-btn.is-primary").first
                primary_btn.hover()
                page.wait_for_timeout(80)
                btn_colors = primary_btn.evaluate("el => { const cs = getComputedStyle(el); return { bg: cs.backgroundColor, fg: cs.color }; }")
                assert btn_colors["bg"] != btn_colors["fg"], f"Broken dark hover contrast: {btn_colors}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "vixi-pulse-dark.png"))

                # 5. Test 1-click inline `验收通过` action right inside `veeco.today_agenda` (Pattern 12 HITL)
                verify_btn = page.locator('.a2ui-today-agenda [data-cmd="botmatteract"][data-action="accept"]').first
                expect(verify_btn).to_be_visible()
                verify_btn.click()
                page.wait_for_timeout(350)

                # 6. Mobile `390x844` viewport verification (including inner card right-edge clipping guard)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(220)
                mob_chk = page.evaluate("""() => {
                    const card = document.querySelector('.a2ui-goal-pulse');
                    const main = document.querySelector('.bot-v4-main');
                    const cr = card ? card.getBoundingClientRect() : null;
                    const mr = main ? main.getBoundingClientRect() : null;
                    return {
                      overflowPx: document.documentElement.scrollWidth - window.innerWidth,
                      cardClipPx: (cr && mr) ? Math.max(0, cr.right - mr.right) : 0,
                    };
                }""")
                assert mob_chk["overflowPx"] <= 1, f"Mobile horizontal overflow: {mob_chk}"
                assert mob_chk["cardClipPx"] <= 1.5, f"Mobile inner card clipped: {mob_chk}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "vixi-pulse-mobile.png"))

                running = submit_turn("现在有什么任务在进行中", {"intent": "workspace", "slots": ["running"]})
                assert running["cards"][0]["props"]["id"] == c_run
                assert "1 项正在执行" in running["content"]
                demo = Path(td) / "projects" / "veeco" / "messages.js"
                demo.write_text("function renderMessage(text) { return markdown(text) }")
                question = submit_turn("这些信息渲染有什么组件吗？纯文本吗？样式规范有吗？",
                                       {"intent": "inspect", "project": "Veeco", "relation": "new"})
                assert question["cards"][0]["kind"] == "inspect_project"
                reply = submit_turn("是的", {"intent": "select", "project": "veeco", "request": "是的"},
                                    {"intent": "select", "project": "veeco", "request": "是的", "choice": 1},
                                    {"intent": "chat", "answer": "消息正文用 Markdown 渲染，入口在 messages.js 第 1 行。"})
                context = json.loads(model.call_args.kwargs["user_text"])
                assert context["项目"] == "veeco" and "样式规范" in context["当前消息"]
                assert "messages.js:1" in str(context["只读结果"])
                assert not reply["cards"]
                expect(page.get_by_text("消息正文用 Markdown 渲染", exact=False).last).to_be_visible()
                if out_dir:
                    page.wait_for_timeout(250)
                    page.screenshot(path=str(out_dir / "vixi-inspect-mobile.png"))
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_timeout(300)
                if out_dir:
                    page.screenshot(path=str(out_dir / "vixi-inspect-desktop.png"))

                # Resolve the execution model only after the project is known.
                from workbench import composer_models
                with store.tx() as db:
                    composer_models.save_project(db, "veeco", "execute", {
                        "agent": "codex", "params": {"model": "project-model"},
                    })
                request = "请修复登录入口"
                reply = submit_turn(request, {"intent": "execute", "request": request,
                                              "summary": "修复登录入口", "constraints": []},
                                    {"intent": "execute", "request": request})
                assert reply["cards"][0]["kind"] == "draft_project", reply
                selection = {"intent": "select", "project": "veeco", "request": "veeco"}
                reply = submit_turn("veeco", selection, selection)
                assert reply["cards"][0]["kind"] == "candidate", reply
                with store.read() as db:
                    draft = db.execute("SELECT line,status,body FROM candidates WHERE id=?", (reply["cards"][0]["id"],)).fetchone()
                    assert draft["line"] == "veeco" and draft["status"] == "pending"
                    assert "请修复登录入口" in draft["body"]
                    saved = db.execute("SELECT value FROM meta WHERE key=?",
                                       ("task_params:" + reply["cards"][0]["id"],)).fetchone()
                    assert saved and json.loads(saved[0])["model"] == "project-model"
                    assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == initial_task_count

                assert not console_errs, f"Console errors: {console_errs}"
                assert not page_errs, f"Page errors: {page_errs}"
                browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
    return metrics


if __name__ == "__main__":
    target = Path(os.environ["APLIOT_UI_SCREENSHOTS"]) if os.environ.get("APLIOT_UI_SCREENSHOTS") else None
    res = run_verify(target)
    print("VERIFY_VIXI_PULSE_UI_OK", json.dumps(res, ensure_ascii=False))
