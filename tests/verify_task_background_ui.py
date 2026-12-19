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

from workbench import artifacts, providers, schedules, secretary_prep, secretary_store, smart_routing, task_background, work_tracks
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
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                       (tid,"turn_user","{}",now()-40))
            download = dict(started_at=now()-600,status="running", stage="downloading", total_bytes=112059752179,
                            completed_bytes=4261744659, free_bytes_now=16227078144,
                            current_file="video-archive/part-00002-of-00010.parquet",
                            dataset_count=6, verified_datasets=["catalog", "channels", "creators"])
            progress.write_text(json.dumps(dict(download, heartbeat_at=now()), indent=2))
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
                page.on("console", lambda msg: errors.append(msg.text) if "Content Security Policy" in msg.text else None)
                page.set_default_timeout(8000)
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url + "/#pair=ui-bg")
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => {applyTheme('light'); command('page','bot')}")
                rail = page.locator("#botTaskPanel")
                pin = rail.locator('[data-bot-key="grp:pinned"] .bot-matter-row')
                expect(rail.locator('[data-bot-key="grp:background"]')).to_have_count(0)
                activity = rail.locator('[data-bot-key="grp:pinned"] .bot-task-activity')
                expect(activity).to_contain_text("心跳")
                activity.locator(".bot-activity-toggle").click()
                expect(activity).to_contain_text("心跳正常")
                expect(activity).to_contain_text("原作业在新指令后仍有更新")
                expect(rail.locator(".bot-activity-detail")).to_have_count(1)
                progress.write_text(json.dumps(dict(status="running", started_at=now()-600, heartbeat_at=now(),
                                                    qualified=582, target=1000)))
                page.evaluate("() => refresh(true)")
                expect(activity).to_contain_text("582 / 1,000")
                page.mouse.move(50,800)
                page.wait_for_timeout(300)
                rail.screenshot(path=output / "background-activity.png")
                progress.write_text(json.dumps(dict(download, heartbeat_at=now()), indent=2))
                page.evaluate("() => refresh(true)")
                activity.locator(".bot-activity-toggle").click()
                badge = pin.locator(".task-background")
                expect(badge).to_have_text("监控中")
                expect(pin.locator(".bot-row-quick-verify")).to_have_count(0)
                continuing = rail.locator('.bot-matter-wrap .task-background')
                worker_badge = continuing.filter(has_text="后台运行中")
                expect(worker_badge).to_be_visible()
                expect(rail).not_to_contain_text("定时已启用")
                expect(rail.locator(".task-background")).to_have_count(2)
                assert pin.evaluate("""row => {
                    const rect = cls => row.querySelector(cls).getBoundingClientRect();
                    const proj = row.querySelector('.bot-row-proj');
                    const pinCs = getComputedStyle(row.querySelector('.bot-row-pin-btn'));
                    return Boolean(proj) && getComputedStyle(proj).display === 'none' &&
                      parseFloat(pinCs.opacity || '0') === 0 && pinCs.pointerEvents === 'none' &&
                      rect('.bot-row-title').right <= rect('.task-background').left &&
                      row.scrollWidth <= row.clientWidth + 1 && row.clientHeight < 40;
                }""")
                pin.hover()
                page.wait_for_timeout(140)
                assert pin.evaluate("""row => {
                    const rect = cls => row.querySelector(cls).getBoundingClientRect();
                    const proj = row.querySelector('.bot-row-proj');
                    const pinCs = getComputedStyle(row.querySelector('.bot-row-pin-btn'));
                    return Boolean(proj) && getComputedStyle(proj).display !== 'none' && rect('.bot-row-proj').width > 0 &&
                      parseFloat(pinCs.opacity || '0') > 0.7 && pinCs.pointerEvents === 'auto' &&
                      rect('.bot-row-title').right <= rect('.bot-row-proj').left &&
                      rect('.bot-row-proj').right <= rect('.task-background').left &&
                      rect('.task-background').right <= rect('.bot-row-pin-btn').left &&
                      row.scrollWidth <= row.clientWidth + 1 && row.clientHeight < 40;
                }""")
                pin.locator(".bot-matter-main").click()
                detail = page.locator("#appTitlebar .task-background")
                expect(detail).to_contain_text("查看进度")
                page.mouse.move(50, 800)
                page.wait_for_timeout(350)
                page.screenshot(path=output / "background-light.png")
                # Only emulate availability of the desktop bridge. No native file operations.
                page.evaluate("window.apliotNative.isNative = true")
                detail.click()
                panel = page.locator("#modal .task-progress")
                summary = panel.locator(".progress-summary")
                expect(page.locator("#modalTitle")).to_have_text("任务进度")
                expect(panel.locator(".art-task-jump")).to_have_count(0)
                for part in ("运行中", "下载中", "3.8%", "4.26 GB / 112.06 GB", "16.23 GB",
                             "已校验数据集 · 3 / 6", download["current_file"], "更新于"):
                    expect(summary).to_contain_text(part)
                expect(summary.locator("li")).to_have_text(download["verified_datasets"])
                expect(summary.get_by_role("progressbar")).to_have_attribute("value", "4261744659")
                expect(panel.locator(".art-code-box")).to_be_hidden()
                for action in ("deleteartifact", "nativereveal", "nativeopen"):
                    expect(panel.locator(f'[data-cmd="{action}"]')).to_be_visible()
                aid = panel.locator('[data-cmd="deleteartifact"]').get_attribute("data-key")
                page.evaluate("window.apliotNative.isNative = false")
                page.screenshot(path=output / "background-progress.png")
                panel.locator("summary").click()
                expect(panel.locator(".art-code-box")).to_contain_text("4261744659")
                expect(panel.locator("[data-copy-code]")).to_be_visible()
                expect(panel.locator('[data-cmd="jumpcollabtask"]')).to_have_attribute("data-key", tid)
                page.screenshot(path=output / "background-progress-source.png")
                with page.expect_download() as dl:
                    panel.locator(".art-dl-link").click()
                assert dl.value.path().read_bytes() == progress.read_bytes()
                source = panel.locator(".art-code-pre")
                source.evaluate("el => el.scrollTop = 24")
                previous_scroll = source.evaluate("el => el.scrollTop")
                assert previous_scroll > 0
                progress.write_text(json.dumps(dict(download, heartbeat_at=now(), completed_bytes=56029876090), indent=2))
                expect(summary).to_contain_text("50%", timeout=16000)
                expect(source).to_contain_text("56029876090")
                assert source.evaluate("el => el.scrollTop") == previous_scroll
                panel.locator("summary").click()
                progress.write_text(json.dumps(dict(status="running", heartbeat_at=now(), completed=1276, total=3847)))
                expect(summary).to_contain_text("1,276 / 3,847 项", timeout=16000)
                expect(summary).to_contain_text("33.2%")
                expect(panel.locator(".art-code-box")).to_be_hidden()
                page.locator("#close").click()
                page.evaluate("aid => command('previewartifact', aid)", aid)
                expect(panel).to_have_count(0)
                expect(page.locator("#modal .art-code-box")).to_be_visible()
                page.locator("#close").click()
                progress.write_text(json.dumps(dict(status="running", heartbeat_at=now(), completed=1300, total=3847)))
                page.evaluate("() => refresh(true)")
                expect(page.locator(".bot-node-status-bar .bot-node-health-pill")).to_have_count(0)
                expect(page.locator(".bot-node-health-detail")).to_contain_text("1,300")
                badge.click()
                expect(summary).to_contain_text("1,300 / 3,847 项")
                page.locator("#close").click()
                page.evaluate("() => {applyTheme('dark'); applyBubbleSkin('codex'); render()}")
                expect(detail).to_be_visible()
                page.wait_for_timeout(300)
                page.screenshot(path=output / "background-dark.png")
                progress.write_text(json.dumps(dict(download, heartbeat_at=now()), indent=2))
                badge.click()
                expect(summary).to_contain_text("3.8%")
                page.screenshot(path=output / "background-progress-dark.png")
                page.locator("#close").click()
                worker_badge.click()
                expect(page.locator("#modalBody")).to_contain_text("进程组")
                page.locator("#close").click()
                leader.stdin.close()
                page.wait_for_timeout(200)
                page.evaluate("() => refresh(true)")
                expect(worker_badge).to_have_count(0)
                pin.hover()
                page.wait_for_timeout(140)
                with page.expect_response("**/api/pin") as unpin:
                    pin.locator(".bot-row-pin-btn").click()
                returned = unpin.value.json()["state"]["tasks"]
                assert next(t for t in returned if t["id"] == tid)["background_activity"]["artifact_id"]
                expect(rail.locator('[data-bot-key="grp:running"] .task-background')).to_have_count(1)
                expect(rail.locator('[data-bot-key="grp:followup"] .task-background')).to_have_count(0)
                page.set_viewport_size(dict(width=390, height=844))
                page.wait_for_timeout(400)
                page.evaluate("id => command('session','task:'+id)", tid)
                mobile = page.locator(".session-workspace > .task-background")
                expect(mobile).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.wait_for_function("() => !document.querySelector('#toast')?.textContent")
                page.screenshot(path=output / "background-mobile.png")
                long_file = "video-archive/channel-statistics/2026-12/part-00012-of-00020.parquet"
                progress.write_text(json.dumps(dict(download, heartbeat_at=now(), current_file=long_file), indent=2))
                mobile.click()
                expect(summary).to_contain_text(long_file)
                assert panel.evaluate("p => p.scrollWidth <= p.clientWidth + 1")
                page.screenshot(path=output / "background-progress-mobile.png")
                panel.locator("summary").click()
                expect(panel.locator(".art-code-box")).to_be_visible()
                assert panel.evaluate("p => p.scrollWidth <= p.clientWidth + 1")
                page.locator("#close").click()
                progress.write_text(json.dumps(dict(status="running", heartbeat_at=now(), total_bytes=0,
                                                    completed_bytes=0, free_bytes_now=0, current_file="<img src=x>")))
                mobile.click()
                expect(summary).to_contain_text("<img src=x>")
                expect(summary.locator("img, progress")).to_have_count(0)
                expect(summary).to_contain_text("0 B")
                progress.write_text(json.dumps(dict(status="done", heartbeat_at=now(), completed=3, total=3)))
                expect(summary.locator(".pill-status")).to_have_text("已完成", timeout=16000)
                expect(summary).to_contain_text("100%")
                page.locator("#close").click()
                page.evaluate("() => refresh(true)")
                expect(mobile).to_have_count(0)
                page.set_viewport_size(dict(width=1440, height=900))
                page.evaluate("() => command('page','bot')")
                expect(rail.locator(".task-background")).to_have_count(0)
                expect(rail.locator(".bot-task-activity")).to_have_count(0)
                assert not errors, errors
                browser.close()
        finally:
            leader.stdin.close()
            server.shutdown()
            server.server_close()
    verify_combined_async_and_running(output)


def verify_combined_async_and_running(output):
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_BROWSER_POOL_DIR": str(Path(folder) / "browser-pool"),
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
    }):
        store = Store(folder)
        stamp = now()
        with store.tx() as db:
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("ui-bg-combo"), stamp + 900))
            db.executemany(
                "INSERT OR REPLACE INTO lines(id, name) VALUES(?, ?)",
                [("veeco", "veeco"), ("vmeg-tkp", "vmeg-tkp")],
            )

            # 1. Pinned task with foreground running turn + 3 work_track_items (03 待推进 0/3) + live async monitor
            combo_tid = create_candidate(
                db,
                dict(line="veeco", title="使用 /vmeg-outreach-skill", body="继续向此前规划的播客渠道检索并监控配额", flow="quick", agent="codex"),
            )
            confirm(db, [{"id": combo_tid, "version": 1}])
            smart_routing.save_task_dispatch(db, combo_tid, dict(tier="L1", label="单体直出"))
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (stamp - 15, combo_tid))
            db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (combo_tid, "turn_user", "{}", stamp - 30))
            work_tracks.enable_track(
                db,
                {
                    "entity_kind": "task",
                    "entity_id": combo_tid,
                    "auto_prefill": False,
                    "items": [
                        {"title": "扩充播客检索列表", "status": "todo"},
                        {"title": "筛选多语种线索", "status": "todo"},
                        {"title": "核实采购权与意愿", "status": "todo"},
                    ],
                },
                store_root=store.root,
            )
            combo_prog = artifacts.task_workspace(store.root, "veeco", combo_tid) / "outreach-progress.json"
            combo_prog.write_text(json.dumps(dict(status="running", started_at=stamp - 600, heartbeat_at=stamp, qualified=692, target=1000)))
            artifacts.scan_and_sync_artifacts(db, store.root, "veeco", combo_tid)

            # 2. Done single task with live async monitor (moves to grp:running without foreground spinner)
            bg_only_tid = create_candidate(
                db,
                dict(line="veeco", title="仅后台监控无前景执行", body="后台长跑采集", flow="build", agent="codex"),
            )
            confirm(db, [{"id": bg_only_tid, "version": 1}])
            smart_routing.save_task_dispatch(db, bg_only_tid, dict(tier="L1", label="单体直出"))
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 90, bg_only_tid))
            db.execute("INSERT INTO deliveries VALUES(?,?,?,?)", (bg_only_tid, "后台采集已启动。", "", stamp - 90))
            bg_prog = artifacts.task_workspace(store.root, "veeco", bg_only_tid) / "bg-only-progress.json"
            bg_prog.write_text(json.dumps(dict(status="running", started_at=stamp - 400, heartbeat_at=stamp, completed=120, total=500)))
            artifacts.scan_and_sync_artifacts(db, store.root, "veeco", bg_only_tid)

            # 3. Stale heartbeat task
            stale_tid = create_candidate(
                db,
                dict(line="vmeg-tkp", title="心跳过期告警验证任务", body="监控心跳停止", flow="build", agent="codex"),
            )
            confirm(db, [{"id": stale_tid, "version": 1}])
            smart_routing.save_task_dispatch(db, stale_tid, dict(tier="L1", label="单体直出"))
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 200, stale_tid))
            db.execute("INSERT INTO deliveries VALUES(?,?,?,?)", (stale_tid, "后台任务已启动。", "", stamp - 200))
            stale_prog = artifacts.task_workspace(store.root, "vmeg-tkp", stale_tid) / "stale-progress.json"
            stale_prog.write_text(json.dumps(dict(status="running", started_at=stamp - 500, heartbeat_at=stamp - 150, completed=10, total=100)))
            artifacts.scan_and_sync_artifacts(db, store.root, "vmeg-tkp", stale_tid)

            # 4. Failed background job task
            failed_tid = create_candidate(
                db,
                dict(line="vmeg-tkp", title="后台失败告警验证任务", body="监控作业失败", flow="build", agent="codex"),
            )
            confirm(db, [{"id": failed_tid, "version": 1}])
            smart_routing.save_task_dispatch(db, failed_tid, dict(tier="L1", label="单体直出"))
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 180, failed_tid))
            db.execute("INSERT INTO deliveries VALUES(?,?,?,?)", (failed_tid, "后台任务已启动。", "", stamp - 180))
            failed_prog = artifacts.task_workspace(store.root, "vmeg-tkp", failed_tid) / "failed-progress.json"
            failed_prog.write_text(json.dumps(dict(status="failed", started_at=stamp - 400, heartbeat_at=stamp, completed=4, total=10)))
            artifacts.scan_and_sync_artifacts(db, store.root, "vmeg-tkp", failed_tid)

            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            combo_mat = secretary_store.find_matter_by_link(db, "task", combo_tid)
            assert combo_mat is not None
            set_pinned(db, "matter", combo_mat["id"])
            for extra_tid in (bg_only_tid, stale_tid, failed_tid):
                m_extra = secretary_store.find_matter_by_link(db, "task", extra_tid)
                assert m_extra is not None
                secretary_prep.auto_verify_matter(db, m_extra["id"], expected_revision=m_extra["revision"])

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                page = browser.new_page(viewport=dict(width=1440, height=900), device_scale_factor=2)
                errors = []
                page.on("pageerror", lambda err: errors.append(str(err)))
                page.on("console", lambda msg: errors.append(msg.text) if "Content Security Policy" in msg.text else None)
                page.set_default_timeout(8000)
                url = f"http://127.0.0.1:{server.server_port}"
                page.goto(url + "/#pair=ui-bg-combo")
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.loaded")

                rail = page.locator("#botTaskPanel")
                pinned_grp = rail.locator('[data-bot-key="grp:pinned"]')
                combo_wrap = pinned_grp.locator(".bot-matter-wrap", has_text="使用 /vmeg-outreach-skill").first
                combo_row = combo_wrap.locator("> .bot-matter-row.has-tree.has-background")
                expect(combo_row).to_be_visible()

                # Expand parent tree if not already expanded
                caret = combo_row.locator(".bot-tree-caret-btn")
                if caret.get_attribute("aria-expanded") != "true":
                    caret.click()
                page.mouse.move(50, 800)
                page.wait_for_timeout(140)
                rail.screenshot(path=output / "combo-resting-light.png", animations="disabled")

                # 1) Tree-integrated activity branch: zero dangling sibling activity, unified spine & alignment
                expect(combo_wrap.locator("> .bot-task-activity")).to_have_count(0)
                tree = combo_wrap.locator("> .bot-tree-children.is-relational")
                expect(tree).to_be_visible()
                act_branch = tree.locator("> .bot-tree-branch.is-activity-branch")
                expect(act_branch).to_have_count(1)
                act_box = act_branch.locator(".bot-task-activity.is-in-tree")
                expect(act_box).to_be_visible()
                expect(act_box.locator(".bot-activity-label")).to_have_text("后台 692 / 1,000")
                expect(act_box.locator(".bot-activity-meta")).to_contain_text("心跳")
                expect(combo_row.locator(".bg-st-ico.is-running")).to_be_visible()
                expect(combo_row.locator(".task-background")).to_have_text("监控中")

                geom = pinned_grp.evaluate(
                    """grp => {
                        const row = grp.querySelector('.bot-matter-row.has-tree.has-background');
                        const title = row.querySelector('.bot-row-title').getBoundingClientRect();
                        const badge = row.querySelector('.task-background').getBoundingClientRect();
                        const cnt = grp.querySelector('.bot-v4-grp-cnt').getBoundingClientRect();
                        const actBranch = grp.querySelector('.bot-tree-branch.is-activity-branch');
                        const stgBranch = grp.querySelector('.bot-tree-branch.is-stage-branch');
                        const actToggle = actBranch.querySelector('.bot-activity-toggle');
                        const stgRow = stgBranch.querySelector('.bot-tree-stage-row');
                        const actCaret = actToggle.querySelector('.bot-activity-caret').getBoundingClientRect();
                        const stgCaret = stgRow.querySelector('.bot-tree-stage-caret').getBoundingClientRect();
                        const actGlyph = actToggle.querySelector('.bot-activity-glyph').getBoundingClientRect();
                        const stgGlyph = stgRow.querySelector('.bot-row-glyph').getBoundingClientRect();
                        const actMeta = actToggle.querySelector('.bot-activity-meta').getBoundingClientRect();
                        const stgMeta = stgRow.querySelector('.bot-row-meta').getBoundingClientRect();
                        return {
                            firstIsActivity: actBranch.parentElement.firstElementChild === actBranch,
                            titleGap: badge.left - title.right,
                            rowHeight: row.getBoundingClientRect().height,
                            rowOverflow: row.scrollWidth - row.clientWidth,
                            badgeRightVsStageMeta: Math.abs(badge.right - stgMeta.right),
                            badgeRightVsGroupCnt: Math.abs(badge.right - cnt.right),
                            actMetaRightVsStageMeta: Math.abs(actMeta.right - stgMeta.right),
                            branchLeftDiff: Math.abs(actBranch.getBoundingClientRect().left - stgBranch.getBoundingClientRect().left),
                            caretLeftDiff: Math.abs(actCaret.left - stgCaret.left),
                            glyphLeftDiff: Math.abs(actGlyph.left - stgGlyph.left),
                            toggleHeight: actToggle.getBoundingClientRect().height,
                        };
                    }"""
                )
                assert geom["firstIsActivity"], geom
                assert geom["titleGap"] >= 4, f"Badge too close to title: {geom}"
                assert geom["rowHeight"] < 40 and geom["rowOverflow"] <= 1, geom
                assert geom["badgeRightVsStageMeta"] <= 1.5, geom
                assert geom["badgeRightVsGroupCnt"] <= 1.5, geom
                assert geom["actMetaRightVsStageMeta"] <= 1.5, geom
                assert geom["branchLeftDiff"] <= 1.0, geom
                assert geom["caretLeftDiff"] <= 1.0, geom
                assert geom["glyphLeftDiff"] <= 1.0, geom
                assert 22 <= geom["toggleHeight"] <= 30, geom

                # Expand activity detail card inside tree & verify zero overlap + alignment
                act_box.locator(".bot-activity-toggle").click()
                expect(act_box).to_have_class(re_compile_contains("is-open"))
                expect(act_box.locator(".bot-activity-detail")).to_be_visible()
                expect(act_box.locator(".bot-activity-detail")).to_contain_text("心跳正常")
                detail_geom = combo_wrap.evaluate(
                    """wrap => {
                        const det = wrap.querySelector('.bot-activity-detail').getBoundingClientRect();
                        const stg = wrap.querySelector('.bot-tree-stage-row').getBoundingClientRect();
                        const stgMeta = wrap.querySelector('.bot-tree-stage-row .bot-row-meta').getBoundingClientRect();
                        return {
                            detBottomVsStageTop: stg.top - det.bottom,
                            detRightVsStageMeta: Math.abs(det.right - stgMeta.right),
                            overflow: wrap.scrollWidth - wrap.clientWidth,
                        };
                    }"""
                )
                assert detail_geom["detBottomVsStageTop"] >= 0, detail_geom
                assert detail_geom["detRightVsStageMeta"] <= 1.5, detail_geom
                assert detail_geom["overflow"] <= 1, detail_geom

                page.mouse.move(50, 800)
                page.wait_for_timeout(120)
                rail.screenshot(path=output / "combo-light.png", animations="disabled")

                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                page.wait_for_timeout(120)
                rail.screenshot(path=output / "combo-dark.png", animations="disabled")

                act_box.locator(".bot-activity-toggle").click()
                expect(act_box.locator(".bot-activity-detail")).to_have_count(0)

                # 2) Collapsed stage retains active highlight when a child node inside it is selected
                stg_row = tree.locator(".bot-tree-stage-row").first
                if stg_row.get_attribute("aria-expanded") != "true":
                    stg_row.click()
                first_leaf = tree.locator(".bot-tree-child", has_text="扩充播客检索列表").first
                first_leaf.click()
                expect(first_leaf).to_have_class(re_compile_contains("is-active"))
                expect(combo_row).to_have_class(re_compile_contains("has-active-child"))
                # Collapse the stage while child remains selected
                stg_row.click()
                expect(stg_row).to_have_attribute("aria-expanded", "false")
                expect(stg_row).to_have_class(re_compile_contains("is-active"))
                expect(combo_row).to_have_class(re_compile_contains("has-active-child"))
                expect(stg_row).not_to_have_css("background-color", "rgba(0, 0, 0, 0)")
                expect(stg_row).not_to_have_css("background-color", "transparent")

                # Collapse entire parent tree -> no dangling activity row, parent keeps spinner + badge + active highlight
                caret.click()
                expect(combo_wrap.locator(".bot-tree-children")).to_have_count(0)
                expect(combo_wrap.locator(".bot-task-activity")).to_have_count(0)
                expect(combo_row.locator(".bg-st-ico.is-running")).to_be_visible()
                expect(combo_row.locator(".task-background")).to_have_text("监控中")
                expect(combo_row).to_have_class(re_compile_contains("is-active"))
                assert "has-active-child" not in (combo_row.get_attribute("class") or "")

                # Re-expand parent tree and verify hover preview card preserves both foreground + background states
                caret.click()
                expect(combo_wrap.locator(".bot-tree-children.is-relational")).to_be_visible()
                combo_row.hover()
                page.wait_for_timeout(160)
                preview_card = page.locator("#apPreviewCard.is-open")
                expect(preview_card).to_be_visible()
                expect(preview_card).to_contain_text("进行中")
                expect(preview_card).to_contain_text("监控中")
                hover_geom = combo_row.evaluate(
                    """row => {
                        const title = row.querySelector('.bot-row-title').getBoundingClientRect();
                        const proj = row.querySelector('.bot-row-proj').getBoundingClientRect();
                        const badge = row.querySelector('.task-background').getBoundingClientRect();
                        const pin = row.querySelector('.bot-row-pin-btn').getBoundingClientRect();
                        const stop = row.querySelector('.bot-row-stop-btn')?.getBoundingClientRect();
                        return {
                            projWidth: proj.width,
                            titleToProj: proj.left - title.right,
                            projToBadge: badge.left - proj.right,
                            badgeToPin: pin.left - badge.right,
                            pinToStop: stop ? (stop.left - pin.right) : 99,
                            overflow: row.scrollWidth - row.clientWidth,
                            height: row.getBoundingClientRect().height,
                        };
                    }"""
                )
                assert hover_geom["projWidth"] > 0 and hover_geom["titleToProj"] >= 0, hover_geom
                assert hover_geom["projToBadge"] >= 4 and hover_geom["badgeToPin"] >= 2 and hover_geom["pinToStop"] >= 2, hover_geom
                assert hover_geom["overflow"] <= 1 and hover_geom["height"] < 40, hover_geom

                # 3) Background-only task in grp:running does NOT show foreground spinner, shows standalone tree-aligned activity
                running_grp = rail.locator('[data-bot-key="grp:running"]')
                bg_only_wrap = running_grp.locator(".bot-matter-wrap", has_text="仅后台监控无前景执行").first
                expect(bg_only_wrap).to_be_visible()
                expect(bg_only_wrap.locator(".bot-row-live-ico")).to_have_count(0)
                expect(bg_only_wrap.locator(".task-background")).to_have_text("监控中")
                expect(bg_only_wrap.locator(".bot-task-activity.is-standalone.has-caret-slot")).to_be_visible()
                bg_only_wrap.locator(".bot-matter-row").hover()
                page.wait_for_timeout(140)
                expect(page.locator("#apPreviewCard.is-open")).to_contain_text("监控中")
                assert "进行中" not in page.locator("#apPreviewCard.is-open").inner_text()

                # 4) Alert (stale) and Failed badges use distinct warn/danger surface colors (not live blue)
                blocked_grp = rail.locator('[data-bot-key="grp:blocked"]')
                live_bg = combo_row.locator(".task-background").evaluate("el => getComputedStyle(el).backgroundColor")
                stale_wrap = blocked_grp.locator(".bot-matter-wrap", has_text="心跳过期告警验证任务").first
                stale_badge = stale_wrap.locator(".task-background.is-alert")
                expect(stale_badge).to_have_text("心跳过期")
                assert "is-failed" not in (stale_badge.get_attribute("class") or "")
                expect(stale_wrap.locator(".bot-task-activity.is-alert")).to_be_visible()
                stale_bg = stale_badge.evaluate("el => getComputedStyle(el).backgroundColor")
                assert stale_bg != live_bg, f"Stale badge kept live blue background: {stale_bg} == {live_bg}"

                failed_wrap = blocked_grp.locator(".bot-matter-wrap", has_text="后台失败告警验证任务").first
                failed_badge = failed_wrap.locator(".task-background.is-alert.is-failed")
                expect(failed_badge).to_have_text("后台失败")
                expect(failed_wrap.locator(".bot-task-activity.is-alert.is-failed")).to_be_visible()
                failed_bg = failed_badge.evaluate("el => getComputedStyle(el).backgroundColor")
                assert failed_bg != live_bg and failed_bg != stale_bg, (
                    f"Failed badge color collision: live={live_bg}, stale={stale_bg}, failed={failed_bg}"
                )

                # 5) Search results distinguish combined foreground + background vs pure background/failed
                rail.locator('[data-cmd="botv4togglesearch"]').click()
                search_inp = rail.locator("#botV4SearchInput")
                search_inp.fill("vmeg-outreach-skill")
                expect(rail.locator(".bot-search-item", has_text="使用 /vmeg-outreach-skill").locator(".bot-search-st")).to_have_text("进行中 · 监控中 0/3")
                search_inp.fill("仅后台监控")
                expect(rail.locator(".bot-search-item", has_text="仅后台监控无前景执行").locator(".bot-search-st")).to_have_text("监控中")
                search_inp.fill("后台失败告警")
                expect(rail.locator(".bot-search-item", has_text="后台失败告警验证任务").locator(".bot-search-st")).to_have_text("后台失败")
                rail.locator('[data-cmd="botv4searchclear"]').click()

                # 6) Mobile 390x844 verification & screenshot
                page.set_viewport_size(dict(width=390, height=844))
                page.wait_for_timeout(200)
                page.evaluate("() => { handleBotCommand('botmobrail', ''); }")
                page.wait_for_timeout(250)
                expect(rail).to_be_visible()
                mob_overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert mob_overflow <= 1, f"Mobile horizontal overflow: {mob_overflow}"
                page.screenshot(path=output / "combo-mobile.png", animations="disabled")

                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            server.server_close()


def re_compile_contains(token):
    import re
    return re.compile(rf"(?:^|\s){re.escape(token)}(?:\s|$)")


if __name__ == "__main__":
    verify(Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-background-ui")))
    print("PASS: task background UI")
