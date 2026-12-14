"""Playwright E2E + visual verification for In-App Dynamic Island (Scheme A + T3)."""
from __future__ import annotations

import argparse
import json
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, providers
from workbench.server import ack_tasks, handler
from workbench.store import Store, digest, now


def _pair_cookie(base: str) -> tuple[str, str]:
    req = Request(
        f"{base}/api/pair",
        data=json.dumps({"code": "island-check", "device": "pw-island"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _seed_store(store: Store) -> dict[str, str]:
    ts = now()
    ids = {
        "attn": "t_island_attn",
        "done1": "t_island_done_1",
        "done2": "t_island_done_2",
        "run1": "t_island_run_1",
        "run2": "t_island_run_2",
    }
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("island-check"), ts + 3600))
        bot_group.create_member(
            db,
            {
                "name": "研发助手",
                "shape": "cloud",
                "color": "green",
                "line": "veeco",
                "ctx_mode": "rw",
                "role": "负责代码审查与回归验证",
            },
            store_root=store.root,
        )

        def add_task(tid: str, title: str, status: str, reason: str = "", offset: int = 0, flow: str = "直接回复") -> None:
            t_ts = ts - offset
            db.execute(
                """INSERT INTO candidates(id, line, title, body, criteria, flow, target, agent, status, version, created)
                   VALUES(?, 'veeco', ?, ?, '完成并验证', ?, NULL, 'codex', 'confirmed', 1, ?)""",
                (tid, title, title, flow, t_ts),
            )
            db.execute(
                """INSERT INTO tasks(id, line, status, revision, stage, tries, reason, created, updated)
                   VALUES(?, 'veeco', ?, 1, 0, 1, ?, ?, ?)""",
                (tid, status, reason, t_ts, t_ts),
            )

        add_task(ids["attn"], "inbox里这一行是不是有点多余。。", "waiting", "agent_question", offset=120)
        add_task(ids["done1"], "对话滚动自动回底问题已修复，桌面端长会话标题和顶部任务动态需要各自保留空间", "done", "", offset=30)
        add_task(ids["done2"], "胶囊样式去边框与对比度优化完成", "done", "", offset=90)
        add_task(
            ids["run1"],
            "关于veeco 0.3.0版本我这边想做的就是打通团队流程和消息渠道配置，我们可以探讨一下接下来可以怎么做",
            "running",
            "",
            offset=45,
            flow="quick",
        )
        add_task(ids["run2"], "多窗口标题栏自适应间距优化", "running", "", offset=80)
    return ids


def _measure_island(page) -> dict:
    return page.evaluate("""() => {
      const r = el => {
        if (!el) return null;
        const b = el.getBoundingClientRect();
        return { left: b.left, top: b.top, right: b.right, bottom: b.bottom, width: b.width, height: b.height };
      };
      const tb = document.querySelector('#appTitlebar');
      const cluster = document.querySelector('#appTitlebar .tb-island-cluster');
      const trigger = document.querySelector('#apTaskIslandTrigger');
      const crumb = document.querySelector('#appTitlebar .tb-main-slot > .tb-crumb');
      const rightWrap = document.querySelector('#appTitlebar .tb-right-wrap');
      const pop = document.querySelector('#apTaskIslandPopover');
      const nav = document.querySelector('#appTitlebar .tb-nav-group');
      return {
        vw: window.innerWidth,
        titlebar: r(tb),
        cluster: r(cluster),
        trigger: r(trigger),
        crumb: r(crumb),
        rightWrap: r(rightWrap),
        nav: r(nav),
        popover: r(pop),
        triggerClass: trigger ? trigger.className : '',
        clusterClass: cluster ? cluster.className : '',
        snap: window.__veecoTaskIslandTest ? window.__veecoTaskIslandTest.getSnapshot() : null,
      };
    }""")


def _check_session_island_spacing(page, *, centered: bool = True) -> None:
    page.evaluate("""() => new Promise(resolve =>
      requestAnimationFrame(() => requestAnimationFrame(resolve)))""")
    layout = _measure_island(page)
    crumb = layout["crumb"]
    pill = layout["trigger"]
    actions = layout["rightWrap"]
    assert pill["left"] - crumb["right"] >= 10, (crumb, pill)
    assert actions["left"] - pill["right"] >= 6, (pill, actions)
    if centered:
        assert abs((pill["left"] + pill["right"]) / 2 - layout["vw"] / 2) <= 1, pill
    assert page.locator("#appTitlebar .tb-crumb-cur").evaluate(
        "el => el.clientWidth > 0 && el.scrollWidth > el.clientWidth"
    )


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
        store = Store(Path(td))
        ids = _seed_store(store)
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
                expect(page.locator("#appTitlebar")).to_be_visible(timeout=15000)
                page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.dataset.theme = 'dark'; }")
                page.wait_for_timeout(150)
                assert page.evaluate("() => document.documentElement.dataset.theme") == "dark", "Failed to enter dark theme"

                # Switch to Bot workspace via unified 64px Bot rail
                bot_nav = page.locator('#sidebar .bot-group-rail .bot-avatar-btn.is-master').first
                if bot_nav.is_visible():
                    bot_nav.click()
                expect(page.locator("#appTitlebar .tb-island-cluster")).to_be_visible(timeout=15000)
                page.wait_for_timeout(300)

                # 1. Verify Bot page centered Horizon Light cluster geometry, full peeking avatar & perf invariants
                m_bot = _measure_island(page)
                assert m_bot["cluster"] is not None, f"Missing .tb-island-cluster: {m_bot}"
                assert m_bot["snap"]["attnCount"] == 1
                assert m_bot["snap"]["reviewCount"] == 2
                assert m_bot["snap"]["runCount"] == 2
                cluster_cx = (m_bot["cluster"]["left"] + m_bot["cluster"]["right"]) / 2.0
                cluster_cy = (m_bot["cluster"]["top"] + m_bot["cluster"]["bottom"]) / 2.0
                tb_cy = (m_bot["titlebar"]["top"] + m_bot["titlebar"]["bottom"]) / 2.0
                assert abs(cluster_cx - m_bot["vw"] / 2.0) <= 2.5, (
                    f"Cluster not horizontally centered: cx={cluster_cx}, vw/2={m_bot['vw']/2.0}"
                )
                assert abs(cluster_cy - tb_cy) <= 1.5, (
                    f"Cluster not vertically centered: cy={cluster_cy}, tb_cy={tb_cy}"
                )
                horizon_check = page.evaluate("""() => {
                  const tb = document.querySelector('#appTitlebar');
                  const cl = document.querySelector('#appTitlebar .tb-island-cluster');
                  const trig = document.querySelector('#apTaskIslandTrigger');
                  const crumb = document.querySelector('#appTitlebar .tb-main-slot > .tb-crumb');
                  const av = cl ? cl.querySelector('.bot-tb-pill-svg') : null;
                  const avRect = av ? av.getBoundingClientRect() : null;
                  const haloStyle = crumb ? getComputedStyle(crumb, '::before') : null;
                  const clusterStyle = cl ? getComputedStyle(cl) : null;
                  const haloBg = haloStyle ? haloStyle.backgroundImage : '';
                  const clusterBg = clusterStyle ? clusterStyle.backgroundImage : '';
                  const haloColor = haloStyle ? haloStyle.getPropertyValue('--bot-halo-color').trim().toLowerCase() : '';
                  const clusterColor = clusterStyle ? clusterStyle.getPropertyValue('--cluster-wash-color').trim().toLowerCase() : '';
                  const tbAnims = document.getAnimations().filter(a => tb && a.effect?.target && tb.contains(a.effect.target) && a.playState === 'running');
                  const nonMascotAnims = tbAnims.filter(a => !a.effect?.target?.closest?.('.bot-tb-mascot-wrap'));
                  const mascotAnims = tbAnims.filter(a => Boolean(a.effect?.target?.closest?.('.bot-tb-mascot-wrap')));
                  return {
                    contain: tb ? getComputedStyle(tb).contain : '',
                    hasBotClusterClass: tb ? tb.classList.contains('has-bot-cluster') : false,
                    hasDeliveryClass: tb ? tb.classList.contains('is-island-delivery') : false,
                    clusterHasToneOk: cl ? cl.classList.contains('is-tone-ok') : false,
                    clusterBorder: cl ? getComputedStyle(cl).borderTopWidth : '',
                    clusterShadow: cl ? getComputedStyle(cl).boxShadow : '',
                    avatarWidth: avRect ? Math.round(avRect.width) : 0,
                    avatarHeight: avRect ? Math.round(avRect.height) : 0,
                    haloHasGradient: haloBg.includes('radial-gradient'),
                    haloColor,
                    clusterColor,
                    haloHasGreen: haloColor === '#10b981' && haloBg.includes('radial-gradient'),
                    clusterHasGreen: clusterColor === '#10b981' && clusterBg.includes('radial-gradient'),
                    triggerText: trig ? (trig.textContent || '').trim() : '',
                    workMode: cl?.querySelector('.bot-tb-pill')?.dataset?.botWorkMode || '',
                    runningNonMascotTitlebarAnims: nonMascotAnims.map(a => a.animationName || a.transitionProperty || 'unknown'),
                    runningMascotTitlebarAnims: mascotAnims.map(a => a.animationName || a.transitionProperty || 'unknown'),
                  };
                }""")
                assert "layout" in horizon_check["contain"] and "style" in horizon_check["contain"], horizon_check
                assert horizon_check["hasBotClusterClass"] is True, horizon_check
                assert horizon_check["hasDeliveryClass"] is True, horizon_check
                assert horizon_check["clusterHasToneOk"] is True, horizon_check
                assert horizon_check["clusterBorder"] == "0px", horizon_check
                assert horizon_check["clusterShadow"] == "none", horizon_check
                assert horizon_check["avatarWidth"] >= 32 and horizon_check["avatarHeight"] >= 32, horizon_check
                assert horizon_check["haloHasGradient"] is True, horizon_check
                assert horizon_check["haloHasGreen"] is True, f"Expected fixed green halo when reviewCount>0: {horizon_check}"
                assert horizon_check["clusterHasGreen"] is True, f"Expected fixed green cluster wash when reviewCount>0: {horizon_check}"
                assert "已完成" not in horizon_check["triggerText"] and "对话滚动" not in horizon_check["triggerText"], horizon_check
                assert horizon_check["runningNonMascotTitlebarAnims"] == [], f"Unexpected infinite non-mascot titlebar animation: {horizon_check}"
                assert horizon_check["workMode"] != "idle" and any(n.startswith("bot-tb-work-") for n in horizon_check["runningMascotTitlebarAnims"]), horizon_check
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-bot-dark-steady.png"))
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); }")
                    page.wait_for_timeout(160)
                    page.screenshot(path=str(out_dir / "island-bot-light-steady.png"))
                    page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")
                    page.wait_for_timeout(160)

                # 2. Verify T3 Silent Shimmer for new delivery:
                #    - Zero extra popup
                #    - Never renders completed task title / '已完成' / '查看' inside trigger
                #    - Shimmer replays cleanly on consecutive deliveries
                #    - After flash ends, fixed green delivery light stays ON while reviewCount > 0
                page.evaluate(
                    """(tid) => {
                      window.__veecoTaskIslandTest.triggerFlash({
                        taskId: tid,
                        title: '对话滚动自动回底问题已修复',
                        tone: 'ok',
                        durationMs: 8000,
                      });
                    }""",
                    ids["done1"],
                )
                page.wait_for_timeout(200)
                m_flash1 = _measure_island(page)
                assert "is-flashing" in m_flash1["clusterClass"], m_flash1
                assert "is-shimmer-a" in m_flash1["clusterClass"], m_flash1
                assert m_flash1["popover"] is None, "T3 must not open a floating popover"
                flash_check = page.evaluate("""() => {
                  const trig = document.querySelector('#apTaskIslandTrigger');
                  return {
                    text: trig ? (trig.textContent || '').trim() : '',
                    tip: trig ? (trig.getAttribute('data-tip') || '') : '',
                    hasFlashWrap: Boolean(trig && trig.querySelector('.tb-island-flash-wrap')),
                    hasFlashId: Boolean(trig && trig.dataset.islandFlashId),
                    chipCount: trig ? trig.querySelectorAll('.tb-island-chip').length : 0,
                  };
                }""")
                assert flash_check["hasFlashWrap"] is False, f"Completed delivery must not render task detail banner: {flash_check}"
                assert flash_check["hasFlashId"] is False, f"Completed delivery must not hijack click to direct-jump: {flash_check}"
                assert flash_check["chipCount"] >= 2, flash_check
                assert "对话滚动" not in flash_check["text"] and "已完成" not in flash_check["text"] and "查看" not in flash_check["text"], flash_check
                assert "对话滚动" not in flash_check["tip"], flash_check
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-bot-dark-t3-shimmer.png"))

                # Second consecutive flash toggles shimmer class so animation replays
                page.evaluate(
                    """(tid) => {
                      window.__veecoTaskIslandTest.triggerFlash({
                        taskId: tid,
                        title: '胶囊样式去边框与对比度优化完成',
                        tone: 'ok',
                        durationMs: 8000,
                      });
                    }""",
                    ids["done2"],
                )
                page.wait_for_timeout(120)
                m_flash2 = _measure_island(page)
                assert "is-shimmer-b" in m_flash2["clusterClass"], m_flash2

                # Clear flash -> fixed green light MUST remain ON while reviewCount > 0 (never snaps back to default)
                page.evaluate("() => window.__veecoTaskIslandTest.clearFlash()")
                page.wait_for_timeout(150)
                steady_after_flash = page.evaluate("""() => {
                  const tb = document.querySelector('#appTitlebar');
                  const cl = document.querySelector('#appTitlebar .tb-island-cluster');
                  const crumb = document.querySelector('#appTitlebar .tb-main-slot > .tb-crumb');
                  const haloStyle = crumb ? getComputedStyle(crumb, '::before') : null;
                  const clusterStyle = cl ? getComputedStyle(cl) : null;
                  const haloBg = haloStyle ? haloStyle.backgroundImage : '';
                  const clusterBg = clusterStyle ? clusterStyle.backgroundImage : '';
                  const haloColor = haloStyle ? haloStyle.getPropertyValue('--bot-halo-color').trim().toLowerCase() : '';
                  const clusterColor = clusterStyle ? clusterStyle.getPropertyValue('--cluster-wash-color').trim().toLowerCase() : '';
                  return {
                    hasDeliveryClass: tb ? tb.classList.contains('is-island-delivery') : false,
                    hasFlashOk: tb ? tb.classList.contains('is-island-flash-ok') : false,
                    clusterHasToneOk: cl ? cl.classList.contains('is-tone-ok') : false,
                    haloColor,
                    clusterColor,
                    haloHasGreen: haloColor === '#10b981' && haloBg.includes('radial-gradient'),
                    clusterHasGreen: clusterColor === '#10b981' && clusterBg.includes('radial-gradient'),
                  };
                }""")
                assert steady_after_flash["hasFlashOk"] is False, steady_after_flash
                assert steady_after_flash["hasDeliveryClass"] is True, steady_after_flash
                assert steady_after_flash["clusterHasToneOk"] is True, steady_after_flash
                assert steady_after_flash["haloHasGreen"] is True, steady_after_flash
                assert steady_after_flash["clusterHasGreen"] is True, steady_after_flash
                page.locator("#apTaskIslandTrigger").click()
                expect(page.locator("#apTaskIslandPopover")).to_be_visible(timeout=5000)
                page.wait_for_timeout(200)
                m_pop = _measure_island(page)
                assert m_pop["popover"] is not None
                pop_cx = (m_pop["popover"]["left"] + m_pop["popover"]["right"]) / 2.0
                trig_cx = (m_pop["trigger"]["left"] + m_pop["trigger"]["right"]) / 2.0
                assert abs(pop_cx - trig_cx) <= 8.0, f"Popover not anchored to trigger: {pop_cx} vs {trig_cx}"
                assert page.locator('#apTaskIslandPopover [data-section="attention"] .ti-row').count() == 1
                assert page.locator('#apTaskIslandPopover [data-section="review"] .ti-row').count() == 2
                assert page.locator('#apTaskIslandPopover [data-section="running"] .ti-row').count() == 2
                density_check = page.evaluate("""() => {
                  const pop = document.querySelector('#apTaskIslandPopover');
                  const rows = Array.from(pop ? pop.querySelectorAll('.ti-row') : []);
                  const heights = rows.map(r => Math.round(r.getBoundingClientRect().height * 10) / 10);
                  const borders = rows.map(r => getComputedStyle(r).borderTopWidth);
                  const headTitle = pop ? pop.querySelector('.ti-title') : null;
                  const secHead = pop ? pop.querySelector('.ti-sec-label') : null;
                  const rowTitle = pop ? pop.querySelector('.ti-row-title') : null;
                  const footFirst = pop ? pop.querySelector('.ti-foot > span') : null;
                  const closeSvg = pop ? pop.querySelector('.ti-close svg') : null;
                  const markAll = pop ? pop.querySelector('.ti-link') : null;
                  const closeBtn = pop ? pop.querySelector('.ti-close') : null;
                  const popStyle = pop ? getComputedStyle(pop) : null;
                  const lefts = [headTitle, secHead, rowTitle, footFirst]
                    .filter(Boolean)
                    .map(el => Math.round(el.getBoundingClientRect().left * 10) / 10);
                  const closeAlignDelta = (markAll && closeBtn)
                    ? Math.abs(
                        (markAll.getBoundingClientRect().top + markAll.getBoundingClientRect().height / 2)
                        - (closeBtn.getBoundingClientRect().top + closeBtn.getBoundingClientRect().height / 2)
                      )
                    : 99;
                  return {
                    popWidth: pop ? Math.round(pop.getBoundingClientRect().width) : 0,
                    maxRowHeight: heights.length ? Math.max(...heights) : 0,
                    heights,
                    borders,
                    leftSpread: lefts.length ? Math.round((Math.max(...lefts) - Math.min(...lefts)) * 10) / 10 : 99,
                    lefts,
                    hasCloseSvg: Boolean(closeSvg),
                    closeAlignDelta: Math.round(closeAlignDelta * 10) / 10,
                    colorScheme: popStyle ? popStyle.colorScheme : '',
                  };
                }""")
                assert density_check["popWidth"] >= 430, density_check
                assert 30 <= density_check["maxRowHeight"] <= 42, f"Popover row too tall: {density_check}"
                assert all(b == "0px" for b in density_check["borders"]), density_check
                assert density_check["leftSpread"] <= 2.0, f"Left grid misaligned: {density_check}"
                assert density_check["hasCloseSvg"] is True, density_check
                assert density_check["closeAlignDelta"] <= 2.0, density_check
                assert "dark" in density_check["colorScheme"], density_check
                assert page.locator("#apTaskIslandPopover .ti-foot-sync").inner_text().strip() == "实时同步中"

                # Enable native desktop bridge -> footer switches from "实时同步中" to interactive switch control
                page.evaluate("""() => {
                  window.__notchPetCalls = [];
                  window.apliotNative = {
                    ...(window.apliotNative || {}),
                    isNative: true,
                    platform: 'darwin',
                    setNotchPet: (enabled) => {
                      window.__notchPetCalls.push(Boolean(enabled));
                      return Promise.resolve({ ok: true });
                    },
                  };
                  if (typeof refreshTaskIslandPopoverInPlace === 'function') refreshTaskIslandPopoverInPlace();
                }""")
                sw_btn = page.locator('#apTaskIslandPopover .ti-foot-toggle[role="switch"][data-cmd="togglenotchpet"]')
                expect(sw_btn).to_be_visible(timeout=3000)
                assert sw_btn.get_attribute("aria-checked") == "true"
                assert sw_btn.locator(".ti-foot-toggle-lbl").inner_text().strip() == "物理灵动岛"
                dark_sw_on = page.evaluate("""() => {
                  const pop = document.querySelector('#apTaskIslandPopover');
                  const btn = pop ? pop.querySelector('.ti-foot-toggle[role="switch"]') : null;
                  const trk = btn ? btn.querySelector('.ti-foot-switch') : null;
                  const thb = trk ? trk.querySelector('.ap-switch-thumb') : null;
                  const secCnt = pop ? pop.querySelector('.ti-sec-cnt') : null;
                  if (btn) btn.dataset.nodeToken = 'keep-alive-1';
                  return {
                    btnIsOn: btn ? btn.classList.contains('is-on') : false,
                    trkIsOn: trk ? trk.classList.contains('is-on') : false,
                    trkBg: trk ? getComputedStyle(trk).backgroundColor : '',
                    thbBg: thb ? getComputedStyle(thb).backgroundColor : '',
                    rightDelta: (trk && secCnt)
                      ? Math.round(Math.abs(trk.getBoundingClientRect().right - secCnt.getBoundingClientRect().right) * 10) / 10
                      : 99,
                  };
                }""")
                assert dark_sw_on["btnIsOn"] is True and dark_sw_on["trkIsOn"] is True, dark_sw_on
                assert dark_sw_on["trkBg"] == "rgb(236, 236, 239)", dark_sw_on
                assert dark_sw_on["thbBg"] == "rgb(24, 24, 27)", dark_sw_on
                assert dark_sw_on["rightDelta"] <= 2.5, f"Switch right grid misaligned: {dark_sw_on}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-bot-dark-popover.png"))
                    page.locator("#apTaskIslandPopover").screenshot(path=str(out_dir / "island-popover-switch-dark-on.png"))

                # Toggle OFF -> preserves switch DOM node in-place for smooth transition & syncs native bridge
                with page.expect_response(lambda r: "/api/notch/config" in r.url and r.status == 200):
                    sw_btn.click()
                expect(sw_btn).to_have_attribute("aria-checked", "false")
                page.mouse.move(10, 10)
                page.wait_for_timeout(220)
                dark_sw_off = page.evaluate("""() => {
                  const btn = document.querySelector('#apTaskIslandPopover .ti-foot-toggle[role="switch"]');
                  const trk = btn ? btn.querySelector('.ti-foot-switch') : null;
                  const thb = trk ? trk.querySelector('.ap-switch-thumb') : null;
                  return {
                    preservedNode: btn ? btn.dataset.nodeToken === 'keep-alive-1' : false,
                    btnIsOn: btn ? btn.classList.contains('is-on') : true,
                    trkIsOn: trk ? trk.classList.contains('is-on') : true,
                    trkBg: trk ? getComputedStyle(trk).backgroundColor : '',
                    thbBg: thb ? getComputedStyle(thb).backgroundColor : '',
                    calls: window.__notchPetCalls || [],
                  };
                }""")
                assert dark_sw_off["preservedNode"] is True, f"Switch DOM node destroyed during toggle: {dark_sw_off}"
                assert dark_sw_off["btnIsOn"] is False and dark_sw_off["trkIsOn"] is False, dark_sw_off
                assert dark_sw_off["trkBg"].startswith("rgba(255, 255, 255, 0."), dark_sw_off
                assert dark_sw_off["thbBg"] == "rgb(255, 255, 255)", dark_sw_off
                assert dark_sw_off["calls"] == [False], dark_sw_off
                if out_dir:
                    page.locator("#apTaskIslandPopover").screenshot(path=str(out_dir / "island-popover-switch-dark-off.png"))

                # Toggle back ON
                with page.expect_response(lambda r: "/api/notch/config" in r.url and r.status == 200):
                    sw_btn.click()
                expect(sw_btn).to_have_attribute("aria-checked", "true")
                assert page.evaluate("() => window.__notchPetCalls") == [False, True]

                # Escape closes popover
                page.keyboard.press("Escape")
                expect(page.locator("#apTaskIslandPopover")).to_have_count(0)

                # 2b. Bot single-task detail view: opening a long-titled running task from the right panel
                #     must clear stale bot-center vars, keep >=10px clearance from #apTaskIslandTrigger across
                #     live re-renders / widths / zoom, preserve full title tooltip, and omit noisy top-meta.
                page.set_viewport_size({"width": 1600, "height": 900})
                matter_id = page.evaluate(
                    "tid => botState.workspace.matters.find(m => m.source_fingerprint === 'task:' + tid).id",
                    ids["run1"],
                )
                page.locator(f'.bot-matter-row[data-matter="{matter_id}"] .bot-matter-main').click()
                expect(page.locator("#tbIslandCenter #apTaskIslandTrigger.tb-island-pill")).to_be_visible(timeout=8000)
                expect(page.locator("#appTitlebar .bot-v4-top-node")).to_be_visible(timeout=8000)
                page.mouse.move(10, 10)
                for width, zoom in (
                    (1600, 100),
                    (1440, 100),
                    (1440, 125),
                    (1280, 100),
                    (960, 100),
                ):
                    page.set_viewport_size({"width": width, "height": 900})
                    page.evaluate(
                        """([z]) => {
                          if (typeof applyWebZoom === 'function') applyWebZoom(z);
                          if (typeof renderBotWorkspace === 'function') renderBotWorkspace();
                          if (typeof renderAppTitlebar === 'function') renderAppTitlebar();
                        }""",
                        [zoom],
                    )
                    page.evaluate("""() => new Promise(resolve =>
                      requestAnimationFrame(() => requestAnimationFrame(resolve)))""")
                    bot_detail = page.evaluate("""() => {
                      const r = el => el ? el.getBoundingClientRect() : null;
                      const crumb = document.querySelector('#appTitlebar .tb-main-slot > .tb-crumb');
                      const pill = document.querySelector('#apTaskIslandTrigger');
                      const rightWrap = document.querySelector('#appTitlebar .tb-right-wrap');
                      const node = document.querySelector('#appTitlebar .bot-v4-top-node');
                      const meta = document.querySelector('#appTitlebar .bot-v4-top-meta');
                      const cr = r(crumb), pr = r(pill), rr = r(rightWrap);
                      return {
                        crumbStyle: crumb ? (crumb.getAttribute('style') || '') : '',
                        gapLeft: (cr && pr) ? (pr.left - cr.right) : -999,
                        gapRight: (pr && rr) ? (rr.left - pr.right) : -999,
                        nodeTitle: node ? (node.getAttribute('title') || '') : '',
                        hasMeta: Boolean(meta),
                      };
                    }""")
                    assert "--bot-titlebar-start" not in bot_detail["crumbStyle"], bot_detail
                    assert "--bot-titlebar-end" not in bot_detail["crumbStyle"], bot_detail
                    assert bot_detail["gapLeft"] >= 10, (width, zoom, bot_detail)
                    assert bot_detail["gapRight"] >= 6, (width, zoom, bot_detail)
                    assert "关于veeco 0.3.0" in bot_detail["nodeTitle"], bot_detail
                    assert bot_detail["hasMeta"] is False, (width, zoom, bot_detail)
                    if out_dir and width == 1600 and zoom == 100:
                        page.screenshot(path=str(out_dir / "island-bot-detail-1600-dark.png"))
                page.evaluate("() => { if (typeof applyWebZoom === 'function') applyWebZoom(100); }")
                page.set_viewport_size({"width": 1440, "height": 900})
                page.locator('#appTitlebar [data-cmd="botbacktochat"]').click()
                expect(page.locator("#appTitlebar .tb-island-cluster")).to_be_visible(timeout=8000)

                # 3. Click during ok delivery shimmer opens popover (user inspects deliveries themselves),
                #    then clicking done1 inside popover stays in Veeco Bot (does NOT enter Agent workbench) & auto-acks done1
                page.evaluate(
                    """(tid) => {
                      window.__veecoTaskIslandTest.triggerFlash({
                        taskId: tid,
                        title: '对话滚动自动回底问题已修复',
                        tone: 'ok',
                        durationMs: 8000,
                      });
                    }""",
                    ids["done1"],
                )
                page.wait_for_timeout(120)
                page.locator("#apTaskIslandTrigger").click()
                expect(page.locator("#apTaskIslandPopover")).to_be_visible(timeout=5000)
                page.locator(f'#apTaskIslandPopover [data-cmd="taskislandjump"][data-key="{ids["done1"]}"]').click()
                page.wait_for_timeout(500)
                expect(page.locator('#appTitlebar [data-cmd="botbacktochat"]')).to_be_visible(timeout=8000)
                expect(page.locator("#tbIslandCenter #apTaskIslandTrigger.tb-island-pill")).to_be_visible(timeout=8000)
                bot_jump_state = page.evaluate("""(tid) => ({
                  page: typeof page !== 'undefined' ? page : '',
                  rightMode: typeof botState !== 'undefined' ? botState.rightMode : '',
                  selectedTaskId: typeof botState !== 'undefined' ? botState.selectedTaskId : '',
                  embeddedTaskId: typeof getBotEmbeddedTaskId === 'function' ? getBotEmbeddedTaskId() : '',
                  botRailActive: Boolean(document.querySelector('#sidebar .bot-group-rail')),
                  agentRailActive: Boolean(document.querySelector('#nav [data-cmd="page"][data-key="agent"]')?.classList.contains('active')),
                  hasBotWorkspace: Boolean(document.querySelector('#workspace .bot-workspace')),
                  hasBackBtn: Boolean(document.querySelector('#appTitlebar [data-cmd="botbacktochat"]')),
                  expectedTid: tid,
                })""", ids["done1"])
                assert bot_jump_state["page"] == "bot", f"In-app island click must stay in Bot, not Agent workbench: {bot_jump_state}"
                assert bot_jump_state["botRailActive"] is True and bot_jump_state["agentRailActive"] is False, bot_jump_state
                assert bot_jump_state["hasBotWorkspace"] is True and bot_jump_state["hasBackBtn"] is True, bot_jump_state
                assert bot_jump_state["embeddedTaskId"] == ids["done1"], bot_jump_state
                m_bot_jump = _measure_island(page)
                assert m_bot_jump["snap"]["reviewCount"] == 1, f"Expected done1 auto-acked, got {m_bot_jump['snap']}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-jump-stays-in-bot-dark.png"))

                # 3b. macOS Dynamic Island (__apliotNativeNavigateTask) click also opens inside Veeco Bot
                #     even if the user was previously on Agent workbench (page === 'session')
                page.evaluate("(tid) => openSession('task', tid)", ids["done1"])
                page.wait_for_timeout(350)
                assert page.evaluate("() => page") == "session"
                page.evaluate("(tid) => window.__apliotNativeNavigateTask(tid, 'task')", ids["run1"])
                page.wait_for_timeout(500)
                expect(page.locator('#appTitlebar [data-cmd="botbacktochat"]')).to_be_visible(timeout=8000)
                mac_jump_state = page.evaluate("""() => ({
                  page: typeof page !== 'undefined' ? page : '',
                  embeddedTaskId: typeof getBotEmbeddedTaskId === 'function' ? getBotEmbeddedTaskId() : '',
                  botRailActive: Boolean(document.querySelector('#sidebar .bot-group-rail')),
                  agentRailActive: Boolean(document.querySelector('#nav [data-cmd="page"][data-key="agent"]')?.classList.contains('active')),
                  hasBotWorkspace: Boolean(document.querySelector('#workspace .bot-workspace')),
                })""")
                assert mac_jump_state["page"] == "bot", f"macOS notch click must open in Bot, not Agent workbench: {mac_jump_state}"
                assert mac_jump_state["botRailActive"] is True and mac_jump_state["agentRailActive"] is False, mac_jump_state
                assert mac_jump_state["hasBotWorkspace"] is True, mac_jump_state
                assert mac_jump_state["embeddedTaskId"] == ids["run1"], mac_jump_state
                if out_dir:
                    page.screenshot(path=str(out_dir / "mac-notch-jump-stays-in-bot-dark.png"))
                # Clicking "返回 Bot 对话" returns cleanly to Vixi chat view
                page.locator('#appTitlebar [data-cmd="botbacktochat"]').click()
                expect(page.locator("#appTitlebar .tb-island-cluster")).to_be_visible(timeout=8000)

                # Explicitly navigate to standalone session page to verify non-Bot titlebar spacing & popover contrast
                page.evaluate("(tid) => openSession('task', tid)", ids["done1"])
                page.wait_for_timeout(450)
                # Now on session page (non-Bot): standalone centered pill #tbIslandCenter > #apTaskIslandTrigger.tb-island-pill
                expect(page.locator("#tbIslandCenter #apTaskIslandTrigger.tb-island-pill")).to_be_visible(timeout=8000)
                m_sess = _measure_island(page)
                assert m_sess["snap"]["reviewCount"] == 1, f"Expected done1 auto-acked, got {m_sess['snap']}"
                assert page.evaluate("() => document.querySelector('#tbIslandCenter')?.classList.contains('is-tone-ok')") is True
                assert m_sess["crumb"]["right"] <= m_sess["trigger"]["left"] + 1.0, (
                    f"Crumb overlaps centered pill: crumb.right={m_sess['crumb']['right']}, pill.left={m_sess['trigger']['left']}"
                )
                assert m_sess["trigger"]["right"] <= m_sess["rightWrap"]["left"] + 1.0, (
                    f"Pill overlaps right actions: pill.right={m_sess['trigger']['right']}, rightWrap.left={m_sess['rightWrap']['left']}"
                )

                # A title update patches the existing DOM without changing the capsule width.
                # The breadcrumb must keep its reserved width even when the geometry is unchanged.
                title = "复核长会话标题和顶部任务动态在桌面端并排显示时的省略与对齐" * 3
                page.evaluate("""([id, title]) => {
                  data.tasks.find(task => task.id === id).display_title = title;
                  renderAppTitlebar();
                }""", [ids["done1"], title])
                expect(page.locator("#appTitlebar .tb-crumb-cur")).to_have_attribute("data-tip", title)
                for width in (1440, 960):
                    page.set_viewport_size({"width": width, "height": 900})
                    _check_session_island_spacing(page)
                    if out_dir and width == 960:
                        page.screenshot(path=str(out_dir / "island-session-narrow-dark.png"))

                page.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
                expect(page.locator("#tbCtxSlot")).to_be_visible()
                _check_session_island_spacing(page, centered=False)
                page.evaluate("() => setCtxPanelOpen(false)")

                page.set_viewport_size({"width": 1440, "height": 900})
                page.evaluate("() => { document.documentElement.dataset.webZoom = '125'; }")
                _check_session_island_spacing(page)
                page.evaluate("() => { delete document.documentElement.dataset.webZoom; }")
                _check_session_island_spacing(page)
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-session-dark-steady.png"))

                # Light mode check on non-Bot page with popover open
                page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); else document.documentElement.dataset.theme = 'light'; }")
                page.wait_for_timeout(200)
                page.locator("#apTaskIslandTrigger").click()
                expect(page.locator("#apTaskIslandPopover")).to_be_visible(timeout=5000)
                page.wait_for_timeout(180)
                light_pop_check = page.evaluate("""() => {
                  const pop = document.querySelector('#apTaskIslandPopover');
                  const warnTag = pop ? pop.querySelector('.ti-tag.is-warn') : null;
                  const okTag = pop ? pop.querySelector('.ti-tag.is-ok') : null;
                  const swTrk = pop ? pop.querySelector('.ti-foot-switch') : null;
                  const swThb = swTrk ? swTrk.querySelector('.ap-switch-thumb') : null;
                  return {
                    warnTagColor: warnTag ? getComputedStyle(warnTag).color : '',
                    okTagColor: okTag ? getComputedStyle(okTag).color : '',
                    colorScheme: pop ? getComputedStyle(pop).colorScheme : '',
                    swTrkBg: swTrk ? getComputedStyle(swTrk).backgroundColor : '',
                    swThbBg: swThb ? getComputedStyle(swThb).backgroundColor : '',
                  };
                }""")
                assert light_pop_check["warnTagColor"] == "rgb(180, 83, 9)", f"Light warn tag color broken: {light_pop_check}"
                assert light_pop_check["okTagColor"] == "rgb(4, 120, 87)", light_pop_check
                assert light_pop_check["swTrkBg"] == "rgb(24, 24, 27)", light_pop_check
                assert light_pop_check["swThbBg"] == "rgb(255, 255, 255)", light_pop_check
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-session-light-popover.png"))
                    page.locator("#apTaskIslandPopover").screenshot(path=str(out_dir / "island-popover-switch-light-on.png"))

                # Light theme + Codex skin contrast check (no dark-on-dark in pill or popover)
                page.evaluate("""() => {
                  const shell = document.querySelector('#workspace .session-shell');
                  if (shell) shell.classList.add('skin-codex');
                  if (typeof refreshTaskIslandPopoverInPlace === 'function') refreshTaskIslandPopoverInPlace();
                }""")
                page.wait_for_timeout(240)
                codex_colors = page.evaluate("""() => {
                  const tb = document.querySelector('#appTitlebar');
                  const pill = document.querySelector('#apTaskIslandTrigger');
                  const pop = document.querySelector('#apTaskIslandPopover');
                  const chipRun = pill ? pill.querySelector('.tb-island-chip.is-run') : null;
                  const swTrk = pop ? pop.querySelector('.ti-foot-switch') : null;
                  const swThb = swTrk ? swTrk.querySelector('.ap-switch-thumb') : null;
                  return {
                    tbDarkSurface: tb ? tb.classList.contains('is-dark-surface') : false,
                    pillBg: pill ? getComputedStyle(pill).backgroundColor : '',
                    pillColor: pill ? getComputedStyle(pill).color : '',
                    chipRunColor: chipRun ? getComputedStyle(chipRun).color : '',
                    popBg: pop ? getComputedStyle(pop).backgroundColor : '',
                    popColor: pop ? getComputedStyle(pop).color : '',
                    popColorScheme: pop ? getComputedStyle(pop).colorScheme : '',
                    popIsDark: pop ? pop.classList.contains('is-dark') : false,
                    swTrkBg: swTrk ? getComputedStyle(swTrk).backgroundColor : '',
                    swThbBg: swThb ? getComputedStyle(swThb).backgroundColor : '',
                  };
                }""")
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-session-codex-popover.png"))
                page.evaluate("""() => {
                  const shell = document.querySelector('#workspace .session-shell');
                  if (shell) shell.classList.remove('skin-codex');
                  if (typeof refreshTaskIslandPopoverInPlace === 'function') refreshTaskIslandPopoverInPlace();
                }""")
                page.wait_for_timeout(120)
                assert codex_colors["tbDarkSurface"] is True, codex_colors
                assert codex_colors["popIsDark"] is True, codex_colors
                assert "dark" in codex_colors["popColorScheme"], codex_colors
                assert codex_colors["pillBg"].startswith("rgba(255, 255, 255, 0."), codex_colors
                assert codex_colors["pillColor"] == "rgb(248, 248, 250)", codex_colors
                assert codex_colors["chipRunColor"] == "rgb(228, 228, 232)", codex_colors
                assert codex_colors["popBg"] == "rgb(37, 37, 37)", codex_colors
                assert codex_colors["popColor"] == "rgb(248, 248, 250)", codex_colors
                assert codex_colors["swTrkBg"] == "rgb(236, 236, 239)", codex_colors
                assert codex_colors["swThbBg"] == "rgb(24, 24, 27)", codex_colors

                # Single-item ack inside popover
                page.locator('#apTaskIslandPopover [data-cmd="taskislandackone"]').first.click()
                page.wait_for_timeout(350)
                m_after_one = _measure_island(page)
                assert m_after_one["snap"]["reviewCount"] == 0, m_after_one["snap"]

                # Mark all read clears remaining attention item & restores non-green running tone
                page.locator('#apTaskIslandPopover [data-cmd="taskislandmarkall"]').click()
                page.wait_for_timeout(350)
                m_after_all = _measure_island(page)
                assert m_after_all["snap"]["attnCount"] == 0, m_after_all["snap"]
                assert m_after_all["snap"]["reviewCount"] == 0, m_after_all["snap"]
                assert page.evaluate("() => !document.querySelector('#appTitlebar')?.classList.contains('is-island-delivery') && document.querySelector('#tbIslandCenter')?.classList.contains('is-tone-run')") is True
                page.keyboard.press("Escape")

                # 4. Narrow desktop width (960x760): zero overlap between crumb, pill, and right actions
                page.set_viewport_size({"width": 960, "height": 760})
                page.wait_for_timeout(260)
                m_narrow = _measure_island(page)
                assert m_narrow["trigger"] is not None
                assert m_narrow["crumb"]["right"] <= m_narrow["trigger"]["left"] + 1.5, (
                    f"Narrow crumb overlaps pill: {m_narrow['crumb']} vs {m_narrow['trigger']}"
                )
                assert m_narrow["trigger"]["right"] <= m_narrow["rightWrap"]["left"] + 1.5, (
                    f"Narrow pill overlaps rightWrap: {m_narrow['trigger']} vs {m_narrow['rightWrap']}"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-narrow-960-light.png"))

                # 5. Dense 10-delivery list check: all 10 unread deliveries fit cleanly in one viewport
                dense_titles = [
                    "智能调度逻辑按任务类型自动分流优化完成",
                    "对话页面滚动查看历史消息防自动回底修复",
                    "信息流与总结卡片缩略图比例收紧优化",
                    "多会话并发打开渲染热路径卡顿治理",
                    "顶部胶囊微交互与过渡动画质感打磨",
                    "新增 Command+N 快捷新建会话与 Inbox 高亮",
                    "合并顶部重复操作入口并收敛工具栏图标",
                    "灵动岛任务完成提醒与实时状态同步加固",
                    "清理切换所属项目下拉框冗余建议与描述",
                    "左右双侧单阶段任务进度状态对齐修复",
                ]
                with store.tx() as db:
                    for rid in (ids["run1"], ids["run2"]):
                        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), rid))
                    ack_tasks(db, [ids["run1"], ids["run2"]], True)
                    base_ts = now()
                    for idx, title in enumerate(dense_titles):
                        dtid = f"t_dense_{idx}"
                        t_ts = base_ts - (idx + 1) * 180
                        db.execute(
                            """INSERT INTO candidates(id, line, title, body, criteria, flow, target, agent, status, version, created)
                               VALUES(?, 'veeco', ?, ?, '完成并验证', '直接回复', NULL, 'antigravity', 'confirmed', 1, ?)""",
                            (dtid, title, title, t_ts),
                        )
                        db.execute(
                            """INSERT INTO tasks(id, line, status, revision, stage, tries, reason, created, updated)
                               VALUES(?, 'veeco', 'done', 1, 0, 1, '', ?, ?)""",
                            (dtid, t_ts, t_ts),
                        )
                page.set_viewport_size({"width": 1440, "height": 900})
                page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")
                page.locator('#sidebar .bot-group-rail .bot-avatar-btn.is-master').first.click()
                page.evaluate("() => typeof refresh === 'function' && refresh(true)")
                page.wait_for_timeout(450)
                page.evaluate("() => window.__veecoTaskIslandTest && window.__veecoTaskIslandTest.clearFlash()")
                page.wait_for_timeout(120)
                page.locator("#apTaskIslandTrigger").click()
                expect(page.locator("#apTaskIslandPopover")).to_be_visible(timeout=5000)
                page.wait_for_timeout(200)
                dense_metrics = page.evaluate("""() => {
                  const pop = document.querySelector('#apTaskIslandPopover');
                  const body = pop ? pop.querySelector('.ti-body') : null;
                  const rows = Array.from(pop ? pop.querySelectorAll('[data-section="review"] .ti-row') : []);
                  const bodyRect = body ? body.getBoundingClientRect() : null;
                  const fullyVisible = bodyRect ? rows.filter(r => {
                    const b = r.getBoundingClientRect();
                    return b.top >= bodyRect.top - 1 && b.bottom <= bodyRect.bottom + 1;
                  }).length : 0;
                  return {
                    total: rows.length,
                    fullyVisible,
                    scrollOverflow: body ? Math.round(body.scrollHeight - body.clientHeight) : -1,
                    popHeight: pop ? Math.round(pop.getBoundingClientRect().height) : 0,
                  };
                }""")
                assert dense_metrics["total"] == 10, dense_metrics
                assert dense_metrics["fullyVisible"] >= 10, f"Expected all 10 dense rows visible at once: {dense_metrics}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-bot-dark-popover-dense10.png"))

                # 5b. Overflow scroll check (14 deliveries): verify dark scrollbar renders cleanly with zero clipping
                extra_titles = [
                    "飞书消息上下文引用与多轮跟进对齐",
                    "工作台浅色暗色语义色 Token 补齐验证",
                    "移动端窄屏标题栏与弹层边距收口",
                    "长列表滚动条暗色适配与行悬停微调",
                ]
                with store.tx() as db:
                    for e_idx, title in enumerate(extra_titles):
                        dtid = f"t_dense_extra_{e_idx}"
                        t_ts = base_ts - (len(dense_titles) + e_idx + 1) * 180
                        db.execute(
                            """INSERT INTO candidates(id, line, title, body, criteria, flow, target, agent, status, version, created)
                               VALUES(?, 'veeco', ?, ?, '完成并验证', '直接回复', NULL, 'antigravity', 'confirmed', 1, ?)""",
                            (dtid, title, title, t_ts),
                        )
                        db.execute(
                            """INSERT INTO tasks(id, line, status, revision, stage, tries, reason, created, updated)
                               VALUES(?, 'veeco', 'done', 1, 0, 1, '', ?, ?)""",
                            (dtid, t_ts, t_ts),
                        )
                page.evaluate("() => typeof refresh === 'function' && refresh(true)")
                page.wait_for_timeout(350)
                scroll_check = page.evaluate("""() => {
                  const body = document.querySelector('#apTaskIslandPopover .ti-body');
                  if (!body) return null;
                  body.scrollTop = 24;
                  const pop = document.querySelector('#apTaskIslandPopover');
                  return {
                    count: pop.querySelectorAll('[data-section="review"] .ti-row').length,
                    overflow: Math.round(body.scrollHeight - body.clientHeight),
                    scrollTop: Math.round(body.scrollTop),
                    colorScheme: getComputedStyle(pop).colorScheme,
                  };
                }""")
                assert scroll_check and scroll_check["count"] == 14 and scroll_check["overflow"] > 20, scroll_check
                assert "dark" in scroll_check["colorScheme"], scroll_check
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-bot-dark-popover-scroll14.png"))
                page.keyboard.press("Escape")

                # 6. Idle collapse: ack dense tasks -> Bot pill returns to pure Vixi & default mascot light
                with store.tx() as db:
                    ack_tasks(
                        db,
                        [f"t_dense_{idx}" for idx in range(len(dense_titles))]
                        + [f"t_dense_extra_{idx}" for idx in range(len(extra_titles))],
                        True,
                    )
                page.evaluate("() => typeof refresh === 'function' && refresh(true)")
                page.wait_for_timeout(500)
                expect(page.locator("#appTitlebar .tb-island-cluster")).to_have_count(0, timeout=8000)
                expect(page.locator("#appTitlebar .tb-crumb > .bot-tb-pill")).to_be_visible(timeout=8000)
                assert page.evaluate("() => !document.querySelector('#appTitlebar')?.classList.contains('is-island-delivery')") is True
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-bot-dark-default-light.png"))

                # 7. Mobile viewport (390x844): titlebar hidden, zero horizontal overflow
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(260)
                expect(page.locator("#appTitlebar")).to_be_hidden()
                mob_overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert mob_overflow <= 1, f"Mobile horizontal overflow: {mob_overflow}px"
                if out_dir:
                    page.screenshot(path=str(out_dir / "island-mobile.png"))

                browser.close()

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            print("IN_APP_TASK_ISLAND_UI_VERIFY_OK")
        finally:
            srv.shutdown()
            srv.server_close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()
    run_verify(args.out_dir)


if __name__ == "__main__":
    main()
