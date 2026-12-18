"""Playwright UI verification for Bot panel resize, left rail right-side tooltip, and clean grouped rows."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import expect, sync_playwright
from workbench import bot_group, bot_hub, line_context, providers, secretary_prep, secretary_store, smart_routing, task_queue, task_todolist
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-bot-panel-ux-") as td, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
    }):
        store = Store(td)
        ts = now()
        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-panel-ux"), ts + 900))
            db.execute(
                "INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)",
                ("vmeg", "vmeg-core"),
            )
            proj_dir = Path(td) / "projects" / "vmeg-core"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "vmeg", "root_path": str(proj_dir), "name": "vmeg-core"})

            # Seed an active running L1 single-stage task with shadow todolist (2/3)
            t_run = create_candidate(db, {"line": "vmeg", "title": "修一下右侧任务列表的层级徽标和路径显示", "body": "删除列表红框里的冗余信息并放到 hover 详情卡", "flow": "auto", "agent": "codex"})
            confirm(db, [{"id": t_run, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 30, t_run))
            smart_routing.save_task_dispatch(db, t_run, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"})
            task_todolist.save_todolist(db, t_run, {
                "mode": "shadow",
                "items": [
                    {"id": "s1", "title": "精简任务列表", "status": "done", "stage": 0},
                    {"id": "s2", "title": "接入 hover 卡片", "status": "done", "stage": 0},
                    {"id": "s3", "title": "回归测试验证", "status": "in_progress", "stage": 0},
                ],
            })
            # Seed a multi-stage L3 build task (tree row) to verify both tree and non-tree hover preview cards
            t_tree = create_candidate(db, {"line": "vmeg", "title": "live translation", "body": "重构实时翻译链路并补齐回归验收", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": t_tree, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=2, updated=? WHERE id=?", (ts - 15, t_tree))
            smart_routing.save_task_dispatch(db, t_tree, {"tier": "L3", "label": "多阶段编排", "short_label": "L3 编排", "reason": "多阶段研发"})

            # Seed additional single running tasks of distinct types (design vs UI styling) to verify semantic icon differentiation
            t_design = create_candidate(db, {"line": "vmeg", "title": "融合 Bot 与 Agent 工作台的方案设计", "body": "先给出一版融合架构方案设计", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_design, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 22, t_design))
            smart_routing.save_task_dispatch(db, t_design, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "方案设计"})

            t_ui = create_candidate(db, {"line": "vmeg", "title": "调整 Bot 相关页面的配色与图标细节", "body": "优化页面配色对比度与图标", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_ui, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 20, t_ui))
            smart_routing.save_task_dispatch(db, t_ui, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "界面调整"})

            # Seed a quick task with a mid-execution patch ([补改]) child node (matching real multi-item stage tree)
            t_patch = create_candidate(db, {"line": "vmeg", "title": "感觉推进中的单任务还是可以有一个icon", "body": "参考通用消息流里的动效 icon 优化任务列表", "flow": "quick", "agent": "antigravity"})
            confirm(db, [{"id": t_patch, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 10, t_patch))
            task_queue.record_merged_item(
                db,
                t_patch,
                title="这里改成执行中，icon图标去掉",
                body="这里改成执行中，icon图标去掉",
                integration_mode="mid_exec",
                target_stage_idx=0,
                reason="研发中段补改",
            )

            # Seed decision items (with informative meta like '2条' and redundant '待拍板')
            secretary_store.upsert_matter(
                db,
                line="personal",
                bucket="todo",
                sub_bucket="decision",
                title="Nancy · dev 首页的功能区你有空测试吗",
                one_line_meta="2条",
                digest_md="2 条飞书对话待拍板",
                priority_score=86,
            )
            secretary_store.upsert_matter(
                db,
                line="personal",
                bucket="todo",
                sub_bucket="decision",
                title="周夕航 · 你分支合并了没呦?",
                one_line_meta="待拍板",
                digest_md="分支合入确认",
                priority_score=82,
            )

            # Seed strict verify items (including one from non-personal line with root_path, plus completed 3/3 shadow steps)
            t_v1 = create_candidate(db, {"line": "personal", "title": "会话里的这些任务在哪里可以汇总看", "body": "汇总检查，做完等我验收", "agent": "codex"})
            confirm(db, [{"id": t_v1, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts - 180, t_v1))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_v1, "已整理汇总视图", "", ts - 180))
            smart_routing.save_task_dispatch(db, t_v1, {"tier": "L1", "label": "单体追踪", "short_label": "L1 单体", "reason": "单步直出"})
            task_todolist.save_todolist(db, t_v1, {
                "mode": "shadow",
                "items": [
                    {"id": "v1", "title": "步骤一", "status": "done", "stage": 0},
                    {"id": "v2", "title": "步骤二", "status": "done", "stage": 0},
                    {"id": "v3", "title": "步骤三", "status": "done", "stage": 0},
                ],
            })
            t_v2 = create_candidate(db, {"line": "vmeg", "title": "vmeg-core live translation 这里的参数校验", "body": "生产环境校验参数", "agent": "codex"})
            confirm(db, [{"id": t_v2, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts - 120, t_v2))
            db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)", (t_v2, "已修复参数校验逻辑", "", ts - 120))

            # Seed a sub-bot so left bot rail has both master and sub-bot for hover tooltip tests
            bot_group.create_member(
                db,
                {
                    "name": "VMEG 研发",
                    "role": "负责 vmeg-core 翻译链路与回归检查",
                    "line": "vmeg",
                    "shape": "orbit",
                    "color": "#3B82F6",
                },
                store_root=store.root,
            )
            bot_hub.record_task_in_bot_thread(db, task_id=t_v1, target_line="personal", confirmed=True, user_text="检查汇总", store_root=store.root)
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-panel-ux", "device": "verify-panel-ux"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector("#botTaskPanel .bot-matter-row", timeout=8000)
                page.wait_for_timeout(200)

                # ── Check 3: Clean grouped rows (no per-row status glyph, no project sub-line, no redundant '待验收'/'待拍板' meta; status icon on group header) ──
                row_audit = page.evaluate("""() => {
                  const decisionGrp = document.querySelector('[data-bot-key="grp:decision"]');
                  const decisionHead = decisionGrp?.querySelector('.bot-v4-grp-head');
                  const decisionGlyph = decisionHead?.querySelector('.bot-grp-glyph');
                  const decisionLbl = decisionHead?.querySelector('.bot-v4-grp-lbl');
                  const decisionCnt = decisionHead?.querySelector('.bot-v4-grp-cnt');
                  const verifyGrp = document.querySelector('[data-bot-key="grp:recent_done"]');
                  const rows = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row'));
                  const metas = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-meta')).map(el => el.textContent.trim());
                  const decisionRows = Array.from(decisionGrp?.querySelectorAll('.bot-matter-row') || []);
                  const firstCs = decisionRows[0] ? getComputedStyle(decisionRows[0]) : null;
                  const firstMeta = decisionRows[0]?.querySelector('.bot-row-meta');
                  const metaCs = firstMeta ? getComputedStyle(firstMeta) : null;
                  const r0 = decisionRows[0]?.getBoundingClientRect();
                  const r1 = decisionRows[1]?.getBoundingClientRect();
                  return {
                    decisionHasGrpGlyph: Boolean(decisionGlyph),
                    decisionHeadIsWarn: Boolean(decisionHead?.classList.contains('is-warn')),
                    decisionGlyphIsWarn: Boolean(decisionGlyph?.classList.contains('is-warn')),
                    decisionHeadColor: decisionHead ? getComputedStyle(decisionHead).color : '',
                    decisionGlyphColor: decisionGlyph ? getComputedStyle(decisionGlyph).color : '',
                    decisionLblColor: decisionLbl ? getComputedStyle(decisionLbl).color : '',
                    decisionCntColor: decisionCnt ? getComputedStyle(decisionCnt).color : '',
                    verifyHasGrpGlyph: Boolean(verifyGrp?.querySelector('.bot-v4-grp-head .bot-grp-glyph')),
                    rowCount: rows.length,
                    perRowGlyphCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-glyph').length,
                    perRowProjSublineCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-body > .bot-row-proj').length,
                    perRowInlineProjCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-top-line > .bot-row-proj').length,
                    perRowVisibleProjCount: Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-top-line > .bot-row-proj')).filter(el => getComputedStyle(el).display !== 'none').length,
                    metas,
                    rowHeight: r0 ? r0.height : 0,
                    rowPitch: (r0 && r1) ? (r1.top - r0.top) : 0,
                    fontSize: firstCs ? firstCs.fontSize : '',
                    fontWeight: firstCs ? firstCs.fontWeight : '',
                    rowColor: firstCs ? firstCs.color : '',
                    metaColor: metaCs ? metaCs.color : '',
                  };
                }""")
                assert row_audit["decisionHasGrpGlyph"] and row_audit["verifyHasGrpGlyph"], f"Group headers missing status glyphs: {row_audit}"
                assert row_audit["decisionHeadIsWarn"] and row_audit["decisionGlyphIsWarn"], f"Decision group header must carry amber .is-warn classes: {row_audit}"
                for k in ("decisionHeadColor", "decisionGlyphColor", "decisionLblColor", "decisionCntColor"):
                    assert row_audit[k] == "rgb(251, 191, 36)", f"Expected dark amber #FBBF24 for {k}: {row_audit}"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-panel-ux-dark-todo.png"))
                assert row_audit["rowCount"] >= 4, f"Expected >= 4 seeded rows: {row_audit}"
                assert row_audit["perRowGlyphCount"] == 0, f"Per-row status glyph must be removed: {row_audit}"
                assert row_audit["perRowProjSublineCount"] == 0, f"Per-row project sub-line must be removed: {row_audit}"
                assert row_audit["perRowInlineProjCount"] >= 1, f"All-lines view should include inline project tag for hover reveal: {row_audit}"
                assert row_audit["perRowVisibleProjCount"] == 0, f"Inline project tag must remain hidden at rest: {row_audit}"
                assert "待验收" not in row_audit["metas"], f"Redundant '待验收' meta must be hidden: {row_audit}"
                assert "待拍板" not in row_audit["metas"], f"Redundant '待拍板' meta must be hidden: {row_audit}"
                assert "2条" in row_audit["metas"], f"Informative meta ('2条') should be preserved: {row_audit}"
                assert 24 <= row_audit["rowHeight"] <= 28, f"Expected compact row height (24-28px): {row_audit}"
                assert 25 <= row_audit["rowPitch"] <= 29, f"Expected compact row pitch (25-29px): {row_audit}"
                assert row_audit["fontSize"] == "13px" and row_audit["fontWeight"] == "400", f"Expected Codex-aligned 13px/400 typography: {row_audit}"
                assert row_audit["rowColor"] == "rgb(228, 228, 232)", f"Expected softer dark row text color #E4E4E8: {row_audit}"
                assert row_audit["metaColor"] == "rgb(156, 156, 164)", f"Expected softer dark meta color #9C9CA4: {row_audit}"

                # ── Check 4: Tracking filter stays in Bot chat (Plan A), strips L1/L2/L3 + project sub-line from rows and differentiates semantic icons by stage & task type ──
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"]').first.click()
                page.wait_for_function("() => botState.tab === 'tracking' && !botState.loading", timeout=5000)
                page.locator('#botTaskPanel .bot-matter-row', has_text='修一下右侧任务列表').first.wait_for(state="visible", timeout=5000)
                assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Switching to 仅进行中 filter must preserve Bot chat"
                # Expand both multi-stage trees to verify stage & child semantic icons without leaving Bot chat
                for tree_title in ("感觉推进中的单任务还是可以有一个icon", "live translation"):
                    caret = page.locator('#botTaskPanel .bot-matter-row.has-tree', has_text=tree_title).locator('.bot-tree-caret-btn').first
                    if caret.get_attribute("aria-expanded") != "true":
                        caret.click()
                page.wait_for_selector('#botTaskPanel .bot-tree-stage-row', timeout=5000)
                assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Expanding tree caret in 进行中 must stay in Bot chat"
                page.mouse.move(0, 0)
                page.wait_for_timeout(180)
                track_audit = page.evaluate("""() => {
                  const filterBar = document.querySelector('#botTaskPanel .bot-v4-filter-bar');
                  const filterBtn = document.querySelector('#botTaskPanel .bot-v4-filter-btn');
                  const pulseGrp = document.querySelector('#botTaskPanel .bot-rp-pulse-grp');
                  const runGrpSec = document.querySelector('#botTaskPanel [data-bot-key="grp:running"]');
                  const runGrpHead = runGrpSec?.querySelector('.bot-v4-grp-head');
                  const rows = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row'));
                  const texts = rows.map(r => r.textContent.trim());
                  const metas = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-meta')).map(el => el.textContent.trim());
                  const singleRow = rows.find(r => !r.classList.contains('has-tree') && r.textContent.includes('修一下右侧任务列表'));
                  const designRow = rows.find(r => !r.classList.contains('has-tree') && r.textContent.includes('融合 Bot 与 Agent 工作台的方案设计'));
                  const uiRow = rows.find(r => !r.classList.contains('has-tree') && r.textContent.includes('调整 Bot 相关页面的配色与图标细节'));
                  const treeRow = rows.find(r => r.classList.contains('has-tree'));
                  const singleGlyph = singleRow?.querySelector('.bot-row-live-ico svg.a2ui-live-glyph');
                  const designKind = designRow?.querySelector('.bot-row-live-ico svg.a2ui-live-glyph')?.dataset?.glyph || '';
                  const uiKind = uiRow?.querySelector('.bot-row-live-ico svg.a2ui-live-glyph')?.dataset?.glyph || '';
                  const singleKind = singleGlyph?.dataset?.glyph || '';
                  const treeLiveIcoCount = treeRow ? treeRow.querySelectorAll('.bot-row-live-ico').length : -1;
                  const treeSpinnerCount = treeRow ? treeRow.querySelectorAll('.bot-grp-glyph .bg-st-ico.is-running').length : -1;
                  const runGrpHeadGlyphCount = runGrpHead ? runGrpHead.querySelectorAll('.bot-grp-glyph').length : -1;
                  const stageRow = document.querySelector('#botTaskPanel .bot-tree-stage-row');
                  const stageGlyph = stageRow?.querySelector('.bot-row-glyph svg.a2ui-live-glyph');
                  const stageKind = stageGlyph?.dataset?.glyph || '';
                  const childNodes = Array.from(document.querySelectorAll('#botTaskPanel .bot-tree-child'));
                  const patchChild = childNodes.find(el => el.textContent.includes('补改'));
                  const patchKind = patchChild?.querySelector('.bot-row-glyph svg.bot-sem-ico')?.dataset?.glyph || '';
                  const runningChild = childNodes.find(el => el.textContent.includes('感觉推进中的单任务'));
                  const runningChildGlyph = runningChild?.querySelector('.bot-row-glyph svg.a2ui-live-glyph');
                  const runningChildKind = runningChildGlyph?.dataset?.glyph || '';
                  const buildStageKinds = childNodes
                    .filter(el => el.closest('.bot-matter-wrap')?.textContent?.includes('live translation'))
                    .map(el => el.querySelector('.bot-row-glyph')?.dataset?.glyphKind || '');
                  const sTitle = singleRow?.querySelector('.bot-row-title')?.getBoundingClientRect();
                  const tTitle = treeRow?.querySelector('.bot-row-title')?.getBoundingClientRect();
                  const sRect = singleRow?.getBoundingClientRect();
                  const icoRect = singleRow?.querySelector('.bot-row-live-ico')?.getBoundingClientRect();
                  const treeSpinRect = treeRow?.querySelector('.bot-grp-glyph')?.getBoundingClientRect();
                  window.__botSingleLiveGlyphRef = singleGlyph || null;
                  window.__botStageLiveGlyphRef = stageGlyph || null;
                  window.__botChildLiveGlyphRef = runningChildGlyph || null;
                  return {
                    filterBarCount: filterBar ? 1 : 0,
                    pulseGrpCount: pulseGrp ? 1 : 0,
                    activeFilter: filterBtn?.dataset?.activeFilter || '',
                    runGrpExists: Boolean(runGrpSec),
                    runGrpHasHead: Boolean(runGrpHead),
                    runGrpHeadText: (runGrpHead?.textContent || '').replace(/\\s+/g, ' ').trim(),
                    count: rows.length,
                    projSublineCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-body > .bot-row-proj').length,
                    inlineProjCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-top-line > .bot-row-proj').length,
                    visibleInlineProjCount: Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-top-line > .bot-row-proj')).filter(el => getComputedStyle(el).display !== 'none').length,
                    hasTierText: texts.some(t => /\\bL[0-3]\\b/.test(t)),
                    metas,
                    hasSingleLiveGlyph: Boolean(singleGlyph),
                    singleHasLiveCls: Boolean(singleRow?.classList.contains('has-live-ico')),
                    singleKind,
                    designKind,
                    uiKind,
                    stageKind,
                    runningChildKind,
                    patchKind,
                    buildStageKinds,
                    treeLiveIcoCount,
                    treeSpinnerCount,
                    runGrpHeadGlyphCount,
                    singleRowH: sRect ? Math.round(sRect.height * 10) / 10 : 0,
                    titleAlignDelta: (sTitle && tTitle) ? Math.abs(sTitle.left - tTitle.left) : 999,
                    icoCenterDelta: (icoRect && treeSpinRect) ? Math.abs((icoRect.left + icoRect.width / 2) - (treeSpinRect.left + treeSpinRect.width / 2)) : 999,
                  };
                }""")
                assert track_audit["filterBarCount"] == 0 and track_audit["pulseGrpCount"] == 0, f"Tracking filter must stay flat without level-2 bar or pulse strip: {track_audit}"
                assert track_audit["activeFilter"] in ("仅进行中", "执行中"), f"Filter button should expose active tracking filter: {track_audit}"
                assert track_audit["runGrpExists"] and track_audit["runGrpHasHead"], f"Running group section should render explicit '执行中' header: {track_audit}"
                assert "执行中" in track_audit["runGrpHeadText"], f"Running group header must label '执行中': {track_audit}"
                assert track_audit["count"] >= 4, f"Expected running matters in tracking tab: {track_audit}"
                assert track_audit["projSublineCount"] == 0, f"Tracking rows must not render project sub-line: {track_audit}"
                assert track_audit["inlineProjCount"] >= 1, f"Tracking rows in all-lines view should include inline project tag for hover reveal: {track_audit}"
                assert track_audit["visibleInlineProjCount"] == 0, f"Tracking rows must hide inline project tag at rest: {track_audit}"
                assert not track_audit["hasTierText"], f"Tracking rows must not show L1/L2/L3 badge text: {track_audit}"
                assert "2/3" in track_audit["metas"], f"Clean shadow progress '2/3' should remain: {track_audit}"
                assert track_audit["hasSingleLiveGlyph"] and track_audit["singleHasLiveCls"], f"Single running task must display animated a2ui SVG icon: {track_audit}"
                assert track_audit["singleKind"] == "verify", f"Active step '回归测试验证' should map to verify glyph: {track_audit}"
                assert track_audit["designKind"] == "think", f"Design task should map to think glyph: {track_audit}"
                assert track_audit["uiKind"] == "browser", f"UI styling task should map to browser glyph: {track_audit}"
                assert track_audit["stageKind"] == "reply", f"'直接回复' running stage should map to reply glyph: {track_audit}"
                assert track_audit["runningChildKind"] == "browser", f"UI icon running child should map to browser glyph: {track_audit}"
                assert track_audit["patchKind"] == "edit", f"Waiting [补改] child should map to static edit glyph: {track_audit}"
                assert set(track_audit["buildStageKinds"]) >= {"search", "think", "code", "verify"}, f"Build stages should differentiate search/think/code/verify: {track_audit}"
                assert track_audit["runGrpHeadGlyphCount"] == 0, f"Running group header must not display loading icon: {track_audit}"
                assert track_audit["treeLiveIcoCount"] == 0, f"Multi-task tree row must keep caret and not duplicate live icon: {track_audit}"
                assert track_audit["treeSpinnerCount"] == 1, f"Running multi-task tree row must display spinner before title: {track_audit}"
                assert 24 <= track_audit["singleRowH"] <= 28, f"Single running task row height drifted: {track_audit}"
                assert track_audit["titleAlignDelta"] <= 1.0, f"Single running task title misaligned with tree row title: {track_audit}"
                assert track_audit["icoCenterDelta"] <= 1.0, f"Single running task icon misaligned with tree spinner center: {track_audit}"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-tree-semantic-icons-dark.png"))
                # Verify in-place DOM patch preserves single-task, stage, and child animated SVG nodes without resetting CSS animations
                page.evaluate("() => render({ quietPoll: true })")
                glyph_preserved = page.evaluate("""() => {
                  const rows = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row.has-live-ico'));
                  const curSingle = rows.find(r => r.textContent.includes('修一下右侧任务列表'))?.querySelector('.bot-row-live-ico svg.a2ui-live-glyph');
                  const curStage = document.querySelector('#botTaskPanel .bot-tree-stage-row .bot-row-glyph svg.a2ui-live-glyph');
                  const childNodes = Array.from(document.querySelectorAll('#botTaskPanel .bot-tree-child'));
                  const curChild = childNodes.find(el => el.textContent.includes('感觉推进中的单任务'))?.querySelector('.bot-row-glyph svg.a2ui-live-glyph');
                  return {
                    single: Boolean(curSingle && curSingle === window.__botSingleLiveGlyphRef),
                    stage: Boolean(curStage && curStage === window.__botStageLiveGlyphRef),
                    child: Boolean(curChild && curChild === window.__botChildLiveGlyphRef),
                  };
                }""")
                assert all(glyph_preserved.values()), f"Quiet poll in-place patch must preserve animated SVG nodes: {glyph_preserved}"

                run_row = page.locator('#botTaskPanel .bot-matter-row', has_text='修一下右侧任务列表').first
                run_row.hover()
                page.wait_for_selector('#apPreviewCard.is-card.is-open', timeout=3000)
                page.wait_for_timeout(160)
                expect(run_row.locator('.bot-row-proj')).to_be_visible()
                expect(run_row.locator('.bot-row-proj')).to_have_text('vmeg-core')
                card_audit = page.evaluate("""() => {
                  const panel = document.getElementById('botTaskPanel')?.getBoundingClientRect();
                  const cardEl = document.getElementById('apPreviewCard');
                  const card = cardEl?.getBoundingClientRect();
                  const titleEl = cardEl?.querySelector('.ap-tip-card-title');
                  const text = cardEl?.innerText || '';
                  const rows = Array.from(cardEl?.querySelectorAll('.ap-tip-card-row') || []);
                  const icoCenters = rows.map(r => { const b = r.querySelector('.ap-tip-card-ico')?.getBoundingClientRect(); return b ? b.left + b.width / 2 : 0; });
                  const valLefts = rows.map(r => { const b = r.querySelector('.ap-tip-card-val')?.getBoundingClientRect(); return b ? b.left : 0; });
                  const spread = arr => arr.length ? Math.max(...arr) - Math.min(...arr) : 999;
                  return {
                    panel, card, text,
                    offsetWidth: cardEl?.offsetWidth || 0,
                    titleFontSize: titleEl ? parseFloat(getComputedStyle(titleEl).fontSize || '0') : 0,
                    rowFontSize: rows[0] ? parseFloat(getComputedStyle(rows[0]).fontSize || '0') : 0,
                    rowCount: rows.length,
                    resumeCount: cardEl?.querySelectorAll('.is-trk-resume').length || 0,
                    icoSpread: spread(icoCenters),
                    valSpread: spread(valLefts),
                  };
                }""")
                assert card_audit["panel"] and card_audit["card"], f"Hover preview card missing geometry: {card_audit}"
                assert card_audit["offsetWidth"] >= 355 and card_audit["card"]["width"] >= 355, f"Hover preview card should be widened for richer content: {card_audit}"
                assert 11.5 <= card_audit["titleFontSize"] <= 12.5, f"Hover preview card title font size should be compact (~12px): {card_audit}"
                assert 11.0 <= card_audit["rowFontSize"] <= 12.0, f"Hover preview card meta font size should be compact (~11.5px): {card_audit}"
                assert card_audit["card"]["right"] <= card_audit["panel"]["left"] - 4, f"Hover preview card must anchor left of right task panel: {card_audit}"
                assert "vmeg-core" in card_audit["text"] and "projects/vmeg-core" in card_audit["text"], f"Preview card missing workspace path: {card_audit}"
                assert "进行中 · 2/3 步" in card_audit["text"], f"Running preview card should fold concise progress inline in status row: {card_audit}"
                assert "L1" not in card_audit["text"] and "单体" not in card_audit["text"] and "进展" not in card_audit["text"], f"Preview card must not show tier jargon or separate progress row: {card_audit}"
                assert card_audit["rowCount"] == 3 and card_audit["resumeCount"] == 0, f"Expected clean 3-row preview card: {card_audit}"
                assert card_audit["icoSpread"] <= 1.0 and card_audit["valSpread"] <= 1.0, f"Preview card rows misaligned: {card_audit}"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-rail-hover-preview-running.png"))
                # Also hover multi-stage tree row ('live translation') and verify clean stage progress without L3 jargon
                tree_main = page.locator('#botTaskPanel .bot-matter-row.has-tree .bot-matter-main', has_text='live translation').first
                tree_main.hover()
                page.wait_for_selector('#apPreviewCard.is-card.is-open', timeout=3000)
                tree_card_text = page.locator('#apPreviewCard').inner_text()
                assert "live translation" in tree_card_text and "vmeg-core" in tree_card_text and "阶段" in tree_card_text, f"Tree row preview card missing details: {tree_card_text}"
                assert "L3" not in tree_card_text and "编排" not in tree_card_text and "进展" not in tree_card_text, f"Tree row preview card must not show L3 jargon or progress row: {tree_card_text}"
                page.mouse.move(700, 450)
                page.wait_for_timeout(150)
                assert page.locator('#apPreviewCard.is-card.is-open').count() == 0, "Hover preview card should close when pointer leaves row"
                page.locator('#botTaskPanel .bot-v4-filter-btn').click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="all"][data-filter-sub="all"]').click()
                page.wait_for_function("() => botState.tab === 'all' && !botState.loading", timeout=5000)
                page.wait_for_selector('#botTaskPanel .bot-matter-row', timeout=5000)

                # Verify '待验收' hover preview card shows clean 3-row layout (no '进展 已完成 3/3 步', no 'L1 单体')
                verify_row = page.locator('#botTaskPanel .bot-matter-row', has_text='会话里的这些任务在哪里可以汇总看').first
                verify_row.hover()
                page.wait_for_selector('#apPreviewCard.is-card.is-open', timeout=3000)
                verify_card = page.evaluate("""() => {
                  const cardEl = document.getElementById('apPreviewCard');
                  const rows = Array.from(cardEl?.querySelectorAll('.ap-tip-card-row') || []);
                  const icoCenters = rows.map(r => { const b = r.querySelector('.ap-tip-card-ico')?.getBoundingClientRect(); return b ? b.left + b.width / 2 : 0; });
                  const valLefts = rows.map(r => { const b = r.querySelector('.ap-tip-card-val')?.getBoundingClientRect(); return b ? b.left : 0; });
                  const spread = arr => arr.length ? Math.max(...arr) - Math.min(...arr) : 999;
                  return {
                    text: cardEl?.innerText || '',
                    rowCount: rows.length,
                    resumeCount: cardEl?.querySelectorAll('.is-trk-resume').length || 0,
                    snippetCount: cardEl?.querySelectorAll('.ap-tip-card-snippet').length || 0,
                    icoSpread: spread(icoCenters),
                    valSpread: spread(valLefts),
                  };
                }""")
                assert "待验收" in verify_card["text"] and "个人工作" in verify_card["text"], f"Verify hover card missing core metadata: {verify_card}"
                assert "L1" not in verify_card["text"] and "单体" not in verify_card["text"] and "进展" not in verify_card["text"] and "3/3" not in verify_card["text"], f"Verify hover card still contains noisy progress/tier labels: {verify_card}"
                assert verify_card["rowCount"] == 3 and verify_card["resumeCount"] == 0 and verify_card["snippetCount"] == 0, f"Verify hover card must stay clean 3-row layout: {verify_card}"
                assert verify_card["icoSpread"] <= 1.0 and verify_card["valSpread"] <= 1.0, f"Verify hover card rows misaligned: {verify_card}"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-rail-hover-preview-verify.png"))
                page.mouse.move(700, 450)
                page.wait_for_timeout(150)

                # ── Check 2: Left bot rail hover info+summary panel (#apBotHoverCard) ──
                master_btn = page.locator(".bot-group-pinned .bot-avatar-btn").first
                master_btn.hover()
                page.wait_for_selector("#apBotHoverCard.is-open", timeout=3000)
                assert page.locator("#apTooltip.is-open").count() == 0, "Legacy 1-line tooltip should not appear on bot rail avatar"
                tip_geom = page.evaluate("""() => {
                  const btn = document.querySelector('.bot-group-pinned .bot-avatar-btn')?.getBoundingClientRect();
                  const rail = document.querySelector('.bot-group-rail')?.getBoundingClientRect();
                  const card = document.getElementById('apBotHoverCard');
                  const tip = card?.getBoundingClientRect();
                  const tb = document.getElementById('appTitlebar')?.getBoundingClientRect();
                  const foot = card?.querySelector('.bot-hc-foot')?.getBoundingClientRect();
                  const acts = card?.querySelector('.bot-hc-foot-acts')?.getBoundingClientRect();
                  return {
                    btn, rail, tip, tb, foot, acts,
                    text: card?.innerText?.trim() || '',
                    hasBasic: Boolean(card?.querySelector('.bot-hc-section.is-basic')),
                    hasSummary: Boolean(card?.querySelector('.bot-hc-section.is-summary')),
                    hasFootMeta: Boolean(card?.querySelector('.bot-hc-foot-meta')),
                    kpiCount: card?.querySelectorAll('.bot-hc-kpi').length || 0,
                    highlightCount: card?.querySelectorAll('.bot-hc-item').length || 0,
                    headline: card?.querySelector('.bot-hc-headline')?.textContent?.trim() || '',
                    hasNativeTitle: Boolean(document.querySelector('.bot-group-pinned .bot-avatar-btn')?.hasAttribute('title')),
                  };
                }""")
                assert tip_geom["tip"] and tip_geom["btn"] and tip_geom["rail"], f"Missing bot hover panel geometry: {tip_geom}"
                assert not tip_geom["hasNativeTitle"], f"Native title should not exist on bot avatar: {tip_geom}"
                assert not tip_geom["hasFootMeta"], f"Bot hover footer meta should be removed: {tip_geom}"
                assert "自动回写共享" not in tip_geom["text"] and "仅只读共享" not in tip_geom["text"] and "当前会话" not in tip_geom["text"], f"Unexpected footer meta text in hover card: {tip_geom}"
                assert tip_geom["foot"] and tip_geom["acts"] and abs(tip_geom["foot"]["right"] - 14 - tip_geom["acts"]["right"]) <= 2.5, f"Bot hover footer actions should stay right-aligned: {tip_geom}"
                assert tip_geom["hasBasic"] and tip_geom["hasSummary"] and tip_geom["kpiCount"] == 3, f"Bot hover panel missing basic/summary sections: {tip_geom}"
                assert tip_geom["highlightCount"] >= 1, f"Bot hover panel should render live highlights: {tip_geom}"
                assert "汇总各工作线与子 Bot 最新进度" not in tip_geom["headline"], f"Headline should be real summary, not static boilerplate: {tip_geom}"
                assert "进展总结" in tip_geom["text"], f"Summary header missing: {tip_geom}"
                assert tip_geom["tip"]["left"] >= tip_geom["btn"]["right"] + 4, f"Panel must appear to the right of bot icon: {tip_geom}"
                assert tip_geom["tip"]["left"] >= tip_geom["rail"]["right"] + 2, f"Panel should sit cleanly outside left bot rail: {tip_geom}"
                assert tip_geom["tip"]["top"] >= (tip_geom["tb"]["bottom"] if tip_geom["tb"] else 0) - 2, f"Panel must not overlap titlebar: {tip_geom}"

                # Regression: background quietPoll + full render + unrelated pane scroll + unrelated focusout must NOT dismiss hovered panel
                page.evaluate("""() => {
                  const inp = document.getElementById('agentInput');
                  if (inp) { inp.focus(); inp.blur(); }
                  render({ quietPoll: true });
                  render();
                  const sc = document.querySelector('.bot-v4-list-scroll') || document.querySelector('.bot-v4-stream-scroll');
                  if (sc) sc.dispatchEvent(new Event('scroll', { bubbles: false }));
                }""")
                page.wait_for_timeout(450)
                assert page.locator("#apBotHoverCard.is-open").count() == 1, "Bot hover panel vanished after background render/scroll/focusout!"

                # Regression: moving pointer slowly across the gap bridge into the hover panel keeps it open
                btn_box = master_btn.bounding_box()
                card_box = page.locator("#apBotHoverCard").bounding_box()
                assert btn_box and card_box, "Missing button/hover card bounding box"
                mid_gap_x = (btn_box["x"] + btn_box["width"] + card_box["x"]) / 2
                mid_gap_y = btn_box["y"] + btn_box["height"] / 2
                page.mouse.move(mid_gap_x, mid_gap_y, steps=4)
                page.wait_for_timeout(320)
                assert page.locator("#apBotHoverCard.is-open").count() == 1, "Bot hover panel vanished while hovering bridge gap!"
                page.mouse.move(card_box["x"] + card_box["width"] / 2, card_box["y"] + card_box["height"] / 2, steps=5)
                page.wait_for_timeout(400)
                assert page.locator("#apBotHoverCard.is-open").count() == 1, "Bot hover panel vanished when pointer entered card!"

                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-panel-ux-dark-tooltip.png"))

                # Hover sub-bot icon as well
                sub_btn = page.locator(".bot-group-list .bot-avatar-btn").first
                sub_btn.hover()
                page.wait_for_timeout(240)
                sub_tip = page.evaluate("""() => {
                  const btn = document.querySelector('.bot-group-list .bot-avatar-btn')?.getBoundingClientRect();
                  const card = document.getElementById('apBotHoverCard');
                  const tip = card?.getBoundingClientRect();
                  return { btn, tip, text: card?.innerText?.trim() || '' };
                }""")
                assert "VMEG 研发" in sub_tip["text"], f"Expected sub-bot panel text: {sub_tip}"
                assert sub_tip["tip"]["left"] >= sub_tip["btn"]["right"] + 4, f"Sub-bot panel must appear to the right: {sub_tip}"

                # Move mouse away to dismiss panel before resizing
                page.mouse.move(700, 450)
                page.wait_for_timeout(320)
                assert page.locator("#apBotHoverCard.is-open").count() == 0, "Bot hover panel should dismiss when pointer leaves both icon and card"

                # ── Check 1: Right task panel horizontal drag resize + persistence + double-click reset ──
                handle = page.locator("#botTaskResizeHandle")
                expect(handle).to_be_visible()
                w_init = page.evaluate("Math.round(document.getElementById('botTaskPanel').getBoundingClientRect().width)")
                assert 296 <= w_init <= 312, f"Unexpected default right panel width: {w_init}"

                hbox = handle.bounding_box()
                assert hbox and hbox["width"] >= 10, f"Resize handle box invalid: {hbox}"
                start_x = hbox["x"] + hbox["width"] / 2
                start_y = hbox["y"] + hbox["height"] / 2

                # Drag left by 140px -> widen panel to ~444px
                page.mouse.move(start_x, start_y)
                page.mouse.down()
                page.mouse.move(start_x - 140, start_y, steps=8)
                page.mouse.up()
                page.wait_for_timeout(120)
                w_widened = page.evaluate("Math.round(document.getElementById('botTaskPanel').getBoundingClientRect().width)")
                assert w_widened >= w_init + 110, f"Dragging left must widen right panel: {w_init} -> {w_widened}"

                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-panel-ux-dark-widened.png"))

                # Reload page and verify resized width persists
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector("#botTaskPanel", timeout=8000)
                w_persisted = page.evaluate("Math.round(document.getElementById('botTaskPanel').getBoundingClientRect().width)")
                assert abs(w_persisted - w_widened) <= 4, f"Resized width did not persist after reload: {w_widened} vs {w_persisted}"

                # Drag right by 180px -> narrow panel to ~264px
                hbox2 = page.locator("#botTaskResizeHandle").bounding_box()
                sx2 = hbox2["x"] + hbox2["width"] / 2
                sy2 = hbox2["y"] + hbox2["height"] / 2
                page.mouse.move(sx2, sy2)
                page.mouse.down()
                page.mouse.move(sx2 + 180, sy2, steps=8)
                page.mouse.up()
                page.wait_for_timeout(120)
                w_narrowed = page.evaluate("Math.round(document.getElementById('botTaskPanel').getBoundingClientRect().width)")
                assert w_narrowed <= w_persisted - 140 and w_narrowed >= 220, f"Dragging right must narrow panel within floor: {w_persisted} -> {w_narrowed}"

                # Double-click resize handle -> reset back to 304px
                page.locator("#botTaskResizeHandle").dblclick()
                page.wait_for_timeout(120)
                w_reset = page.evaluate("Math.round(document.getElementById('botTaskPanel').getBoundingClientRect().width)")
                assert 296 <= w_reset <= 312, f"Double-click should reset width to ~304px: {w_reset}"

                # Light theme & Mobile 390x844 visual checks (unified 'all' view shows both 待拍板 & 执行中)
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                page.wait_for_timeout(150)
                page.wait_for_selector('[data-bot-key="grp:decision"] .bot-v4-grp-head.is-warn', timeout=5000)
                page.wait_for_timeout(120)
                light_decision_colors = page.evaluate("""() => {
                  const head = document.querySelector('[data-bot-key="grp:decision"] .bot-v4-grp-head');
                  const glyph = head?.querySelector('.bot-grp-glyph');
                  const lbl = head?.querySelector('.bot-v4-grp-lbl');
                  const cnt = head?.querySelector('.bot-v4-grp-cnt');
                  return {
                    head: head ? getComputedStyle(head).color : '',
                    glyph: glyph ? getComputedStyle(glyph).color : '',
                    lbl: lbl ? getComputedStyle(lbl).color : '',
                    cnt: cnt ? getComputedStyle(cnt).color : '',
                  };
                }""")
                for k, v in light_decision_colors.items():
                    assert v == "rgb(180, 83, 9)", f"Expected light amber #B45309 for {k}: {light_decision_colors}"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-panel-ux-light-todo.png"))
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"][data-filter-sub="running"]').click()
                page.wait_for_function("() => botState.tab === 'tracking' && !botState.loading", timeout=5000)
                page.locator('#botTaskPanel .bot-matter-row.has-tree .bot-tree-caret-btn').first.wait_for(state="visible", timeout=5000)
                page.locator('#botTaskPanel .bot-matter-row.has-tree .bot-tree-caret-btn').first.click()
                page.wait_for_selector('#botTaskPanel .bot-tree-stage-row', timeout=5000)
                page.wait_for_timeout(150)
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-tree-semantic-icons-light.png"))
                page.locator(".bot-group-pinned .bot-avatar-btn").first.hover()
                page.wait_for_selector("#apBotHoverCard.is-open", timeout=3000)
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-panel-ux-light.png"))

                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); botState.mobileRailOpen = true; render(); }")
                page.wait_for_timeout(150)
                mob_handle_hidden = page.evaluate("""() => {
                  const h = document.getElementById('botTaskResizeHandle');
                  return !h || getComputedStyle(h).display === 'none';
                }""")
                assert mob_handle_hidden, "Resize handle must be hidden on mobile viewport"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-panel-ux-mobile.png"))

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
    print("PASS: verify_bot_panel_ux_ui")


if __name__ == "__main__":
    out = os.environ.get("VEECO_PANEL_UX_SHOTS")
    run_verify(Path(out) if out else None)
