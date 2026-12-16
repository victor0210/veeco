"""Playwright E2E & visual verification for Goal Card polish, progress bar palette, and outer quick-verify flows."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import expect, sync_playwright
from workbench import line_context, providers, secretary_prep
from workbench.server import handler, mutate
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-goal-card-qv-ui-") as td, patch.dict(os.environ, {
        "APLIOT_AGENT_MODE": "local",
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
    }):
        store = Store(td)
        ts = now()
        start_d = (datetime.now() - timedelta(days=8)).strftime("%Y-%m-%d")
        due_d1 = (datetime.now() + timedelta(days=12)).strftime("%Y-%m-%d")
        due_d2 = (datetime.now() + timedelta(days=16)).strftime("%Y-%m-%d")
        due_d3 = (datetime.now() + timedelta(days=5)).strftime("%Y-%m-%d")

        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("goal-qv-ui"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES('veeco','veeco',0,1)")
            proj_dir = Path(td) / "projects" / "veeco"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "veeco", "root_path": str(proj_dir), "name": "veeco"})

            # Goal 1: `review` (100%, 待终验) — Agent goal with pending verify final_review & milestone
            g_rev = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "调研并体验 10 个音视频翻译竞品",
                    "start_date": start_d,
                    "due": due_d1,
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1 · 调研与输出"}],
                    "milestones": [
                        {"id": "m1", "phase_id": "p1", "title": "资料收集与口径核对", "owner_type": "agent", "owner_label": "本地 Agent", "status": "done", "progress": 100},
                        {"id": "m2", "phase_id": "p1", "title": "结构化结论与行动方案产出", "owner_type": "agent", "owner_label": "本地 Agent", "status": "done", "progress": 100},
                    ],
                    "request_id": "seed-g-rev",
                },
            )
            gid_rev = g_rev["id"]
            t_m2 = create_candidate(db, {"line": "personal", "goal": gid_rev, "title": "结构化结论与行动方案产出", "body": "完成后等我亲自验收", "flow": "brief"}, external=f"goal:{gid_rev}:m:m2")
            t_fr = create_candidate(db, {"line": "personal", "goal": gid_rev, "title": "终验：调研并体验 10 个音视频翻译竞品", "body": "终验汇总", "flow": "brief"}, external=f"goal:{gid_rev}:final_review")
            confirm(db, [{"id": t_m2, "version": 1}, {"id": t_fr, "version": 1}])
            for tid in (t_m2, t_fr):
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts - 30, tid))
                db.execute("INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)", (tid, "交付已完成，请人工核验。", "sha", ts - 30))
            spec_rev = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid_rev,)).fetchone())
            ms_rev = json.loads(spec_rev["milestones_json"])
            ms_rev[1]["task_id"] = t_m2
            db.execute("UPDATE goal_specs SET status='review', milestones_json=?, updated=? WHERE goal=?", (json.dumps(ms_rev, ensure_ascii=False), ts - 20, gid_rev))

            # Goal 2: `active` (50%, 推进中) — Human + Agent hybrid / life goal
            g_life = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "本周力量训练 3 次并整理饮食记录",
                    "start_date": start_d,
                    "due": due_d2,
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1 · 日常打卡"}],
                    "milestones": [
                        {"id": "l1", "phase_id": "p1", "title": "周二周四完成两次核心训练", "owner_type": "me", "owner_label": "我", "status": "done", "progress": 100},
                        {"id": "l2", "phase_id": "p1", "title": "周末完成第 3 练并复盘饮食", "owner_type": "me", "owner_label": "我", "status": "pending", "progress": 0},
                    ],
                    "request_id": "seed-g-life",
                },
            )
            gid_life = g_life["id"]

            # Goal 3: `warn` (33%, 1 处卡点) — Org goal with blocked milestone
            g_warn = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "veeco",
                    "scope": "org",
                    "title": "Veeco v0.3.0 团队协作与目标发布",
                    "start_date": start_d,
                    "due": due_d3,
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1 · 联调发版"}],
                    "milestones": [
                        {"id": "w1", "phase_id": "p1", "title": "Org Hub 私网联机打通", "owner_type": "agent", "owner_label": "Antigravity", "status": "done", "progress": 100},
                        {"id": "w2", "phase_id": "p1", "title": "飞书交互卡权限边界确认", "owner_type": "external", "owner_label": "林川·飞书", "owner_tone": "warn", "status": "blocked", "progress": 25},
                        {"id": "w3", "phase_id": "p1", "title": "三态回归与发版签字", "owner_type": "me", "owner_label": "我", "status": "pending", "progress": 0, "deps": ["w2"]},
                    ],
                    "request_id": "seed-g-warn",
                },
            )
            gid_warn = g_warn["id"]

            # Goal 4: Already `done` goal — should land in collapsible `已达成` section, never hanging in active list
            g_done = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "读完《Designing Data-Intensive Applications》前四章",
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "阶段 1"}],
                    "milestones": [
                        {"id": "d1", "phase_id": "p1", "title": "读完并整理读书笔记", "owner_type": "me", "owner_label": "我", "status": "done", "progress": 100},
                    ],
                    "request_id": "seed-g-done",
                },
            )
            gid_done = g_done["id"]
            mutate(db, "/api/goal/action", {"id": gid_done, "action": "complete", "revision": g_done["goal"]["revision"]})

            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, daemon=True)
        th.start()
        try:
            url = f"http://127.0.0.1:{port}"
            with sync_playwright() as p:
                endpoint = os.getenv("VEECO_TEST_CDP_URL")
                browser = p.chromium.connect_over_cdp(endpoint) if endpoint else p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                console_errs: list[str] = []
                page_errs: list[str] = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))

                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "goal-qv-ui", "device": "verify-goal-qv"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                console_errs.clear()
                page_errs.clear()

                # 1. Start in Light mode -> verify `事项` tab quick-verify inline buttons on `待验收` rows
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector(".bgt-rail-tabs", timeout=10000)
                expect(page.locator(".bot-row-quick-verify.is-verify")).to_have_count(2)
                page.wait_for_timeout(200)
                if out_dir:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "1-matters-quick-verify-light.png"))

                # 2. Switch to `专项` tab -> verify one prioritized list + 1 DEFAULT-COLLAPSED `已达成` goal (zero subbar)
                goals_tab = page.locator('.bgt-rail-tab[data-key="goals"]')
                expect(goals_tab).to_contain_text("3")
                goals_tab.click()
                expect(page.locator(".bgt-dir-subbar")).to_have_count(0)
                expect(page.locator('#botTaskList [data-goal-scope]')).to_have_count(0)
                expect(page.locator('[data-bot-key="goals-dir-list"]')).to_have_count(1)
                expect(page.locator('.bgt-dir-card').first).to_have_attribute('data-key', gid_warn)

                def check_creation_above_list():
                    action = page.locator('#botTaskPanel [data-cmd="botgoalcanvascreate"]')
                    expect(action).to_have_count(1)
                    expect(action).to_have_text("+ New Goal")
                    expect(action).to_be_in_viewport(ratio=1)
                    positions = page.locator('#botTaskList').evaluate("""list => {
                        const rail = list.closest('#botTaskPanel');
                        const header = rail.querySelector('.bgt-dir-create');
                        const tabs = rail.querySelector('.bgt-rail-tabs');
                        const top = header.getBoundingClientRect().top;
                        const extra = document.createElement('div');
                        const row = list.querySelector('.bgt-dir-card');
                        for (let i=0; i<24; ++i) extra.append(row.cloneNode(true));
                        list.append(extra);
                        list.scrollTop = list.scrollHeight;
                        const results = {
                            scrolled: list.scrollTop, moved: header.getBoundingClientRect().top - top,
                            gap: top - tabs.getBoundingClientRect().bottom,
                            overlap: header.getBoundingClientRect().bottom - list.getBoundingClientRect().top,
                            clipped: extra.lastChild.getBoundingClientRect().bottom - list.getBoundingClientRect().bottom,
                        };
                        extra.remove();
                        list.scrollTop = 0;
                        return results;
                    }""")
                    assert positions['scrolled'] > 0 and abs(positions['moved']) < 1, positions
                    assert abs(positions['gap']) <= 1 and max(positions['overlap'],positions['clipped']) <= 1, positions

                check_creation_above_list()
                expect(page.locator('[data-bot-key="goals-dir-list"] .bgt-dir-card')).to_have_count(3)
                expect(page.locator(".bgt-dir-completed-cnt")).to_have_text("1")
                expect(page.locator(".bgt-dir-completed-head")).to_have_attribute("aria-expanded", "false")
                expect(page.locator(".bgt-dir-card.is-done-card")).to_have_count(0)

                # Expand `已达成` section temporarily so all 4 tones (`accent`, `active`, `warn`, `done`) are visible for light/dark comparison
                page.locator('[data-cmd="botgoalcompletedtoggle"]').click()
                expect(page.locator(".bgt-dir-completed-head")).to_have_attribute("aria-expanded", "true")
                expect(page.locator(".bgt-dir-card.is-done-card")).to_have_count(1)

                # Verify distinct progress bar tones (no longer all emerald green!)
                tones = page.evaluate("""() => ({
                    rev: Boolean(document.querySelector('.bgt-dir-card.is-tone-accent .bgt-time-fill.is-accent')),
                    act: Boolean(document.querySelector('.bgt-dir-card.is-tone-active .bgt-time-fill.is-active')),
                    warn: Boolean(document.querySelector('.bgt-dir-card.is-tone-warn .bgt-time-fill.is-warn')),
                    inlineStyles: document.querySelectorAll('[style*="linear-gradient"]').length,
                })""")
                assert tones["rev"] and tones["act"] and tones["warn"], f"Missing expected tones: {tones}"
                assert tones["inlineStyles"] == 0, "CSP check: zero inline style gradients"

                page.wait_for_timeout(220)
                if out_dir:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "2-goal-cards-light.png"))

                # 3. Switch to Dark + Codex skin -> capture Goal Directory & Matters quick-verify
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); }")
                page.wait_for_timeout(240)
                if out_dir:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "3-goal-cards-dark-codex.png"))

                # 4. Open Goal Tree for `gid_life` -> test inline circular node checkmark & outer Goal Card `验收`
                page.locator(f'.bgt-dir-card[data-key="{gid_life}"] .bgt-dc-main').click()
                if page.locator(".gchat-more:visible").count():
                    page.locator(".gchat-more:visible").click()
                    page.locator('#apPopover [data-act="tree"]').click()
                expect(page.locator("#bgtTreeBoard")).to_be_visible()
                expect(page.locator(".bgt-node-check-btn")).to_have_count(2)
                page.wait_for_timeout(250)
                if out_dir:
                    page.screenshot(path=str(out_dir / "4-goal-tree-inline-verify-dark.png"))

                # Return to Goal Directory & click outer `验收` directly on life goal card without opening any task!
                page.locator('[data-cmd="botgoalback"]').click()
                expect(page.locator('[data-bot-key="goals-dir-list"] .bgt-dir-card')).to_have_count(3)
                page.locator(f'.bgt-dir-card[data-key="{gid_life}"] .bgt-dc-verify-btn').click()
                expect(page.locator('[data-bot-key="goals-dir-list"] .bgt-dir-card')).to_have_count(2, timeout=5000)
                expect(page.locator(".bgt-dir-completed-cnt")).to_have_text("2")

                # 5. Switch to `事项` tab -> click outer quick-verify `✓` on `终验` matter -> auto-completes `gid_rev` AND archives `t_m2` matter!
                page.locator('.bgt-rail-tab[data-key="matters"]').click()
                expect(page.locator(".bot-row-quick-verify.is-verify")).to_have_count(2)
                # Click quick verify on the `终验：调研并体验` row (reason badge moves off list row into hover card / detail titlebar)
                fr_row = page.locator('.bot-matter-row:has-text("终验：调研并体验")')
                expect(fr_row.locator('.bot-row-meta')).to_have_count(0)
                expect(fr_row.locator('.bot-matter-main')).to_have_attribute("data-tip-status", "待验收 · 目标终验")
                fr_row_btn = fr_row.locator('.bot-row-quick-verify')
                assert fr_row_btn.evaluate("el => parseFloat(getComputedStyle(el).opacity || '0')") == 0
                fr_row.hover()
                page.wait_for_timeout(150)
                assert fr_row_btn.evaluate("el => parseFloat(getComputedStyle(el).opacity || '0')") > 0.7
                expect(fr_row_btn).to_be_visible()
                fr_row_btn.click()
                # Both `终验` AND leftover milestone `结构化结论与行动方案产出` verify matters are archived automatically!
                expect(page.locator(".bot-row-quick-verify.is-verify")).to_have_count(0, timeout=5000)

                # Switch back to `目标` tab -> `gid_rev` has automatically moved from active list to `已达成` (`3`)!
                # Reset `completedOpen = false` to verify default collapsed state both with active goals AND when 0 active goals remain!
                page.evaluate("() => { botGoalsState.completedOpen = false; render(); }")
                page.locator('.bgt-rail-tab[data-key="goals"]').click()
                expect(page.locator('[data-bot-key="goals-dir-list"] .bgt-dir-card')).to_have_count(1, timeout=5000)
                expect(page.locator(".bgt-dir-completed-cnt")).to_have_text("3")
                expect(page.locator(".bgt-dir-completed-head")).to_have_attribute("aria-expanded", "false")
                expect(page.locator(".bgt-dir-card.is-done-card")).to_have_count(0)

                # 6. Mobile 390x844 check (Light mode, with `已达成` cleanly collapsed by default and no toast covering header)
                page.evaluate("() => { if (typeof toast === 'function') toast(''); applyTheme('light'); applyBubbleSkin('auto'); botState.mobileRailOpen = true; render(); }")
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(280)
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                check_creation_above_list()
                assert overflow <= 2, f"Mobile horizontal overflow detected: {overflow}px"
                if out_dir:
                    page.screenshot(path=str(out_dir / "5-mobile-goal-cards-390.png"))

                # 7. Verify 0-active-goals state: `已达成` STILL stays collapsed by default, the large creation prompt appears above history, and toggles cleanly!
                page.set_viewport_size({"width": 1440, "height": 900})
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); botState.mobileRailOpen = false; render(); }")
                page.locator(f'.bgt-dir-card[data-key="{gid_warn}"] .bgt-dc-verify-btn').click()
                intro = page.locator("#botTaskPanel > .bgt-dir-create.is-empty")
                expect(intro.locator(".bgt-dir-avatar")).to_be_visible(timeout=5000)
                expect(intro.locator(".bgt-dir-cta")).to_have_text("+ 新建专项")
                expect(page.locator("#botTaskPanel")).not_to_contain_text("暂无进行中的专项")
                assert intro.evaluate("el=>el.getBoundingClientRect().bottom<=document.querySelector('.bgt-dir-completed').getBoundingClientRect().top")
                expect(page.locator('#botTaskPanel [data-cmd="botgoalcanvascreate"]')).to_have_count(1)
                expect(page.locator('#botTaskList button[data-cmd="botgoalopencreate"]')).to_have_count(0)
                expect(page.locator(".bgt-dir-completed-cnt")).to_have_text("4")
                expect(page.locator(".bgt-dir-completed-head")).to_have_attribute("aria-expanded", "false")
                expect(page.locator(".bgt-dir-card.is-done-card")).to_have_count(0)
                page.evaluate("() => { if (typeof toast === 'function') toast(''); }")
                page.wait_for_timeout(220)
                if out_dir:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "6-all-done-collapsed-default-dark.png"))
                # Toggle open & close even when 0 active goals exist
                page.locator('[data-cmd="botgoalcompletedtoggle"]').click()
                expect(page.locator(".bgt-dir-completed-head")).to_have_attribute("aria-expanded", "true")
                expect(page.locator(".bgt-dir-card.is-done-card")).to_have_count(4)
                page.locator('[data-cmd="botgoalcompletedtoggle"]').click()
                expect(page.locator(".bgt-dir-completed-head")).to_have_attribute("aria-expanded", "false")
                expect(page.locator(".bgt-dir-card.is-done-card")).to_have_count(0)

                # Real draft deletions must stay scoped to the selected row.
                with store.tx() as db:
                    draft = mutate(db, "/api/goal/launch", dict(line="veeco", scope="personal",
                        title="Lookalike 建连 10 万外部 Leads", canvas=True, mode="planning",
                        milestones=[dict(id="find",title="寻找相似客户")]))["goal"]
                    empty = mutate(db, "/api/goal/launch", dict(line="veeco", scope="org",
                        title="Outreach · <draft> & demo", canvas=True, mode="planning"))["goal"]
                page.reload()
                page.wait_for_function('() => Boolean(data?.goals)')
                page.evaluate("() => { applyTheme('dark'); command('page','bot') }")
                page.locator('.bgt-rail-tab[data-key="goals"]').click()
                def card(goal):
                    return page.locator(f'.bgt-dir-card[data-key="{goal}"]')
                row = card(draft["id"])
                expect(row).to_contain_text("待定稿")
                expect(page.locator(".bgt-dir-cta")).to_have_text("+ New Goal")
                expect(row).to_contain_text("1 项任务")
                expect(row).not_to_contain_text("画布")
                expect(card(empty["id"])).not_to_contain_text("0/0")
                expect(page.locator(".bgt-dir-card .bgt-time-bar")).to_have_count(0)
                remove = row.locator(".bgt-dc-delete")
                confirm_delete = page.locator('#modal[open] [data-cmd="botgoaldeleteconfirm"]')
                remove.click()
                expect(confirm_delete).to_be_visible()
                expect(page.locator("#modalBody")).to_contain_text(draft["title"])
                expect(page.locator("#modalBody")).to_contain_text("独立任务")
                if out_dir:
                    page.screenshot(path=str(out_dir / "goal-delete.png"))
                page.locator("#modalBody [data-close-modal]").click()
                expect(row).to_be_visible()
                assert page.evaluate("() => botState.rightMode !== 'goal'")
                remove.click()
                # A newer revision must never be submitted under a previous confirmation.
                page.evaluate("id => {data.goals.find(g=>g.id===id).revision++}",draft["id"])
                confirm_delete.click()
                expect(confirm_delete).to_have_count(0)
                with store.read() as db:
                    assert db.execute("SELECT 1 FROM goals WHERE id=?", (draft["id"],)).fetchone()
                page.evaluate("async () => {await refresh(true);render()}")
                remove.click()
                confirm_delete.click()
                expect(row).to_have_count(0)
                expect(card(empty["id"])).to_be_visible()
                expect(page.locator('.bgt-rail-tab[data-key="goals"] .bgt-rail-tab-cnt')).to_have_text("1")
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { botState.mobileRailOpen=true;render() }")
                card(empty["id"]).locator(".bgt-dc-delete").click()
                expect(page.locator("#modalBody")).to_contain_text(empty["title"])
                page.keyboard.press("Escape")
                expect(confirm_delete).to_have_count(0)
                card(empty["id"]).locator(".bgt-dc-delete").click()
                confirm_delete.click()
                expect(card(empty["id"])).to_have_count(0)
                expect(intro.locator('.bgt-dir-avatar')).to_be_in_viewport(ratio=1)
                page.locator('[data-cmd="botgoalcompletedtoggle"]').click()
                card(gid_rev).locator(".bgt-dc-delete").click()
                confirm_delete.click()
                expect(card(gid_rev)).to_have_count(0)
                with store.read() as db:
                    for gid in (draft["id"],empty["id"],gid_rev):
                        assert not db.execute("SELECT 1 FROM goals WHERE id=?", (gid,)).fetchone()
                    assert db.execute("SELECT 1 FROM goals WHERE id=?", (gid_life,)).fetchone()
                    assert db.execute("SELECT goal FROM candidates WHERE id=?", (t_m2,)).fetchone()[0] is None
                    assert db.execute("SELECT 1 FROM tasks WHERE id=?", (t_m2,)).fetchone()

                assert not page_errs, f"Uncaught page errors: {page_errs}"
                assert not console_errs, f"Console errors: {console_errs}"
                ctx.close()
                if not endpoint:
                    browser.close()
        finally:
            httpd.shutdown()


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    run_verify(out)
    print("verify_goal_card_and_quick_verify_ui: PASS")
