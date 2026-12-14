"""Playwright verification of graph preferences and pause controls in multi-node DAGs."""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import expect, sync_playwright

from workbench import providers, secretary_graph as sg, secretary_store as ss
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def _pair_cookie(base: str) -> tuple[str, str]:
    req = Request(
        f"{base}/api/pair",
        data=json.dumps({"code": "dag-pause", "device": "pw-dag-pause"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _seed(store: Store) -> tuple[str, str]:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("dag-pause"), now() + 3600))
        tid = create_candidate(
            db,
            {
                "line": "veeco",
                "title": "多阶段研发与独立验收测试",
                "body": "验证多节点视图去重顶部暂停按钮后底部停止按钮同步生效",
                "flow": "build",
                "agent": "antigravity",
            },
            "手动",
            "seed-dag-pause-dedup",
        )
        confirm(db, [{"id": tid, "version": 1}])
        db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (now(), tid))
        mat = ss.upsert_matter(
            db,
            line="veeco",
            bucket="tracking",
            sub_bucket="running",
            title="多阶段研发与独立验收测试",
            one_line_meta="0/2",
        )
        ss.link_source_to_matter(db, mat["id"], "task", tid)
        sg.upsert_matter_graph(
            db,
            mat["id"],
            nodes=[
                {
                    "id": "nd_dev",
                    "stage_idx": 0,
                    "stage_label": "01 研发与实现",
                    "slug": "研发与实现",
                    "title": "研发与实现",
                    "status": "running",
                    "runner": "Antigravity",
                    "progress_text": "正在实现中",
                    "linked_task_id": tid,
                    "sort_order": 0,
                },
                {
                    "id": "nd_ver",
                    "stage_idx": 1,
                    "stage_label": "02 独立验收",
                    "slug": "独立验收",
                    "title": "独立验收",
                    "status": "waiting",
                    "runner": "Codex",
                    "progress_text": "等待研发与实现完成",
                    "sort_order": 1,
                },
            ],
            edges=[{"src_node_id": "nd_dev", "dst_node_id": "nd_ver", "edge_kind": "depends_on"}],
            replace=True,
        )
        return mat["id"], tid


def _check_graph_preference(page, mid: str, out_dir: Path | None) -> None:
    graph = page.locator(f'[data-graph-host][data-matter="{mid}"]')
    row = page.locator(f'.bot-matter-main[data-key="{mid}"]')
    expect(graph).to_have_attribute("data-graph-host", "compact")
    page.get_by_role("button", name="收起关系图", exact=True).click()
    expect(graph).to_have_attribute("data-graph-host", "collapsed")
    page.locator('.bot-tree-child[data-node="nd_ver"]').click()
    expect(graph.locator('.bg-crumb.is-selected')).to_have_attribute("data-node", "nd_ver")
    page.locator('#appTitlebar [data-cmd="botbacktochat"]').click()
    expect(graph).to_have_count(0)
    row.click()
    expect(graph).to_have_attribute("data-graph-host", "collapsed")

    page.reload(wait_until="domcontentloaded")
    row.click()
    expect(graph).to_have_attribute("data-graph-host", "collapsed")
    if out_dir:
        page.screenshot(path=str(out_dir / "graph-reloaded.png"), animations="disabled", scale="css")
    page.get_by_role("button", name="全景大图", exact=True).click()
    page.get_by_role("button", name="退出全景", exact=True).click()
    expect(graph).to_have_attribute("data-graph-host", "collapsed")
    # Leaving via navigation should dismiss the temporary panorama too.
    page.get_by_role("button", name="全景大图", exact=True).click()
    expect(graph).to_have_attribute("data-graph-host", "panoramic")
    page.locator('#appTitlebar [data-cmd="botbacktochat"]').click()
    expect(graph).to_have_count(0)
    row.click()
    expect(graph).to_have_attribute("data-graph-host", "collapsed")
    page.get_by_role("button", name="展开关系图", exact=True).click()
    expect(graph).to_have_attribute("data-graph-host", "compact")
    page.reload(wait_until="domcontentloaded")
    row.click()
    expect(graph).to_have_attribute("data-graph-host", "compact")


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
        store = Store(Path(td))
        mid, tid = _seed(store)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        base = f"http://127.0.0.1:{port}"
        try:
            cname, cval = _pair_cookie(base)
            console_errors: list[str] = []
            page_errors: list[str] = []
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(base, wait_until="domcontentloaded")
                page.wait_for_selector(".bot-v4-rail", timeout=15000)
                page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")

                # Open the multi-node tracking matter
                page.evaluate(f"() => handleBotCommand('botselectmatter', {json.dumps(mid)})")
                page.wait_for_selector(".bot-dag-target-bar", timeout=10000)
                page.wait_for_selector('#officeComposerForm .composer-stop-btn[data-cmd="stoptask"]', timeout=10000)
                page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                page.wait_for_timeout(150)

                # 1. Embedded direct-node mode: NO duplicate topbar pause button; bottom stop button IS visible
                top_ctrl_count = page.locator('#appTitlebar [data-cmd="botnodecontrol"]').count()
                bottom_stop_vis = page.locator('#officeComposerForm .composer-stop-btn[data-cmd="stoptask"]').is_visible()
                assert top_ctrl_count == 0, f"Expected no topbar botnodecontrol in embedded node view, got {top_ctrl_count}"
                assert bottom_stop_vis, "Expected bottom composer stop button to be visible"
                if out_dir:
                    page.screenshot(path=str(out_dir / "dag_embedded_dark.png"))

                # Light theme screenshot
                page.evaluate("() => { localStorage.setItem('veeco_theme', 'light'); document.documentElement.dataset.theme = 'light'; }")
                page.wait_for_timeout(200)
                if out_dir:
                    page.screenshot(path=str(out_dir / "dag_embedded_light.png"))

                _check_graph_preference(page, mid, out_dir)

                # 2. Switch to global Bot dispatch -> bottom stop disappears, topbar pause button returns
                page.locator('[data-cmd="botdagswitchglobal"]').click()
                page.wait_for_selector('#appTitlebar [data-cmd="botnodecontrol"]', timeout=8000)
                top_lbl_global = page.locator('#appTitlebar [data-cmd="botnodecontrol"]').inner_text().strip()
                assert top_lbl_global == "暂停", f"Expected topbar '暂停' when composer targets global Bot, got {top_lbl_global!r}"

                # Switch back to direct node -> topbar pause disappears again
                page.locator('[data-cmd="botdagswitchnode"]').click()
                page.wait_for_selector(".bot-dag-target-bar", timeout=8000)
                assert page.locator('#appTitlebar [data-cmd="botnodecontrol"]').count() == 0

                # 3. Switch to Panoramic mode -> bottom composer hidden, topbar shows '暂停本节点'
                page.locator('[data-cmd="botgraphmode"][data-mode="panoramic"]').first.click()
                page.wait_for_selector('#appTitlebar [data-cmd="botnodecontrol"]', timeout=8000)
                top_lbl_pano = page.locator('#appTitlebar [data-cmd="botnodecontrol"]').inner_text().strip()
                assert top_lbl_pano == "暂停本节点", f"Expected '暂停本节点' in panoramic mode, got {top_lbl_pano!r}"
                if out_dir:
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(out_dir / "dag_panoramic_dark.png"))

                # Back to compact mode and click bottom stop button -> task & DAG node both become paused
                page.locator('[data-cmd="botgraphmode"][data-mode="compact"]').first.click()
                page.wait_for_selector('#officeComposerForm .composer-stop-btn[data-cmd="stoptask"]', timeout=8000)
                page.locator('#officeComposerForm .composer-stop-btn[data-cmd="stoptask"]').click()
                page.wait_for_function(
                    f"""() => {{
                      const nd = (botState.activeDetail?.graph?.nodes || []).find(n => n.id === 'nd_dev');
                      return nd && nd.status === 'paused';
                    }}""",
                    timeout=10000,
                )
                assert page.locator('#appTitlebar [data-cmd="botnodecontrol"]').count() == 0, "Topbar should remain clean after stopping via bottom button"
                assert page.locator('#officeComposerForm .composer-stop-btn').count() == 0, "Bottom stop button should disappear once paused"
                paused_detail = page.locator('.bot-node-health-detail').inner_text().strip()
                assert "右上角" not in paused_detail and "下方" in paused_detail, f"Unexpected paused detail copy: {paused_detail!r}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "dag_after_stop_dark.png"))

                # With the only task paused, the detail still provides a neutral, operable island.
                page.evaluate("() => refresh(true)")
                island = page.locator("#tbIslandCenter #apTaskIslandTrigger")
                expect(island).to_have_text("任务动态")
                if out_dir:
                    page.locator("#appTitlebar").screenshot(path=str(out_dir / "dag-idle-titlebar.png"))
                island.press("Enter")
                popover = page.get_by_role("dialog", name="任务动态中心")
                expect(popover.locator(".ti-empty")).to_be_visible()
                if out_dir:
                    expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)
                    page.screenshot(path=str(out_dir / "dag-idle-island-open.png"), animations="disabled")
                page.keyboard.press("Escape")
                expect(popover).to_have_count(0)

                # 4. Resume via bottom embedded composer (empty submit) -> DAG node clears paused state immediately
                page.locator('#officeComposerForm .composer-send-btn').click()
                page.wait_for_function(
                    """() => {
                      const nd = (botState.activeDetail?.graph?.nodes || []).find(n => n.id === 'nd_dev');
                      return nd && nd.status !== 'paused';
                    }""",
                    timeout=10000,
                )
                assert page.locator('#appTitlebar [data-cmd="botnodecontrol"]').count() == 0, "Topbar should stay clean after resuming via bottom composer"

                page.evaluate("() => refresh(true)")
                expect(island).to_be_visible()
                expect(island).not_to_have_text("任务动态")
                assert not console_errors, f"Console errors: {console_errors}"
                assert not page_errors, f"Page errors: {page_errors}"
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
    print("PASS: verify_bot_dag_pause_dedup_ui")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="", help="Optional screenshot output directory")
    args = ap.parse_args()
    run_verify(Path(args.out) if args.out else None)
