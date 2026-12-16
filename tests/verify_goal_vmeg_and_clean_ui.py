"""Playwright UX walkthrough for VMEG 12-node planning/launch/runs AND clean 3-node once counter-example."""
import json
import os
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, goals_plans as gp, providers, secretary_pulse
from workbench.server import handler
from workbench.store import Store, digest, now

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "goal_vmeg_lookalike.json"


def _step_review(m, requires=None, basis="assumed"):
    book = m["playbook"]
    return {
        "id": m["id"],
        "requires": list(m["deps"]) if requires is None else requires,
        "input": f"样本-{m['id']}",
        "output": f"产出-{m['id']}",
        "check": f"核对-{m['id']}",
        "result": "ok",
        "path": book["resource"],
        "action": book["method"],
        "probe": book["test"],
        "basis": basis,
    }


def verify():
    out = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", tempfile.gettempdir()))
    out.mkdir(exist_ok=True, parents=True)
    fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
    review = {
        "steps": [
            _step_review(m, requires=["M9", "M10"] if m["id"] == "M11" else None, basis="given" if m["id"] == "M1" else "assumed")
            for m in fx["milestones_12"]
        ],
        "counterexample": "评论先出而邮箱滞后",
        "observed": "日结标注缺口",
        "advice": "确认评论口径并补连 M11 前置",
    }
    plan_payload = {
        "operation": "replace_plan",
        "reply": "已拟定 12 项 VMEG 建连推进方案。",
        "summary": "人工审核外发，按批回收与日结并行。",
        "criteria": fx["criteria"],
        "phases": fx["phases"],
        "milestones": fx["milestones_12"],
        "scale": fx["scale"],
        "design_review": review,
    }

    with tempfile.TemporaryDirectory() as root, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "auto",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": str(Path(root) / "profiles"),
        },
    ):
        store = Store(root)
        with store.tx() as db:
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            bot_hub.ensure_bot_thread(db, store_root=store.root)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("vmeg-ux"), now() + 900))
            vmeg_goal = gp.launch_goal(
                db,
                {
                    "line": "personal",
                    "mode": "planning",
                    "canvas": True,
                    "title": fx["title"],
                    "brief": fx["brief"],
                    "boundaries": fx["boundaries"],
                },
            )["goal"]
            vmeg_id = vmeg_goal["id"]

            # Clean 3-node once counter-example: must show ZERO cadence badges and ZERO run boxes.
            small_goal = gp.launch_goal(
                db,
                {
                    "line": "personal",
                    "mode": "planning",
                    "canvas": True,
                    "title": "季度技术方案评审",
                    "brief": "完成架构调研并产出设计评审稿",
                    "phases": [{"id": "s1", "title": "调研"}, {"id": "s2", "title": "拟稿"}, {"id": "s3", "title": "审阅"}],
                    "milestones": [
                        {"id": "n1", "phase_id": "s1", "title": "收集现有方案对比", "deps": [], "owner_type": "agent", "risk": "low"},
                        {"id": "n2", "phase_id": "s2", "title": "编写方案评审稿", "deps": ["n1"], "owner_type": "agent", "risk": "low"},
                        {"id": "n3", "phase_id": "s3", "title": "本人确认发布节奏", "deps": ["n2"], "owner_type": "me", "risk": "low"},
                    ],
                    "criteria": [{"id": "sc1", "text": "完成评审定稿", "kind": "human", "definition_basis": "given", "verifier": "评审纪要", "anti_proxy": "无"}],
                },
            )["goal"]
            small_id = small_goal["id"]
            gp.goal_action(db, {"id": small_id, "action": "finalize", "revision": small_goal["revision"]})

        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as srv, sync_playwright() as pw:
            Thread(target=srv.serve_forever, daemon=True).start()
            endpoint = os.getenv("VEECO_TEST_CDP_URL")
            browser = pw.chromium.connect_over_cdp(endpoint) if endpoint else pw.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            p = ctx.new_page()
            errors = []
            p.on("pageerror", lambda x: errors.append(str(x)))
            p.on("console", lambda x: errors.append(x.text[:250]) if x.type == "error" else None)
            p.set_default_timeout(8000)

            def shot(name):
                p.wait_for_timeout(250)
                p.screenshot(path=str(out / (name + ".png")))

            try:
                url = "http://127.0.0.1:" + str(srv.server_port)
                p.goto(url + "/#pair=vmeg-ux")
                p.wait_for_function("() => Boolean(data?.tasks)")
                p.evaluate("() => { applyTheme('light'); command('page', 'bot'); }")
                p.locator("[data-cmd=botrailmode][data-key=goals]").first.click()

                # 1. Clean 3-node small `once` goal counter-example: ZERO cadence badges, ZERO run boxes!
                p.locator(f'[data-bot-key="goal-card:{small_id}"]').first.click()
                p.wait_for_selector('[data-cmd="botgoalcanvas"][data-j="canvas"]:visible')
                p.locator('[data-cmd="botgoalcanvas"][data-j="canvas"]:visible').first.click()
                p.wait_for_selector(".gc-view")
                expect(p.locator(".gc-cadence")).to_have_count(0)
                p.locator('[data-cmd="botgoalcanvas"][data-act="task"][data-key="n2"]:visible').first.click()
                expect(p.locator(".bgt-runs-box")).to_have_count(0)
                shot("clean-small-goal")

                # Return to goals directory before opening VMEG planning goal.
                p.locator('[data-cmd="botgoalback"]:visible').first.click()
                p.locator("[data-cmd=botrailmode][data-key=goals]").first.click()

                # 2. VMEG 12-node planning -> readiness repair -> launch review -> finalize -> runs!
                p.locator(f'[data-bot-key="goal-card:{vmeg_id}"]').first.click()
                p.wait_for_selector("#agentInput")
                real_turn = gp.compute_goal_pm_chat_turn

                def _synthetic_turn(ctx):
                    ctx2 = dict(ctx, fast_provider_cfg={"model": "synthetic"})
                    with patch.object(secretary_pulse, "_light_transport", return_value=(json.dumps(plan_payload), None)):
                        return real_turn(ctx2)

                with patch.object(gp, "compute_goal_pm_chat_turn", side_effect=_synthetic_turn):
                    p.fill("#agentInput", "先出一版 12 项执行方案")
                    p.locator("#agentInput").press("Enter")
                    expect(p.locator(".gchat-ready")).to_be_visible()
                    expect(p.locator(".gchat-criteria-bar")).to_contain_text("10 万")

                # Expand task graph (`查看任务`) -> see both missing suggested dashed edges M9->M11, M10->M11!
                p.locator(".gchat-switch:visible").first.click()
                expect(p.locator(".gchat-suggested")).to_have_count(2)

                # Confirm criterion (always visible in criteria bar) + expand readiness bar & add missing M11 links!
                p.locator('.gchat-criteria-bar [data-cmd="botgoalcanvas"][data-act="confirmCriterion"]:visible').first.click()
                expect(p.locator('[data-cmd="botgoalcanvas"][data-act="confirmCriterion"]')).to_have_count(0)
                if not p.locator('.gchat-ready [data-act="addDep"]:visible').count():
                    p.locator(".gchat-ready summary:visible").first.click()
                p.locator('.gchat-ready [data-act="addDep"]:visible').first.click()
                # Wait for first addDep to apply (either 1 remaining or collapsed map refresh -> re-expand if needed)
                p.wait_for_timeout(400)
                if p.locator(".gchat-switch:visible").count() and "查看任务" in p.locator(".gchat-switch:visible").first.inner_text():
                    p.locator(".gchat-switch:visible").first.click()
                if p.locator('.gchat-ready [data-act="addDep"]').count():
                    expect(p.locator(".gchat-suggested")).to_have_count(1)
                    if not p.locator('.gchat-ready [data-act="addDep"]:visible').count():
                        p.locator(".gchat-ready summary:visible").first.click()
                    p.locator('.gchat-ready [data-act="addDep"]:visible').first.click()
                expect(p.locator(".gchat-suggested")).to_have_count(0)

                # Switch to canvas -> verify cadence badges (`按批` x2, `每日` x1) -> launch review -> finalize!
                p.locator(".gchat-map [data-j=canvas]:visible").first.click()
                p.wait_for_selector(".gc-view")
                full_btn = p.locator('[data-cmd="botgoalcanvas"][data-act="mode"][data-key="full"]:visible')
                if full_btn.count():
                    full_btn.first.click()
                expect(p.locator('.gc-frame[data-task="M9"] .gc-cadence')).to_have_text("按批")
                expect(p.locator('.gc-frame[data-task="M10"] .gc-cadence')).to_have_text("按批")
                expect(p.locator('.gc-frame[data-task="M12"] .gc-cadence')).to_have_text("每日")
                expect(p.locator('.gc-frame[data-task="M1"] .gc-cadence')).to_have_count(0)

                p.locator('[data-cmd="botgoalcanvas"][data-act="check"]:visible').first.click()
                expect(p.locator(".gc-review")).to_contain_text("启动即开始")
                p.locator('[data-cmd="botgoalcanvas"][data-act="finalize"]:visible').first.click()
                shot("vmeg-ux-desktop")

                assert not errors, errors
                print("VMEG UX and clean small goal UI PASS")
            finally:
                ctx.close()
                if not endpoint:
                    browser.close()
                srv.shutdown()


if __name__ == "__main__":
    verify()
