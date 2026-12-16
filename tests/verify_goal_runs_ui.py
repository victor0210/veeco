"""Playwright UI verification for per-node cadence badges, batch/window runs, and redo flows."""
import os
import tempfile
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, goals_plans as gp, providers
from workbench.server import handler
from workbench.store import Store, digest, now


def verify():
    out = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", tempfile.gettempdir()))
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as root, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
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
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("ui-runs"), now() + 900))
            g = gp.launch_goal(
                db,
                {
                    "line": "personal",
                    "mode": "planning",
                    "canvas": True,
                    "title": "分批与每日汇总UI验证",
                    "brief": "验证按批执行、确认完成与重做UI",
                    "phases": [
                        {"id": "p1", "title": "准备"},
                        {"id": "p2", "title": "分批采集"},
                        {"id": "p3", "title": "每日汇总"},
                    ],
                    "milestones": [
                        {"id": "m1", "phase_id": "p1", "title": "准备模板", "deps": [], "owner_type": "agent", "risk": "low"},
                        {
                            "id": "m2",
                            "phase_id": "p2",
                            "title": "分批整理名单",
                            "deps": ["m1"],
                            "owner_type": "me",
                            "risk": "low",
                            "cadence": {"mode": "batch"},
                        },
                        {
                            "id": "m3",
                            "phase_id": "p3",
                            "title": "每日战报汇总",
                            "deps": ["m2"],
                            "owner_type": "agent",
                            "risk": "low",
                            "cadence": {"mode": "window", "at": "09:00"},
                        },
                    ],
                    "criteria": [{"id": "c1", "text": "完成所有批次", "kind": "human", "verifier": "Run log", "anti_proxy": "No"}],
                },
            )["goal"]
            gid = g["id"]
            gp.goal_action(db, {"id": gid, "action": "finalize", "revision": g["revision"]})
            g = gp.get_goal_detail(db, gid)
            m1_tid = next(n for n in g["nodes"] if n["id"] == "m1")["task_id"]
            db.execute("INSERT OR REPLACE INTO deliveries(task,body) VALUES(?,?)", (m1_tid, "模板已就绪"))
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), m1_tid))
            gp.on_goal_task_finished(db, m1_tid)

        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as srv, sync_playwright() as pw:
            Thread(target=srv.serve_forever, daemon=True).start()
            endpoint = os.getenv("VEECO_TEST_CDP_URL")
            browser = pw.chromium.connect_over_cdp(endpoint) if endpoint else pw.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            p = ctx.new_page()
            errors = []
            p.on("pageerror", lambda x: errors.append(str(x)))
            p.on("console", lambda x: errors.append(x.text[:250]) if x.type == "error" else None)
            p.set_default_timeout(7000)

            def shot(name):
                p.wait_for_timeout(250)
                p.screenshot(path=str(out / (name + ".png")))

            try:
                url = "http://127.0.0.1:" + str(srv.server_port)
                p.goto(url + "/#pair=ui-runs")
                p.wait_for_function("() => Boolean(data?.tasks)")
                p.evaluate("() => { applyTheme('light'); command('page', 'bot'); }")
                p.locator("[data-cmd=botrailmode][data-key=goals]").first.click()
                p.locator(f'[data-bot-key="goal-card:{gid}"]').first.click()
                p.wait_for_selector('[data-cmd="botgoalcanvas"][data-j="canvas"]:visible')
                p.locator('[data-cmd="botgoalcanvas"][data-j="canvas"]:visible').first.click()
                p.wait_for_selector(".gc-view")
                full_btn = p.locator('[data-cmd="botgoalcanvas"][data-act="mode"][data-key="full"]:visible')
                if full_btn.count():
                    full_btn.first.click()

                # Assert cadence badges ONLY on batch (m2) and window (m3), NOT once (m1).
                expect(p.locator('.gc-frame[data-task="m1"] .gc-cadence')).to_have_count(0)
                expect(p.locator('.gc-frame[data-task="m2"] .gc-cadence')).to_have_count(1)
                expect(p.locator('.gc-frame[data-task="m2"] .gc-cadence')).to_have_text("按批")
                expect(p.locator('.gc-frame[data-task="m3"] .gc-cadence')).to_have_count(1)
                expect(p.locator('.gc-frame[data-task="m3"] .gc-cadence')).to_have_text("每日")

                # Open tasks tab and select batch node m2.
                p.locator('[data-cmd="botgoalcanvas"][data-act="task"][data-key="m2"]:visible').first.click()
                runs_box = p.locator('[data-bot-key="node-runs:m2"]')
                expect(runs_box).to_be_visible()
                expect(runs_box.locator('[data-cmd="botgoalrunprompt"][data-op="add_batch"]')).to_be_visible()
                expect(runs_box.locator('[data-cmd="botgoalrunop"][data-op="close_source"]')).to_be_visible()

                # Click 新增一批 -> inline prompt -> fill label & amount -> submit.
                runs_box.locator('[data-cmd="botgoalrunprompt"][data-op="add_batch"]').click()
                expect(p.locator("#bgtRunLabel")).to_be_visible()
                p.fill("#bgtRunLabel", "华东第1批")
                p.fill("#bgtRunAmount", "200")
                p.locator('[data-cmd="botgoalrunsubmit"]').click()

                run_row = runs_box.locator('[data-bot-key="run-row:m2:b1"]')
                expect(run_row).to_be_visible()
                expect(run_row).to_contain_text("华东第1批")
                expect(run_row).to_contain_text("200")
                with store.read() as db:
                    m2_runs = next(n for n in gp.get_goal_detail(db, gid)["nodes"] if n["id"] == "m2")["runs"]
                    assert len(m2_runs) == 1 and m2_runs[0]["status"] == "pending"

                # Capture screenshots with run box visible (light, dark, mobile 390x844).
                shot("runs-desktop-light")
                p.evaluate("() => applyTheme('dark')")
                shot("runs-desktop-dark")
                p.evaluate("() => applyTheme('light')")
                p.set_viewport_size({"width": 390, "height": 844})
                p.locator('[data-cmd="botgoalcanvas"][data-act="tab"][data-key="tasks"]:visible').first.click()
                if not runs_box.is_visible():
                    p.locator('[data-bot-key="gc-task:m2"] .gc-row:visible').first.click()
                expect(runs_box).to_be_visible()
                shot("runs-mobile-light")
                assert p.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
                p.locator('button[data-cmd="botmobrailclose"]:visible').first.click()
                p.set_viewport_size({"width": 1440, "height": 900})
                p.locator('[data-cmd="botgoalcanvas"][data-act="task"][data-key="m2"]:visible').first.click()

                # Confirm manual run `b1` on `me` node.
                run_row.locator('[data-cmd="botgoalrunop"][data-op="complete_me"]').click()
                expect(run_row).to_contain_text("已完成")
                with store.read() as db:
                    m2_runs = next(n for n in gp.get_goal_detail(db, gid)["nodes"] if n["id"] == "m2")["runs"]
                    assert m2_runs[0]["status"] == "done" and m2_runs[0]["attempt"] == 1

                # Redo with empty reason must NOT fire API / increment attempt.
                run_row.locator('[data-cmd="botgoalrunprompt"][data-op="redo_run"]').click()
                expect(p.locator("#bgtRunReason")).to_be_visible()
                p.locator('[data-cmd="botgoalrunsubmit"]').click()
                with store.read() as db:
                    m2_runs = next(n for n in gp.get_goal_detail(db, gid)["nodes"] if n["id"] == "m2")["runs"]
                    assert m2_runs[0]["attempt"] == 1 and m2_runs[0]["status"] == "done"

                # Fill reason and submit redo -> attempt 2.
                p.fill("#bgtRunReason", "字段映射需要调整")
                p.locator('[data-cmd="botgoalrunsubmit"]').click()
                expect(run_row).to_contain_text("v2")
                with store.read() as db:
                    m2_runs = next(n for n in gp.get_goal_detail(db, gid)["nodes"] if n["id"] == "m2")["runs"]
                    assert m2_runs[0]["attempt"] == 2 and m2_runs[0]["status"] == "pending"

                assert not errors, errors
                print("Goal runs UI PASS")
            finally:
                ctx.close()
                if not endpoint:
                    browser.close()
                srv.shutdown()


if __name__ == "__main__":
    verify()
