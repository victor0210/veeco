"""Continuing work in the task rail, detail title and responsive session."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import artifacts, providers, schedules, secretary_prep, secretary_store, smart_routing, task_background
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, set_pinned


def verify(output):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_BROWSER_POOL_DIR": str(Path(folder) / "browser-pool"),
        "APLIOT_DISABLE_UPDATE_CHECK": "1", "APLIOT_DISABLE_REMOTE_ACCESS": "1",
    }):
        store = Store(folder)
        with store.tx() as db:
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("ui-bg"), now() + 900))
            tasks = []
            for title in ("采集全目录并核对每一组记录的完整性", "每日数据巡检", "构建离线索引", "整理交付清单"):
                tid = create_candidate(db, dict(line="personal", title=title, body=title, flow="build", agent="codex"))
                confirm(db, [{"id": tid, "version": 1}])
                smart_routing.save_task_dispatch(db, tid, dict(tier="L1", label="单体直出"))
                db.execute("UPDATE tasks SET status='done' WHERE id=?", (tid,))
                db.execute("INSERT INTO deliveries VALUES(?,?,?,?)", (tid, "本轮结果已保存。", "", now()))
                tasks.append(tid)
            tid, scheduled, worker, done = tasks
            progress = artifacts.task_workspace(store.root, "personal", tid) / "sample-progress.json"
            progress.write_text(json.dumps(dict(status="running", heartbeat_at=now(), completed=1276, total=3847)))
            artifacts.scan_and_sync_artifacts(db, store.root, "personal", tid)
            schedules.mutate(db, "create", dict(line="personal", title="每日数据巡检", instructions="检查进度",
                             session_kind="task", session_id=scheduled, repeat_kind="daily"))
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            mats = [secretary_store.find_matter_by_link(db, "task", t) for t in tasks]
            for mat in mats[:3]:
                secretary_prep.auto_verify_matter(db, mat["id"], expected_revision=mat["revision"])
            set_pinned(db, "matter", mats[0]["id"])
        # The child stays alive until we close the pipe, including on assertion failure.
        leader = subprocess.Popen([sys.executable, "-c", "import subprocess; subprocess.Popen(['cat'])"],
                                  stdin=subprocess.PIPE, start_new_session=True)
        leader.wait(timeout=5)
        task_background.track_after_exit(dict(VEECO_RUNTIME_ROOT=str(store.root.resolve()), APLIOT_LINE="personal",
                                             APLIOT_TASK_ID=worker), leader.pid)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                page = browser.new_page(viewport=dict(width=1440, height=900))
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.set_default_timeout(8000)
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url + "/#pair=ui-bg")
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => {applyTheme('light'); command('page','bot')}")
                rail = page.locator("#botTaskPanel")
                pin = rail.locator('[data-bot-key="grp:pinned"] .bot-matter-row')
                badge = pin.locator(".task-background")
                expect(badge).to_have_text("监控中")
                expect(pin.locator(".bot-row-quick-verify")).to_have_count(0)
                continuing = rail.locator('[data-bot-key="grp:background"] .task-background')
                scheduled_badge = continuing.filter(has_text="定时已启用")
                worker_badge = continuing.filter(has_text="后台运行中")
                expect(worker_badge).to_be_visible()
                expect(scheduled_badge).to_have_text("定时已启用")
                expect(rail.locator(".task-background")).to_have_count(3)
                assert pin.evaluate("""row => {
                    const rect = cls => row.querySelector(cls).getBoundingClientRect();
                    return rect('.bot-row-title').right <= rect('.task-background').left &&
                      rect('.task-background').right <= rect('.bot-row-pin-btn').left &&
                      row.scrollWidth <= row.clientWidth + 1 && row.clientHeight < 40;
                }""")
                pin.locator(".bot-matter-main").click()
                detail = page.locator("#appTitlebar .task-background")
                expect(detail).to_contain_text("查看进度")
                page.mouse.move(50, 800)
                page.wait_for_timeout(350)
                page.screenshot(path=output / "background-light.png")
                detail.click()
                expect(page.locator("#modalBody")).to_contain_text("1276")
                page.screenshot(path=output / "background-progress.png")
                page.locator("#close").click()
                progress.write_text(json.dumps(dict(status="running", heartbeat_at=now(), completed=1300, total=3847)))
                page.evaluate("() => refresh(true)")
                expect(page.locator(".bot-node-health-detail")).to_contain_text("1,300")
                badge.click()
                expect(page.locator("#modalBody")).to_contain_text("1300")
                page.locator("#close").click()
                page.evaluate("() => {applyTheme('dark'); applyBubbleSkin('codex'); render()}")
                expect(detail).to_be_visible()
                page.wait_for_timeout(300)
                page.screenshot(path=output / "background-dark.png")
                worker_badge.click()
                expect(page.locator("#modalBody")).to_contain_text("进程组")
                page.locator("#close").click()
                leader.stdin.close()
                page.wait_for_timeout(200)
                page.evaluate("() => refresh(true)")
                expect(worker_badge).to_have_count(0)
                with page.expect_response("**/api/pin") as unpin:
                    pin.locator(".bot-row-pin-btn").click()
                returned = unpin.value.json()["state"]["tasks"]
                assert next(t for t in returned if t["id"] == tid)["background_activity"]["artifact_id"]
                expect(rail.locator('[data-bot-key="grp:background"] .task-background')).to_have_count(2)
                page.set_viewport_size(dict(width=390, height=844))
                page.wait_for_timeout(400)
                page.evaluate("id => command('session','task:'+id)", tid)
                mobile = page.locator(".session-workspace > .task-background")
                expect(mobile).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.wait_for_function("() => !document.querySelector('#toast')?.textContent")
                page.screenshot(path=output / "background-mobile.png")
                progress.write_text('{"status":"done"}')
                page.evaluate("() => refresh(true)")
                expect(mobile).to_have_count(0)
                page.set_viewport_size(dict(width=1440, height=900))
                page.evaluate("() => command('page','bot')")
                expect(rail.locator(".task-background")).to_have_count(1)
                expect(rail.locator(".task-background")).to_have_text("定时已启用")
                scheduled_badge.click()
                page.wait_for_function("() => page === 'schedules' && Boolean(selectedScheduleId)")
                assert not errors, errors
                browser.close()
        finally:
            leader.stdin.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    verify(Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-background-ui")))
    print("PASS: task background UI")
