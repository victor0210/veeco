"""Playwright UI verification for stage-aware silent merge & parallel-branch DAG + right-rail tree integration."""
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

from playwright.sync_api import sync_playwright
from workbench import collab, line_context, providers, secretary_prep, smart_routing
from workbench.server import handler, mutate
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-bot-collab-dag-") as td, patch.dict(os.environ, {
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
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-collab-dag"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", ("vmeg", "vmeg-core"))
            proj_dir = Path(td) / "projects" / "vmeg-core"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "vmeg", "root_path": str(proj_dir), "name": "vmeg-core", "git_mode": "direct"})

            # 1. Host build task running at stage 2 (03 研发)
            t_host = create_candidate(
                db,
                {
                    "line": "vmeg",
                    "title": "live translation",
                    "body": "优化 live translation 麦克风下拉别撑开容器高度",
                    "flow": "build",
                    "agent": "codex",
                    "reviewer": "codex",
                },
                external="seed-host-lt",
            )
            confirm(db, [{"id": t_host, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=2, lease='L-H', expires=?, updated=? WHERE id=?", (ts + 300, ts - 12, t_host))
            smart_routing.save_task_dispatch(db, t_host, {"tier": "L3", "label": "多阶段编排", "short_label": "L3 编排", "reason": "多阶段研发"})
            collab.upsert_context_card(db, t_host, live_summary="正在调整 LiveMicrophoneSelect.vue 下拉高度")
            db.execute(
                "UPDATE task_context_cards SET touched_files_json=? WHERE task=?",
                ('["LiveMicrophoneSelect.vue","LiveSelect.vue"]', t_host),
            )
            db.execute("INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)", (t_host, 0, "已完成下拉组件定位", "codex", ts - 180))
            db.execute("INSERT OR REPLACE INTO steps VALUES(?,?,?,?,?)", (t_host, 1, "已定稿 popover 贴边定位方案", "codex", ts - 120))

            # 2. Mid-exec high-conflict merge into 03 研发
            res_mid = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg",
                    "title": "麦克风下拉主题色统一改 #7b4dff",
                    "body": "live translation 顺便把 LiveMicrophoneSelect.vue 麦克风下拉主题色统一改成 #7b4dff",
                    "flow": "auto",
                    "agent": "codex",
                    "reviewer": "codex",
                    "collab_strategy": "auto",
                    "request_id": "ui-mid-1",
                },
            )
            assert res_mid.get("merged") and res_mid.get("integration_mode") == "mid_exec", res_mid

            # 3. Non-conflicting disjoint-file write -> parallel_branch integrated into 03 研发
            res_par = mutate(
                db,
                "/api/candidate/run",
                {
                    "line": "vmeg",
                    "title": "导出弹窗增加 SRT 导出",
                    "body": "live translation 在 TranscriptExportModal.vue 增加 SRT 导出按钮并自测验收",
                    "flow": "build",
                    "agent": "antigravity",
                    "reviewer": "antigravity",
                    "collab_strategy": "auto",
                    "request_id": "ui-par-1",
                },
            )
            assert res_par.get("parallel_branch") and res_par.get("integration_mode") == "parallel_branch", res_par
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 6, res_par["id"]))

            # 4. Also add a tail_followup item (as if queued while in acceptance)
            collab.merge_into_task(
                db,
                t_host,
                "vmeg",
                "验收完成后顺便补一个下拉快捷搜索过滤框",
                title="补下拉快捷搜索框",
                source="auto_merge",
                integration_mode="tail_followup",
                reason="主任务即将验收，排在验收通过后自动续跑",
            )

            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark")
                page = ctx.new_page()
                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-collab-dag", "device": "verify-collab-dag"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector(".bot-v4-shell", timeout=10000)

                # Filter to 仅进行中: must stay in Bot chat (Plan A) until user clicks the task to enter DAG
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"][data-filter-sub="all"]').click()
                page.wait_for_function("() => botState.tab === 'tracking' && !botState.loading", timeout=5000)
                page.wait_for_selector("#botTaskPanel .bot-matter-row", timeout=8000)
                assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Switching to 仅进行中 filter must not hijack Bot chat"
                assert page.locator(".bg-canvas-shell").count() == 0, "DAG must not auto-open before clicking a task"
                page.locator('#botTaskPanel .bot-matter-row [data-cmd="botselectmatter"]').first.click()
                page.wait_for_selector(".bg-canvas-shell", timeout=8000)
                page.wait_for_timeout(350)

                # Verify zero duplicate standalone matter row for parallel branch, zero L1/L3 badges, zero project sub-lines
                rail_info = page.evaluate("""() => {
                  const rows = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row'));
                  const titles = rows.map(r => (r.querySelector('.bot-row-title')?.textContent || '').trim());
                  const metas = rows.map(r => (r.querySelector('.bot-row-meta')?.textContent || '').trim());
                  return {
                    count: rows.length,
                    titles,
                    metas,
                    projSublineCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-body > .bot-row-proj').length,
                    inlineProjCount: document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-top-line > .bot-row-proj').length,
                    visibleInlineProjCount: Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row .bot-row-top-line > .bot-row-proj')).filter(el => getComputedStyle(el).display !== 'none').length,
                  };
                }""")
                assert rail_info["count"] == 1, f"Expected parallel branch nested under live translation, got {rail_info}"
                assert rail_info["titles"] == ["live translation"], rail_info
                assert rail_info["projSublineCount"] == 0, rail_info
                assert rail_info["inlineProjCount"] >= 1 and rail_info["visibleInlineProjCount"] == 0, rail_info
                assert not any("L1" in m or "L2" in m or "L3" in m for m in rail_info["metas"]), rail_info
                assert page.locator(".bot-dispatch-tier-tag").count() == 0, "Dispatch tier tag must not appear in DAG view"
                dag_header_txt = page.evaluate("() => ((document.getElementById('desktopTitlebar')?.innerText || '') + ' ' + (document.querySelector('.bot-node-status-bar')?.innerText || ''))")
                for jargon in ("L0", "L1", "L2", "L3", "单体", "双步", "编排"):
                    assert jargon not in dag_header_txt, f"Unexpected tier jargon {jargon!r} in DAG header/status bar: {dag_header_txt!r}"

                # Verify collab badges in both DAG & expanded right-rail tree
                dag_info = page.evaluate("""() => {
                  const dagBadges = Array.from(document.querySelectorAll('.bg-canvas-shell .bg-collab-tag')).map(el => el.textContent.trim());
                  const treeBadges = Array.from(document.querySelectorAll('#botTaskPanel .bot-tree-collab-tag')).map(el => el.textContent.trim());
                  const collabEdges = document.querySelectorAll('.bg-edges-svg .bg-edge.is-collab-ref').length;
                  const nodeCount = document.querySelectorAll('.bg-nodes-layer .bg-node:not(.bg-node-root)').length;
                  return { dagBadges, treeBadges, collabEdges, nodeCount };
                }""")
                assert dag_info["nodeCount"] >= 5, f"Expected host stages + collab nodes in DAG: {dag_info}"
                assert "并行" in dag_info["dagBadges"] and "补改" in dag_info["dagBadges"], dag_info
                assert "并行" in dag_info["treeBadges"] and "补改" in dag_info["treeBadges"], dag_info
                assert dag_info["collabEdges"] >= 1, dag_info

                # Click the 并行 node in DAG and verify integration_meta banner appears cleanly
                par_btn = page.locator(".bg-nodes-layer .bg-node", has_text="并行").first
                par_btn.click()
                page.wait_for_selector(".bot-node-collab-banner", timeout=5000)
                banner_text = page.locator(".bot-node-collab-banner").inner_text()
                assert "无冲突并行分支" in banner_text, banner_text

                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "bot-collab-dag-preview.png"))

                # Also hover the live translation row to verify hover preview card includes collab summary
                page.locator("#botTaskPanel .bot-matter-main").first.hover()
                page.wait_for_selector("#apPreviewCard.is-card.is-open", timeout=3000)
                tip_txt = page.locator("#apPreviewCard").inner_text()
                assert "vmeg-core" in tip_txt and "含 " in tip_txt, f"Hover card missing collab summary: {tip_txt!r}"

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    out_arg = None
    if "--out-dir" in sys.argv:
        idx = sys.argv.index("--out-dir")
        if idx + 1 < len(sys.argv):
            out_arg = Path(sys.argv[idx + 1])
    run_verify(out_arg)
    print("PASS: verify_bot_collab_dag_ui")
