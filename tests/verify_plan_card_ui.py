"""Playwright visual & functional verification for the redesigned Plan Confirm Card and Permissions popover."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workbench import goals_plans, server
from workbench.store import Store, confirm, create_candidate, digest, now

SHOT_DIR = Path(
    "/Users/humengtao/.gemini/antigravity/brain/cb00d85a-7902-48ec-a973-b9de217020ab/scratch/plan_ui_shots"
)


def main() -> None:
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["APLIOT_DISABLE_REMOTE_ACCESS"] = "1"
        os.environ["APLIOT_DISABLE_SCHEDULER"] = "1"
        os.environ["APLIOT_DISABLE_WORKERS"] = "1"
        store = Store(Path(tmp))
        with store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="梳理今天成都天气并给出穿衣与通勤建议",
                    flow="brief",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            goals_plans.on_plan_stage_finished(
                db,
                cid,
                json.dumps(
                    {
                        "summary": "先查询成都今日实时天气与空气质量，再给出一页穿衣与通勤建议。",
                        "criteria": ["注明观测时间与数据来源", "给出早晚温差穿衣提示"],
                        "questions": [],
                        "steps": [
                            {
                                "id": "s1",
                                "title": "获取成都今日实时天气与逐小时预报",
                                "detail": "读取温度、体感、湿度、风速与降水概率",
                                "risk": "low",
                            },
                            {
                                "id": "s2",
                                "title": "整理简洁结论与出行建议",
                                "detail": "按穿衣、雨具、空气质量给出 3 条可执行建议",
                                "risk": "low",
                            },
                            {
                                "id": "s3",
                                "title": "写入每日简报归档",
                                "detail": "保存至工作目录 weather_brief.md 供回查",
                                "risk": "write",
                            },
                        ],
                    },
                    ensure_ascii=False,
                ),
            )
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("plan-smoke-code"), now() + 900))

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(store))
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                console_errors: list[str] = []
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: console_errors.append(str(e)))

                # Open session directly in dark theme
                page.goto(f"{base}/#pair=plan-smoke-code", wait_until="networkidle")
                page.wait_for_selector("#appTitlebar", state="visible", timeout=10000)
                page.evaluate("(tid) => { document.documentElement.dataset.theme = 'dark'; localStorage.setItem('apliot_theme', 'dark'); openSession('task', tid); }", cid)
                page.wait_for_selector(".ap-plan-card", timeout=10000)
                time.sleep(0.35)

                # Assert invariants on desktop dark
                metrics = page.evaluate("""() => {
                    const card = document.querySelector('.ap-plan-card');
                    const composer = document.querySelector('.session-composer-box, .session-composer-card, .session-composer');
                    const cardRect = card ? card.getBoundingClientRect() : null;
                    const compRect = composer ? composer.getBoundingClientRect() : null;
                    const bareSelects = Array.from(document.querySelectorAll('.ap-plan-card select')).filter(s => {
                        const cs = getComputedStyle(s);
                        return cs.display !== 'none' && cs.visibility !== 'hidden' && cs.opacity !== '0' && s.getBoundingClientRect().width > 2;
                    }).length;
                    const inlineStyles = document.querySelectorAll('.ap-plan-card [style]').length;
                    return {
                        hasCard: Boolean(card),
                        bareSelects,
                        inlineStyles,
                        overflow: document.documentElement.scrollWidth > window.innerWidth,
                        cardLeft: cardRect?.left || 0,
                        cardRight: cardRect?.right || 0,
                        compLeft: compRect?.left || 0,
                        compRight: compRect?.right || 0,
                        hasPermTrigger: Boolean(card?.querySelector('.ap-plan-perm-btn')),
                        hasReviseBoxDefault: Boolean(card?.querySelector('.ap-plan-revise-box')),
                        critFoldOpenDefault: Boolean(card?.querySelector('.ap-plan-crit-fold')?.open),
                    };
                }""")
                assert metrics["hasCard"], "Plan card not rendered"
                assert metrics["bareSelects"] == 0, f"Visible bare select found: {metrics}"
                assert metrics["inlineStyles"] == 0, f"Inline style found in plan card: {metrics}"
                assert not metrics["overflow"], f"Horizontal overflow on desktop: {metrics}"
                assert metrics["hasPermTrigger"], "Permissions richPicker button missing"
                assert not metrics["hasReviseBoxDefault"], "Revise box should stay collapsed by default"
                assert not metrics["critFoldOpenDefault"], "Criteria fold should stay collapsed by default"

                # Shot 1: Desktop dark clean plan card
                page.screenshot(path=str(SHOT_DIR / "01_desktop_dark_plan.png"))

                # Shot 2: Click permissions pill inside Plan Card -> open #apPopover
                page.click(".ap-plan-card button.ap-plan-perm-btn")
                page.wait_for_selector("#apPopover.is-detailed", timeout=5000)
                time.sleep(0.2)
                page.screenshot(path=str(SHOT_DIR / "02_desktop_dark_perm_popover.png"))

                # Select '关键点审批' and verify button updates
                page.click('#apPopover .ap-popover-opt[data-value="step_confirm"]')
                time.sleep(0.15)
                lbl = page.locator(".ap-plan-card button.ap-plan-perm-btn .ap-picker-label").text_content()
                assert lbl == "关键点审批", f"Expected 关键点审批, got {lbl!r}"

                # Shot 3: Click '修改方案' -> inline revise input expands
                page.click('.ap-plan-card [data-plan-revise-toggle]')
                page.wait_for_selector('.ap-plan-card .ap-plan-revise-box', timeout=5000)
                time.sleep(0.15)
                page.screenshot(path=str(SHOT_DIR / "03_desktop_dark_revise_open.png"))
                page.click('.ap-plan-card [data-plan-revise-toggle]')
                time.sleep(0.15)

                # Shot 4: Click '新会话' & open 3-tier Approval Mode popover (#agentExecMode)
                page.get_by_text("新会话").first.click()
                page.wait_for_selector('[data-picker-trigger="agentExecMode"]', timeout=5000)
                time.sleep(0.2)
                page.click('[data-picker-trigger="agentExecMode"]')
                page.wait_for_selector("#apPopover.is-detailed", timeout=5000)
                time.sleep(0.2)
                mode_vals = page.evaluate("""() => Array.from(document.querySelectorAll('#apPopover .ap-popover-opt')).map(b => b.dataset.value)""")
                assert mode_vals == ["review", "sandbox", "turbo"], f"Expected 3-tier approval modes, got {mode_vals}"
                page.screenshot(path=str(SHOT_DIR / "04_desktop_dark_mode_popover.png"))
                page.keyboard.press("Escape")
                time.sleep(0.15)
                # Return to plan task for light & mobile screenshots
                page.evaluate("(tid) => openSession('task', tid)", cid)
                page.wait_for_selector(".ap-plan-card", timeout=5000)
                time.sleep(0.2)

                # Shot 5: Desktop Light theme
                page.evaluate("() => { document.documentElement.dataset.theme = 'light'; localStorage.setItem('apliot_theme', 'light'); }")
                time.sleep(0.25)
                page.screenshot(path=str(SHOT_DIR / "05_desktop_light_plan.png"))

                # Shot 6: Mobile 390x844 Dark
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; localStorage.setItem('apliot_theme', 'dark'); }")
                time.sleep(0.35)
                mob_overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth")
                assert not mob_overflow, "Horizontal overflow on mobile 390x844"
                page.screenshot(path=str(SHOT_DIR / "06_mobile_dark_plan.png"))

                assert not console_errors, f"Console errors: {console_errors}"
                print("ALL_PLAN_UI_CHECKS_OK", json.dumps(metrics, ensure_ascii=False))
                browser.close()
        finally:
            httpd.shutdown()


if __name__ == "__main__":
    main()
