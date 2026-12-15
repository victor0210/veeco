"""Playwright UI visual & geometry verification for goal-linked matter rows in Veeco Bot right panel."""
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

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from workbench import line_context, providers, secretary_prep, smart_routing  # noqa: E402
from workbench.server import handler, mutate  # noqa: E402
from workbench.store import Store, confirm, create_candidate, digest, now  # noqa: E402


def assert_goal_mark_matches_title(mark):
    colors = mark.evaluate("""el => ({
        stroke: getComputedStyle(el.querySelector('svg')).stroke,
        title: getComputedStyle(el.previousElementSibling).color,
        background: getComputedStyle(el).backgroundColor,
    })""")
    assert colors["stroke"] == colors["title"], colors
    assert colors["background"] == "rgba(0, 0, 0, 0)", colors


def run_verify(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-goal-row-") as td, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
        },
    ):
        store = Store(td)
        ts = now()
        start_d = (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")
        due_d1 = (datetime.now() + timedelta(days=10)).strftime("%Y-%m-%d")
        due_d2 = (datetime.now() + timedelta(days=16)).strftime("%Y-%m-%d")

        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("goal-row-ui"), ts + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("goal-row-mob"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES('personal','个人工作',0,1)")
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES('veeco','veeco',0,1)")
            proj_dir = Path(td) / "projects" / "veeco"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "veeco", "root_path": str(proj_dir), "name": "veeco"})

            # Goal 1: 100% done goal with 2 consecutive verify tasks (mirrors real screenshot)
            g1_res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "personal",
                    "scope": "personal",
                    "title": "调研并体验10个音视频翻译相关的竞品",
                    "start_date": start_d,
                    "due": due_d1,
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "竞品调研与体验"}],
                    "milestones": [
                        {"id": "n1", "phase_id": "p1", "title": "资料收集与口径核对", "owner_type": "agent", "owner_label": "Antigravity", "status": "done", "progress": 100},
                        {"id": "n2", "phase_id": "p1", "title": "结构化结论与行动方案产出", "owner_type": "agent", "owner_label": "Antigravity", "status": "done", "progress": 100},
                    ],
                    "request_id": "goal-row-seed-g1",
                },
            )
            g1_id = g1_res["id"]

            # Seed legacy `<goal> · <milestone>` and `<goal>（<subtask>）` titles to verify prefix stripping
            t1_id = create_candidate(
                db,
                {
                    "line": "personal",
                    "goal": g1_id,
                    "title": "调研并体验10个音视频翻译相关的竞品 · 资料收集与口径核对",
                    "body": "涉及外部付费账号与高风险核验",
                    "flow": "research",
                    "agent": "codex",
                },
            )
            t2_id = create_candidate(
                db,
                {
                    "line": "personal",
                    "goal": g1_id,
                    "title": "调研并体验10个音视频翻译相关的竞品 · 结构化结论与行动方案产出",
                    "body": "涉及外部账号体验与高风险对外发布确认",
                    "flow": "research",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t1_id, "version": 1}, {"id": t2_id, "version": 1}])
            for tid in (t1_id, t2_id):
                db.execute(
                    "UPDATE tasks SET status='done', updated=? WHERE id=?",
                    (ts - 30, tid),
                )

            spec1 = db.execute("SELECT milestones_json FROM goal_specs WHERE goal=?", (g1_id,)).fetchone()
            ms1 = json.loads(spec1["milestones_json"])
            ms1[0]["task_id"] = t1_id
            ms1[1]["task_id"] = t2_id
            db.execute("UPDATE goal_specs SET milestones_json=? WHERE goal=?", (json.dumps(ms1, ensure_ascii=False), g1_id))

            # Goal 2: long-title goal with 1 blocked node to verify warn state & zero stat truncation
            g2_res = mutate(
                db,
                "/api/goal/launch",
                {
                    "line": "veeco",
                    "scope": "org",
                    "title": "Veeco v0.3.0 团队协作与目标进度树长标题验证发布",
                    "start_date": start_d,
                    "due": due_d2,
                    "launch_first": False,
                    "phases": [{"id": "p1", "title": "联调收口"}],
                    "milestones": [
                        {"id": "m1", "phase_id": "p1", "title": "飞书审批权限确认", "owner_type": "external", "owner_label": "林川·飞书", "status": "blocked", "progress": 20},
                        {"id": "m2", "phase_id": "p1", "title": "右侧栏目标关联视觉优化", "owner_type": "agent", "owner_label": "Antigravity", "status": "running", "progress": 60},
                    ],
                    "request_id": "goal-row-seed-g2",
                },
            )
            g2_id = g2_res["id"]

            t3_id = create_candidate(
                db,
                {
                    "line": "veeco",
                    "goal": g2_id,
                    "title": "右侧栏目标关联视觉优化与三主题自检",
                    "body": "优化右侧栏目标关联条目视觉层级与对齐",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t3_id, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=1, updated=? WHERE id=?", (ts - 20, t3_id))
            smart_routing.save_task_dispatch(db, t3_id, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"})
            spec2 = db.execute("SELECT milestones_json FROM goal_specs WHERE goal=?", (g2_id,)).fetchone()
            ms2 = json.loads(spec2["milestones_json"])
            ms2[1]["task_id"] = t3_id
            db.execute("UPDATE goal_specs SET milestones_json=? WHERE goal=?", (json.dumps(ms2, ensure_ascii=False), g2_id))

            # Add a multi-task tree matter in running so `has-caret-slot` is active on all groups
            t_tree_id = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "@引用其他任务包装为紧凑标签与悬停预览",
                    "body": "实现任务引用标签与上下文注入",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t_tree_id, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=1, updated=? WHERE id=?", (ts - 10, t_tree_id))
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

            # Force verify high_risk state on t1 and t2 so they render in `待验收` with `高风险`
            for tid in (t1_id, t2_id):
                db.execute(
                    "UPDATE bot_matters SET bucket='todo', sub_bucket='verify', one_line_meta='高风险' WHERE source_fingerprint=?",
                    (f"task:{tid}",),
                )

            # Attach 2 tree nodes to t_tree so `listHasTree=true` (`has-caret-slot` active)
            row = db.execute(
                "SELECT id FROM bot_matters WHERE source_fingerprint=?",
                (f"task:{t_tree_id}",),
            ).fetchone()
            if row:
                mid = row["id"]
                db.execute(
                    "INSERT INTO bot_task_nodes(id,matter_id,line,parent_node_id,stage_idx,stage_label,slug,title,status,runner,error_summary,linked_task_id,sort_order,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("tn1", mid, "veeco", "", 0, "01 研发与实现", "研发与实现", "研发与实现", "running", "Antigravity", "", t_tree_id, 0, ts),
                )
                db.execute(
                    "INSERT INTO bot_task_nodes(id,matter_id,line,parent_node_id,stage_idx,stage_label,slug,title,status,runner,error_summary,linked_task_id,sort_order,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    ("tn2", mid, "veeco", "", 1, "02 独立验收", "独立验收", "独立验收", "waiting", "Antigravity", "", "", 1, ts),
                )
                db.execute("UPDATE bot_matters SET one_line_meta='0/2' WHERE id=?", (mid,))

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
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))

                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "goal-row-ui", "device": "verify-goal-row"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                console_errs.clear()
                page_errs.clear()

                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector('[data-bot-key="grp:verify"] .bot-matter-row', timeout=10000)

                expect(page.locator(".bgt-row-goal-link")).to_have_count(0)
                expect(page.locator(".bot-matter-wrap.has-goal-link")).to_have_count(0)

                verify_rows = page.locator('[data-bot-key="grp:verify"] .bot-matter-row')
                expect(verify_rows.get_by_role("img", name="所属专项：调研并体验10个音视频翻译相关的竞品")).to_have_count(2)
                plain_row = page.locator(".bot-matter-row").filter(has_text="@引用其他任务")
                expect(plain_row).to_be_visible()
                expect(plain_row.locator(".bot-row-goal-mark")).to_have_count(0)

                assert_goal_mark_matches_title(verify_rows.locator(".bot-row-goal-mark").first)
                metrics = page.evaluate("""() => {
                    const verifyRows = Array.from(document.querySelectorAll('[data-bot-key="grp:verify"] .bot-matter-row'));
                    return verifyRows.map(row => {
                        const title = row.querySelector('.bot-row-title');
                        const proj = row.querySelector('.bot-row-proj');
                        const projCs = proj ? getComputedStyle(proj) : null;
                        const qv = row.querySelector('.bot-row-quick-verify.is-verify');
                        const qvCs = qv ? getComputedStyle(qv) : null;
                        const rowR = row.getBoundingClientRect();
                        const hasInlineStyle = row.hasAttribute('style')
                            || Array.from(row.querySelectorAll('*')).some(el => el.hasAttribute('style'));
                        return {
                            height: rowR.height,
                            titleText: title ? title.textContent.trim() : '',
                            projText: proj ? proj.textContent.trim() : '',
                            projDisplay: projCs ? projCs.display : '',
                            projWidth: proj ? proj.getBoundingClientRect().width : -1,
                            metaCount: row.querySelectorAll('.bot-row-meta').length,
                            hasQuickVerify: Boolean(qv),
                            qvOpacity: qvCs ? parseFloat(qvCs.opacity || '0') : -1,
                            hasInlineStyle,
                        };
                    });
                }""")

                assert len(metrics) == 2, metrics
                for r in metrics:
                    assert r["height"] <= 38.0, f"Verify row should stay compact single-line: {r}"
                    assert r["projText"] == "个人工作" and r["projDisplay"] == "none" and r["projWidth"] == 0, (
                        f"Resting verify row must keep workline tag hidden until hover: {r}"
                    )
                    assert r["metaCount"] == 0, f"Verify row tail must hide verify-reason meta: {r}"
                    assert r["hasQuickVerify"] and r["qvOpacity"] == 0, f"Quick-verify button must stay hidden at rest: {r}"
                    assert not r["hasInlineStyle"], f"Inline style violates CSP: {r}"

                verify_titles = {r["titleText"] for r in metrics}
                assert verify_titles == {"资料收集与口径核对", "结构化结论与行动方案产出"}, (
                    f"Goal prefix should be stripped so concrete task names are visible: {verify_titles}"
                )

                panel = page.locator("#botTaskPanel")
                panel.screenshot(path=str(out_dir / "goal_row_dark_codex.png"))

                # Hover first verify row to confirm inline project chip + quick-verify + hover preview card all reveal cleanly
                first_verify_row = page.locator('[data-bot-key="grp:verify"] .bot-matter-row').first
                first_verify_row.locator('.bot-matter-main').hover()
                page.wait_for_selector(".ap-tooltip.is-card.is-open", timeout=5000)
                hover_proj = first_verify_row.evaluate("""row => {
                    const proj = row.querySelector('.bot-row-proj');
                    const qv = row.querySelector('.bot-row-quick-verify.is-verify');
                    return {
                        projDisplay: proj ? getComputedStyle(proj).display : '',
                        projWidth: proj ? proj.getBoundingClientRect().width : 0,
                        projText: proj ? proj.textContent.trim() : '',
                        qvOpacity: qv ? parseFloat(getComputedStyle(qv).opacity || '0') : 0,
                    };
                }""")
                assert hover_proj["projDisplay"] != "none" and hover_proj["projWidth"] > 0 and hover_proj["projText"] == "个人工作", hover_proj
                assert hover_proj["qvOpacity"] > 0.7, hover_proj
                tip_info = page.evaluate("""() => {
                    const el = document.querySelector('.ap-tooltip.is-card.is-open');
                    if (!el) return null;
                    return {
                        title: el.querySelector('.ap-tip-card-title')?.textContent?.trim() || '',
                        goal: el.querySelector('.ap-tip-card-goal')?.textContent?.trim() || '',
                        text: el.innerText || '',
                    };
                }""")
                assert tip_info and tip_info["title"] in verify_titles, f"Unexpected hover title: {tip_info}"
                assert tip_info["goal"] == "所属专项：调研并体验10个音视频翻译相关的竞品", f"Expected goal metadata row: {tip_info}"
                assert "个人工作" in tip_info["text"] and "待验收 · 高风险" in tip_info["text"], f"Hover card missing metadata: {tip_info}"
                tip_bounds = page.locator(".ap-tooltip.is-card.is-open").bounding_box()
                group_bounds = page.locator('[data-bot-key="grp:recent_done"]').bounding_box()
                assert tip_bounds and group_bounds
                left = min(tip_bounds["x"], group_bounds["x"]) - 4
                top = min(tip_bounds["y"], group_bounds["y"]) - 4
                right = max(box["x"] + box["width"] for box in (tip_bounds, group_bounds)) + 4
                bottom = max(box["y"] + box["height"] for box in (tip_bounds, group_bounds)) + 4
                page.screenshot(path=str(out_dir / "goal_row_dark_hover_card.png"),
                                clip={"x": left, "y": top, "width": right - left, "height": bottom - top})

                # Open first verify row detail view -> verify titlebar reason badge & 38px goal link bar jump
                page.mouse.move(700, 450)
                page.wait_for_timeout(120)
                page.locator('[data-bot-key="grp:verify"] .bot-matter-row .bot-matter-main').first.click()
                page.wait_for_selector(".bgt-goal-link-bar", timeout=5000)
                badge = page.locator("#appTitlebar .bot-verify-tag.is-warn")
                expect(badge).to_be_visible()
                expect(badge).to_have_text("高风险")
                goal_bar = page.locator(".bgt-goal-link-bar")
                expect(goal_bar).to_contain_text("调研并体验10个音视频翻译相关的竞品")
                page.screenshot(path=str(out_dir / "goal_row_dark_detail.png"))

                goal_bar.locator('[data-cmd="botgoalopen"]').click()
                page.wait_for_function("() => botState.rightMode === 'goal'")
                assert page.evaluate("() => botGoalsState.activeGoalId") == g1_id

                # Single-workline filter (`personal`) hides `.bot-row-proj` too, leaving only title + quick-verify checkmark
                page.evaluate("() => { botState.rightMode = 'chat'; botState.tab = 'all'; botState.selectedMatterId = ''; botState.selectedTaskId = ''; botState.line = 'personal'; render(); }")
                page.wait_for_selector('[data-bot-key="grp:verify"] .bot-matter-row', timeout=5000)
                single_line_audit = page.evaluate("""() => {
                    const rows = Array.from(document.querySelectorAll('[data-bot-key="grp:verify"] .bot-matter-row'));
                    return rows.map(r => ({
                        projCount: r.querySelectorAll('.bot-row-proj').length,
                        metaCount: r.querySelectorAll('.bot-row-meta').length,
                        qvCount: r.querySelectorAll('.bot-row-quick-verify.is-verify').length,
                    }));
                }""")
                assert len(single_line_audit) == 2 and all(
                    x["projCount"] == 0 and x["metaCount"] == 0 and x["qvCount"] == 1 for x in single_line_audit
                ), f"Single-workline verify row should hide both proj and meta tags: {single_line_audit}"

                # Reset to all-worklines & Light theme screenshot
                page.evaluate("() => { botState.line = ''; applyTheme('light'); applyBubbleSkin('minimal'); render(); }")
                page.wait_for_timeout(180)
                assert_goal_mark_matches_title(verify_rows.locator(".bot-row-goal-mark").first)
                panel.screenshot(path=str(out_dir / "goal_row_light.png"))

                # Verify secondary task surfaces (recent sidebar, #taskN ref meta, inline card helper) also strip prefix
                surface_titles = page.evaluate("""([tid1, tid2]) => {
                    const recent = typeof recentSidebarRows === 'function' ? recentSidebarRows() : [];
                    const r1 = recent.find(x => x.kind === 'task' && x.id === tid1)?.title || '';
                    const r2 = recent.find(x => x.kind === 'task' && x.id === tid2)?.title || '';
                    const ref1 = typeof _resolveLiveTaskRefMeta === 'function' ? _resolveLiveTaskRefMeta(tid1).title : '';
                    const ref2 = typeof _resolveLiveTaskRefMeta === 'function' ? _resolveLiveTaskRefMeta(tid2).title : '';
                    const live1 = (data?.tasks || []).find(x => x.id === tid1);
                    const ag1 = (typeof _agDisplayTaskTitle === 'function' && live1) ? _agDisplayTaskTitle(live1) : '';
                    return { r1, r2, ref1, ref2, ag1 };
                }""", [t1_id, t2_id])
                assert surface_titles["r1"] == "资料收集与口径核对", surface_titles
                assert surface_titles["r2"] == "结构化结论与行动方案产出", surface_titles
                assert surface_titles["ref1"] == "资料收集与口径核对", surface_titles
                assert surface_titles["ref2"] == "结构化结论与行动方案产出", surface_titles
                assert surface_titles["ag1"] == "资料收集与口径核对", surface_titles

                page.locator('#botTaskPanel [data-cmd="botv4togglesearch"]').click()
                with page.expect_response(lambda r: "/api/bot/v4/workspace?" in r.url and "q=" in r.url and r.ok):
                    page.locator("#botV4SearchInput").fill("资料收集")
                search_hit = page.locator(".bot-search-item").filter(has_text="资料收集")
                expect(search_hit.get_by_role("img", name="所属专项：调研并体验10个音视频翻译相关的竞品")).to_be_visible()

                assert_goal_mark_matches_title(search_hit.locator(".bot-row-goal-mark"))

                # Mobile 390x844 check
                mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                mob_page = mob_ctx.new_page()
                mob_page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                mob_page.on("pageerror", lambda e: page_errs.append(str(e)))
                mob_page.goto(url)
                resp2 = mob_page.request.post(f"{url}/api/pair", data={"code": "goal-row-mob", "device": "verify-mob"})
                assert resp2.ok, resp2.status
                mob_page.reload()
                mob_page.wait_for_function("() => Boolean(data)")
                console_errs.clear()
                page_errs.clear()
                mob_page.evaluate(
                    "() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); botState.mobileRailOpen = true; render(); }"
                )
                mob_page.wait_for_selector('[data-bot-key="grp:verify"] .bot-matter-row', timeout=10000)
                expect(mob_page.locator(".bgt-row-goal-link")).to_have_count(0)
                expect(mob_page.locator('[data-bot-key="grp:verify"] .bot-row-meta')).to_have_count(0)
                mobile_marks = mob_page.locator('[data-bot-key="grp:verify"] .bot-row-goal-mark')
                expect(mobile_marks).to_have_count(2)
                expect(mobile_marks.first).to_be_visible()
                assert_goal_mark_matches_title(mobile_marks.first)
                mob_overflow = mob_page.evaluate("""() => {
                    const panel = document.querySelector('#botTaskPanel');
                    const rows = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row'));
                    return rows.map(r => r.getBoundingClientRect().right - panel.getBoundingClientRect().right);
                }""")
                assert all(v <= 1.0 for v in mob_overflow), f"Mobile overflow: {mob_overflow}"
                mob_page.screenshot(path=str(out_dir / "goal_row_mobile_390.png"))
                mob_ctx.close()

                assert not console_errs, f"Console errors: {console_errs}"
                assert not page_errs, f"Page errors: {page_errs}"
                browser.close()
                print(
                    f"PASS verify_bot_goal_row_link_ui: verifyRows={len(metrics)} "
                    f"maxHeight={max(r['height'] for r in metrics):.1f}px goals=({g1_id},{g2_id})"
                )
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    out_path = Path(os.environ.get("VEECO_UI_SHOT_DIR") or "/tmp/veeco-goal-row-shots")
    run_verify(out_path)
