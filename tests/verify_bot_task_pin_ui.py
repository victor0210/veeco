"""Playwright E2E & multi-skin visual verification for right-panel Task Pin («已置顶» group, inline pin/unpin, context menu, and «最近任务» bidirectional sync)."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import providers, secretary_prep, secretary_store, smart_routing, task_todolist
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LAN": "1",
            "APLIOT_DISABLE_RELAY": "1",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
        },
    ):
        store = Store(folder)
        stamp = now()
        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "agy") else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-pin-ui"), stamp + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-pin-ui-mob"), stamp + 900))
            db.executemany(
                "INSERT OR REPLACE INTO lines(id, name) VALUES(?, ?)",
                [("veeco", "veeco"), ("vmeg-tkp", "vmeg-tkp")],
            )

            # 1. Multi-stage running DAG task (matching user's screenshot scenario)
            t_dag = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "我在想这种东西感觉好像不需要那么复杂的查询链路",
                    "body": "精简查询与上下文拼接",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t_dag, "version": 1}])
            db.execute("UPDATE tasks SET status='running', stage=2, updated=? WHERE id=?", (stamp - 20, t_dag))
            smart_routing.save_task_dispatch(
                db, t_dag, {"tier": "L3", "label": "多阶段编排", "short_label": "L3 编排", "reason": "多阶段研发"}
            )
            dag_steps = [
                {"title": "梳理查询", "status": "done", "stage": 0},
                {"title": "精简查询", "status": "in_progress", "stage": 2},
                {"title": "更新上下文", "status": "pending", "stage": 2},
                {"title": "回归验收", "status": "pending", "stage": 3},
            ]
            task_todolist.save_todolist(db, t_dag, {"items": dag_steps})

            # 2. Single running task with 1/3 shadow steps
            t_single = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "主bot聚焦以后小蓝点没有了呢？",
                    "body": "保持主 Bot 运行态蓝点常亮",
                    "flow": "auto",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t_single, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (stamp - 45, t_single))
            smart_routing.save_task_dispatch(
                db, t_single, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"}
            )
            task_todolist.save_todolist(
                db,
                t_single,
                {
                    "mode": "shadow",
                    "items": [
                        {"id": "s1", "title": "排查主 Bot 聚焦蓝点样式", "status": "done", "stage": 0},
                        {"id": "s2", "title": "修复激活态指示点显示", "status": "in_progress", "stage": 0},
                        {"id": "s3", "title": "补跑单测与截图验收", "status": "pending", "stage": 0},
                    ],
                },
            )

            # 3. Cross-line running task
            t_other = create_candidate(
                db,
                {
                    "line": "vmeg-tkp",
                    "title": "帮我把菲律宾的新寄样白名单都开开吧",
                    "body": "开启寄样白名单",
                    "flow": "auto",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t_other, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (stamp - 70, t_other))
            smart_routing.save_task_dispatch(
                db, t_other, {"tier": "L1", "label": "单体直出", "short_label": "L1 单体", "reason": "单步直出"}
            )
            task_todolist.save_todolist(
                db,
                t_other,
                {
                    "mode": "shadow",
                    "items": [
                        {"id": "s1", "title": "核对国家与商户白名单", "status": "done", "stage": 0},
                        {"id": "s2", "title": "写入配置并校验", "status": "done", "stage": 0},
                        {"id": "s3", "title": "回传验证结果", "status": "in_progress", "stage": 0},
                    ],
                },
            )

            # 4. Pending verify task (with inline quick-verify button)
            t_verify = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "右侧面板最近会话快速筛选",
                    "body": "做完等我验收",
                    "flow": "build",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t_verify, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 120, t_verify))
            db.execute(
                "INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)",
                (t_verify, "已完成右侧最近会话筛选融合。", "", stamp - 120),
            )

            # 5. Historical completed task
            t_done = create_candidate(
                db,
                {
                    "line": "veeco",
                    "title": "统一左栏与两级设置菜单收口",
                    "body": "生产环境自动巡检",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": t_done, "version": 1}])
            db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 600, t_done))
            db.execute(
                "INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)",
                (t_done, "左栏与两级设置菜单已通过验收。", "", stamp - 600),
            )

            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            dag_id = secretary_store.find_matter_by_link(db, "task", t_dag)["id"]
            m_done = secretary_store.find_matter_by_link(db, "task", t_done)
            assert m_done is not None
            secretary_prep.auto_verify_matter(db, m_done["id"], expected_revision=m_done["revision"])

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                page.set_default_timeout(10000)
                page.goto(url, wait_until="domcontentloaded")
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-pin-ui", "device": "verify-pin"})
                assert resp.ok, resp.status
                page.reload(wait_until="domcontentloaded")
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")

                rail = page.locator("#botTaskPanel")
                expect(rail).to_be_visible()
                page.wait_for_selector("#botTaskPanel .bot-matter-row", timeout=10000)
                expect(rail.locator('[data-bot-key="grp:pinned"]')).to_have_count(0)

                # 1) Hover single task row -> project tag & pin button stay hidden at rest, reveal cleanly on hover with zero overlap on meta/title
                single_row = rail.locator(".bot-matter-row", has_text="主bot聚焦以后小蓝点没有了呢").first
                rest_geom = single_row.evaluate(
                    """row => {
                        const projEl = row.querySelector('.bot-row-proj');
                        const projCs = projEl ? getComputedStyle(projEl) : null;
                        const projRect = projEl?.getBoundingClientRect();
                        const pinEl = row.querySelector('.bot-row-pin-btn');
                        const cs = pinEl ? getComputedStyle(pinEl) : null;
                        return {
                            projCount: row.querySelectorAll('.bot-row-proj').length,
                            projDisplay: projCs ? projCs.display : '',
                            projWidth: projRect ? projRect.width : -1,
                            pinOpacity: cs ? parseFloat(cs.opacity || '0') : -1,
                            pinPointerEvents: cs ? cs.pointerEvents : '',
                        };
                    }"""
                )
                assert rest_geom["projCount"] == 1 and rest_geom["projDisplay"] == "none" and rest_geom["projWidth"] == 0, (
                    f"Resting row should keep project tag hidden: {rest_geom}"
                )
                assert rest_geom["pinOpacity"] == 0 and rest_geom["pinPointerEvents"] == "none", (
                    f"Unpinned pin button should stay hidden at rest: {rest_geom}"
                )
                single_row.hover()
                page.wait_for_timeout(160)
                single_pin_btn = single_row.locator(".bot-row-pin-btn")
                expect(single_pin_btn).to_be_visible()
                geom = single_row.evaluate(
                    """row => {
                        const pinEl = row.querySelector('.bot-row-pin-btn');
                        const pin = pinEl?.getBoundingClientRect();
                        const cs = pinEl ? getComputedStyle(pinEl) : null;
                        const projEl = row.querySelector('.bot-row-proj');
                        const proj = projEl?.getBoundingClientRect();
                        const meta = row.querySelector('.bot-row-meta')?.getBoundingClientRect();
                        const title = row.querySelector('.bot-row-title')?.getBoundingClientRect();
                        const rightTextEdge = meta ? meta.right : (proj ? proj.right : (title ? title.right : 0));
                        return {
                            projDisplay: projEl ? getComputedStyle(projEl).display : '',
                            projText: projEl ? projEl.textContent.trim() : '',
                            projLeft: proj ? proj.left : 0,
                            projRight: proj ? proj.right : 0,
                            projWidth: proj ? proj.width : 0,
                            titleRight: title ? title.right : 0,
                            metaLeft: meta ? meta.left : 0,
                            pinOpacity: cs ? parseFloat(cs.opacity || '0') : 0,
                            pinPointerEvents: cs ? cs.pointerEvents : '',
                            pinLeft: pin ? pin.left : 0,
                            rightTextEdge,
                            overflow: row.scrollWidth > row.clientWidth + 1,
                            height: row.getBoundingClientRect().height,
                        };
                    }"""
                )
                assert geom["projDisplay"] != "none" and geom["projWidth"] > 0 and geom["projText"] == "veeco", (
                    f"Project tag should reveal on hover: {geom}"
                )
                assert geom["titleRight"] <= geom["projLeft"] and geom["projRight"] <= geom["metaLeft"], (
                    f"Hovered project tag overlaps title or meta: {geom}"
                )
                assert geom["pinOpacity"] > 0.7 and geom["pinPointerEvents"] == "auto", f"Pin button not visible on hover: {geom}"
                assert geom["rightTextEdge"] <= geom["pinLeft"] - 2, f"Row meta overlaps hover pin button: {geom}"
                assert not geom["overflow"] and geom["height"] <= 38, f"Hovered row overflowed or wrapped: {geom}"

                # Click pin button -> «已置顶» top group appears and lifts task out of «执行中»; pinned row also hides pin at rest
                single_pin_btn.click()
                pinned_grp = rail.locator('[data-bot-key="grp:pinned"]')
                expect(pinned_grp).to_be_visible()
                expect(pinned_grp.locator(".bot-v4-grp-head")).to_contain_text("已置顶")
                expect(pinned_grp.locator(".bot-v4-grp-cnt")).to_have_text("1")
                pinned_single_after = pinned_grp.locator(".bot-matter-row", has_text="主bot聚焦以后小蓝点没有了呢")
                expect(pinned_single_after).to_have_count(1)
                page.mouse.move(0, 0)
                page.wait_for_timeout(160)
                pinned_rest = pinned_single_after.first.evaluate(
                    """row => {
                        const pinEl = row.querySelector('.bot-row-pin-btn');
                        const cs = pinEl ? getComputedStyle(pinEl) : null;
                        return {
                            pinOpacity: cs ? parseFloat(cs.opacity || '0') : -1,
                            pinPointerEvents: cs ? cs.pointerEvents : '',
                        };
                    }"""
                )
                assert pinned_rest["pinOpacity"] == 0 and pinned_rest["pinPointerEvents"] == "none", (
                    f"Pinned row should also hide pin button at rest: {pinned_rest}"
                )
                expect(
                    rail.locator('[data-bot-key="grp:running"] .bot-matter-row', has_text="主bot聚焦以后小蓝点没有了呢")
                ).to_have_count(0)

                # 2) Verify project tag + quick-verify + pin button stay hidden at rest, reveal side-by-side on hover without overlap,
                #    and pin/unpin a verify row cleanly (showing semantic status dot, zero resting proj/meta clutter)
                verify_row = rail.locator(".bot-matter-row.has-quick-verify", has_text="右侧面板最近会话快速筛选").first
                verify_rest = verify_row.evaluate(
                    """row => {
                        const projEl = row.querySelector('.bot-row-proj');
                        const pinEl = row.querySelector('.bot-row-pin-btn');
                        const qvEl = row.querySelector('.bot-row-quick-verify');
                        return {
                            projCount: row.querySelectorAll('.bot-row-proj').length,
                            projDisplay: projEl ? getComputedStyle(projEl).display : '',
                            projWidth: projEl ? projEl.getBoundingClientRect().width : -1,
                            metaCount: row.querySelectorAll('.bot-row-meta').length,
                            pinOpacity: pinEl ? parseFloat(getComputedStyle(pinEl).opacity || '0') : -1,
                            pinPointerEvents: pinEl ? getComputedStyle(pinEl).pointerEvents : '',
                            qvOpacity: qvEl ? parseFloat(getComputedStyle(qvEl).opacity || '0') : -1,
                            qvPointerEvents: qvEl ? getComputedStyle(qvEl).pointerEvents : '',
                        };
                    }"""
                )
                assert verify_rest["projCount"] == 1 and verify_rest["projDisplay"] == "none" and verify_rest["projWidth"] == 0, verify_rest
                assert verify_rest["metaCount"] == 0, verify_rest
                assert verify_rest["pinOpacity"] == 0 and verify_rest["pinPointerEvents"] == "none", verify_rest
                assert verify_rest["qvOpacity"] == 0 and verify_rest["qvPointerEvents"] == "none", verify_rest
                verify_row.hover()
                page.wait_for_timeout(160)
                qv_geom = verify_row.evaluate(
                    """row => {
                        const title = row.querySelector('.bot-row-title')?.getBoundingClientRect();
                        const projEl = row.querySelector('.bot-row-proj');
                        const proj = projEl?.getBoundingClientRect();
                        const pinEl = row.querySelector('.bot-row-pin-btn');
                        const qvEl = row.querySelector('.bot-row-quick-verify');
                        const pin = pinEl?.getBoundingClientRect();
                        const qv = qvEl?.getBoundingClientRect();
                        return {
                            projDisplay: projEl ? getComputedStyle(projEl).display : '',
                            projText: projEl ? projEl.textContent.trim() : '',
                            projLeft: proj ? proj.left : 0,
                            projRight: proj ? proj.right : 0,
                            projWidth: proj ? proj.width : 0,
                            pinOpacity: pinEl ? parseFloat(getComputedStyle(pinEl).opacity || '0') : 0,
                            pinPointerEvents: pinEl ? getComputedStyle(pinEl).pointerEvents : '',
                            qvOpacity: qvEl ? parseFloat(getComputedStyle(qvEl).opacity || '0') : 0,
                            qvPointerEvents: qvEl ? getComputedStyle(qvEl).pointerEvents : '',
                            titleRight: title ? title.right : 0,
                            pinLeft: pin ? pin.left : 0,
                            pinRight: pin ? pin.right : 0,
                            qvLeft: qv ? qv.left : 0,
                            overflow: row.scrollWidth > row.clientWidth + 1,
                            height: row.getBoundingClientRect().height,
                        };
                    }"""
                )
                assert qv_geom["projDisplay"] != "none" and qv_geom["projWidth"] > 0 and qv_geom["projText"] == "veeco", qv_geom
                assert qv_geom["pinOpacity"] > 0.7 and qv_geom["pinPointerEvents"] == "auto", qv_geom
                assert qv_geom["qvOpacity"] > 0.7 and qv_geom["qvPointerEvents"] == "auto", qv_geom
                assert qv_geom["titleRight"] <= qv_geom["projLeft"] and qv_geom["projRight"] <= qv_geom["pinLeft"] - 2, (
                    f"Hovered project tag overlaps title or pin button: {qv_geom}"
                )
                assert qv_geom["pinRight"] <= qv_geom["qvLeft"] - 1, f"Pin button overlaps quick-verify button: {qv_geom}"
                assert not qv_geom["overflow"] and qv_geom["height"] <= 38, qv_geom

                verify_row.locator(".bot-row-pin-btn").click()
                pinned_verify = pinned_grp.locator(".bot-matter-row", has_text="右侧面板最近会话快速筛选").first
                expect(pinned_verify.locator(".bot-row-status-dot.is-verify")).to_be_visible()
                assert pinned_verify.evaluate(
                    "r => r.querySelectorAll('.bot-row-meta').length === 0"
                ), "Pinned verify row must omit verify-reason meta"
                page.mouse.move(0, 0)
                page.wait_for_timeout(120)
                pinned_verify_rest = pinned_verify.evaluate(
                    """row => {
                        const projEl = row.querySelector('.bot-row-proj');
                        const pinEl = row.querySelector('.bot-row-pin-btn');
                        const qvEl = row.querySelector('.bot-row-quick-verify');
                        return {
                            projDisplay: projEl ? getComputedStyle(projEl).display : '',
                            projWidth: projEl ? projEl.getBoundingClientRect().width : -1,
                            pinOpacity: pinEl ? parseFloat(getComputedStyle(pinEl).opacity || '0') : -1,
                            pinPointerEvents: pinEl ? getComputedStyle(pinEl).pointerEvents : '',
                            qvOpacity: qvEl ? parseFloat(getComputedStyle(qvEl).opacity || '0') : -1,
                            qvPointerEvents: qvEl ? getComputedStyle(qvEl).pointerEvents : '',
                        };
                    }"""
                )
                assert pinned_verify_rest["projDisplay"] == "none" and pinned_verify_rest["projWidth"] == 0, pinned_verify_rest
                assert pinned_verify_rest["pinOpacity"] == 0 and pinned_verify_rest["pinPointerEvents"] == "none", pinned_verify_rest
                assert pinned_verify_rest["qvOpacity"] == 0 and pinned_verify_rest["qvPointerEvents"] == "none", pinned_verify_rest
                if out_dir:
                    rail.screenshot(path=str(out_dir / "pinned-verify-dark.png"), animations="disabled")
                    page.evaluate("applyTheme('light'); applyBubbleSkin('auto')")
                    page.wait_for_timeout(80)
                    rail.screenshot(path=str(out_dir / "pinned-verify-light.png"), animations="disabled")
                    page.evaluate("applyTheme('dark'); applyBubbleSkin('codex')")
                    page.wait_for_timeout(80)
                pinned_verify.hover()
                page.wait_for_timeout(160)
                expect(page.locator("#apPreviewCard.is-open")).to_be_visible()
                expect(pinned_verify.locator(".bot-row-proj")).to_be_visible()
                expect(pinned_verify.locator(".bot-row-proj")).to_have_text("veeco")
                if out_dir:
                    page.screenshot(path=str(out_dir / "pinned-verify-hover-dark.png"), animations="disabled")
                pinned_verify.locator(".bot-row-pin-btn").click()
                expect(pinned_grp.locator(".bot-v4-grp-cnt")).to_have_text("1")

                # Display titles can be summarized independently of the original task.
                dag_selector = f'.bot-matter-row.has-tree[data-matter="{dag_id}"]'
                dag_row = rail.locator(dag_selector)
                running_group = rail.locator('[data-bot-key="grp:running"]')
                expect(running_group.locator(".bot-v4-grp-head .bot-grp-glyph")).to_have_count(0)
                running_color = running_group.locator(".bot-v4-grp-head.is-running").evaluate(
                    "el => getComputedStyle(el).color"
                )
                expect(dag_row.locator(".bg-st-ico.is-running")).to_be_visible()
                expect(dag_row.locator(".bg-st-ico.is-running")).to_have_css("color", running_color)
                dag_row.hover()
                dag_row.locator(".bot-row-pin-btn").click()
                expect(pinned_grp.locator(".bot-v4-grp-cnt")).to_have_text("2")
                # Expand pinned DAG row's stage tree right inside «已置顶»
                pinned_dag = pinned_grp.locator(dag_selector)
                spinner = pinned_dag.locator(".bg-st-ico.is-running")
                expect(spinner).to_be_visible()
                expect(spinner).to_have_css("color", running_color)
                expect(pinned_grp.locator(".bot-row-live-ico")).to_have_css("color", running_color)
                pinned_title = pinned_dag.locator(".bot-row-title")
                expect(pinned_title).to_have_css("white-space", "nowrap")
                expect(pinned_title).to_have_css("text-overflow", "ellipsis")
                assert pinned_title.evaluate("el => el.scrollWidth > el.clientWidth && el.clientWidth > 0")
                caret = pinned_dag.locator(".bot-tree-caret-btn")
                if caret.get_attribute("aria-expanded") != "true":
                    caret.click()
                expect(pinned_grp.locator(".bot-tree-children")).to_be_visible()
                stage = pinned_grp.locator(".bot-tree-stage-row")
                first = pinned_grp.locator(".bot-tree-child", has_text="精简查询")
                second = pinned_grp.locator(".bot-tree-child", has_text="更新上下文")
                live = ".bot-row-glyph.is-live .a2ui-live-glyph"
                expect(stage.locator(live)).to_be_visible()
                expect(first.locator(live)).to_have_css("color", running_color)
                expect(second.locator(".is-sem-wait")).to_be_visible()
                expect(pinned_grp.locator(".bot-tree-child .is-live")).to_have_count(1)
                caret.click()
                expect(spinner).to_be_visible()
                expect(pinned_grp.locator(".bot-tree-children")).to_have_count(0)
                caret.click()
                expect(first.locator(live)).to_be_visible()

                # Hover pinned row first, then hover pinned button to show dual-glyph unpin icon state in dark screenshot
                pinned_single = pinned_grp.locator(".bot-matter-row", has_text="主bot聚焦以后小蓝点没有了呢").first
                pinned_single.hover()
                page.wait_for_timeout(120)
                pinned_single.locator(".bot-row-pin-btn").hover()
                dual_state = pinned_single.locator(".bot-row-pin-btn").evaluate(
                    """btn => ({
                        onDisplay: getComputedStyle(btn.querySelector('.is-pin-on')).display,
                        offDisplay: getComputedStyle(btn.querySelector('.is-pin-off')).display,
                    })"""
                )
                assert dual_state["onDisplay"] == "none" and dual_state["offDisplay"] == "block", f"Expected pin-off icon on hover: {dual_state}"

                # Verify group order: «已置顶» must be the very first group in #botTaskList
                first_grp_key = rail.locator("#botTaskList > section.bot-v4-grp").first.get_attribute("data-bot-key")
                assert first_grp_key == "grp:pinned", f"Pinned group must be first, got {first_grp_key}"

                if out_dir:
                    page.screenshot(path=str(out_dir / "task-pin-dark-pinned-group.png"), animations="disabled")
                    page.mouse.move(0, 0)
                    pinned_grp.screenshot(path=str(out_dir / "pinned-running.png"))

                # The next normal poll must move the live marker without a click or reload.
                with store.tx() as db:
                    dag_steps[1]["status"] = "done"
                    dag_steps[2]["status"] = "in_progress"
                    task_todolist.save_todolist(db, t_dag, {"items": dag_steps})
                expect(first.locator(".is-status-done")).to_be_visible(timeout=15000)
                expect(second.locator(live)).to_be_visible()
                expect(spinner).to_be_visible()
                expect(pinned_dag.locator(".bot-row-meta")).to_have_text("2/4")
                if out_dir:
                    page.evaluate("applyTheme('light'); applyBubbleSkin('auto')")
                    pinned_grp.screenshot(path=str(out_dir / "pinned-advanced.png"))
                    page.evaluate("applyTheme('dark'); applyBubbleSkin('codex')")

                # 3) Persistence across page reload
                page.reload(wait_until="domcontentloaded")
                page.wait_for_function("() => Boolean(data) && botState.loaded")
                page.wait_for_selector('#botTaskPanel [data-bot-key="grp:pinned"]', timeout=10000)
                expect(rail.locator('[data-bot-key="grp:pinned"] .bot-v4-grp-cnt')).to_have_text("2")
                expect(spinner).to_be_visible()

                # 4) Bidirectional sync with «最近任务» tab
                recent_tab = rail.locator('.bgt-rail-tabs [data-cmd="botrailmode"][data-key="recent"]')
                recent_tab.click()
                recent_list = rail.locator("#botRecentTasks")
                expect(recent_list).to_be_visible()
                expect(recent_list.locator(".bot-recent-row.is-pinned")).to_have_count(2)
                if out_dir:
                    page.screenshot(path=str(out_dir / "task-pin-recent-sync-dark.png"), animations="disabled")

                # Unpin one item directly from «最近任务» and verify «事项» «已置顶» updates to 1
                recent_pinned_row = recent_list.locator(".bot-recent-row.is-pinned", has_text="主bot聚焦以后小蓝点没有了呢")
                recent_rest = recent_pinned_row.evaluate(
                    """row => {
                        const proj = row.querySelector('.bot-recent-proj');
                        const age = row.querySelector('.bot-recent-age');
                        const btn = row.querySelector('.bot-recent-pin-btn');
                        const cs = btn ? getComputedStyle(btn) : null;
                        return {
                            projCount: row.querySelectorAll('.bot-recent-proj').length,
                            projDisplay: proj ? getComputedStyle(proj).display : '',
                            projWidth: proj ? proj.getBoundingClientRect().width : -1,
                            ageVisible: age ? getComputedStyle(age).display !== 'none' : false,
                            opacity: cs ? parseFloat(cs.opacity || '0') : -1,
                            pointerEvents: cs ? cs.pointerEvents : '',
                        };
                    }"""
                )
                assert recent_rest["projCount"] == 1 and recent_rest["projDisplay"] == "none" and recent_rest["projWidth"] == 0, recent_rest
                assert recent_rest["ageVisible"], recent_rest
                assert recent_rest["opacity"] == 0 and recent_rest["pointerEvents"] == "none", recent_rest
                recent_pinned_row.hover()
                page.wait_for_timeout(140)
                recent_hover = recent_pinned_row.evaluate(
                    """row => {
                        const title = row.querySelector('.bot-recent-title')?.getBoundingClientRect();
                        const proj = row.querySelector('.bot-recent-proj');
                        const projRect = proj?.getBoundingClientRect();
                        const age = row.querySelector('.bot-recent-age');
                        const btn = row.querySelector('.bot-recent-pin-btn');
                        const btnRect = btn?.getBoundingClientRect();
                        return {
                            projDisplay: proj ? getComputedStyle(proj).display : '',
                            projText: proj ? proj.textContent.trim() : '',
                            projWidth: projRect ? projRect.width : 0,
                            projLeft: projRect ? projRect.left : 0,
                            projRight: projRect ? projRect.right : 0,
                            titleRight: title ? title.right : 0,
                            pinLeft: btnRect ? btnRect.left : 0,
                            ageDisplay: age ? getComputedStyle(age).display : '',
                            pinOpacity: btn ? parseFloat(getComputedStyle(btn).opacity || '0') : 0,
                            overflow: row.scrollWidth > row.clientWidth + 1,
                        };
                    }"""
                )
                assert recent_hover["projDisplay"] != "none" and recent_hover["projWidth"] > 0 and recent_hover["projText"] == "veeco", recent_hover
                assert recent_hover["ageDisplay"] == "none" and recent_hover["pinOpacity"] > 0.7, recent_hover
                assert recent_hover["titleRight"] <= recent_hover["projLeft"] and recent_hover["projRight"] <= recent_hover["pinLeft"] - 2, recent_hover
                assert not recent_hover["overflow"], recent_hover
                if out_dir:
                    page.screenshot(path=str(out_dir / "task-pin-recent-hover-dark.png"), animations="disabled")
                recent_pinned_row.locator(".bot-recent-pin-btn").click()
                expect(recent_list.locator(".bot-recent-row.is-pinned")).to_have_count(1)
                recent_tab.click()
                expect(rail.locator('[data-bot-key="grp:pinned"] .bot-v4-grp-cnt')).to_have_text("1")

                # 5) Search mode pin badge + Light theme right-click context menu
                page.evaluate("applyTheme('light'); applyBubbleSkin('auto'); render();")
                rail.locator('[data-cmd="botv4togglesearch"]').click()
                search_inp = rail.locator("#botV4SearchInput")
                expect(search_inp).to_be_visible()
                search_inp.fill("查询")
                expect(rail.locator(".bot-search-item.is-pinned .bot-search-pin")).to_have_count(1)
                search_title = rail.locator(".bot-search-item.is-pinned .bot-search-item-title")
                expect(search_title).to_have_css("white-space", "nowrap")
                expect(search_title).to_have_css("text-overflow", "ellipsis")
                rail.locator('[data-cmd="botv4searchclear"]').click()

                # Right-click context menu on a task row in Light theme
                target_row = rail.locator(".bot-matter-row", has_text="菲律宾的新寄样白名单").first
                target_row.click(button="right")
                ctx_menu = page.locator("#apItemMenu")
                expect(ctx_menu).to_be_visible()
                expect(ctx_menu).to_contain_text("置顶任务")
                if out_dir:
                    page.screenshot(path=str(out_dir / "task-pin-light-context-menu.png"), animations="disabled")
                ctx_menu.locator('[data-cmd="bottogglepin"]').click()
                expect(rail.locator('[data-bot-key="grp:pinned"] .bot-v4-grp-cnt')).to_have_text("2")

                # 6) Collapse «已置顶», then pin a completed task -> auto-expands «已置顶» and lifts completed task out of «已完成»
                rail.locator('[data-bot-key="grp:pinned"] [data-cmd="bottogglegrp"]').click()
                expect(rail.locator('[data-bot-key="grp:pinned"]')).to_contain_text("已置顶")
                expect(rail.locator('[data-bot-key="grp:pinned"] .bot-matter-row')).to_have_count(0)
                done_grp = rail.locator('[data-bot-key="grp:completed"]')
                if done_grp.locator('[data-cmd="bottogglecompleted"]').get_attribute("aria-expanded") != "true":
                    done_grp.locator('[data-cmd="bottogglecompleted"]').click()
                done_row = done_grp.locator(".bot-matter-row", has_text="统一左栏与两级设置菜单收口").first
                expect(done_row).to_be_visible()
                done_row.hover()
                done_row.locator(".bot-row-pin-btn").click()
                expect(rail.locator('[data-bot-key="grp:pinned"] .bot-v4-grp-cnt')).to_have_text("3")
                expect(rail.locator('[data-bot-key="grp:pinned"] .bot-matter-row', has_text="统一左栏与两级设置菜单收口")).to_be_visible()
                expect(pinned_grp.locator(".is-completed-row .bg-st-ico.is-running")).to_have_count(0)

                # Global UI invariants check (zero bare visible <select>, zero inline style in #botTaskPanel, composer alignment <= 1.5px)
                desktop_invariants = page.evaluate(
                    """() => {
                        const bareSelects = Array.from(document.querySelectorAll('select')).filter(s => {
                            const cs = getComputedStyle(s);
                            return !s.closest('.sr-only') && !s.classList.contains('sr-only') && cs.display !== 'none' && cs.visibility !== 'hidden' && s.offsetWidth > 2;
                        }).length;
                        const inlineStyles = document.querySelectorAll('#botTaskPanel [style]').length;
                        const streamInner = document.querySelector('.bot-v4-stream-inner');
                        const pillBox = document.querySelector('#agentForm.bot-pill-box');
                        let alignDiff = 0;
                        if (streamInner && pillBox) {
                            const sr = streamInner.getBoundingClientRect();
                            const pr = pillBox.getBoundingClientRect();
                            alignDiff = Math.max(Math.abs(sr.left - pr.left), Math.abs(sr.right - pr.right));
                        }
                        return { bareSelects, inlineStyles, alignDiff };
                    }"""
                )
                assert desktop_invariants["bareSelects"] == 0, f"Found bare <select>: {desktop_invariants}"
                assert desktop_invariants["inlineStyles"] == 0, f"Found inline style in #botTaskPanel: {desktop_invariants}"
                assert desktop_invariants["alignDiff"] <= 1.5, f"Stream/composer alignment > 1.5px: {desktop_invariants}"

                # 7) Mobile narrow viewport (390x844) drawer verification
                mob_ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    device_scale_factor=2,
                    is_mobile=True,
                    has_touch=True,
                )
                mob_page = mob_ctx.new_page()
                mob_page.set_default_timeout(10000)
                mob_page.goto(url, wait_until="domcontentloaded")
                m_resp = mob_page.request.post(f"{url}/api/pair", data={"code": "bot-pin-ui-mob", "device": "verify-pin-mob"})
                assert m_resp.ok, m_resp.status
                mob_page.reload(wait_until="domcontentloaded")
                mob_page.wait_for_function("() => Boolean(data)")
                mob_page.evaluate("() => { command('page', 'bot'); }")
                mob_page.wait_for_function("() => botState.loaded")
                mob_page.evaluate("() => { handleBotCommand('botmobrail', ''); }")
                mob_rail = mob_page.locator("#botTaskPanel")
                expect(mob_rail).to_be_visible()
                expect(mob_rail.locator('[data-bot-key="grp:pinned"] .bot-v4-grp-cnt')).to_have_text("3")
                expect(mob_rail.locator(dag_selector).locator(".bot-row-title")).to_have_css("white-space", "nowrap")
                expect(mob_rail.locator(dag_selector).locator(".bg-st-ico.is-running")).to_be_visible()
                mob_caret = mob_rail.locator(dag_selector).locator(".bot-tree-caret-btn")
                if mob_caret.get_attribute("aria-expanded") != "true":
                    mob_caret.click()
                expect(mob_rail.locator(".bot-tree-child", has_text="更新上下文").locator(live)).to_be_visible()
                overflow_px = mob_page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert overflow_px <= 1, f"Mobile horizontal overflow detected: {overflow_px}px"
                if out_dir:
                    mob_page.screenshot(path=str(out_dir / "task-pin-mobile-390x844.png"), animations="disabled")

                mob_ctx.close()
                # Parallel work must not disappear behind the four-row stage preview.
                with store.tx() as db:
                    parallel = [{"title": f"分支 {n}", "stage": 2, "status": "in_progress"} for n in range(5)]
                    task_todolist.save_todolist(db, t_dag, {
                        "items": [dag_steps[0], *parallel, {"title": "等待汇总", "stage": 2}],
                    })
                page.evaluate("() => loadBotWorkspace(true, {quiet: true, fresh: true})")
                if caret.get_attribute("aria-expanded") != "true":
                    caret.click()
                expect(pinned_grp.locator(".bot-tree-child .is-live")).to_have_count(5)
                expect(pinned_grp.locator(".bot-tree-more")).to_contain_text("其余 1 项")
                with store.tx() as db:
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), t_dag))
                    db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)",
                               (t_dag, "查询已精简。", "", now()))
                page.evaluate("() => loadBotWorkspace(true, {quiet: true, fresh: true})")
                finished = pinned_grp.locator(f'.bot-matter-row[data-matter="{dag_id}"]')
                expect(finished).to_be_visible()
                expect(finished.locator(".bg-st-ico.is-running, .bot-row-live-ico")).to_have_count(0)
                expect(pinned_grp.locator(".bot-tree-child .is-live")).to_have_count(0)

                # 8) Divider deduplication between «已置顶» and «已完成»
                # 8a) Non-adjacent: when an active group sits between «已置顶» and «已完成», both dividers remain
                with store.tx() as db:
                    secretary_store.upsert_matter(
                        db,
                        source_fingerprint="manual:arch-divider-check",
                        line="veeco",
                        title="已完成历史归档对照任务",
                        bucket="archived",
                        sub_bucket="done",
                        digest_md="已完成",
                    )
                    db.execute(
                        "INSERT OR REPLACE INTO meta VALUES(?,?)",
                        ("pair:" + digest("bot-pin-ui-mob-divider"), now() + 900),
                    )
                page.evaluate("() => loadBotWorkspace(true, {quiet: true, fresh: true})")
                expect(rail.locator('[data-bot-key="grp:pinned"]')).to_be_visible()
                expect(rail.locator('[data-bot-key="grp:completed"]')).to_be_visible()
                non_adj_styles = page.evaluate(
                    """() => {
                        const pinned = document.querySelector('#botTaskList > [data-bot-key="grp:pinned"]');
                        const completed = document.querySelector('#botTaskList > [data-bot-key="grp:completed"]');
                        const pcs = getComputedStyle(pinned);
                        const ccs = getComputedStyle(completed);
                        return {
                            adjacent: pinned.nextElementSibling === completed,
                            pinnedBottomWidth: pcs.borderBottomWidth,
                            pinnedBottomStyle: pcs.borderBottomStyle,
                            completedTopWidth: ccs.borderTopWidth,
                            completedTopStyle: ccs.borderTopStyle,
                        };
                    }"""
                )
                assert not non_adj_styles["adjacent"], f"Expected non-adjacent groups: {non_adj_styles}"
                assert non_adj_styles["pinnedBottomWidth"] == "1px" and non_adj_styles["pinnedBottomStyle"] == "solid", non_adj_styles
                assert non_adj_styles["completedTopWidth"] == "1px" and non_adj_styles["completedTopStyle"] == "solid", non_adj_styles

                # 8b) Adjacent (exact screenshot case): only «已置顶» directly above «已完成» -> single divider only
                with store.tx() as db:
                    arch_ts = now()
                    for tid_arch in (t_single, t_verify):
                        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (arch_ts, tid_arch))
                        db.execute("INSERT OR REPLACE INTO meta VALUES(?, ?)", (f"archive:task:{tid_arch}", str(arch_ts)))
                    db.execute(
                        "UPDATE bot_matters SET bucket='archived', sub_bucket='done', updated_at=? WHERE source_fingerprint IN (?, ?)",
                        (arch_ts, f"task:{t_single}", f"task:{t_verify}"),
                    )
                page.evaluate("() => loadBotWorkspace(true, {quiet: true, fresh: true})")
                expect(rail.locator('[data-bot-key="grp:running"]')).to_have_count(0)
                expect(rail.locator('[data-bot-key="grp:recent_done"]')).to_have_count(0)
                completed_grp = rail.locator('[data-bot-key="grp:completed"]')
                if completed_grp.locator('[data-cmd="bottogglecompleted"]').get_attribute("aria-expanded") == "true":
                    completed_grp.locator('[data-cmd="bottogglecompleted"]').click()
                expect(completed_grp.locator('[data-cmd="bottogglecompleted"]')).to_have_attribute("aria-expanded", "false")
                adj_styles = page.evaluate(
                    """() => {
                        const pinned = document.querySelector('#botTaskList > [data-bot-key="grp:pinned"]');
                        const completed = document.querySelector('#botTaskList > [data-bot-key="grp:completed"]');
                        const pcs = getComputedStyle(pinned);
                        const ccs = getComputedStyle(completed);
                        const pr = pinned.getBoundingClientRect();
                        const cr = completed.getBoundingClientRect();
                        return {
                            adjacent: pinned.nextElementSibling === completed,
                            pinnedBottomWidth: pcs.borderBottomWidth,
                            pinnedBottomStyle: pcs.borderBottomStyle,
                            completedTopWidth: ccs.borderTopWidth,
                            completedTopStyle: ccs.borderTopStyle,
                            completedMarginTop: ccs.marginTop,
                            completedPaddingTop: ccs.paddingTop,
                            gap: cr.top - pr.bottom,
                        };
                    }"""
                )
                assert adj_styles["adjacent"], f"Expected adjacent pinned & completed groups: {adj_styles}"
                assert adj_styles["pinnedBottomWidth"] == "1px" and adj_styles["pinnedBottomStyle"] == "solid", adj_styles
                assert adj_styles["completedTopWidth"] == "0px" and adj_styles["completedTopStyle"] == "none", adj_styles
                assert adj_styles["completedMarginTop"] == "0px" and adj_styles["completedPaddingTop"] == "0px", adj_styles
                assert 3.5 <= adj_styles["gap"] <= 4.5, f"Unexpected gap between adjacent groups: {adj_styles}"

                if out_dir:
                    page.evaluate("applyTheme('light'); applyBubbleSkin('auto')")
                    page.wait_for_timeout(80)
                    rail.screenshot(path=str(out_dir / "pinned-completed-single-divider-light.png"), animations="disabled")
                    page.evaluate("applyTheme('dark'); applyBubbleSkin('codex')")
                    page.wait_for_timeout(80)
                    rail.screenshot(path=str(out_dir / "pinned-completed-single-divider-dark.png"), animations="disabled")

                # 8c) Collapsed «已置顶» immediately followed by «已完成» still keeps single divider
                pinned_grp.locator('[data-cmd="bottogglegrp"]').click()
                expect(pinned_grp.locator('[data-cmd="bottogglegrp"]')).to_have_attribute("aria-expanded", "false")
                collapsed_adj = page.evaluate(
                    """() => {
                        const pinned = document.querySelector('#botTaskList > [data-bot-key="grp:pinned"]');
                        const completed = document.querySelector('#botTaskList > [data-bot-key="grp:completed"]');
                        const pcs = getComputedStyle(pinned);
                        const ccs = getComputedStyle(completed);
                        return {
                            adjacent: pinned.nextElementSibling === completed,
                            pinnedBottomWidth: pcs.borderBottomWidth,
                            pinnedBottomStyle: pcs.borderBottomStyle,
                            completedTopWidth: ccs.borderTopWidth,
                            completedTopStyle: ccs.borderTopStyle,
                        };
                    }"""
                )
                assert collapsed_adj["adjacent"], collapsed_adj
                assert collapsed_adj["pinnedBottomWidth"] == "1px" and collapsed_adj["pinnedBottomStyle"] == "solid", collapsed_adj
                assert collapsed_adj["completedTopWidth"] == "0px" and collapsed_adj["completedTopStyle"] == "none", collapsed_adj
                pinned_grp.locator('[data-cmd="bottogglegrp"]').click()

                # 8d) Mobile narrow viewport (390x844) single-divider check & screenshot
                mob_div_ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    device_scale_factor=2,
                    is_mobile=True,
                    has_touch=True,
                )
                mob_div_page = mob_div_ctx.new_page()
                mob_div_page.set_default_timeout(10000)
                mob_div_page.goto(url, wait_until="domcontentloaded")
                m_div_resp = mob_div_page.request.post(
                    f"{url}/api/pair", data={"code": "bot-pin-ui-mob-divider", "device": "verify-pin-mob-div"}
                )
                assert m_div_resp.ok, m_div_resp.status
                mob_div_page.reload(wait_until="domcontentloaded")
                mob_div_page.wait_for_function("() => Boolean(data)")
                mob_div_page.evaluate("() => { command('page', 'bot'); }")
                mob_div_page.wait_for_function("() => botState.loaded")
                mob_div_page.evaluate("() => { handleBotCommand('botmobrail', ''); }")
                mob_div_rail = mob_div_page.locator("#botTaskPanel")
                expect(mob_div_rail).to_be_visible()
                expect(mob_div_rail.locator('[data-bot-key="grp:pinned"]')).to_be_visible()
                expect(mob_div_rail.locator('[data-bot-key="grp:completed"]')).to_be_visible()
                mob_adj_styles = mob_div_page.evaluate(
                    """() => {
                        const pinned = document.querySelector('#botTaskList > [data-bot-key="grp:pinned"]');
                        const completed = document.querySelector('#botTaskList > [data-bot-key="grp:completed"]');
                        const pcs = getComputedStyle(pinned);
                        const ccs = getComputedStyle(completed);
                        return {
                            adjacent: pinned.nextElementSibling === completed,
                            pinnedBottomWidth: pcs.borderBottomWidth,
                            pinnedBottomStyle: pcs.borderBottomStyle,
                            completedTopWidth: ccs.borderTopWidth,
                            completedTopStyle: ccs.borderTopStyle,
                            overflow: document.documentElement.scrollWidth - window.innerWidth,
                        };
                    }"""
                )
                assert mob_adj_styles["adjacent"], mob_adj_styles
                assert mob_adj_styles["pinnedBottomWidth"] == "1px" and mob_adj_styles["pinnedBottomStyle"] == "solid", mob_adj_styles
                assert mob_adj_styles["completedTopWidth"] == "0px" and mob_adj_styles["completedTopStyle"] == "none", mob_adj_styles
                assert mob_adj_styles["overflow"] <= 1, mob_adj_styles
                if out_dir:
                    mob_div_page.screenshot(path=str(out_dir / "pinned-completed-single-divider-mobile.png"), animations="disabled")
                mob_div_ctx.close()

                ctx.close()
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
    print("PASS: verify_bot_task_pin_ui")


if __name__ == "__main__":
    out = os.environ.get("APLIOT_UI_SCREENSHOTS") or os.environ.get("APLIOT_TASK_WORKSPACE") or ""
    run_verify(Path(out) if out else None)
