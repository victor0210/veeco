"""Playwright E2E + screenshot verification for Notch auto-expand on new pending items & toggle switches."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store

REPO_ROOT = Path(__file__).resolve().parent.parent
NOTCH_HTML = REPO_ROOT / "desktop" / "electron" / "notch.html"


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOTS_DIR", "/tmp/veeco-notch-auto-expand-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        store = Store(Path(tmp))
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "antigravity") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)

                    # --- Part 1: Electron notch.html behavior & visual verification ---
                    notch_ctx = browser.new_context(viewport={"width": 440, "height": 520}, device_scale_factor=2)
                    np = notch_ctx.new_page()
                    notch_errs: list[str] = []
                    np.on("pageerror", lambda e: notch_errs.append(str(e)))
                    np.add_init_script(
                        """
                        window.__ipcEvents = [];
                        window.veecoNotch = {
                          onStatus: () => {},
                          onGeometry: () => {},
                          onPointerLeave: () => {},
                          setExpanded: (expanded, height) => window.__ipcEvents.push({ type: 'expand', expanded, height }),
                          setCollapsedWidth: (width) => window.__ipcEvents.push({ type: 'collapsed_width', width }),
                          setInteractive: (interactive, rect) => window.__ipcEvents.push({ type: 'interactive', interactive, rect }),
                          setAutoExpand: (val) => window.__ipcEvents.push({ type: 'auto_expand', val }),
                          openMain: () => window.__ipcEvents.push({ type: 'open_main' }),
                          openTask: (tid, kind) => window.__ipcEvents.push({ type: 'open_task', tid, kind }),
                        };
                        """
                    )
                    np.goto(NOTCH_HTML.as_uri())
                    np.evaluate(
                        """() => window.__veecoNotchTest.applyGeometry({
                          hasPhysicalNotch: true,
                          hardwareNotchWidth: 180,
                          collapsedWidth: 272,
                          collapsedBadgeWidth: 336,
                          expandedWidth: 384,
                          barHeight: 34,
                        })"""
                    )
                    # 1) Initial idle state -> stays collapsed at compact 272px, zero "Veeco" or status prose in bar
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 0, attention_count: 0, review_count: 0,
                          tasks: [],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    assert np.evaluate("() => window.__veecoNotchTest.hasBadge()") is False
                    assert np.evaluate("() => window.__veecoNotchTest.getCollapsedWidth()") == 272
                    assert np.evaluate("() => window.__veecoNotchTest.isAutoExpand()") is True
                    assert np.locator("#bar").inner_text().strip() == ""
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "idle"
                    assert np.locator("#statusIndicator").get_attribute("data-status-label") == "待命中"
                    idle_box = np.locator("#island").bounding_box()
                    assert abs(idle_box["width"] - 272.0) <= 1.0, idle_box
                    np.screenshot(path=str(out_dir / "00-notch-collapsed-idle.png"))

                    # 2) Running task arrives -> still stays collapsed, shows comet orbital spinner (no waveform, no prose text)
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 1, attention_count: 0, review_count: 0,
                          tasks: [{
                            id: 't-run-1', kind: 'task', bucket: 'running', status: 'running',
                            title: '搭建 Agent 自动调度体系', agent: 'codex', agent_label: 'Codex',
                            activity: '正在编写并校验回归断言…', updated_at: 1700000100, elapsed_sec: 5
                          }],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    assert np.locator("#bar").inner_text().strip() == ""
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "running"
                    assert np.locator("#statusIndicator .eq-bar").count() == 0
                    assert np.locator("#statusIndicator .dial-run-arc").count() == 1
                    forms = np.evaluate("() => window.__veecoNotchTest.getRunningForms()")
                    assert len(forms) == 8, forms
                    d_mochi = np.evaluate("() => window.__veecoNotchTest.getBodyPath()")
                    np.evaluate("() => { window.__bodyNodeRef = document.getElementById('petBodyPath'); }")
                    np.screenshot(path=str(out_dir / "01-notch-collapsed-running.png"))
                    # Verify genuine continuous SVG path morph (mid-frame differs from both start and settled end, same DOM <path>)
                    got_cat = np.evaluate("() => window.__veecoNotchTest.setRunningForm(1, false)")
                    assert got_cat == "cat"
                    np.wait_for_timeout(190)
                    d_mid = np.evaluate("() => window.__veecoNotchTest.getBodyPath()")
                    np.screenshot(path=str(out_dir / "01-morph-mid-mochi-to-cat.png"))
                    np.wait_for_timeout(560)
                    d_cat = np.evaluate("() => window.__veecoNotchTest.getBodyPath()")
                    assert d_mid != d_mochi and d_mid != d_cat and d_cat != d_mochi, (d_mochi[:40], d_mid[:40], d_cat[:40])
                    assert np.evaluate("() => document.getElementById('petBodyPath') === window.__bodyNodeRef") is True
                    np.screenshot(path=str(out_dir / "01-morph-1-cat.png"))
                    # Verify remaining morph forms settle cleanly
                    for idx, fname in [(2, "ghost"), (3, "bot"), (4, "bunny"), (5, "octo"), (6, "star"), (7, "sprout")]:
                        got = np.evaluate(f"() => window.__veecoNotchTest.setRunningForm({idx}, true)")
                        assert got == fname, (idx, got)
                        assert np.locator("#petThumb").get_attribute("data-form") == fname
                        np.wait_for_timeout(60)
                        np.screenshot(path=str(out_dir / f"01-morph-{idx}-{fname}.png"))
                    # Multi-task running shows compact count inside orbital ring
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 3, attention_count: 0, review_count: 0,
                          tasks: [],
                        })"""
                    )
                    assert np.locator("#statusIndicator .dial-run-num").inner_text().strip() == "3"
                    np.screenshot(path=str(out_dir / "01-notch-running-multi.png"))

                    # 2b) Review deliverable state -> stays collapsed, widens to badge width 336px with mint label
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 0, attention_count: 0, review_count: 2,
                          tasks: [],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    assert np.evaluate("() => window.__veecoNotchTest.hasBadge()") is True
                    assert np.evaluate("() => window.__veecoNotchTest.getCollapsedWidth()") == 336
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "review"
                    assert np.locator("#bar").inner_text().strip() == "新交付 2"
                    np.wait_for_timeout(460)
                    review_box = np.locator("#island").bounding_box()
                    assert abs(review_box["width"] - 336.0) <= 1.0, review_box
                    np.screenshot(path=str(out_dir / "01b-notch-collapsed-review.png"))

                    # A delivery takes precedence over background work, even when collapsed.
                    mixed = {
                        "auto_expand": False, "running_count": 3, "review_count": 1,
                        "tasks": [
                            {"id": str(i), "bucket": "running", "status": "running", "title": title,
                             "activity": "正在核对", "agent_label": "Codex"}
                            for i, title in enumerate(["核对模型设置", "调整列表间距", "精简结果说明"])
                        ] + [{"id": "result", "bucket": "review", "status": "review",
                              "title": "整理日程提醒方案", "activity": "已交付 · 点击查看", "agent_label": "Codex"}],
                    }
                    render = "data => window.__veecoNotchTest.render(data)"
                    np.evaluate(render, mixed)
                    indicator = np.locator("#statusIndicator")
                    assert indicator.inner_text() == "新交付 1"
                    gap = np.locator(".notch-gap").bounding_box()
                    np.evaluate(render, dict(mixed, review_count=100))
                    assert indicator.inner_text() == "新交付 99+"
                    chip = indicator.bounding_box()
                    assert chip["x"] >= gap["x"] + gap["width"], (chip, gap)
                    island_box = np.locator("#island").bounding_box()
                    assert chip["x"] + chip["width"] <= island_box["x"] + island_box["width"], (chip, island_box)
                    np.evaluate(render, mixed)
                    np.screenshot(path=str(out_dir / "mixed-collapsed.png"))
                    np.locator("#bar").click()
                    np.wait_for_timeout(450)
                    assert np.locator(".task .badge").all_inner_texts() == ["新交付"] + ["执行中"] * 3
                    assert np.locator("#footSummary").inner_text() == "运行 3 · 待处理 0 · 新交付 1"
                    assert np.locator(".task .badge.review").evaluate("el => getComputedStyle(el).color") == "rgb(128, 221, 176)"
                    rev_box = np.locator('[data-tid="result"]').bounding_box()
                    run_box = np.locator('[data-tid="0"]').bounding_box()
                    assert rev_box and run_box and rev_box["y"] < run_box["y"], (rev_box, run_box)
                    assert rev_box["height"] > run_box["height"] + 6, (rev_box, run_box)
                    assert np.locator('[data-tid="result"].is-priority.is-review').count() == 1
                    assert np.locator('[data-tid="0"].is-background.is-compact').count() == 1
                    np.screenshot(path=str(out_dir / "mixed-expanded.png"))

                    # 2c) Regression: 4 running + 1 review MUST show review prominently at top + all 4 running compact below
                    four_run_one_rev = {
                        "auto_expand": False, "running_count": 4, "review_count": 1,
                        "tasks": [
                            {"id": f"r{i}", "bucket": "running", "status": "running", "title": title,
                             "activity": act, "agent_label": "Antigravity"}
                            for i, (title, act) in enumerate([
                                ("可以，按照你的建议来吧", "正在通过 ACP 常驻通道调度执行…"),
                                ("你可以直接帮我申请起吗？需要我提供信息的时候再…", "正在翻看项目文件与线索…"),
                                ("我说的无头不是完全看不到东西哦", "已完成：File workbench/browser_pool.py"),
                                ("我准备给项目在 landing page 也加一个 live…", "已完成：File website/index.html"),
                            ])
                        ] + [{
                            "id": "rev-top", "bucket": "review", "status": "review",
                            "title": "灵动岛展示排序与视觉层级排查报告", "activity": "已交付 · 点击查看", "agent_label": "Antigravity",
                        }],
                    }
                    np.evaluate(render, four_run_one_rev)
                    np.wait_for_timeout(160)
                    assert np.locator(".task").count() == 5
                    assert np.locator(".task .badge").all_inner_texts() == ["新交付"] + ["执行中"] * 4
                    assert np.locator("#footSummary").inner_text() == "运行 4 · 待处理 0 · 新交付 1"
                    np.screenshot(path=str(out_dir / "mixed-4run-1review.png"))

                    # 2d) Full 3-tier layout (takeover + approval + 2 deliveries + 6 running/queued = 10 items)
                    tiered_10 = {
                        "auto_expand": False, "blocked_count": 1, "pending_count": 1, "attention_count": 2,
                        "review_count": 2, "running_count": 6,
                        "tasks": [
                            {"id": "blk-1", "bucket": "attention", "status": "blocked",
                             "title": "登录状态已失效，需扫码接管", "activity": "等待人工登录验证", "agent_label": "Antigravity"},
                            {"id": "pend-1", "bucket": "attention", "status": "pending",
                             "title": "发布前变更方案待批准", "activity": "执行方案待批准 · 点击审批", "agent_label": "Codex"},
                            {"id": "rev-1", "bucket": "review", "status": "review",
                             "title": "重构灵动岛任务优先级与层级", "activity": "已交付 · 点击查看", "agent_label": "Antigravity"},
                            {"id": "rev-2", "bucket": "review", "status": "review",
                             "title": "补充移动端导航回归测试", "activity": "已交付 · 点击查看", "agent_label": "Claude"},
                        ] + [
                            {"id": f"bg-{i}", "bucket": "running", "status": "queued" if i == 5 else "running",
                             "title": f"后台同步任务 #{i + 1} · 校验模块依赖", "activity": "正在推进执行中…", "agent_label": "Codex"}
                            for i in range(6)
                        ],
                    }
                    np.evaluate(render, tiered_10)
                    np.wait_for_timeout(200)
                    assert np.locator(".task").count() == 10
                    assert np.locator(".task .badge").all_inner_texts() == [
                        "需接管", "待审批", "新交付", "新交付", "执行中", "执行中", "执行中", "执行中", "执行中", "排队中"
                    ]
                    assert np.locator(".task-sec-head").count() == 3
                    assert np.locator(".task-more").count() == 0
                    np.screenshot(path=str(out_dir / "tiered-10-items.png"))

                    # 2e) Overflow > 12 items shows clickable overflow footer inside scrollable list
                    overflow_14 = {
                        "auto_expand": False, "blocked_count": 1, "pending_count": 0, "attention_count": 1,
                        "review_count": 1, "running_count": 12,
                        "tasks": [
                            {"id": "ov-blk", "bucket": "attention", "status": "blocked",
                             "title": "关键审批需确认", "activity": "等待你的确认", "agent_label": "Codex"},
                            {"id": "ov-rev", "bucket": "review", "status": "review",
                             "title": "周报汇总已完成", "activity": "已交付 · 点击查看", "agent_label": "Claude"},
                        ] + [
                            {"id": f"ov-r{i}", "bucket": "running", "status": "running",
                             "title": f"并行巡检任务 {i + 1}", "activity": "执行中", "agent_label": "Antigravity"}
                            for i in range(12)
                        ],
                    }
                    np.evaluate(render, overflow_14)
                    np.wait_for_timeout(180)
                    assert np.locator(".task").count() == 12
                    assert np.locator(".task-more").count() == 1
                    assert "还有 2 项" in np.locator(".task-more").inner_text()
                    np.screenshot(path=str(out_dir / "tiered-overflow-14.png"))

                    # 2f) Running-only quiet view (6 running items, zero priority items)
                    running_only_6 = {
                        "auto_expand": False, "running_count": 6, "attention_count": 0, "review_count": 0,
                        "tasks": [
                            {"id": f"ro-{i}", "bucket": "running", "status": "running",
                             "title": f"后台巡检任务 {i + 1}", "activity": "正在核对变更与单测…", "agent_label": "Codex"}
                            for i in range(6)
                        ],
                    }
                    np.evaluate(render, running_only_6)
                    np.wait_for_timeout(180)
                    assert np.locator(".task").count() == 6
                    assert np.locator(".task.is-background:not(.is-compact)").count() == 6
                    assert np.locator(".task-sec-head").count() == 0
                    np.screenshot(path=str(out_dir / "running-only-6.png"))

                    # Restore mixed before testing click dismissal
                    np.evaluate(render, mixed)
                    np.wait_for_timeout(120)
                    np.locator('[data-tid="result"]').click()
                    assert indicator.get_attribute("data-state") == "running"
                    assert np.evaluate("() => window.__veecoNotchTest.hasBadge()") is False
                    np.evaluate(render, dict(mixed, pending_count=1))
                    assert indicator.inner_text() == "待审批 1"
                    np.evaluate(render, dict(mixed, pending_count=3, blocked_count=1))
                    assert indicator.inner_text() == "需接管 1"
                    np.evaluate(render, {"running_count": 1, "tasks": [
                        {"id": "q", "bucket": "running", "status": "queued", "title": "排队的任务"}]})
                    assert indicator.inner_text() == "排队中 1"
                    np.mouse.move(1, 250)
                    np.wait_for_timeout(300)

                    # Back to running before attention transition -> shrinks smoothly back to compact 272px
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 1, attention_count: 0, review_count: 0,
                          tasks: [{
                            id: 't-run-1', kind: 'task', bucket: 'running', status: 'running',
                            title: '搭建 Agent 自动调度体系', agent: 'codex', agent_label: 'Codex',
                            activity: '正在编写并校验回归断言…', updated_at: 1700000100, elapsed_sec: 5
                          }],
                        })"""
                    )
                    np.wait_for_timeout(300)

                    # 3) Task becomes blocked / needs user action -> MUST auto-expand smoothly (interpolated height/width, no snap)!
                    collapsed_rect = np.evaluate("() => document.getElementById('island').getBoundingClientRect()")
                    assert abs(collapsed_rect["width"] - 272.0) <= 1.0, collapsed_rect
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 0, attention_count: 1, blocked_count: 1, pending_count: 0, review_count: 0,
                          tasks: [{
                            id: 't-run-1', kind: 'task', bucket: 'attention', status: 'blocked',
                            title: '搭建 Agent 自动调度体系', agent: 'codex', agent_label: 'Codex',
                            activity: '等待你的确认或补充信息', updated_at: 1700000120, elapsed_sec: 1
                          }],
                        })"""
                    )
                    np.wait_for_timeout(90)
                    mid_rect = np.evaluate("() => document.getElementById('island').getBoundingClientRect()")
                    np.wait_for_timeout(370)
                    full_rect = np.evaluate("() => document.getElementById('island').getBoundingClientRect()")
                    assert collapsed_rect["height"] + 8 < mid_rect["height"] < full_rect["height"] - 4, (collapsed_rect, mid_rect, full_rect)
                    assert abs((collapsed_rect["left"] + collapsed_rect["width"] / 2) - (full_rect["left"] + full_rect["width"] / 2)) <= 1.0
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is True
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "attention"
                    assert np.locator("#statusIndicator").get_attribute("data-status-label") == "需接管 · 1"
                    assert np.locator("#bar").inner_text().strip() == "需接管 1"
                    assert np.locator("#autoExpandBtn").get_attribute("aria-checked") == "true"
                    expand_evts = np.evaluate("() => window.__ipcEvents.filter(x => x.type === 'expand' && x.expanded)")
                    assert len(expand_evts) >= 1 and expand_evts[-1]["height"] >= 110, expand_evts
                    np.screenshot(path=str(out_dir / "02-notch-auto-expanded-attention.png"))

                    # 3b) Clicking the attention card immediately dismisses it, collapses, and suppresses hover bounce-back!
                    np.locator('[data-tid="t-run-1"]').click()
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "idle"
                    assert np.locator("#statusIndicator").get_attribute("data-status-label") == "待命中"
                    assert np.locator("#bar").inner_text().strip() == ""
                    open_evts = np.evaluate("() => window.__ipcEvents.filter(x => x.type === 'open_task')")
                    assert open_evts and open_evts[-1]["tid"] == "t-run-1", open_evts
                    # Immediate synthetic mouseenter during post-click cooldown must NOT re-expand
                    np.locator("#island").dispatch_event("mouseenter")
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    np.screenshot(path=str(out_dir / "02b-notch-clicked-dismissed.png"))
                    # Expire cooldown via mouseleave + wait so subsequent tests can hover normally
                    np.locator("#island").dispatch_event("mouseleave")
                    np.wait_for_timeout(300)

                    # 4) Re-expand via new attention item, then clear externally -> MUST auto-collapse when pointer is outside!
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 0, attention_count: 1, pending_count: 1, blocked_count: 0, review_count: 0,
                          tasks: [{
                            id: 't-plan-2', kind: 'task', bucket: 'attention', status: 'pending',
                            title: '方案待批准', agent: 'codex', agent_label: 'Codex',
                            activity: '执行方案待批准 · 点击审批', updated_at: 1700000135, elapsed_sec: 1
                          }],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is True
                    assert np.locator("#statusIndicator").get_attribute("data-status-label") == "待审批 · 1"
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 1, attention_count: 0, review_count: 0,
                          tasks: [{
                            id: 't-run-1', kind: 'task', bucket: 'running', status: 'running',
                            title: '搭建 Agent 自动调度体系', agent: 'codex', agent_label: 'Codex',
                            activity: '继续推进执行中…', updated_at: 1700000150, elapsed_sec: 2
                          }],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False

                    # 4b) Task finishes into completed 'review' delivery while auto_expand=true -> MUST auto-expand!
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: true,
                          running_count: 0, attention_count: 0, pending_count: 0, blocked_count: 0, review_count: 1,
                          tasks: [{
                            id: 't-done-9', kind: 'task', bucket: 'review', status: 'review',
                            title: '这里不太合适', agent: 'antigravity', agent_label: 'Antigravity',
                            activity: '已交付 · 点击查看', updated_at: 1700000180, elapsed_sec: 1
                          }],
                        })"""
                    )
                    np.wait_for_timeout(440)
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is True
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "review"
                    assert np.locator("#statusIndicator").get_attribute("data-status-label") == "新交付 · 1"
                    np.screenshot(path=str(out_dir / "02c-notch-auto-expanded-review.png"))
                    # Clicking the completed delivery card dismisses it and collapses cleanly
                    np.locator('[data-tid="t-done-9"]').click()
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "idle"
                    np.locator("#island").dispatch_event("mouseleave")
                    np.wait_for_timeout(300)

                    # 5) Hover open -> click in-island auto-expand switch OFF -> verify IPC & non-expansion on new pending/review
                    np.locator("#island").hover()
                    np.wait_for_timeout(120)
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is True
                    np.locator("#autoExpandBtn").click()
                    assert np.locator("#autoExpandBtn").get_attribute("aria-checked") == "false"
                    ae_evts = np.evaluate("() => window.__ipcEvents.filter(x => x.type === 'auto_expand')")
                    assert ae_evts and ae_evts[-1]["val"] is False, ae_evts
                    np.screenshot(path=str(out_dir / "03-notch-switch-off.png"))

                    # Move mouse out so it collapses
                    np.mouse.move(1, 250)
                    np.wait_for_timeout(340)
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False

                    # New pending item arrives while auto_expand=false -> must NOT auto-expand, shows compact amber sonar + count
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: false,
                          running_count: 0, attention_count: 1, pending_count: 1, review_count: 0,
                          tasks: [{
                            id: 'c-new-1', kind: 'candidate', bucket: 'attention', status: 'pending',
                            title: '飞书群新线索待拍板', agent: 'ceo', agent_label: 'CEO',
                            activity: '待审批 · 点击拍板派工', updated_at: 1700000200, elapsed_sec: 1
                          }],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False
                    assert np.locator("#statusIndicator").get_attribute("data-state") == "attention"
                    assert np.locator("#bar").inner_text().strip() == "待审批 1"
                    np.screenshot(path=str(out_dir / "03b-notch-collapsed-attention.png"))

                    # New completed review item while auto_expand=false -> must NOT auto-expand
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: false,
                          running_count: 0, attention_count: 0, pending_count: 0, blocked_count: 0, review_count: 1,
                          tasks: [{
                            id: 't-done-off-1', kind: 'task', bucket: 'review', status: 'review',
                            title: '关闭自动展开后的新交付', agent: 'codex', agent_label: 'Codex',
                            activity: '已交付 · 点击查看', updated_at: 1700000210, elapsed_sec: 1
                          }],
                        })"""
                    )
                    assert np.evaluate("() => window.__veecoNotchTest.isExpanded()") is False

                    # 6) Non-notch display compact pill preview (126px with badge, 96px when idle/running)
                    np.evaluate(
                        """() => window.__veecoNotchTest.applyGeometry({
                          hasPhysicalNotch: false,
                          hardwareNotchWidth: 0,
                          collapsedWidth: 96,
                          collapsedBadgeWidth: 126,
                          expandedWidth: 356,
                          barHeight: 32,
                        })"""
                    )
                    np.wait_for_timeout(80)
                    non_notch_badge_box = np.locator("#island").bounding_box()
                    assert abs(non_notch_badge_box["width"] - 126.0) <= 1.0, non_notch_badge_box
                    np.screenshot(path=str(out_dir / "03c-notch-non-notch-pill.png"))
                    np.evaluate(
                        """() => window.__veecoNotchTest.render({
                          ok: true, enabled: true, auto_expand: false,
                          running_count: 0, attention_count: 0, pending_count: 0, blocked_count: 0, review_count: 0,
                          tasks: [],
                        })"""
                    )
                    np.wait_for_timeout(300)
                    non_notch_idle_box = np.locator("#island").bounding_box()
                    assert abs(non_notch_idle_box["width"] - 96.0) <= 1.0, non_notch_idle_box
                    np.screenshot(path=str(out_dir / "03d-notch-non-notch-idle.png"))
                    assert not notch_errs, notch_errs
                    notch_ctx.close()

                    # --- Part 2: Workbench Settings (Light, Dark, Quick Jump, Mobile 390x844) ---
                    desk_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    p = desk_ctx.new_page()
                    page_errs: list[str] = []
                    p.on("pageerror", lambda e: page_errs.append(str(e)))
                    p.on(
                        "console",
                        lambda m: page_errs.append(m.text)
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    p.goto(base)
                    p.locator("#sidebar").wait_for(state="visible")
                    assert p.locator("#notchPetToggle .icon-pet-mochi").count() == 1
                    assert p.locator("#notchPetToggle.is-pet-on").count() == 1
                    pet_after_content = p.evaluate(
                        "() => getComputedStyle(document.querySelector('#notchPetToggle'), '::after').content"
                    )
                    assert pet_after_content in ("none", "normal", ""), f"Unexpected notch dot ::after={pet_after_content!r}"
                    assert p.locator("#quotaNav").count() == 0, "Standalone #quotaNav should be removed"
                    assert p.locator("#railQuotaBtn").count() == 0, "Standalone #railQuotaBtn should be removed"
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    p.wait_for_timeout(120)
                    p.screenshot(path=str(out_dir / "03e-rail-dark.png"))
                    p.evaluate("document.documentElement.dataset.theme = 'light'")
                    p.wait_for_timeout(120)
                    p.screenshot(path=str(out_dir / "03f-rail-light.png"))
                    p.get_by_role("button", name="接入与设置").click()
                    p.locator("#settingsModalRoot").wait_for(state="visible")
                    p.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
                    p.locator("#settingsModalRoot #set-sec-appearance").wait_for(state="visible")

                    auto_sw = p.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchautoexpand"]')
                    pet_sw = p.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchpet"]')
                    assert auto_sw.count() == 1
                    assert pet_sw.count() == 1
                    assert auto_sw.get_attribute("aria-checked") == "true"

                    p.evaluate("document.documentElement.dataset.theme = 'light'")
                    p.wait_for_timeout(100)
                    p.screenshot(path=str(out_dir / "04-settings-appearance-light.png"))

                    # Toggle auto_expand OFF via Settings switch -> check API persistence
                    with p.expect_response(lambda r: r.url.endswith("/api/notch/config") and r.status == 200) as cfg_resp:
                        auto_sw.click()
                    res_json = cfg_resp.value.json()
                    assert res_json["enabled"] is True and res_json["auto_expand"] is False, res_json
                    assert auto_sw.get_attribute("aria-checked") == "false"

                    # Toggle auto_expand back ON + inspect Dark mode
                    with p.expect_response(lambda r: r.url.endswith("/api/notch/config") and r.status == 200) as cfg_resp2:
                        auto_sw.click()
                    res_json2 = cfg_resp2.value.json()
                    assert res_json2["enabled"] is True and res_json2["auto_expand"] is True, res_json2
                    assert auto_sw.get_attribute("aria-checked") == "true"

                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    p.wait_for_timeout(100)
                    p.screenshot(path=str(out_dir / "05-settings-appearance-dark.png"))

                    # Check zero bare visible <select> outside richPicker
                    bare_selects = p.evaluate(
                        """() => Array.from(document.querySelectorAll('select')).filter(s => {
                          if (s.closest('.select-pill.is-custom-picker')) return false;
                          const st = getComputedStyle(s);
                          if (st.display === 'none' || st.visibility === 'hidden') return false;
                          const r = s.getBoundingClientRect();
                          return r.width > 2 && r.height > 2;
                        }).length"""
                    )
                    assert bare_selects == 0, f"Found {bare_selects} bare selects"

                    # Quick Jump Cmd+K check
                    p.keyboard.press("Escape")
                    p.locator("#settingsModalRoot").wait_for(state="hidden")

                    # Foreground active session auto-marks blocked attention as seen -> Notch clears automatically
                    from workbench.store import confirm, create_candidate, now as store_now
                    with store.tx() as db:
                        fg_cid = create_candidate(
                            db,
                            dict(
                                line="personal",
                                title="前台会话受阻测试",
                                body="nihao",
                                flow="brief",
                                agent="codex",
                                reviewer="codex",
                            ),
                        )
                        confirm(db, [dict(id=fg_cid, version=1)])
                        db.execute(
                            "UPDATE tasks SET status='blocked', revision=3, reason=?, updated=? WHERE id=?",
                            ("Hermes 执行失败 (1): No Google OAuth credentials found.", store_now(), fg_cid),
                        )
                    p.bring_to_front()
                    with p.expect_response(lambda r: r.url.endswith("/api/notch/seen") and r.status == 200) as seen_resp:
                        p.evaluate(f"async () => {{ await refresh(true); await openSession('task', {json.dumps(fg_cid)}); }}")
                    seen_json = seen_resp.value.json()
                    assert seen_json["ok"] is True
                    assert f"task:{fg_cid}" in seen_json["marked"], seen_json
                    assert seen_json["notch"]["attention_count"] == 0, seen_json["notch"]

                    # Verify session stream vs composer horizontal alignment <= 1.5px in both Light & Dark themes
                    p.locator(".session-stream").wait_for(state="visible")
                    for theme_name in ("light", "dark"):
                        p.evaluate(f"document.documentElement.dataset.theme = {json.dumps(theme_name)}")
                        p.wait_for_timeout(80)
                        align = p.evaluate(
                            """() => {
                              const s = document.querySelector('.session-stream')?.getBoundingClientRect();
                              const c = document.querySelector('.session-composer-box')?.getBoundingClientRect();
                              if (!s || !c) return null;
                              return { leftDiff: Math.abs(s.left - c.left), rightDiff: Math.abs(s.right - c.right) };
                            }"""
                        )
                        assert align and align["leftDiff"] <= 1.5 and align["rightDiff"] <= 1.5, align
                        p.screenshot(path=str(out_dir / f"08-session-blocked-seen-{theme_name}.png"))

                    p.keyboard.press("Meta+k" if os.uname().sysname == "Darwin" else "Control+k")
                    p.locator("dialog#modal.dialog-jump").wait_for(state="visible")
                    p.get_by_label("搜索页面、流程或任务").fill("自动展开")
                    p.wait_for_timeout(80)
                    assert p.locator('#jumpResults [data-cmd="togglenotchautoexpand"]').count() == 1
                    p.screenshot(path=str(out_dir / "06-quick-jump-auto-expand.png"))
                    assert not page_errs, page_errs
                    desk_ctx.close()

                    # Mobile 390x844 Settings Appearance check
                    mob_ctx = browser.new_context(
                        viewport={"width": 390, "height": 844},
                        device_scale_factor=2,
                        is_mobile=True,
                        has_touch=True,
                    )
                    mp = mob_ctx.new_page()
                    mob_errs: list[str] = []
                    mp.on("pageerror", lambda e: mob_errs.append(str(e)))
                    mp.on(
                        "console",
                        lambda m: mob_errs.append(m.text)
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )
                    mp.goto(base)
                    mp.wait_for_load_state("networkidle")
                    mp.evaluate("() => { settingsSection = 'set-sec-appearance'; page = 'settings'; render(); }")
                    mp.locator("#set-sec-appearance [data-cmd='togglenotchautoexpand']").wait_for(state="visible")
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mp.locator("#set-sec-appearance [data-cmd='togglenotchautoexpand']").scroll_into_view_if_needed()
                    mp.wait_for_timeout(80)
                    mp.screenshot(path=str(out_dir / "07-mobile-settings-appearance.png"))
                    assert not mob_errs, mob_errs
                    mob_ctx.close()

                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print("ALL_NOTCH_AUTO_EXPAND_CHECKS_PASSED")


if __name__ == "__main__":
    run()
