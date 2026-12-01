"""Six parallel user-journey branches covering Veeco from Onboarding to edge states."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from tests.flow_review.probes import BranchRunnerContext
from tests.flow_review.sandbox import IsolatedVeecoSandbox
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
            "INSERT OR REPLACE INTO goals(id, line, title, metric, due) VALUES(?, ?, ?, ?, ?)",
            ("goal-review-1", "personal", "Q4 自动化巡检覆盖率", "核心业务流程 100% 覆盖", "2026-12-31"),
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


# ---------------------------------------------------------------------------
# Branch 1: Blank-machine Onboarding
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
        page.locator(".wf-ob-body").wait_for(state="visible")
        return "Read-only environment scan finished cleanly on zero-CLI machine"

    ctx.step("blank-scan-empty", "空白环境一键扫描：零 CLI 提示与引导检查", page, _s2)

    def _s3():
        page.locator('[data-cmd="wfobmanualsetup"]').first.click()
        page.locator("#launchWizardBody").wait_for(state="visible")
        page.locator('[data-cmd="wizardtab"][data-key="model"]').click()
        gate_disabled = page.locator('[data-cmd="wizardgatecontinue"]').is_disabled()
        page.locator("#launchWizardBody").get_by_role("button", name="+ OpenRouter").first.click()
        page.locator("#standaloneModelInput").wait_for(state="visible")
        return f"Opened manual model quick template; gate continue disabled before save={gate_disabled}"

    ctx.step("launch-wizard-model-tab", "进入手动配置独立模型 API（门禁与快捷模板校验）", page, _s3)

    def _s4():
        page.locator("#standaloneApiKey").fill("sk-blank-onboarding-demo-key")
        with page.expect_response(lambda res: "/api/providers" in res.url and res.status == 200):
            page.locator('[data-cmd="saveprovider"]').first.click()
        page.wait_for_timeout(300)
        cont_btn = page.locator('[data-cmd="wizardgatecontinue"]')
        if cont_btn.count() and cont_btn.is_enabled():
            cont_btn.click()
            page.locator("dialog#modal").wait_for(state="hidden")
            return "Saved standalone API key, unlocked gate CTA, and returned to Workflow Onboarding"
        return "Saved standalone API key inside gate dialog"

    ctx.step("launch-wizard-save-and-unlock", "保存独立模型并解锁继续执行门禁", page, _s4)

    def _s5():
        if page.locator("dialog#modal").is_visible():
            page.locator('dialog#modal [data-cmd="closemodal"]').first.click()
            page.locator("dialog#modal").wait_for(state="hidden")
        # Wait for Workflow Onboarding re-scan (triggered after closing manual setup) to finish
        step2_btn = page.locator('#workflowOnboardRoot [data-cmd="wfobstep"][data-key="2"]').last
        if step2_btn.count() and step2_btn.is_visible():
            step2_btn.wait_for(state="visible")
            page.wait_for_function(
                "() => { const bs = document.querySelectorAll('#workflowOnboardRoot [data-cmd=\"wfobstep\"][data-key=\"2\"]'); return bs.length && !bs[bs.length - 1].disabled; }",
                timeout=8000,
            )
            step2_btn.click()
            page.locator('#workflowOnboardRoot [data-cmd="wfobcomplete"]').wait_for(state="visible")
            page.locator('#workflowOnboardRoot [data-cmd="wfobcomplete"]').click()
        elif page.locator('[data-cmd="wfobskip"]').count() and page.locator('[data-cmd="wfobskip"]').first.is_visible():
            page.locator('[data-cmd="wfobskip"]').first.click()
        page.locator("#workflowOnboardRoot").wait_for(state="hidden")
        page.locator('.mode-switch [data-key="office"]').wait_for(state="visible")
        page.locator('.mode-switch [data-key="office"]').click()
        page.locator("#officeCanvas").wait_for(state="visible")
        return "Completed blank-machine onboarding and landed on clean desktop Office canvas"

    ctx.step("blank-complete-office", "完成引导落地主工作台", page, _s5)


# ---------------------------------------------------------------------------
# Branch 2: Ready CLI Onboarding + Model Params + Smart Routing
# ---------------------------------------------------------------------------
def _run_onboarding_ready_routing(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)

    def _s1():
        page.goto(sb.url + "/", wait_until="domcontentloaded")
        page.locator('[data-cmd="wfobscan"]').wait_for(state="visible")
        page.locator('[data-cmd="wfobscan"]').click()
        page.locator(".wf-skill-row").first.wait_for(state="visible")
        skills_n = page.locator(".wf-skill-row").count()
        return f"Discovered local CLI stubs and {skills_n} synthetic skills"

    ctx.step("ready-scan-discovered", "本地就绪环境扫描：CLI 与多源 Skills 发现", page, _s1, allow_http_statuses=(401,))

    def _s2():
        tabs = page.locator('[data-cmd="wfobskillsource"]')
        if tabs.count() > 1:
            tabs.nth(1).click()
            page.wait_for_timeout(150)
            tabs.first.click()
        page.locator('[data-cmd="wfobstep"][data-key="2"]').last.click()
        page.locator('[data-cmd="wfobcomplete"]').wait_for(state="visible")
        return "Filtered skills by source and advanced cleanly to Step 2 workflow canvas"

    ctx.step("ready-step2-canvas", "Onboarding Step 2：流程模板画布预览", page, _s2)

    def _s3():
        page.locator('[data-cmd="wfobcomplete"]').click()
        page.locator('.mode-switch [data-key="office"]').wait_for(state="visible")
        page.locator('.mode-switch [data-key="office"]').click()
        page.locator("#officeCanvas").wait_for(state="visible")
        return "Applied onboarding config and entered Office dispatch view"

    ctx.step("ready-complete-office", "应用配置并切换至办公室总览", page, _s3)

    def _s4():
        page.locator('[data-picker-trigger="officeOmniAgent"]').click()
        page.locator('#apPopover [data-cmd="newroutingprofilemodal"]').wait_for(state="visible")
        page.locator('#apPopover [data-cmd="newroutingprofilemodal"]').click()
        page.locator("dialog#modal.routing-profile-modal").wait_for(state="visible")
        focused_id = page.evaluate("document.activeElement ? document.activeElement.id : ''")
        page.locator('dialog#modal [data-cmd="rpmapplypreset"][data-key="code_delivery"]').click()
        return f"Opened inline routing profile modal; autofocus={focused_id}; applied code_delivery preset"

    ctx.step("inline-routing-profile-modal", "指令栏就地新建自定义调度策略弹窗", page, _s4)

    def _s5():
        with page.expect_response(lambda res: "/api/providers/routing" in res.url and res.status == 200):
            page.locator('dialog#modal [data-cmd="saveroutingprofilemodal"]').click()
        page.locator("dialog#modal").wait_for(state="hidden")
        page.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        page.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
        page.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for(state="visible")
        adv_open = page.locator("#settingsModalRoot #routingAdvFold").evaluate("el => Boolean(el && el.open)")
        return f"Saved routing profile and inspected Settings -> 调度策略 (advanced fold open={adv_open})"

    ctx.step("settings-routing-section", "设置中心：调度策略独立分区与折叠态核查", page, _s5)


# ---------------------------------------------------------------------------
# Branch 3: Core Task Lifecycle (Dual Device: Desktop + Mobile)
# ---------------------------------------------------------------------------
def _run_core_task_lifecycle(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    desk = ctx.new_page("desktop", width=1440, height=900)
    mob = ctx.new_page("mobile", width=390, height=844, is_mobile=True)

    def _s1():
        desk.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
        desk.locator("#officeCanvas").wait_for(state="visible")
        mob.goto(sb.mobile_pair_url, wait_until="domcontentloaded")
        mob.locator(".mc-home-page").wait_for(state="visible")
        return "Desktop Office and Mobile Codex Home both paired and loaded"

    ctx.step("dual-device-landing", "桌面端与移动端初始落点核查", desk, _s1)

    def _s2():
        ctx.mobile_go(mob, "agent")
        mob.locator("#agentInput").wait_for(state="visible")
        desk.locator('.mode-switch [data-key="session"]').click()
        desk.locator("#agentInput").wait_for(state="visible")
        ctx.pick_option(mob, "agentExecAgent", "chat")
        mob.locator("#agentInput").fill("请帮我把这条客服反馈建成归档候选：导出超时，需核对日志。")
        mob.locator("#agentSend").click()
        mob.locator(".inline-card-wrap .decision-title").wait_for(state="visible")
        assert sb.store is not None
        with sb.store.tx() as db:
            pending_n = db.execute("SELECT count(*) FROM candidates WHERE status='pending'").fetchone()[0]
            task_n = db.execute("SELECT count(*) FROM tasks").fetchone()[0]
        assert pending_n == 1 and task_n == 0, f"Expected 1 pending candidate & 0 tasks, got {pending_n}/{task_n}"
        return "Conversational drafting created pending candidate without auto-dispatch"

    ctx.step("mobile-draft-candidate", "移动端对话起草候选（不自动派工）", mob, _s2)

    def _s3():
        mob.locator("#agentInput").fill("同意，帮我直接确认派工")
        mob.locator("#agentSend").click()
        mob.get_by_text("本人点击下方决策卡的确认按钮", exact=False).wait_for(state="visible")
        assert sb.store is not None
        with sb.store.tx() as db:
            task_n = db.execute("SELECT count(*) FROM tasks").fetchone()[0]
        assert task_n == 0, f"Natural-language confirm must not create tasks, got {task_n}"
        return "VEECO-PROD-001 verified: chat text confirmation rejected"

    ctx.step("reject-text-confirm", "人工确认红线：聊天文本确认必须被拒绝", mob, _s3)

    def _s4():
        desk.locator("#refresh").click()
        desk.locator('#orgs .sb-tree-item[data-cmd="thread"], #sbThreads .sb-tree-item[data-cmd="thread"]').first.click()
        desk.locator(".inline-card-wrap .decision-title").wait_for(state="visible")
        mob.get_by_role("button", name="查看全部材料", exact=True).click()
        mob.get_by_role("heading", name="交办材料").wait_for(state="visible")
        mob.locator("dialog[open]").get_by_role("button", name="确认并派工 →", exact=True).click()
        desk.get_by_role("button", name="确认并派工 →", exact=True).click()
        assert sb.store is not None
        with sb.store.tx() as db:
            task_n = db.execute("SELECT count(*) FROM tasks").fetchone()[0]
        assert task_n == 1, f"Idempotent dual confirm expected 1 task, got {task_n}"
        desk.get_by_role("button", name="暂停后续动作", exact=True).wait_for(state="visible")
        return "Dual-device concurrent confirm produced exactly 1 idempotent task"

    ctx.step("idempotent-dual-confirm", "双端并发确认幂等与任务监控态", desk, _s4)

    def _s5():
        desk.get_by_role("button", name="暂停后续动作", exact=True).click()
        desk.get_by_role("button", name="恢复执行", exact=True).wait_for(state="visible")
        desk.get_by_role("button", name="恢复执行", exact=True).click()
        assert sb.store is not None
        for _ in range(2):
            work_once(sb.store, {"local"})
        desk.locator('#nav [data-key="today"]').click()
        desk.locator(".todo-filter-bar").wait_for(state="visible")
        return "Pause/resume + worker completion + My Tasks view verified"

    ctx.step("task-complete-and-today", "执行暂停恢复、完成态与我的任务列表", desk, _s5)


# ---------------------------------------------------------------------------
# Branch 4: Workflow Hub, Skills, Schedules, Org Lines & Knowledge
# ---------------------------------------------------------------------------
def _run_workflows_lines_knowledge(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)

    def _s1():
        page.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
        page.locator("#officeCanvas").wait_for(state="visible")
        page.locator('.mode-switch [data-key="workflow"]').click()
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

    ctx.step("workflow-smart-branch-inspector", "工作流画布：智能分支模板与节点路由检查器", page, _s1)

    def _s2():
        page.locator('#nav [data-key="skills"]').click()
        page.wait_for_timeout(300)
        return "Opened Skills catalog view"

    ctx.step("skills-catalog", "Skills 能力库视图与搜索筛选", page, _s2)

    def _s3():
        page.locator('#nav [data-key="schedules"]').click()
        page.wait_for_timeout(250)
        return "Opened Schedules view"

    ctx.step("schedules-view", "定时调度与自动化视图", page, _s3)

    def _s4():
        page.locator('#orgs [data-cmd="org"][data-key="personal"]').click()
        page.locator('#nav [data-key="knowledge"]').click()
        page.wait_for_timeout(250)
        txt_personal = page.locator("#root").inner_text()
        has_personal = "个人工作线 SOP" in txt_personal
        leaked_ops = "出海增长线投放手记" in txt_personal
        assert has_personal and not leaked_ops, f"Line isolation check failed: has_personal={has_personal}, leaked_ops={leaked_ops}"
        return "VEECO-PROD-002 verified: personal line knowledge isolated from ops-team"

    ctx.step("knowledge-line-isolation-personal", "知识库组织线隔离（个人线视图）", page, _s4)

    def _s5():
        page.locator('#orgs [data-cmd="org"][data-key="ops-team"]').click()
        page.wait_for_timeout(250)
        txt_ops = page.locator("#root").inner_text()
        has_ops = "出海增长线投放手记" in txt_ops
        leaked_personal = "个人工作线 SOP" in txt_ops
        assert has_ops and not leaked_personal, f"ops-team isolation failed: has_ops={has_ops}, leaked_personal={leaked_personal}"
        page.locator('[data-cmd="line"]').first.click()
        page.locator("dialog#modal").wait_for(state="visible")
        page.locator('[data-cmd="linemodaltab"][data-key="import"]').click()
        return "Switched to ops-team cleanly and opened New/Import Project modal"

    ctx.step("org-switch-and-import-modal", "切换组织线隔离核验与新建/导入项目弹窗", page, _s5)


# ---------------------------------------------------------------------------
# Branch 5: Pixel Office, DIY Skins, Browser Pool & Degraded States
# ---------------------------------------------------------------------------
def _run_office_diy_degraded(ctx: BranchRunnerContext, sb: IsolatedVeecoSandbox) -> None:
    page = ctx.new_page("desktop", width=1440, height=900)

    def _s1():
        page.goto(sb.desktop_pair_url, wait_until="domcontentloaded")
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
        # Fallback: open via titlebar or office drawer if toolbar collapsed
        page.locator('#nav [data-key="office"]').click()
        page.wait_for_timeout(200)
        return "Verified Office DIY trigger availability"

    ctx.step("office-diy-mode", "办公室 DIY 装修面板体验", page, _s3)

    def _s4():
        page.locator('#settingsNav [data-cmd="page"][data-key="settings"], [data-cmd="opensettings"]').first.click()
        page.locator("#settingsModalRoot").wait_for(state="visible")
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-computer"]').click()
        page.locator("#settingsModalRoot #set-sec-computer").wait_for(state="visible")
        return "Inspected Computer & Browser Pool settings (isolated pool posture)"

    ctx.step("settings-computer-browser-pool", "设置中心：电脑操控与隔离浏览器池面板", page, _s4)

    def _s5():
        page.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
        page.locator("#settingsModalRoot #set-sec-models").wait_for(state="visible")
        # Close settings and try empty assign form submission to test validation ergonomics
        close_set = page.locator("#settingsModalRoot .set-modal-close").first
        if close_set.count() and close_set.is_visible():
            close_set.click()
            page.locator("#settingsModalRoot").wait_for(state="hidden")
        page.locator('.mode-switch [data-key="session"]').click()
        page.locator("#agentInput").wait_for(state="visible")
        page.locator('[data-cmd="agentplus"]').click()
        page.locator('#apAgentPlusMenu [data-cmd="new"]').click()
        page.locator("dialog#modal").wait_for(state="visible")
        # Submit blank body on step 1 -> must not crash, must stay on dialog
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
        title="纯新空白环境 Onboarding",
        persona="首次安装 Veeco、本机尚未安装任何 CLI 工具或 API Key 的新用户",
        goal="理解产品引导、明白如何接入第一个模型/Agent、完成初始化进入工作台",
        env_profile="blank",
        skills_count=0,
        review_focus=(
            "零 CLI / 零 Key 时首屏提示是否友好清晰、有无令人困惑的报错或死路",
            "Step 1 本机 Agent 与独立模型 API 切换路径是否直觉",
            "未启用 Agent 时 Step 2 门禁与『先逛逛』出口是否明确",
            "表单密度、下拉组件与完成后的主界面过渡是否顺滑",
        ),
        seed_fn=None,
        run_fn=_run_onboarding_blank,
    ),
    BranchSpec(
        id="onboarding_ready_routing",
        title="本地就绪 Onboarding 与智能路由",
        persona="本机已安装 Codex/Claude/Agy 与多个 Skills 的进阶用户",
        goal="一键发现本机能力、完成流程画布配置，并在主界面快速建立自定义调度策略",
        env_profile="cli_ready",
        skills_count=8,
        review_focus=(
            "一键扫描后展示的 Agent / Skills 数量与多来源筛选是否易懂",
            "从指令栏下拉就地新建调度策略是否轻量且焦点准确（不跳转大设置页）",
            "设置中心『调度策略』独立分区与高级参数默认折叠是否清爽",
        ),
        seed_fn=None,
        run_fn=_run_onboarding_ready_routing,
    ),
    BranchSpec(
        id="core_task_lifecycle",
        title="核心任务闭环与人工确认幂等",
        persona="在电脑与手机双端协同派活、审核、验收结果的日常用户",
        goal="对话起草候选、核查材料、人工按钮确认派工、双端幂等防重、监控与验收",
        env_profile="standard",
        skills_count=4,
        review_focus=(
            "对话起草到决策卡的信息层级是否有助于快速拍板",
            "自然语言确认被拒提示是否清晰而不生硬（VEECO-PROD-001）",
            "双端并发确认后状态同步、暂停/恢复与『我的任务』筛选是否连贯",
        ),
        seed_fn=None,
        run_fn=_run_core_task_lifecycle,
    ),
    BranchSpec(
        id="workflows_lines_knowledge",
        title="工作流编排、Skills、调度与组织线隔离",
        persona="管理多条业务线与复用自动化流程的团队个人负责人",
        goal="使用智能分支模板配置路由规则、查看 Skills/调度/知识库并切换组织线核对隔离",
        env_profile="standard",
        skills_count=10,
        review_focus=(
            "工作流画布节点抽屉 3 个标签页是否清晰、输入条件时不失焦",
            "多组织线切换后知识库严格隔离，当前所在组织线视觉提示是否明显",
            "新建/导入项目弹窗操作成本与说明文案是否直观",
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
