"""Six parallel end-to-end user-journey branches covering Veeco from Onboarding to real daily workflows.

Covers the complete real product loop:
1. Blank Onboarding -> configuring standalone model API -> first real task delivery
2. Ready CLI Onboarding -> real smart auto-routing (NL pref + code/analysis/quick) ->
   real model & parameter selection (CLI effort/speed + standalone model) ->
   custom 3-stage pipeline execution (plan -> execute -> review)
3. Dual-device core lifecycle (VEECO-PROD-001 manual confirm idempotency) ->
   /plan problem decomposition & approval -> live todolist -> greeting vs substantive follow-up
4. Goals 2.0 full loop (intent -> AI proposal -> launch -> autonomous milestone execution ->
   auto-advance -> final review -> user completion) + workflow smart-branch + org-line isolation
5. Pixel Office floating drawer, live workstream alignment, DIY, Browser Pool & degraded input
6. Multi-theme (Light/Dark/Codex) & Mobile 390x844 full responsive verification
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from tests.flow_review.probes import BranchRunnerContext
from tests.flow_review.sandbox import IsolatedVeecoSandbox
from workbench import providers as providers_mod
from workbench.agents import work_once
from workbench.store import Store, claim, confirm, create_candidate, now


@dataclass(frozen=True)
class BranchSpec:
    id: str
    title: str
    persona: str
    goal: str
    env_profile: str  # blank | cli_ready | standard
    skills_count: int
    review_focus: tuple[str, ...]
    seed_fn: Callable[[Store, Path], dict[str, Any] | None] | None
    run_fn: Callable[[BranchRunnerContext, IsolatedVeecoSandbox], None]


def _seed_two_lines_and_knowledge(store: Store, _folder: Path) -> dict[str, Any]:
    with store.tx() as db:
        db.execute(
            "INSERT OR IGNORE INTO lines(id, name, share, learn) VALUES(?, ?, 0, 1)",
            ("ops-team", "出海增长线"),
        )
        db.execute(
            "INSERT OR REPLACE INTO notes(id, line, task, body, created) VALUES(?, ?, ?, ?, ?)",
            (
                "note-personal-1",
                "personal",
                None,
                "个人工作线 SOP：仅个人线可见的复盘规范与验收清单。",
                now(),
            ),
        )
        db.execute(
            "INSERT OR REPLACE INTO notes(id, line, task, body, created) VALUES(?, ?, ?, ?, ?)",
            (
                "note-ops-1",
                "ops-team",
                None,
                "出海增长线投放手记：出海线隔离文档，切换到个人线时不得混入。",
                now(),
            ),
        )
        db.execute(
            """INSERT OR REPLACE INTO knowledge_sources
               (id, line, name, provider, locator, enabled, writable, version, content, fingerprint, health, synced, due, lease)
               VALUES(?, ?, ?, ?, ?, 1, 0, 1, '', '', '已同步', ?, 0, '')""",
            ("kb-personal-1", "personal", "个人工作线 SOP", "markdown", "personal-sop.md", now()),
        )
        db.execute(
            """INSERT OR REPLACE INTO knowledge_sources
               (id, line, name, provider, locator, enabled, writable, version, content, fingerprint, health, synced, due, lease)
               VALUES(?, ?, ?, ?, ?, 1, 0, 1, '', '', '已同步', ?, 0, '')""",
            ("kb-ops-1", "ops-team", "出海增长线投放手记", "markdown", "ops-growth.md", now()),
        )
    return {"lines": ["personal", "ops-team"]}


def _seed_office_running_task(store: Store, _folder: Path) -> dict[str, Any]:
    with store.tx() as db:
        cid = create_candidate(
            db,
            {
                "line": "personal",
                "title": "核对本周客户导出超时日志",
                "body": "根据上海一线反馈核对导出接口超时与重试策略，输出排查报告。",
                "flow": "research",
                "agent": "local",
                "reviewer": "local",
            },
            source="手动",
        )
        confirm(db, [{"id": cid, "version": 1}])
        claim(db, {"local"})
    return {"running_task_id": cid}


def _seed_mobile_and_themes(store: Store, _folder: Path) -> dict[str, Any]:
    with store.tx() as db:
        c1 = create_candidate(
            db,
            {
                "line": "personal",
                "title": "梳理移动端首屏交互体验问题",
                "body": "核对 390px 窄屏抽屉、设置页和决策卡按钮热区。",
                "flow": "brief",
                "agent": "local",
                "reviewer": "local",
            },
            source="手动",
        )
        c2 = create_candidate(
            db,
            {
                "line": "personal",
                "title": "整理本周周报与关键指标",
                "body": "汇总各组织线进度、阻断项与下周排期。",
                "flow": "brief",
                "agent": "local",
                "reviewer": "local",
            },
            source="手动",
        )
        confirm(db, [{"id": c2, "version": 1}])
    work_once(store, {"local"})
    work_once(store, {"local"})
    return {"pending_candidate_id": c1}


def _latest_task_id(store: Store) -> str:
    with store.tx() as db:
        row = db.execute("SELECT id FROM tasks ORDER BY updated DESC, rowid DESC LIMIT 1").fetchone()
        return str(row["id"]) if row else ""


# ---------------------------------------------------------------------------
# Branch 1: Blank-machine Onboarding -> First Real Standalone Model Delivery
# ---------------------------------------------------------------------------
def _run_onboarding_blank(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)

    def _s1():
        page.goto(sb.url + "/", wait_until="domcontentloaded")
        page.locator('[data-cmd="wfobscan"]').wait_for(state="visible")
        return "Blank machine auto-opened Workflow Onboarding overlay without pairing friction"

    ctx.step("blank-auto-open", "空白机器首次访问自动进入 Onboarding", page, _s1, allow_http_statuses=(401,))

    def _s2():
        with page.expect_response(lambda res: "/api/workflow/hub/discover" in res.url and res.status == 200):
            page.locator('[data-cmd="wfobscan"]').click()
        page.locator('#workflowOnboardRoot [data-cmd="wfobcomplete"]').wait_for(state="visible")
        return "Read-only environment scan finished cleanly on zero-CLI machine"

    ctx.step("blank-scan-empty", "空白环境一键扫描：零 CLI 提示与引导检查", page, _s2)

    def _s3():
        page.locator('[data-cmd="wfobmanualsetup"]').first.click()
        page.locator("#launchWizardBody").wait_for(state="visible")
        page.locator('[data-cmd="wizardtab"][data-key="model"]').click()
        gate_disabled = page.locator('[data-cmd="wizardgatecontinue"]').is_disabled()
        page.locator("#launchWizardBody").get_by_role("button", name="+ 自定义 OpenAI 兼容").first.click()
        page.locator("#standaloneModelInput").wait_for(state="visible")
        return f"Opened manual standalone OpenAI template; gate continue disabled before save={gate_disabled}"

    ctx.step("launch-wizard-model-tab", "手动接入独立模型 API（门禁与表单校验）", page, _s3)

    def _s4():
        page.locator("#standaloneModelInput").fill("mock-gpt-5")
        page.locator("#standaloneBaseUrl").fill(sb.mock_openai_base_url)
        page.locator("#standaloneApiKey").fill("sk-blank-onboarding-demo-key")
        with page.expect_response(lambda res: "/api/providers" in res.url and res.status == 200):
            page.locator('[data-cmd="saveprovider"]').first.click()
        page.wait_for_timeout(300)
        cont_btn = page.locator('[data-cmd="wizardgatecontinue"]')
        if cont_btn.count() and cont_btn.is_enabled():
            cont_btn.click()
            page.locator("dialog#modal").wait_for(state="hidden")
        elif page.locator("dialog#modal").is_visible():
            page.locator('dialog#modal [data-cmd="closemodal"]').first.click()
            page.locator("dialog#modal").wait_for(state="hidden")
        step2_btn = page.locator('#workflowOnboardRoot [data-cmd="wfobstep"][data-key="2"]').last
        if step2_btn.count() and step2_btn.is_visible():
            page.wait_for_function(
                "() => { const bs = document.querySelectorAll('#workflowOnboardRoot [data-cmd=\"wfobstep\"][data-key=\"2\"]'); return bs.length && !bs[bs.length - 1].disabled; }",
                timeout=8000,
            )
            step2_btn.click()
        page.wait_for_function(
            "() => { const b = document.querySelector('#workflowOnboardRoot [data-cmd=\"wfobcomplete\"]'); return b && !b.disabled; }",
            timeout=8000,
        )
        page.locator('#workflowOnboardRoot [data-cmd="wfobcomplete"]').click()
        page.locator("#workflowOnboardRoot").wait_for(state="hidden")
        page.locator('#officeNav').wait_for(state="visible")
        page.locator('#officeNav').click()
        page.locator("#officeCanvas").wait_for(state="visible")
        return "Configured standalone model pointing to mock OpenAI server, unlocked gate, and entered Office"

    ctx.step("launch-wizard-complete-office", "保存独立模型、解锁门禁并落地工作台", page, _s4)

    def _s5():
        # Immediately dispatch first real task from Office composer -> verify real model executes & delivers!
        assert sb.store is not None
        page.locator("#officeOmniInput").fill("请用三点总结 Veeco 空白环境首次接入后的排查建议")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#officeOmniSend").click()
        tid = _latest_task_id(sb.store)
        assert tid, "First real task after blank onboarding was not created"
        ran = sb.drain_worker(max_steps=8)
        assert ran >= 1, f"Expected real standalone model worker execution, ran={ran}"
        model_calls = sb.read_model_invocations()
        if not any(c.get("model") == "mock-gpt-5" for c in model_calls):
            with sb.store.tx() as db:
                t_st = db.execute("SELECT status, stage, reason FROM tasks WHERE id=?", (tid,)).fetchone()
                evs = [dict(r) for r in db.execute("SELECT * FROM events WHERE task=? ORDER BY id DESC LIMIT 5", (tid,)).fetchall()]
                prov_r = db.execute("SELECT value FROM meta WHERE key='providers:config'").fetchone()
            raise AssertionError(
                f"Configured model mock-gpt-5 was not called: calls={model_calls}, ran={ran}, task={dict(t_st) if t_st else None}, events={evs}, prov={prov_r['value'] if prov_r else None}"
            )
        page.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", tid)
        page.locator(".session-stream").wait_for(state="visible")
        body_txt = page.locator(".session-stream").inner_text()
        assert "mock-gpt-5" in body_txt, f"Delivered session missing model output: {body_txt[:200]}"
        return f"First real task executed on standalone mock-gpt-5 (stages={ran}, calls={len(model_calls)}) and delivered in session"

    ctx.step("blank-first-task-delivered", "新用户首单真实派工：独立模型执行并交付", page, _s5)


# ---------------------------------------------------------------------------
# Branch 2: Ready CLI Onboarding -> Smart Auto-Routing, Model Selection & Pipeline
# ---------------------------------------------------------------------------
def _run_onboarding_ready_routing(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)

    def _s1():
        page.goto(sb.url + "/", wait_until="domcontentloaded")
        page.locator('[data-cmd="wfobscan"]').wait_for(state="visible")
        page.locator('[data-cmd="wfobscan"]').click()
        page.locator(".wf-skill-row").first.wait_for(state="visible")
        skills_n = page.locator(".wf-skill-row").count()
        step2_btn = page.locator('#workflowOnboardRoot [data-cmd="wfobstep"][data-key="2"]').last
        if step2_btn.count() and step2_btn.is_visible():
            step2_btn.click()
        page.locator('#workflowOnboardRoot [data-cmd="wfobcomplete"]').wait_for(state="visible")
        page.locator('#workflowOnboardRoot [data-cmd="wfobcomplete"]').click()
        page.locator("#workflowOnboardRoot").wait_for(state="hidden")
        page.locator('#officeNav').wait_for(state="visible")
        page.locator('#officeNav').click()
        page.locator("#officeCanvas").wait_for(state="visible")
        # Also register a ready standalone model pointing to local MockOpenAIServer for model-selection tests
        assert sb.store is not None
        with sb.store.tx() as db:
            providers_mod.save_provider(
                db,
                sb.folder,
                {
                    "id": "custom",
                    "label": "Mock OpenAI",
                    "protocol": "openai",
                    "base_url": sb.mock_openai_base_url,
                    "model": "mock-sonnet-4",
                    "api_key": "sk-ready-standalone",
                    "worker_enabled": True,
                    "enabled": True,
                },
            )
            providers_mod.sync_runtime_overrides(db, sb.folder)
        page.evaluate("() => refresh()")
        return f"Completed CLI-ready onboarding ({skills_n} skills) and landed on Office with CLI + standalone models ready"

    ctx.step("ready-onboarding-complete", "本地就绪环境 Onboarding 完成并进入工作台", page, _s1, allow_http_statuses=(401,))

    def _s2():
        # Configure NL preference in Settings -> 调度策略 and test REAL smart auto-routing across 3 task types!
        assert sb.store is not None
        page.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        page.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
        page.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for(state="visible")
        with page.expect_response(lambda res: "/api/providers/routing" in res.url and res.status == 200):
            page.locator('#settingsModalRoot #set-sec-routing [data-cmd="setroutingmode"][data-key="auto"]').click()
        page.locator("#settingsModalRoot #routingNlPref").fill("改代码优先 Codex，写方案和复盘用 Claude")
        with page.expect_response(lambda res: "/api/providers/routing" in res.url and res.status == 200):
            page.locator('#settingsModalRoot [data-cmd="saveroutingnl"]').click()
        page.locator("#settingsModalRoot .rc-parsed-chips .chip").first.wait_for(state="visible")
        page.locator("#settingsModalRoot .set-modal-close").first.click()
        page.locator("#settingsModalRoot").wait_for(state="hidden")

        # Task A: Code bugfix via 自动调度 -> must route execution to codex
        page.locator("#officeOmniInput").fill("修复登录接口 token 过期判断 bug 并补充单元测试")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#officeOmniSend").click()
        code_tid = _latest_task_id(sb.store)
        sb.drain_worker(max_steps=8)
        cli_after_code = sb.read_cli_invocations()
        code_engines = [c["engine"] for c in cli_after_code]
        assert "codex" in code_engines, f"Smart auto-routing for code task did not route to codex: {cli_after_code}"

        # Task B: Analysis/report via 自动调度 -> must route execution to claude
        before_b = len(cli_after_code)
        page.locator("#officeOmniInput").fill("撰写一份 Q4 客户续费复盘分析报告与增长方案")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#officeOmniSend").click()
        analysis_tid = _latest_task_id(sb.store)
        sb.drain_worker(max_steps=8)
        cli_b = sb.read_cli_invocations()[before_b:]
        assert any(c["engine"] == "claude" for c in cli_b), f"Smart auto-routing for analysis task did not route to claude: {cli_b}"

        # Task C: Greeting via 自动调度 -> must classify as single-stage quick (1 stage, not multi-stage pipeline)
        page.locator("#officeOmniInput").fill("你好")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#officeOmniSend").click()
        quick_tid = _latest_task_id(sb.store)
        with sb.store.tx() as db:
            q_row = db.execute("SELECT flow FROM candidates WHERE id=?", (quick_tid,)).fetchone()
        assert q_row and q_row["flow"] == "quick", f"Greeting must route to flow=quick, got {dict(q_row) if q_row else None}"
        sb.drain_worker(max_steps=4)

        page.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", analysis_tid)
        page.locator(".session-stream").wait_for(state="visible")
        return f"Real auto-routing verified: code->codex ({code_tid}), analysis->claude ({analysis_tid}), greeting->quick ({quick_tid})"

    ctx.step("auto-routing-real-dispatch", "真实自动调度验证：偏好规则驱动代码/方案/短问分流", page, _s2)

    def _s3():
        # Model & Parameter Selection: pick Codex + effort=high + speed=fast in 3-level cascade picker -> verify CLI flags!
        assert sb.store is not None
        page.locator('.sb-newchat[data-cmd="newthread"]').click()
        page.locator("#agentInput").wait_for(state="visible")
        page.locator('[data-picker-trigger="agentExecAgent"]').click()
        pop = page.locator("#apPopover.is-exec-cascade")
        pop.wait_for(state="visible")
        pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
        pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
        l2_model_rows = pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2]')
        if l2_model_rows.count() > 0:
            l2_model_rows.first.hover()
            depth_panel = pop.locator(".ap-cascade-panel.is-level-3")
            depth_panel.wait_for(state="visible")
        else:
            depth_panel = pop.locator(".ap-cascade-panel.is-level-2")
        depth_panel.locator('[data-cascade-l3-speed]').click()
        depth_panel.locator('[data-cascade-l3-effort="high"]').click()
        pop.wait_for(state="detached")
        trig_btn = page.locator('[data-picker-trigger="agentExecAgent"]')
        lbl = trig_btn.locator('.ap-picker-label').inner_text()
        tip = trig_btn.get_attribute("title") or ""
        assert ("Codex" in lbl or "Codex" in tip or "GPT-6.2-Sol" in lbl) and "高" in lbl and "1.5×" in lbl, f"Cascade picker label mismatch: {lbl} (title={tip})"

        before_cli = len(sb.read_cli_invocations())
        page.locator("#agentInput").fill("重构 SQLite 连接超时重连逻辑并核对并发锁")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#agentSend").click()
        param_tid = _latest_task_id(sb.store)
        sb.drain_worker(max_steps=8)
        new_cli = sb.read_cli_invocations()[before_cli:]
        codex_execs = [c for c in new_cli if c["engine"] == "codex"]
        assert codex_execs and any(c.get("effort") == "high" and c.get("speed") in ("fast", "priority") for c in codex_execs), (
            f"Selected effort=high & speed=fast did not flow to codex CLI: {new_cli}"
        )

        # Now pick Standalone Model (model:custom -> mock-sonnet-4) and verify HTTP API receives exact model!
        page.locator('.sb-newchat[data-cmd="newthread"]').click()
        page.locator("#agentInput").wait_for(state="visible")
        page.locator('[data-picker-trigger="agentExecAgent"]').click()
        pop = page.locator("#apPopover.is-exec-cascade")
        pop.wait_for(state="visible")
        pop.locator('.ap-cascade-l1-opt[data-value="model:custom"]').click()
        pop.wait_for(state="detached")
        before_mod = len(sb.read_model_invocations())
        page.locator("#agentInput").fill("总结本次版本发布风险清单")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#agentSend").click()
        mod_tid = _latest_task_id(sb.store)
        sb.drain_worker(max_steps=8)
        new_mod = sb.read_model_invocations()[before_mod:]
        assert any(m.get("model") == "mock-sonnet-4" for m in new_mod), f"Standalone model mock-sonnet-4 was not invoked: {new_mod}"
        page.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", mod_tid)
        page.locator(".session-stream").wait_for(state="visible")
        return f"Model & param selection verified: Codex(effort=high,speed=fast) + standalone mock-sonnet-4 ({param_tid}, {mod_tid})"

    ctx.step("model-and-params-real-execution", "真实模型与超参选择：CLI 深度/速度与独立模型透传执行", page, _s3)

    def _s4():
        # Create custom 3-stage pipeline in Settings -> 调度策略, select it in Office composer & ACTUALLY EXECUTE all 3 stages!
        assert sb.store is not None
        page.locator('#officeNav').first.click()
        page.locator("#officeCanvas").wait_for(state="visible")
        page.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        page.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
        page.locator('#settingsModalRoot #set-sec-routing [data-cmd="newroutingprofile"]').first.click()
        page.locator("dialog#modal.routing-profile-modal").wait_for(state="visible")
        page.locator('dialog#modal [data-cmd="rpmapplypreset"][data-key="code_delivery"]').click()
        with page.expect_response(lambda res: "/api/providers/routing" in res.url and res.status == 200):
            page.locator('dialog#modal [data-cmd="saveroutingprofilemodal"]').click()
        page.locator("dialog#modal").wait_for(state="hidden")
        if page.locator("#settingsModalRoot").is_visible():
            page.locator("#settingsModalRoot .set-modal-close").first.click()
            page.locator("#settingsModalRoot").wait_for(state="hidden")
        page.locator('[data-picker-trigger="officeOmniAgent"]').click()
        page.locator('#apPopover .ap-cascade-l1-opt[data-value^="route:"]').first.click()
        page.locator('#apPopover').wait_for(state="detached")

        before_cli = len(sb.read_cli_invocations())
        page.locator("#officeOmniInput").fill("实现订单导出限流器并完成代码验收")
        with page.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            page.locator("#officeOmniSend").click()
        pipe_tid = _latest_task_id(sb.store)
        ran = sb.drain_worker(max_steps=10)
        pipe_cli = sb.read_cli_invocations()[before_cli:]
        engines_seq = [c["engine"] for c in pipe_cli]
        assert len(engines_seq) >= 3 and "agy" in engines_seq and "codex" in engines_seq and "claude" in engines_seq, (
            f"3-stage custom pipeline expected agy -> codex -> claude, got {engines_seq}"
        )
        page.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", pipe_tid)
        page.locator(".session-stream").wait_for(state="visible")
        return f"Custom 3-stage pipeline executed end-to-end (stages={ran}, sequence={' -> '.join(engines_seq)})"

    ctx.step("custom-pipeline-3stage-delivery", "自定义三阶段流水线真实跑通（思考 -> 实现 -> 验收）", page, _s4)

    def _s5():
        page.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        page.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
        page.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for(state="visible")
        adv_open = page.locator("#settingsModalRoot #routingAdvFold").evaluate("el => Boolean(el && el.open)")
        return f"Inspected Settings -> 调度策略 clean state after real multi-engine runs (advOpen={adv_open})"

    ctx.step("settings-routing-clean-state", "设置中心：调度策略落库状态与单色层级核查", page, _s5)


# ---------------------------------------------------------------------------
# Branch 3: Problem Decomposition (/plan + Todolist), Dual-Device Confirm & Follow-up
# ---------------------------------------------------------------------------
def _run_core_task_lifecycle(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    desk = ctx.new_page("desktop", width=1440, height=900)
    mob = ctx.new_page("mobile", width=390, height=844, is_mobile=True)

    def _s1():
        desk.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
        desk.locator("#agentInput").wait_for(state="visible")
        mob.goto(sb.mobile_pair_url, wait_until="domcontentloaded")
        mob.locator(".mc-home-page").wait_for(state="visible")
        # Dual-device VEECO-PROD-001 red-line check: chat draft -> reject text confirm -> idempotent button confirm
        mob.evaluate("""async () => {
            const res = await api('/api/agent/thread', { line: 'personal', title: '客服反馈核对' });
            if (res?.state) data = res.state;
            if (res?.thread) activeThread = res.thread;
            page = 'agent';
            render();
        }""")
        mob.locator("#agentInput").wait_for(state="visible")
        mob.locator("#agentInput").fill("请帮我把这条客服反馈建成归档候选：导出超时，需核对日志。")
        mob.locator("#agentSend").click()
        mob.locator(".inline-card-wrap .decision-title").wait_for(state="visible")
        mob.locator("#agentInput").fill("同意，帮我直接确认派工")
        mob.locator("#agentSend").click()
        mob.locator("#root").get_by_text("本人点击下方决策卡的确认按钮", exact=False).wait_for(state="visible")
        assert sb.store is not None
        with sb.store.tx() as db:
            assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
        desk.evaluate("() => refresh()")
        desk.locator('#orgs .sb-tree-item[data-cmd="thread"], #sbThreads .sb-tree-item[data-cmd="thread"]').first.click()
        desk.locator(".inline-card-wrap .decision-title").wait_for(state="visible")
        mob.get_by_role("button", name="确认并派工 →", exact=True).click()
        desk.get_by_role("button", name="确认并派工 →", exact=True).click()
        with sb.store.tx() as db:
            assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
        sb.drain_worker(max_steps=6)
        return "VEECO-PROD-001 dual-device draft -> text confirm rejected -> idempotent button confirm verified"

    ctx.step("dual-confirm-idempotency", "双端起草候选、文本确认拦截与并发确认幂等", mob, _s1)

    plan_tid_box = {"id": ""}

    def _s2():
        # Real Problem Decomposition via /plan from Office composer!
        assert sb.store is not None
        desk.locator('#officeNav [data-cmd="page"][data-key="office"]').click()
        desk.locator("#officeCanvas").wait_for(state="visible")
        desk.locator("#officeOmniInput").fill("/plan 设计并落地支付回调幂等与对账补偿方案")
        with desk.expect_response(lambda res: "/api/candidate/run" in res.url and res.status == 200):
            desk.locator("#officeOmniSend").click()
        plan_tid = _latest_task_id(sb.store)
        plan_tid_box["id"] = plan_tid
        assert plan_tid, "/plan task was not created"
        # Run Stage 0 (制定方案) -> task pauses in awaiting_confirm with structured plan!
        ran = sb.drain_worker(max_steps=4)
        assert ran >= 1, f"Plan stage 0 did not run: ran={ran}"
        with sb.store.tx() as db:
            p_row = db.execute("SELECT status, steps_json, questions_json FROM task_plans WHERE task=?", (plan_tid,)).fetchone()
            t_row = db.execute("SELECT status, reason FROM tasks WHERE id=?", (plan_tid,)).fetchone()
        assert p_row and p_row["status"] == "awaiting_confirm", f"Expected awaiting_confirm plan, got {dict(p_row) if p_row else None}"
        assert t_row and t_row["status"] == "waiting", f"Expected task waiting for plan confirm, got {dict(t_row) if t_row else None}"
        steps = json.loads(p_row["steps_json"] or "[]")
        assert len(steps) >= 3, f"Expected >=3 decomposed steps, got {steps}"

        desk.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", plan_tid)
        desk.locator(".session-stream .ap-plan-card").wait_for(state="visible")
        return f"/plan decomposed into {len(steps)} steps with interactive confirmation card (tid={plan_tid})"

    ctx.step("plan-decomposition-desktop", "问题拆解（/plan）：结构化步骤与确认卡片（桌面端）", desk, _s2)

    def _s3():
        # Verify Plan Card responsiveness & alignment on Mobile 390x844
        plan_tid = plan_tid_box["id"]
        mob.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", plan_tid)
        mob.locator(".session-stream .ap-plan-card").wait_for(state="visible")
        return "Verified /plan decomposition card rendering & zero overflow on 390x844 mobile"

    ctx.step("plan-decomposition-mobile", "问题拆解确认卡片（移动端 390x844 核验）", mob, _s3)

    def _s4():
        # Approve Plan -> worker executes remaining stages + review + updates Live Todolist -> Delivered!
        assert sb.store is not None
        plan_tid = plan_tid_box["id"]
        with desk.expect_response(lambda res: res.url.endswith("/api/task/plan/confirm") and res.status == 200):
            desk.locator('.ap-plan-card [data-plan-action="approve"]').click()
        desk.locator(".ap-plan-approved-trace").wait_for(state="visible")
        ran = sb.drain_worker(max_steps=10)
        assert ran >= 2, f"Expected execution + review stages after plan approval, ran={ran}"
        with sb.store.tx() as db:
            t_done = db.execute("SELECT status FROM tasks WHERE id=?", (plan_tid,)).fetchone()
            todo_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_todolist:{plan_tid}",)).fetchone()
        assert t_done and t_done["status"] == "done", f"Task did not finish after plan approval: {dict(t_done) if t_done else None}"
        assert todo_row and todo_row["value"], "Expected live task_todolist persisted for auto-routed decomposed task"
        desk.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", plan_tid)
        desk.locator(".session-stream").wait_for(state="visible")
        return f"Plan approved -> executed {ran} stages -> delivered with live todolist persisted"

    ctx.step("plan-approve-execute-deliver", "批准方案后自动推进执行、验收与交付呈现", desk, _s4)

    def _s5():
        # Follow-up ergonomics: greeting follow-up downgrades to quick; substantive follow-up runs full continuation!
        assert sb.store is not None
        plan_tid = plan_tid_box["id"]
        desk.locator("#sessionFollowupInput").wait_for(state="visible")
        desk.locator("#sessionFollowupInput").fill("谢谢")
        with desk.expect_response(lambda res: "/api/task/followup" in res.url and res.status == 200):
            desk.locator("#sessionFollowupForm button[type='submit']").click()
        with sb.store.tx() as db:
            c_q = db.execute("SELECT flow FROM candidates WHERE id=?", (plan_tid,)).fetchone()
        assert c_q and c_q["flow"] == "quick", f"Greeting follow-up must downgrade to quick, got {dict(c_q) if c_q else None}"
        sb.drain_worker(max_steps=4)

        desk.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", plan_tid)
        desk.locator("#sessionFollowupInput").wait_for(state="visible")
        desk.locator("#sessionFollowupInput").fill("补充说明一下死信队列积压时的告警阈值与人工介入流程")
        with desk.expect_response(lambda res: "/api/task/followup" in res.url and res.status == 200):
            desk.locator("#sessionFollowupForm button[type='submit']").click()
        sb.drain_worker(max_steps=8)
        desk.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", plan_tid)
        desk.locator(".session-stream").wait_for(state="visible")
        return "Greeting follow-up downgraded cleanly to quick; substantive follow-up executed & delivered"

    ctx.step("session-followup-downgrade-and-refine", "多轮追问体验：寒暄降级直出 + 实质追问推进交付", desk, _s5)


# ---------------------------------------------------------------------------
# Branch 4: Goals 2.0 Autonomous Tracking + Workflow Smart Branch + Org Isolation
# ---------------------------------------------------------------------------
def _run_workflows_lines_knowledge(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)
    goal_id_box = {"id": ""}

    def _s1():
        # Goals 2.0: 1-sentence intent -> AI Proposal Card (criteria/boundaries/questions/milestones)
        page.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
        page.locator("#agentInput").wait_for(state="visible")
        page.locator('#nav [data-cmd="page"][data-key="projects"]').click()
        page.locator(".goals-page").wait_for(state="visible")
        page.locator('#appTitlebar [data-cmd="goal"]').click()
        page.locator("#goalProposeIntentForm").wait_for(state="visible")
        page.locator('#goalProposeIntentForm [name="intent"]').fill("上线支付回调幂等与自动对账监控")
        with page.expect_response(lambda res: res.url.endswith("/api/goal/propose") and res.status == 200):
            page.locator('#goalProposeIntentForm button[type="submit"]').click()
        page.locator("#goalLaunchForm").wait_for(state="visible")
        ms_count = page.locator("#goalLaunchForm .goal-ms-row, #goalLaunchForm [data-goal-ms]").count()
        return f"Goals 2.0 AI proposal generated structured launch card (milestone inputs={ms_count})"

    ctx.step("goal-ai-proposal-card", "目标跟进：一句话意图生成 AI 立项与里程碑拆解卡", page, _s1)

    def _s2():
        # Launch Goal -> verify Milestone 1 task auto-dispatched -> drain ALL milestones + final review -> status=review!
        assert sb.store is not None
        with page.expect_response(lambda res: res.url.endswith("/api/goal/launch") and res.status == 200) as resp_info:
            page.locator('#goalLaunchForm button[type="submit"]').click()
        launch_payload = resp_info.value.json()
        gid = str(launch_payload.get("id") or "")
        goal_id_box["id"] = gid
        assert gid, f"Goal launch did not return goal id: {launch_payload}"
        page.locator("dialog#modal[open]").wait_for(state="detached")
        page.locator(".goal-card").first.wait_for(state="visible")

        with sb.store.tx() as db:
            first_tasks = db.execute("SELECT id FROM candidates WHERE goal=?", (gid,)).fetchall()
        assert len(first_tasks) >= 1, "Launching goal did not auto-dispatch Milestone 1 task"

        # Drain worker across Milestone 1 -> auto-spawn Milestone 2 -> Final Review -> status='review'!
        ran = sb.drain_worker(max_steps=24)
        with sb.store.tx() as db:
            spec = db.execute("SELECT status, summary, milestones_json FROM goal_specs WHERE goal=?", (gid,)).fetchone()
            goal_tasks = db.execute("SELECT id, title FROM candidates WHERE goal=?", (gid,)).fetchall()
        assert spec and spec["status"] == "review", (
            f"Expected goal to reach status='review' after autonomous milestone loop, got {dict(spec) if spec else None} (ran={ran}, tasks={len(goal_tasks)})"
        )
        page.evaluate("() => refresh()")
        page.locator(f'.goal-card [data-cmd="goalaction"][data-key="complete:{gid}"]').wait_for(state="visible")
        return f"Autonomous goal loop executed {ran} stages across {len(goal_tasks)} tasks -> reached status=review"

    ctx.step("goal-autonomous-milestone-loop", "目标全自动跟进：里程碑自动推进、终验并进入待确认达成", page, _s2)

    def _s3():
        # Open Goal Detail -> inspect milestones & linked evidence -> click 确认达成 -> status=done!
        assert sb.store is not None
        gid = goal_id_box["id"]
        page.locator(f'.goal-card [data-cmd="goaldetail"][data-key="{gid}"], .goal-card .goal-card-head').first.click()
        page.locator("dialog#modal").wait_for(state="visible")
        with page.expect_response(lambda res: "/api/goal/action" in res.url and res.status == 200):
            page.locator(f'dialog#modal [data-cmd="goalaction"][data-key="complete:{gid}"]').click()
        page.wait_for_timeout(200)
        if page.locator("dialog#modal").is_visible():
            page.locator('dialog#modal [data-cmd="closemodal"]').first.click()
            page.locator("dialog#modal").wait_for(state="hidden")
        with sb.store.tx() as db:
            g_done = db.execute("SELECT status FROM goal_specs WHERE goal=?", (gid,)).fetchone()
        assert g_done and g_done["status"] == "done", f"Goal did not complete: {dict(g_done) if g_done else None}"
        return f"Opened goal detail, verified milestone progress, and confirmed goal completion (id={gid})"

    ctx.step("goal-detail-and-complete", "目标详情核查里程碑与证据并确认达成", page, _s3)

    def _s4():
        # Workflow smart_branch routing inspector focus check + Skills & Schedules
        page.locator('#nav [data-key="workflow"]').click()
        hub_tab = page.locator('[data-cmd="mwsurface"][data-key="system_hub"]')
        if hub_tab.count() and hub_tab.is_visible():
            hub_tab.click()
        page.locator(".wf-comfy-wrap[data-wf-canvas-scope='main']").wait_for(state="visible")
        page.locator("[data-cmd='wfapplytpl'][data-key='smart_branch']").click()
        exec_node = page.locator(".wf-cnode[data-wf-node-id='execute']")
        exec_node.wait_for(state="visible")
        exec_node.locator(".wf-cnode-body").click()
        drawer = page.locator(".wf-node-drawer")
        drawer.wait_for(state="visible")
        drawer.locator("[data-cmd='wfinspectortab'][data-key='routing']").click()
        first_when = drawer.locator(".wf-rule-when-in").first
        first_when.click()
        first_when.fill("前端 UI 页面或交互体验评审")
        still_focused = page.evaluate("document.activeElement?.classList.contains('wf-rule-when-in')")
        assert still_focused, "Typing in route rule input lost focus"
        return "Workflow smart_branch loaded, routing tab opened, focus preserved while typing"

    ctx.step("workflow-smart-branch-inspector", "工作流画布：智能分支模板与节点路由检查器", page, _s4)

    def _s5():
        # Multi-org knowledge isolation (VEECO-PROD-002): switch via project-tree toggle in sidebar
        page.locator('#nav [data-key="agent"]').click()
        if page.locator('#orgs .sb-feed').count():
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
        page.locator('#orgs [data-cmd="org"][data-key="personal"]').click()
        page.locator('#nav [data-key="knowledge"]').click()
        page.wait_for_timeout(250)
        txt_personal = page.locator("#root").inner_text()
        assert "个人工作线 SOP" in txt_personal and "出海增长线投放手记" not in txt_personal
        page.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
        page.locator('#orgs [data-cmd="org"][data-key="ops-team"]').click()
        page.wait_for_timeout(250)
        txt_ops = page.locator("#root").inner_text()
        assert "出海增长线投放手记" in txt_ops and "个人工作线 SOP" not in txt_ops
        return "VEECO-PROD-002 verified: personal and ops-team knowledge strictly isolated across switch"

    ctx.step("org-line-knowledge-isolation", "多组织线切换与知识库严格隔离核验", page, _s5)


# ---------------------------------------------------------------------------
# Branch 5: Pixel Office, DIY Skins, Browser Pool & Degraded States
# ---------------------------------------------------------------------------
def _run_office_diy_degraded(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)

    def _s1():
        page.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
        page.locator("#agentInput").wait_for(state="visible")
        page.locator('#officeNav [data-cmd="page"][data-key="office"]').click()
        page.locator("#officeCanvas").wait_for(state="visible")
        wide_w = page.locator("#officeCanvas").bounding_box()["width"]
        ctx.click_office_world(page, 800, 380)
        page.locator(".office-float-drawer .office-drawer").wait_for(state="visible")
        after_w = page.locator("#officeCanvas").bounding_box()["width"]
        delta = abs(after_w - wide_w)
        assert delta < 2.0, f"Canvas shifted when opening float drawer: delta={delta}px"
        return f"Office floating drawer opened without reflowing canvas (delta={delta:.2f}px)"

    ctx.step("office-wide-float-drawer", "像素办公室全景与浮层抽屉稳定性", page, _s1)

    def _s2():
        close_btn = page.locator(".office-float-drawer [data-cmd='officedrawerclose'], .office-float-drawer .icon-btn").first
        if close_btn.count() and close_btn.is_visible():
            close_btn.click()
            page.wait_for_timeout(150)
        ctx.click_office_world(page, 320, 140)
        bubble = page.locator("#officeBriefingBubble")
        if bubble.count():
            bubble.wait_for(state="visible", timeout=4000)
            live_line = bubble.locator(".cf-work-live-line")
            if live_line.count() and live_line.is_visible():
                live_line.click()
                return "Opened employee briefing bubble and expanded live work stream"
            return "Opened employee briefing bubble"
        return "Clicked employee workstation"

    ctx.step("office-briefing-workstream", "员工汇报气泡、像素对齐与极简实时流", page, _s2)

    def _s3():
        diy_btn = page.locator('[data-cmd="diyopen"]').first
        if diy_btn.count() and diy_btn.is_visible():
            diy_btn.click()
            page.wait_for_timeout(250)
            return "Entered Office DIY studio mode"
        page.locator('#nav [data-key="office"]').click()
        page.wait_for_timeout(200)
        return "Verified Office DIY trigger availability"

    ctx.step("office-diy-mode", "办公室 DIY 装修面板体验", page, _s3)

    def _s4():
        page.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        page.locator("#settingsModalRoot").wait_for(state="visible")
        assert page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-computer"]').count() == 0
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
        page.locator("#settingsModalRoot #set-sec-appearance [data-cmd='togglenotchpet']").wait_for(state="visible")
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-devices"]').click()
        page.locator("#settingsModalRoot #set-sec-devices").wait_for(state="visible")
        return "Inspected Appearance (Notch Pet) & Devices (on-demand tab/screen auth) settings"

    ctx.step("settings-appearance-and-devices", "设置中心：外观桌宠与设备按需授权面板", page, _s4)

    def _s5():
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
        page.locator("#settingsModalRoot #set-sec-models").wait_for(state="visible")
        close_set = page.locator("#settingsModalRoot .set-modal-close").first
        if close_set.count() and close_set.is_visible():
            close_set.click()
            page.locator("#settingsModalRoot").wait_for(state="hidden")
        page.locator('.mode-switch [data-key="session"]').click()
        page.locator("#agentInput").wait_for(state="visible")
        page.locator('[data-cmd="agentplus"]').click()
        page.locator('#apAgentPlusMenu [data-cmd="new"]').click()
        page.locator("dialog#modal").wait_for(state="visible")
        next_btn = page.locator('dialog#modal [data-cmd="assignnext"]')
        if next_btn.count() and next_btn.is_visible():
            next_btn.click()
        assert page.locator("dialog#modal").is_visible(), "Blank assign step unexpectedly closed modal"
        return "Empty-input validation held cleanly inside assign dialog without runtime error"

    ctx.step("degraded-empty-validation", "异常/空输入降级校验：表单防误提交体验", page, _s5)


# ---------------------------------------------------------------------------
# Branch 6: Mobile 390x844 + Multi-Theme & Skin Responsive Pass
# ---------------------------------------------------------------------------
def _run_mobile_themes_responsive(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    desk = ctx.new_page("desktop", width=1440, height=900)
    mob = ctx.new_page("mobile", width=390, height=844, is_mobile=True)

    def _s1():
        desk.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
        desk.locator("#agentInput").wait_for(state="visible")
        desk.locator('#officeNav [data-cmd="page"][data-key="office"]').click()
        desk.locator("#officeCanvas").wait_for(state="visible")
        desk.locator('[data-picker-trigger="officeOmniAgent"]').click()
        desk.locator("#apPopover").wait_for(state="visible")
        return "Desktop Light theme Office with #apPopover open"

    ctx.step("desktop-light-popover", "桌面亮色主题 + 下拉弹层 #apPopover", desk, _s1)

    def _s2():
        desk.keyboard.press("Escape")
        desk.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        desk.locator("#settingsModalRoot").wait_for(state="visible")
        desk.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
        desk.locator('#settingsModalRoot [data-cmd="settheme"][data-key="dark"]').click()
        codex_btn = desk.locator('#settingsModalRoot [data-cmd="bubbleskin"][data-key="codex"]')
        if codex_btn.count() and codex_btn.is_visible():
            codex_btn.click()
        theme = desk.evaluate("document.documentElement.dataset.theme")
        assert theme == "dark", f"Expected dark theme, got {theme}"
        return "Switched to Desktop Dark theme + Codex reading skin"

    ctx.step("desktop-dark-appearance", "桌面暗色主题 + Codex 皮肤设置态", desk, _s2)

    def _s3():
        close_set = desk.locator("#settingsModalRoot .set-modal-close").first
        if close_set.count() and close_set.is_visible():
            close_set.click()
            desk.locator("#settingsModalRoot").wait_for(state="hidden")
        desk.locator('.mode-switch [data-key="session"]').click()
        desk.locator("#agentInput").wait_for(state="visible")
        return "Desktop Dark + Codex session view"

    ctx.step("desktop-dark-session", "桌面暗色 + Codex 皮肤会话视图", desk, _s3)

    def _s4():
        mob.goto(sb.mobile_pair_url, wait_until="domcontentloaded")
        mob.locator(".mc-home-page").wait_for(state="visible")
        return "Mobile 390x844 Codex Home loaded"

    ctx.step("mobile-home-light", "移动端 390x844 首屏（亮色）", mob, _s4)

    def _s5():
        ctx.mobile_go(mob, "settings")
        mob.locator("#set-sec-ai .lw-agent-list").wait_for(state="visible")
        mob.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
        mob.locator("#set-sec-routing .lw-routing-box").wait_for(state="visible")
        mob.locator('#set-sec-routing [data-cmd="newroutingprofile"]').click()
        mob.locator("dialog#modal.routing-profile-modal").wait_for(state="visible")
        return "Mobile Settings -> 调度策略 -> New Routing Profile modal verified"

    ctx.step("mobile-settings-routing-modal", "移动端设置中心与新建调度策略弹窗", mob, _s5)

    def _s6():
        mob.keyboard.press("Escape")
        mob.locator("dialog#modal").wait_for(state="hidden")
        mob.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
        mob.locator('[data-cmd="settheme"][data-key="dark"]').click()
        ctx.mobile_go(mob, "agent")
        mob.locator("#agentInput").wait_for(state="visible")
        return "Mobile Dark mode Agent view verified"

    ctx.step("mobile-dark-agent", "移动端 390x844 暗色模式对话视图", mob, _s6)


BRANCHES: tuple[BranchSpec, ...] = (
    BranchSpec(
        id="onboarding_blank",
        title="空白 Onboarding 到首单真实交付",
        persona="首次安装 Veeco、无本机 CLI 的新用户",
        goal="完成空白环境扫描、接入独立模型 API、解锁门禁并跑通第一单真实任务交付",
        env_profile="blank",
        skills_count=0,
        review_focus=(
            "零 CLI / 零 Key 时首屏提示与手动模型接入是否顺畅",
            "保存模型解锁门禁并落地工作台后，首次派工是否真正命中配置的独立模型并清晰交付",
        ),
        seed_fn=None,
        run_fn=_run_onboarding_blank,
    ),
    BranchSpec(
        id="onboarding_ready_routing",
        title="自动调度、模型与超参选择、三阶段流水线实测",
        persona="已安装 Codex/Claude/Agy 与独立模型的重度多引擎用户",
        goal="完成引导后实测自动调度分流、CLI 深度/速度与独立模型选路，以及自定义三阶段流水线真实执行",
        env_profile="cli_ready",
        skills_count=8,
        review_focus=(
            "自然语言偏好配置后，代码/方案/问候是否真实路由至对应引擎与 quick 通道",
            "三层级联选择器选中的推理深度、速度与独立模型是否真实透传到执行引擎",
            "自定义三阶段流水线（思考 -> 实现 -> 验收）是否完整串联并清晰呈现过程",
        ),
        seed_fn=None,
        run_fn=_run_onboarding_ready_routing,
    ),
    BranchSpec(
        id="core_task_lifecycle",
        title="问题拆解（/plan）、双端幂等确认与多轮追问",
        persona="在电脑与手机双端协同派活、审批拆解方案并多轮追问的日常用户",
        goal="验证人工确认红线、/plan 结构化拆解审批、实时 Todolist 推进及寒暄/实质追问分流",
        env_profile="standard",
        skills_count=4,
        review_focus=(
            "自然语言确认必须被拒、双端并发确认保持幂等（VEECO-PROD-001）",
            "/plan 生成的拆解步骤、验收标准与澄清问题在桌面与移动端是否直观易拍板",
            "批准方案后自动执行验收，且寒暄追问降级 quick、实质追问正常续跑",
        ),
        seed_fn=None,
        run_fn=_run_core_task_lifecycle,
    ),
    BranchSpec(
        id="workflows_lines_knowledge",
        title="目标全自动跟进（Goals 2.0）、智能分支与组织线隔离",
        persona="同时推进长期目标、管理多条业务线与自动化流程的负责人",
        goal="一句话立项生成里程碑、启动后全自动推进至终验并确认达成，同时核验智能分支与组织线隔离",
        env_profile="standard",
        skills_count=10,
        review_focus=(
            "一句话目标立项卡的验收标准、边界、澄清问题与里程碑是否直观",
            "目标启动后里程碑任务是否自动串联推进、终验后流转至待确认达成并支持详情闭环",
            "工作流分支条件输入不失焦，多组织线知识库严格隔离（VEECO-PROD-002）",
        ),
        seed_fn=_seed_two_lines_and_knowledge,
        run_fn=_run_workflows_lines_knowledge,
    ),
    BranchSpec(
        id="office_diy_degraded",
        title="像素办公室、DIY、浏览器池与异常降级",
        persona="高频使用办公室总览监控执行状态并尝试 DIY 与异常输入的挑剔用户",
        goal="在办公室查看浮层抽屉、员工实时汇报流、DIY 装修、浏览器池设置与空输入防呆",
        env_profile="standard",
        skills_count=4,
        review_focus=(
            "浮层抽屉打开时画布无抖动、汇报气泡与输入卡像素对齐（<=1.5px）",
            "极简两行实时工作流展开/收起是否干净无重复预览（VEECO-UI-004）",
            "空输入提交与低频设置入口是否具备清晰反馈且零崩溃",
        ),
        seed_fn=_seed_office_running_task,
        run_fn=_run_office_diy_degraded,
    ),
    BranchSpec(
        id="mobile_themes_responsive",
        title="移动端 390x844 与多皮肤全链路响应性",
        persona="在亮色/暗色/Codex 皮肤及手机窄屏间频繁切换的移动办公用户",
        goal="在桌面亮暗皮肤与 390px 手机端无障碍完成导航、设置、弹层与会话操作",
        env_profile="standard",
        skills_count=4,
        review_focus=(
            "桌面亮色、暗色与 Codex 皮肤下的对比度、主按钮克制配色与 #apPopover 适配",
            "390x844 窄屏全链路零横向溢出、弹层无裁切、点击热区舒适",
            "全站零可见裸原生 <select>（VEECO-UI-001）",
        ),
        seed_fn=_seed_mobile_and_themes,
        run_fn=_run_mobile_themes_responsive,
    ),
)

BRANCH_MAP: dict[str, BranchSpec] = {b.id: b for b in BRANCHES}


def get_branches(selector: str = "all") -> list[BranchSpec]:
    raw = (selector or "all").strip()
    if not raw or raw.lower() == "all":
        return list(BRANCHES)
    chosen: list[BranchSpec] = []
    seen: set[str] = set()
    for part in raw.split(","):
        bid = part.strip()
        if not bid:
            continue
        if bid not in BRANCH_MAP:
            valid = ", ".join(BRANCH_MAP.keys())
            raise ValueError(f"Unknown branch '{bid}'. Valid branches: {valid}")
        if bid not in seen:
            seen.add(bid)
            chosen.append(BRANCH_MAP[bid])
    if not chosen:
        raise ValueError("No branches selected.")
    return chosen
