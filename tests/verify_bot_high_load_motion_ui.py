"""Playwright E2E & visual verification for Bot high-concurrency smooth periodic semantic glyph motion."""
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
from workbench import line_context, providers, smart_routing, task_todolist, work_tracks
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_HIGH_LOAD_MOTION_SHOTS", "/tmp/veeco-high-load-motion-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run_verify(out_dir: Path = OUT_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-high-load-motion-") as td, patch.dict(os.environ, {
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
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("hl-motion"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", ("veeco", "veeco"))
            proj_dir = Path(td) / "projects" / "veeco"
            proj_dir.mkdir(parents=True, exist_ok=True)
            line_context.save_line_context(db, {"line": "veeco", "root_path": str(proj_dir), "name": "veeco"})

            seeded = [
                ("排查会话开多以后应用卡顿根因", "调查应用卡顿原因与动画开销", "quick", None),
                ("调整右侧任务列表配色与页面细节", "优化右侧列表按钮与页面视觉", "quick", None),
                ("重构智能调度逻辑与代码模块", "修改后端调度代码并补齐测试", "quick", None),
                ("融合工作台与秘书面板的方案设计", "先给出一版架构方案设计", "quick", None),
                ("核查回归测试验证与门禁检查", "执行端到端回归测试验收", "quick", "回归测试验证"),
                ("整理并润色项目工程文档说明", "编辑修改 README 与工程记录文档", "quick", "编辑修改文档"),
                ("直接回复用户当前进度与说明", "简短回复说明现状", "quick", "直接回复"),
                ("阅读归档知识库手册与规范", "整理知识库阅读材料", "quick", "阅读知识库手册"),
                ("运维环境配置与隧道插件部署", "检查隧道与插件运行状态", "quick", "部署隧道插件"),
                ("汇总本周复盘与项目进展周报", "撰写汇总报告与清单", "quick", "撰写周报汇总"),
            ]
            for idx, (title, body, flow, step_title) in enumerate(seeded):
                cid = create_candidate(db, {"line": "veeco", "title": title, "body": body, "flow": flow, "agent": "codex"})
                confirm(db, [{"id": cid, "version": 1}])
                db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 10 - idx * 5, cid))
                smart_routing.save_task_dispatch(db, cid, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"})
                if step_title:
                    task_todolist.save_todolist(db, cid, {
                        "mode": "shadow",
                        "items": [
                            {"id": "s1", "title": "前置准备", "status": "done", "stage": 0},
                            {"id": "s2", "title": step_title, "status": "in_progress", "stage": 0},
                        ],
                    })
            tree_cid = create_candidate(db, {"line": "veeco", "title": "多阶段并行发布流水线", "body": "并行推进构建与灰度验证", "flow": "build", "agent": "codex"})
            confirm(db, [{"id": tree_cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 120, tree_cid))
            smart_routing.save_task_dispatch(db, tree_cid, {"tier": "L2", "label": "多步协作", "short_label": "L2 多步", "reason": "多子项执行"})
            work_tracks.enable_track(db, {
                "entity_kind": "task",
                "entity_id": tree_cid,
                "auto_prefill": False,
                "items": [
                    {"title": "构建前端静态包", "status": "done"},
                    {"title": "执行灰度回归校验", "status": "todo"},
                ],
            }, store_root=store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                errs: list[str] = []
                page.on("pageerror", lambda e: errs.append(str(e)))
                page.goto(base + "/", wait_until="networkidle")
                page.evaluate("""async () => {
                  await fetch('/api/pair', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ code: 'hl-motion', device: 'hl-pw' })
                  });
                }""")
                page.reload(wait_until="networkidle")
                page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; if (typeof goPage === 'function') goPage('bot'); }")
                page.wait_for_selector("#botTaskPanel .bot-matter-row.has-live-ico", timeout=10000)
                page.wait_for_timeout(300)

                audit = page.evaluate("""() => {
                  const load = document.documentElement.dataset.runningLoad || '';
                  const rows = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row.has-live-ico'));
                  const byKind = {};
                  const expectedParts = {
                    search: ['.sr-scope', 'lo-sr-scan', '.sr-s2', 'lo-sr-s2'],
                    browser: ['.br-dot', 'lo-br-dot', '.br-s2', 'lo-br-s2'],
                    code: ['.cg-s1-c', 'lo-cg-cursor', '.cg-s2', 'lo-cg-s2'],
                    think: ['.tg-main', 'lo-tg-main', '.tg-ring', 'lo-tg-ring'],
                    verify: ['.vf-scan', 'lo-vf-scan', '.vf-check', 'lo-vf-check'],
                    edit: ['.ed-pen', 'lo-ed-pen', '.ed-s2', 'lo-ed-s2'],
                    reply: ['.rp-d1', 'lo-rp-d1', '.rp-d3', 'lo-rp-d3'],
                    book: ['.bk-leaf', 'lo-bk-flip', '.bk-s2', 'lo-bk-s2'],
                    tool: ['.tl-body', 'lo-tl-rock', '.tl-s2', 'lo-tl-s2'],
                    organize: ['.og-grid', 'lo-og-grid', '.og-s3', 'lo-og-s3'],
                  };
                  const phases = new Set();
                  for (const row of rows) {
                    const ico = row.querySelector('.bot-row-live-ico');
                    const svg = ico?.querySelector('svg.a2ui-live-glyph');
                    const kind = svg?.dataset?.glyph || '';
                    const phaseCls = Array.from(ico?.classList || []).find(c => c.startsWith('is-phase-')) || '';
                    if (phaseCls) phases.add(phaseCls);
                    const spec = expectedParts[kind];
                    if (!spec) continue;
                    const [partSel, expAnim, act2Sel, expAct2Anim] = spec;
                    const part = svg.querySelector(partSel);
                    const act2 = svg.querySelector(act2Sel);
                    const svgCs = getComputedStyle(svg);
                    const partCs = part ? getComputedStyle(part) : null;
                    const act2Cs = act2 ? getComputedStyle(act2) : null;
                    byKind[kind] = {
                      title: row.querySelector('.bot-row-title')?.textContent?.trim() || '',
                      phaseCls,
                      svgAnim: svgCs.animationName,
                      partAnim: partCs?.animationName || '',
                      expAnim,
                      partDur: parseFloat(partCs?.animationDuration || '0'),
                      partTiming: partCs?.animationTimingFunction || '',
                      partDelay: parseFloat(partCs?.animationDelay || '0'),
                      partDashOff: partCs?.strokeDashoffset || '',
                      partDashArr: partCs?.strokeDasharray || '',
                      act2Anim: act2Cs?.animationName || '',
                      expAct2Anim,
                      act2Timing: act2Cs?.animationTimingFunction || '',
                    };
                  }
                  const grpSpin = document.querySelector('#botTaskPanel .bg-st-ico.is-running');
                  const grpSpinCs = grpSpin ? getComputedStyle(grpSpin) : null;
                  const firstSvg = rows[0]?.querySelector('svg.a2ui-live-glyph');
                  const firstKind = firstSvg?.dataset?.glyph || '';
                  const firstPartSel = (expectedParts[firstKind] || ['.cg-s1-c'])[0];
                  document.documentElement.classList.add('is-win-unfocused');
                  const unfocusedState = firstSvg?.querySelector(firstPartSel)
                    ? getComputedStyle(firstSvg.querySelector(firstPartSel)).animationPlayState : '';
                  document.documentElement.classList.remove('is-win-unfocused');
                  return {
                    load,
                    rowCount: rows.length,
                    phases: Array.from(phases),
                    byKind,
                    grpSpinTiming: grpSpinCs?.animationTimingFunction || '',
                    unfocusedState,
                  };
                }""")

                assert audit["load"] == "high", f"Expected data-running-load='high': {audit}"
                assert audit["rowCount"] >= 10, f"Expected >=10 running rows with live icons: {audit}"
                assert len(audit["phases"]) >= 2, f"Expected staggered phase classes across rows: {audit}"
                assert "steps(" not in audit["grpSpinTiming"], f"Group spinner must be smooth, not stepped: {audit}"
                for kind in ("search", "browser", "code", "think", "verify", "edit", "reply", "book", "tool", "organize"):
                    info = audit["byKind"].get(kind)
                    assert info is not None, f"Missing glyph kind {kind!r} in audit: {audit}"
                    assert info["svgAnim"] == "none", f"Outer SVG must not use barebones ap-soft-pulse ({kind}): {info}"
                    assert info["partAnim"] == info["expAnim"], f"Unexpected animation for {kind}: {info}"
                    assert info["act2Anim"] == info["expAct2Anim"], f"Secondary act must animate smoothly in high load ({kind}): {info}"
                    assert info["partDur"] >= 10.0, f"Expected periodic long-rest cycle >= 10s for {kind}: {info}"
                    assert "steps(" not in info["partTiming"], f"Must use smooth full-FPS easing, not steps() ({kind}): {info}"
                    assert "steps(" not in info["act2Timing"], f"Secondary act must use smooth full-FPS easing ({kind}): {info}"
                    assert info["partDashOff"] in ("0", "0px"), f"Expected zero dashoffset repaint for {kind}: {info}"
                    assert info["partDashArr"] == "none", f"Expected stroke-dasharray: none for {kind}: {info}"
                    if info["phaseCls"] == "is-phase-1":
                        assert abs(info["partDelay"] - (-3.0)) < 0.05, f"Phase 1 delay mismatch ({kind}): {info}"
                    elif info["phaseCls"] == "is-phase-2":
                        assert abs(info["partDelay"] - (-6.0)) < 0.05, f"Phase 2 delay mismatch ({kind}): {info}"
                    elif info["phaseCls"] == "is-phase-3":
                        assert abs(info["partDelay"] - (-9.0)) < 0.05, f"Phase 3 delay mismatch ({kind}): {info}"
                assert audit["unfocusedState"] == "paused", f"Window blur must pause animations: {audit}"

                # Verify hover upgrades row back to continuous normal animation
                search_row = page.locator('#botTaskPanel .bot-matter-row.has-live-ico', has_text='排查会话开多').first
                search_row.hover()
                page.wait_for_timeout(120)
                hover_anim = page.evaluate("""() => {
                  const row = Array.from(document.querySelectorAll('#botTaskPanel .bot-matter-row.has-live-ico'))
                    .find(r => r.textContent.includes('排查会话开多'));
                  const part = row?.querySelector('.a2ui-search-glyph .sr-scope');
                  return part ? getComputedStyle(part).animationName : '';
                }""")
                assert hover_anim == "sr-scan", f"Hover should upgrade to full sr-scan animation, got {hover_anim!r}"
                page.mouse.move(10, 10)
                page.wait_for_timeout(120)

                # Verify smooth continuous interpolation across short 80ms samples (proves full-FPS smooth motion, not choppy 1fps steps)
                # Force one search icon to phase 0 and sample transforms at short intervals during its active burst (0-3.8s)
                samples = page.evaluate("""async () => {
                  const ico = document.querySelector('#botTaskPanel .bot-matter-row.has-live-ico .bot-row-live-ico.is-kind-search');
                  if (!ico) return [];
                  ico.classList.remove('is-phase-1', 'is-phase-2', 'is-phase-3');
                  ico.classList.add('is-phase-0');
                  const scope = ico.querySelector('.sr-scope');
                  const s2 = ico.querySelector('.sr-s2');
                  // Restart animation cleanly at t=0
                  ico.style.display = 'none';
                  void ico.offsetHeight;
                  ico.style.display = '';
                  const out = [];
                  for (let i = 0; i < 6; i++) {
                    await new Promise(r => setTimeout(r, 90));
                    const cs = getComputedStyle(scope);
                    out.push(cs.transform);
                  }
                  return out;
                }""")
                unique_transforms = len(set(samples))
                assert unique_transforms >= 4, f"Expected smooth full-FPS interpolation across 90ms samples, got {samples}"

                # Verify prefers-reduced-motion still disables all animations cleanly
                page.emulate_media(reduced_motion="reduce")
                page.wait_for_timeout(100)
                rm_audit = page.evaluate("""() => {
                  const p = document.querySelector('#botTaskPanel .bot-matter-row.has-live-ico .a2ui-search-glyph .sr-scope');
                  const g = document.querySelector('#botTaskPanel .bg-st-ico.is-running');
                  return {
                    glyph: p ? getComputedStyle(p).animationName : '',
                    groupSpin: g ? getComputedStyle(g).animationName : '',
                  };
                }""")
                assert rm_audit["glyph"] == "none", f"prefers-reduced-motion must disable high-load glyph animations: {rm_audit}"
                assert rm_audit["groupSpin"] == "none", f"prefers-reduced-motion must disable high-load group spinner: {rm_audit}"
                page.emulate_media(reduced_motion="no-preference")
                page.wait_for_timeout(100)

                # Screenshots: dark, light, mobile
                overflow_dark = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow_dark <= 1, f"Dark desktop horizontal overflow: {overflow_dark}px"
                page.screenshot(path=str(out_dir / "high_load_dark_desktop.png"))
                page.locator("#botTaskPanel").screenshot(path=str(out_dir / "high_load_rail_dark.png"))

                page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                page.wait_for_timeout(150)
                overflow_light = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow_light <= 1, f"Light desktop horizontal overflow: {overflow_light}px"
                page.locator("#botTaskPanel").screenshot(path=str(out_dir / "high_load_rail_light.png"))

                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(200)
                overflow_mob = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert overflow_mob <= 1, f"Mobile horizontal overflow: {overflow_mob}px"
                page.screenshot(path=str(out_dir / "high_load_mobile.png"))

                assert not errs, f"Page errors: {errs}"
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
    print(f"OK: high_load_motion_ui verified -> {out_dir}")


if __name__ == "__main__":
    run_verify()
