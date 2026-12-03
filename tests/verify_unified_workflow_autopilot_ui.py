"""Playwright E2E + visual self-review for Unified Workflow / Schedule / Goal Autopilot UX."""
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import goals_plans, my_workflows, providers, schedules
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-unified-autopilot-shots"))


def _assert_no_bare_selects(page, label=""):
    bad = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.closest('.select-pill.is-custom-picker')) return false;
        const st = getComputedStyle(s);
        if (st.display === 'none' || st.visibility === 'hidden') return false;
        const r = s.getBoundingClientRect();
        return r.width > 2 && r.height > 2;
    }).length""")
    assert bad == 0, f"[{label}] Found {bad} visible bare <select>"


def _assert_no_inline_styles_new(page, label=""):
    bad = page.evaluate("""() => {
        const els = document.querySelectorAll('.ap-autopilot-panel [style], .todo-autopilot-strip [style], .sched-shell [style]');
        return Array.from(els).length;
    }""")
    assert bad == 0, f"[{label}] Found {bad} unexpected inline style attribute(s)"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "auto",
            "DEEPSEEK_API_KEY": "",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_HOST_AGENT_SCAN": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), sync_playwright() as p:
        s = Store(folder)
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            providers.save_cli_settings(db, s.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "claude", "enabled": True})
            # Seed a cron-triggered custom workflow + run paused at gate.approval
            wf = my_workflows.save_my_workflow(db, {
                "line": "personal",
                "name": "每周五飞书周报流",
                "description": "定时汇总本周核心交付与风险，人工拍板后归档",
                "definition": {
                    "version": 2,
                    "nodes": [
                        {"id": "t1", "type": "trigger.cron", "title": "每周五 17:00", "config": {"cron": "0 17 * * 5", "timezone": "Asia/Shanghai", "payload_note": "汇总本周进展"}},
                        {"id": "g1", "type": "gate.approval", "title": "周报终稿拍板", "config": {"prompt": "请核对本周核心进展与下周风险项，通过后自动归档。"}},
                        {"id": "e1", "type": "agent.execute", "title": "整理输出", "config": {"engine": "codex", "prompt": "整理：{{prev}}"}},
                    ],
                    "edges": [
                        {"id": "e1", "from": "t1", "to": "g1", "label": ""},
                        {"id": "e2", "from": "g1", "to": "e1", "label": "通过"},
                    ],
                },
            })
            my_workflows.start_workflow_run(db, s.root, wf["id"], {"input": "完成工作流、定时任务与目标三模块融合重构"})
            # Seed a standalone light schedule
            light_sched = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "每日早 9 点竞品动态",
                "instructions": "检索昨日核心竞品发布记录，提炼 3 条变化摘要",
                "repeat_kind": "daily",
                "time_of_day": "09:00",
                "confirm_mode": "auto",
            })
            # Seed a goal with due review schedule
            goals_plans.launch_goal(db, {
                "line": "personal",
                "title": "两周完成官网 SEO 巡检与首屏提速",
                "metric": "LCP < 1.8s 且零索引错误",
                "due": "2030-08-01",
                "auto_schedule_review": True,
                "milestones": [{"title": "全站技术巡检", "criteria": "输出 P0 问题清单"}],
            })
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-uni"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-uni"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        try:
            ctx_desk = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            ctx_mob = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            b = ctx_desk.new_page()
            a = ctx_mob.new_page()
            for pg, tag in ((b, "desktop"), (a, "mobile")):
                pg.set_default_timeout(12000)
                pg.on("pageerror", lambda err, t=tag: errors.append(f"{t}:pageerror:{err}"))
                pg.on("console", lambda msg, t=tag: errors.append(f"{t}:console:{msg.text}") if ("Content Security Policy" in msg.text or msg.type == "error") else None)

            # 1) Today / 我的待办: quiet-run strip + floating 2-tier autopilot popover + workflow gate card
            b.goto(url + "/#pair=desk-uni", wait_until="domcontentloaded")
            b.locator('#nav [data-cmd="page"][data-key="today"]').click()
            b.locator(".todo-autopilot-strip").wait_for(state="visible")
            b.locator('.todo-card.is-wf-gate').wait_for(state="visible")
            b.evaluate("applyTheme('dark'); render();")
            b.wait_for_timeout(120)
            _assert_no_bare_selects(b, "today-dark")
            _assert_no_inline_styles_new(b, "today-dark")
            align = b.evaluate("""() => {
                const strip = document.querySelector('.todo-autopilot-strip')?.getBoundingClientRect();
                const feed = document.querySelector('.todo-feed')?.getBoundingClientRect();
                const cmp = document.getElementById('todoDispatchForm')?.getBoundingClientRect();
                const gateH = document.querySelector('.todo-card.is-wf-gate')?.getBoundingClientRect()?.height || 999;
                return {
                    stripLeftDiff: Math.abs(strip.left - cmp.left),
                    stripRightDiff: Math.abs(strip.right - cmp.right),
                    feedLeftDiff: Math.abs(feed.left - cmp.left),
                    feedRightDiff: Math.abs(feed.right - cmp.right),
                    gateH
                };
            }""")
            assert align["stripLeftDiff"] <= 1.5 and align["stripRightDiff"] <= 1.5, align
            assert align["feedLeftDiff"] <= 1.5 and align["feedRightDiff"] <= 1.5, align
            assert align["gateH"] <= 88, align

            # Open 2-tier autopilot floating menu on Today (dark)
            b.locator('[data-cmd="autopilotmenu"]').click()
            b.locator("#apAutopilotMenu").wait_for(state="visible")
            b.screenshot(path=str(OUT_DIR / "01-today-autopilot-popover-dark.png"))
            # Switch to full_auto then back to checkpoint
            b.locator('#apAutopilotMenu [data-cmd="autopilotmode"][data-key="full_auto"]').click()
            b.locator('.todo-ap-mode-btn.is-warn').wait_for(state="visible")
            b.locator('[data-cmd="autopilotmenu"]').click()
            b.locator('#apAutopilotMenu [data-cmd="autopilotmode"][data-key="checkpoint"]').click()
            b.wait_for_timeout(100)

            # Light theme screenshot of Today with workflow gate card
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "02-today-workflow-gate-light.png"))

            # Approve workflow gate directly from Today -> card disappears
            b.locator('.todo-card.is-wf-gate [data-cmd="todowfgateapprove"]').click()
            b.wait_for_timeout(300)
            assert b.locator('.todo-card.is-wf-gate').count() == 0, "Workflow gate card must vanish after approve"

            # 2) Workflow page: Default Flow (默认流程) with 2-tier cards + channel skip hint (dark & light)
            b.evaluate("applyTheme('dark'); render();")
            b.locator('[data-cmd="mwopenhub"]').click()
            b.locator("#myWorkflowsShell .ap-autopilot-panel").wait_for(state="visible")
            b.locator("#myWorkflowsShell .ap-channel-skip-bar").wait_for(state="visible")
            _assert_no_bare_selects(b, "workflow-default-dark")
            _assert_no_inline_styles_new(b, "workflow-default-dark")
            b.screenshot(path=str(OUT_DIR / "03-workflow-default-autopilot-dark.png"))
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "04-workflow-default-autopilot-light.png"))

            # Switch to Custom Flow tab -> verify synced schedule pill
            b.evaluate("applyTheme('dark'); render();")
            b.locator('.mw-surface-tab[data-key="my"]').click()
            b.locator('.mw-sched-pill').wait_for(state="visible")
            b.screenshot(path=str(OUT_DIR / "05-workflow-custom-sched-pill-dark.png"))

            # 3) Schedules page: verify workflow & goal source tags + upgrade standalone light schedule
            b.locator('.mw-sched-pill').click()
            b.locator('.sched-shell').wait_for(state="visible")
            b.locator('.sched-src-tag.is-workflow').wait_for(state="visible")
            b.locator('.sched-src-tag.is-goal').wait_for(state="visible")
            _assert_no_bare_selects(b, "schedules-dark")
            _assert_no_inline_styles_new(b, "schedules-dark")
            b.screenshot(path=str(OUT_DIR / "06-schedules-unified-sources-dark.png"))

            # Click standalone schedule -> upgrade to custom workflow
            b.locator(f'.sched-list-item[data-key="{light_sched["id"]}"]').click()
            b.locator('[data-cmd="schedupgrade"]').wait_for(state="visible")
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "07-schedules-upgrade-btn-light.png"))
            b.locator('[data-cmd="schedupgrade"]').click()
            b.locator('#myWorkflowsShell .mw-sched-pill').wait_for(state="visible")

            # 4) Mobile 390x844 checks (Today + Workflow default + Schedules)
            a.goto(url + "/#pair=mob-uni", wait_until="domcontentloaded")
            a.wait_for_timeout(350)
            a.evaluate("page='today'; render();")
            a.locator(".todo-autopilot-strip").wait_for(state="visible")
            assert not a.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1"), "Mobile Today overflow"
            a.screenshot(path=str(OUT_DIR / "08-mobile-today-390.png"))

            a.evaluate("page='workflow'; myWorkflowsState.surface='system_hub'; render();")
            a.locator(".ap-autopilot-panel").wait_for(state="visible")
            assert not a.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1"), "Mobile Workflow Default overflow"
            a.screenshot(path=str(OUT_DIR / "09-mobile-workflow-default-390.png"))

            assert not errors, f"Console/page/CSP errors: {errors}"
            print("ALL UNIFIED WORKFLOW / SCHEDULE / GOAL AUTOPILOT UI CHECKS PASSED!")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
