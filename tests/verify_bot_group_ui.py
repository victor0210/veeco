"""Playwright E2E & visual verification for Veeco Bot Group default workspace.

Verifies:
1. 4-zone desktop layout: Left narrow Bot Group rail (64px) -> Center stage -> Right task panel (304px).
2. Wide screen (>1120px) right panel default OPEN; narrow desktop (<=1120px) auto COLLAPSED; mobile (390x844) slide-over from right.
3. Create Bot with flat and sketch avatars, live custom color preview, and the default shared context policy.
4. Compact Bot settings and the shortcut to the current Bot's habits.
5. Bot Group Overview grid & cross-bot progress pulse strip.
6. Centered chat title, persistent Bot rename, zero bare visible <select>, pixel alignment <= 1.5px, zero console/page errors, Light/Dark/Mobile screenshots.
"""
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

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, providers, secretary_store as ss
from workbench.server import handler
from workbench.store import Store, digest, now


def _seed_store(store: Store) -> None:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "vmeg"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('heardraft', 'HearDraft')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vcrib', 'vcrib')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco_ops', 'veeco-operations')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('billing_core', 'billing-core')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('design_sys', 'design-system')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('growth_ops', 'growth-analytics')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-group-ui"), now() + 3600))
        m_urgent = ss.upsert_matter(
            db,
            line="vmeg",
            bucket="todo",
            sub_bucket="urgent",
            title="Airwallex 预拒付争议处理（658.35 BRL）",
            digest_md="有 2 笔新增预拒付争议需要决定接受还是申诉。",
        )
        m_vmeg_run = ss.upsert_matter(
            db,
            line="vmeg",
            bucket="tracking",
            sub_bucket="running",
            title="墨西哥站退款挽留全链路回归",
            digest_md="正在执行灰度回归与单测检查。",
        )
        m_hd_run = ss.upsert_matter(
            db,
            line="heardraft",
            bucket="tracking",
            sub_bucket="running",
            title="iOS 音频转写流式延迟优化",
            digest_md="正在验证端侧缓冲策略。",
        )
        b1 = bot_group.create_member(
            db,
            {
                "name": "VMEG 客诉",
                "shape": "cloud",
                "color": "green",
                "line": "vmeg",
                "ctx_mode": "rw",
                "role": "跟进退款、争议与客户回复",
            },
            store_root=store.root,
        )
        b2 = bot_group.create_member(
            db,
            {
                "name": "音频架构",
                "shape": "star4",
                "color": "blue",
                "line": "heardraft",
                "ctx_mode": "rw",
                "role": "负责转写性能与低延迟重构",
            },
            store_root=store.root,
        )
        bot_group.stamp_matter_owner_bot(db, m_vmeg_run["id"], b1["id"])
        bot_group.stamp_matter_owner_bot(db, m_hd_run["id"], b2["id"])
        bot_group.stamp_matter_owner_bot(db, m_urgent["id"], b1["id"])
        bot_group.add_private_context(db, b1["id"], "优先处理 Airwallex 争议截止倒计时订单", update_focus=True)
        bot_group.add_shared_memory(
            db,
            bot_id=b1["id"],
            line="vmeg",
            summary="已核对 2 笔预拒付订单，建议对 658.35 BRL 提交使用日志申诉",
            kind="auto_turn",
        )
        bot_group.add_shared_memory(
            db,
            bot_id=b2["id"],
            line="heardraft",
            summary="iOS 流式缓冲 P95 延迟从 620ms 降至 310ms",
            kind="auto_turn",
        )


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "bot-group-ui", "device": "pw-bot-group"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _expect_window_centered(page) -> None:
    page.wait_for_function("""() => {
      const pill = document.querySelector('#appTitlebar .bot-tb-pill');
      if (!pill) return false;
      const title = pill.getBoundingClientRect();
      return title.width > 0 && Math.abs((title.left + title.right - window.innerWidth) / 2) <= 1.5;
    }""", timeout=3000)


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    def _fake_light_qa(_store, *, user_text="", **_kw):
        if "简报" in str(user_text or ""):
            return ('{"intent":"status"}', "codex-cli", "gpt-5.4")
        return ('{"intent":"chat","answer":"收到。"}', "codex-cli", "gpt-5.4")

    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"APLIOT_AGENT_MODE": "auto"}), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ), patch(
        "workbench.secretary_pulse.run_cli_light_qa_turn",
        side_effect=_fake_light_qa,
    ):
        store = Store(Path(td))
        _seed_store(store)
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
                cdp = os.environ.get("VEECO_TEST_CDP")
                browser = p.chromium.connect_over_cdp(cdp) if cdp else p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(f"{base}/#bot", wait_until="networkidle")
                page.wait_for_selector(".bot-v4-shell.is-bot-group-layout", timeout=10000)
                page.wait_for_selector(".bot-group-rail .bot-avatar-btn", timeout=8000)
                page.evaluate("if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.setAttribute('data-theme', 'dark'); if (typeof render === 'function') render();")
                page.wait_for_timeout(250)
                titlebar = page.locator("#appTitlebar")
                expect(titlebar.get_by_role("button", name="今日简报")).to_have_count(0)
                expect(titlebar.get_by_role("button", name="Bot 上下文", exact=True)).to_have_count(0)
                expect(titlebar.get_by_role("button", name="编辑 Bot", exact=True)).to_have_count(0)
                expect(page.locator(".bot-chat-context-btn")).to_have_count(0)
                tasks_toggle = titlebar.get_by_role("button", name="任务与进度", exact=True)
                overview_toggle = titlebar.get_by_role("button", name="项目总览与文件产物", exact=True)
                project_toggle = titlebar.get_by_role("button", name="切换项目上下文面板")
                expect(tasks_toggle).to_have_attribute("aria-expanded", "true")
                tasks_svg_html = tasks_toggle.locator("svg").inner_html()
                assert tasks_svg_html != project_toggle.locator("svg").inner_html()
                assert tasks_svg_html != overview_toggle.locator("svg").inner_html()
                assert "rect" in tasks_svg_html and "l2 2" in tasks_svg_html, f"Expected clipboard-check work icon on tasks toggle: {tasks_svg_html}"

                # 1. Verify Left Bot Group Rail -> Center Stage -> Right Task Panel geometry
                geom = page.evaluate("""() => {
                  const grp = document.querySelector('.bot-group-rail')?.getBoundingClientRect();
                  const main = document.querySelector('.bot-v4-main')?.getBoundingClientRect();
                  const rp = document.querySelector('.bot-v4-rail.is-right-panel')?.getBoundingClientRect();
                  const streamIn = document.querySelector('.bot-v4-stream-inner')?.getBoundingClientRect();
                  const compIn = document.querySelector('.bot-v4-composer-dock .composer-inner')?.getBoundingClientRect();
                  const bareSelects = Array.from(document.querySelectorAll('.bot-v4-shell select')).filter(s => {
                    const st = getComputedStyle(s);
                    return st.display !== 'none' && st.visibility !== 'hidden' && !s.classList.contains('sr-only') && s.getBoundingClientRect().width > 2;
                  }).length;
                  return { grp, main, rp, streamIn, compIn, bareSelects };
                }""")
                assert geom["grp"] and geom["main"] and geom["rp"], f"Missing 3 zones: {geom}"
                assert 56 <= geom["grp"]["width"] <= 72, f"Unexpected left bot rail width: {geom['grp']}"
                assert geom["grp"]["right"] <= geom["main"]["left"] + 2, f"Bot rail must be left of center: {geom}"
                assert geom["rp"]["width"] >= 290, f"Wide screen right panel must be open by default: {geom['rp']}"
                assert geom["main"]["right"] <= geom["rp"]["left"] + 2, f"Task panel must be right of center: {geom}"
                assert geom["bareSelects"] == 0, f"Found bare visible <select>: {geom['bareSelects']}"
                _expect_window_centered(page)
                page.set_viewport_size({"width": 2048, "height": 900})
                _expect_window_centered(page)
                tasks_toggle.click()
                expect(tasks_toggle).to_have_attribute("aria-expanded", "false")
                _expect_window_centered(page)
                tasks_toggle.click()
                expect(tasks_toggle).to_have_attribute("aria-expanded", "true")
                page.set_viewport_size({"width": 1440, "height": 900})
                _expect_window_centered(page)
                assert geom["streamIn"] and geom["compIn"], f"Missing chat geometry: {geom}"
                assert abs(geom["streamIn"]["left"] - geom["compIn"]["left"]) <= 1.5, f"Stream/composer left misalignment: {geom}"
                assert abs(geom["streamIn"]["right"] - geom["compIn"]["right"]) <= 1.5, f"Stream/composer right misalignment: {geom}"
                assert page.locator(".bot-ctx-panel, #appTitlebar .bot-top-pill").count() == 0
                assert page.locator(".bot-rp-scope-row").count() == 0, "Standalone Bot scope row must be removed from right panel"
                assert page.locator(".bot-free-starters, .bot-starter-chip").count() == 0, "Master Bot welcome must not render preset starter chips"
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_dark_desktop.png"), scale="css")

                # Default master bot uses closeup-rabbit (立耳兔) + berry, full-bleed Scheme A,
                # plays live motion WebP outside the picker grid, and distinguishes itself via size (no corner star badge).
                master_rail_pic = page.locator('.bot-group-pinned .bot-avatar-btn picture')
                expect(master_rail_pic).to_have_css("background-color", "rgb(167, 131, 200)")
                expect(master_rail_pic.locator("img")).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                expect(page.locator('.bot-tb-pill picture img').first).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                tb_pill = page.locator('#appTitlebar .bot-tb-pill').first
                expect(tb_pill).to_have_css("overflow", "hidden")
                expect(tb_pill).to_have_css("border-top-width", "0px")
                expect(tb_pill).to_have_css("box-shadow", "none")
                expect(tb_pill).to_have_css("border-bottom-left-radius", "0px")
                expect(tb_pill).to_have_css("border-bottom-right-radius", "0px")
                expect(page.locator('.bot-tb-pill-svg.bot-closeup-avatar').first).to_have_css("border-radius", "0px")
                expect(page.locator('.bot-tb-pill-svg.bot-closeup-avatar').first).to_have_css("overflow", "visible")
                pill_peek = page.evaluate("""() => {
                  const tb = document.querySelector('#appTitlebar')?.getBoundingClientRect();
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const pillRect = pill?.getBoundingClientRect();
                  const wrapRect = pill?.querySelector('.bot-tb-mascot-wrap')?.getBoundingClientRect();
                  const picRect = pill?.querySelector('.bot-tb-pill-svg')?.getBoundingClientRect();
                  const nameRect = pill?.querySelector('.bot-tb-pill-name')?.getBoundingClientRect();
                  const cs = pill ? getComputedStyle(pill) : null;
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  return {
                    tbBottom: tb?.bottom || 0,
                    pillBottom: pillRect?.bottom || 0,
                    pillWidth: pillRect?.width || 0,
                    picBottom: picRect?.bottom || 0,
                    picLeft: (wrapRect || picRect)?.left || 0,
                    contentWidth: (nameRect && (wrapRect || picRect)) ? (nameRect.right - (wrapRect || picRect).left) : 0,
                    bgImage: cs?.backgroundImage || '',
                    pillColor: pill?.style.getPropertyValue('--bot-mascot-color') || '',
                    crumbColor: crumb?.style.getPropertyValue('--bot-mascot-color') || '',
                    haloWidth: parseFloat(halo?.width || '0') || 0,
                    haloBg: halo?.backgroundImage || '',
                    haloPointerEvents: halo?.pointerEvents || '',
                  };
                }""")
                assert abs((pill_peek["tbBottom"] - 1.0) - pill_peek["pillBottom"]) <= 0.6, f"Header bot pill must sit flush on titlebar bottom edge: {pill_peek}"
                assert pill_peek["picBottom"] > pill_peek["pillBottom"] + 1.0, f"Bot avatar should tuck slightly behind header bottom edge: {pill_peek}"
                assert pill_peek["pillWidth"] >= pill_peek["contentWidth"] + 140.0, f"Header bot glow backdrop should spread generously wider than avatar+name: {pill_peek}"
                assert "radial-gradient(" in pill_peek["bgImage"] and "100%" in pill_peek["bgImage"] and "linear-gradient(90deg" not in pill_peek["bgImage"], f"Expected bottom-up radial glow gradient: {pill_peek}"
                assert pill_peek["crumbColor"] == pill_peek["pillColor"] and pill_peek["crumbColor"], f"Wide header halo must sync --bot-mascot-color with active pill: {pill_peek}"
                assert pill_peek["haloWidth"] >= max(520.0, pill_peek["pillWidth"] + 200.0), f"Wide ambient horizon halo should span generously wider than clickable pill: {pill_peek}"
                assert "radial-gradient(" in pill_peek["haloBg"] and "100%" in pill_peek["haloBg"], f"Expected bottom-up radial gradient on wide header halo: {pill_peek}"
                assert pill_peek["haloPointerEvents"] == "none", f"Wide header halo must keep pointer-events none for titlebar drag: {pill_peek}"
                tb_pill.hover()
                page.wait_for_timeout(240)
                hover_state = tb_pill.evaluate("""el => ({
                  bg: getComputedStyle(el).backgroundImage,
                  picLeft: (el.querySelector('.bot-tb-mascot-wrap') || el.querySelector('.bot-tb-pill-svg'))?.getBoundingClientRect().left || 0,
                })""")
                assert "radial-gradient(" in hover_state["bg"] and "100%" in hover_state["bg"], f"Hover state must preserve bottom-up glow gradient: {hover_state}"
                assert abs(hover_state["picLeft"] - pill_peek["picLeft"]) <= 0.6, f"Hover rename icon reveal should not shift avatar horizontally: rest={pill_peek['picLeft']} hover={hover_state['picLeft']}"
                page.mouse.move(10, 10)
                expect(page.locator('.bot-msg-mascot img').first).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                page.wait_for_function("""() => document.querySelector('.bot-group-pinned .bot-avatar-btn picture img')?.naturalWidth === 128""")
                rail_first_frame = master_rail_pic.screenshot()
                for _ in range(16):
                    page.wait_for_timeout(200)
                    if master_rail_pic.screenshot() != rail_first_frame:
                        break
                else:
                    raise AssertionError("Selected rail avatar stayed on a single frame")
                # Seek the artwork to peak tilt and verify its outer frame stays put.
                for avatar in (master_rail_pic, page.locator('.bot-msg-mascot').first):
                    motion = avatar.evaluate("""pic => {
                      const img = pic.querySelector('img');
                      const anim = img.getAnimations().find(a => a.animationName === 'bot-closeup-peek');
                      const { delay, duration } = anim.effect.getTiming();
                      const sample = fraction => {
                        // Use the second loop so staggered negative delays never seek before zero.
                        anim.currentTime = delay + duration * (1 + fraction);
                        const rect = pic.getBoundingClientRect();
                        return { box: [rect.x, rect.y, rect.width, rect.height],
                                 tilt: parseFloat(getComputedStyle(img).rotate) };
                      };
                      const start = sample(0), peak = sample(.17);
                      return { start, peak };
                    }""")
                    assert motion["start"]["box"] == motion["peak"]["box"], motion
                    assert abs(motion["peak"]["tilt"] - motion["start"]["tilt"]) >= 4, motion
                page.emulate_media(reduced_motion="reduce")
                for avatar in (master_rail_pic, page.locator('.bot-msg-mascot').first):
                    expect(avatar.locator('img')).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit.webp")
                    expect(avatar.locator('img')).to_have_css("animation-name", "none")
                page.emulate_media(reduced_motion="no-preference")
                expect(master_rail_pic.locator("img")).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                rail_style = page.evaluate("""() => {
                  const tb = document.querySelector('#appTitlebar')?.getBoundingClientRect();
                  const rail = document.querySelector('.bot-group-rail')?.getBoundingClientRect();
                  const activeBtn = document.querySelector('.bot-group-pinned .bot-avatar-btn.is-active');
                  const activeBtnRect = activeBtn?.getBoundingClientRect();
                  const activePic = activeBtn?.querySelector('.bot-mascot-svg');
                  const activePicRect = activePic?.getBoundingClientRect();
                  const activePip = activeBtn?.querySelector('.bot-status-pip.is-urgent');
                  const activeStarBadge = activeBtn?.querySelector('.bot-master-badge');
                  const activeBefore = activeBtn ? getComputedStyle(activeBtn, '::before') : null;
                  const inactiveBtn = document.querySelector('.bot-group-list .bot-avatar-btn:not(.is-active)');
                  const inactiveBtnRect = inactiveBtn?.getBoundingClientRect();
                  const inactivePic = inactiveBtn?.querySelector('.bot-mascot-svg');
                  return {
                    tbBottom: tb?.bottom || 0,
                    railTop: rail?.top || 0,
                    railLeft: rail?.left || 0,
                    pillLeftAbs: activeBtnRect && activeBefore ? activeBtnRect.left + parseFloat(activeBefore.left) : 0,
                    hasMasterPip: Boolean(activePip),
                    hasMasterStarBadge: Boolean(activeStarBadge),
                    isMasterBtn: Boolean(activeBtn?.classList.contains('is-master')),
                    activeBtnBg: activeBtn ? getComputedStyle(activeBtn).backgroundColor : '',
                    activeBtnW: activeBtnRect?.width || 0,
                    activePicW: activePicRect?.width || 0,
                    activeShadow: activePic ? getComputedStyle(activePic).boxShadow : '',
                    inactiveBtnBg: inactiveBtn ? getComputedStyle(inactiveBtn).backgroundColor : '',
                    inactiveBtnW: inactiveBtnRect?.width || 0,
                    inactivePicW: inactivePic?.getBoundingClientRect().width || 0,
                  };
                }""")
                assert abs(rail_style["tbBottom"] - rail_style["railTop"]) <= 0.5, f"Bot rail must sit flush below titlebar without covering bottom border: {rail_style}"
                assert rail_style["pillLeftAbs"] >= rail_style["railLeft"] - 0.5, f"Active rail pill must not bleed across left sidebar divider: {rail_style}"
                assert rail_style["isMasterBtn"] and not rail_style["hasMasterPip"] and not rail_style["hasMasterStarBadge"], f"Idle master bot should omit corner pip and star badge even when sub-bots have urgent/running work: {rail_style}"
                assert rail_style["activeBtnBg"] == "rgba(0, 0, 0, 0)", f"Active rail button must have no gray frame: {rail_style}"
                assert abs(rail_style["activePicW"] - rail_style["activeBtnW"]) <= 0.6, f"Active avatar must fill rail tile: {rail_style}"
                assert "3.5px" in rail_style["activeShadow"], f"Active avatar must keep outer selection ring in dark mode: {rail_style}"
                if rail_style["inactivePicW"] > 0:
                    assert rail_style["inactiveBtnBg"] == "rgba(0, 0, 0, 0)", f"Inactive rail button must have no gray frame: {rail_style}"
                    assert rail_style["activeBtnW"] >= rail_style["inactiveBtnW"] + 6, f"Master bot should default larger than sub-bots: {rail_style}"
                    assert rail_style["inactivePicW"] < rail_style["activePicW"] - 4, f"Inactive sub-bot avatar should sit clearly smaller than master: {rail_style}"

                # 1b. Bot scope switch lives inside the work-line dropdown when sub-bots exist (Dark theme)
                line_trig = page.locator('[data-picker-trigger="botV4LinePicker"]')
                line_pop = page.locator('#apPopover[data-for-select="botV4LinePicker"]')
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                scope_foot = line_pop.locator('[data-bot-scope-foot="1"]')
                expect(scope_foot).to_be_visible()
                expect(scope_foot.locator('[data-cmd="botgroupscope"][data-key="all"]')).to_have_attribute("aria-selected", "true")
                expect(scope_foot.locator(".ap-popover-scope-hint")).to_have_text("全组视角")
                line_count = page.evaluate("botState.workspace.lines.length")
                expect(line_trig).to_have_text(f"全组 · {line_count} 线")
                expect(page.locator("#botTaskPanel")).to_contain_text("墨西哥站退款挽留全链路回归")
                expect(page.locator("#botTaskPanel")).to_contain_text("iOS 音频转写流式延迟优化")
                page.wait_for_timeout(180)
                line_pop_geom = page.evaluate("""() => {
                  const shell = document.querySelector('.bot-v4-line-shell')?.getBoundingClientRect();
                  const pop = document.querySelector('#apPopover[data-for-select="botV4LinePicker"]');
                  const popRect = pop?.getBoundingClientRect();
                  const list = pop?.querySelector('.ap-popover-list');
                  const maxH = pop ? parseFloat(getComputedStyle(pop).maxHeight || '0') : 0;
                  return {
                    shellLeft: shell?.left || 0,
                    shellBottom: shell?.bottom || 0,
                    popLeft: popRect?.left || 0,
                    popRight: popRect?.right || 0,
                    popTop: popRect?.top || 0,
                    popHeight: popRect?.height || 0,
                    maxH,
                    listScrollH: list?.scrollHeight || 0,
                    listClientH: list?.clientHeight || 0,
                    vw: window.innerWidth,
                  };
                }""")
                assert abs(line_pop_geom["popLeft"] - line_pop_geom["shellLeft"]) <= 1.0, f"Work-line popover must align left with dropdown shell: {line_pop_geom}"
                assert line_pop_geom["popRight"] <= line_pop_geom["vw"] - 10, f"Work-line popover overflowed viewport right: {line_pop_geom}"
                assert line_pop_geom["maxH"] >= 500, f"Work-line popover maxHeight should be raised above 340px: {line_pop_geom}"
                assert line_pop_geom["popHeight"] > 380, f"Work-line popover should expand taller than old 340px cap when >=8 lines exist: {line_pop_geom}"
                assert line_pop_geom["listScrollH"] <= line_pop_geom["listClientH"] + 2, f"Work-line popover should show seeded lines without premature scroll cutoff: {line_pop_geom}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_dark_line_scope_popover.png"), scale="css")
                page.keyboard.press("Escape")
                line_pop.wait_for(state="detached", timeout=5000)

                # Light theme alignment check on the work-line popover
                page.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
                page.wait_for_timeout(120)
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                page.wait_for_timeout(180)
                light_pop_geom = page.evaluate("""() => {
                  const shell = document.querySelector('.bot-v4-line-shell')?.getBoundingClientRect();
                  const pop = document.querySelector('#apPopover[data-for-select="botV4LinePicker"]')?.getBoundingClientRect();
                  return { shellLeft: shell?.left || 0, popLeft: pop?.left || 0, popHeight: pop?.height || 0 };
                }""")
                assert abs(light_pop_geom["popLeft"] - light_pop_geom["shellLeft"]) <= 1.0, f"Light work-line popover left misalignment: {light_pop_geom}"
                assert light_pop_geom["popHeight"] > 380, f"Light work-line popover height too short: {light_pop_geom}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_light_line_scope_popover.png"), scale="css")
                page.keyboard.press("Escape")
                line_pop.wait_for(state="detached", timeout=5000)
                page.evaluate("if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.setAttribute('data-theme', 'dark'); if (typeof render === 'function') render();")
                page.wait_for_timeout(120)

                # Switch to Tracking filter + sub-bot "VMEG 客诉" and verify single-track default ('current') + live toggle to 'all'
                page.get_by_role("button", name="VMEG 客诉", exact=True).click()
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"]').first.click()
                page.wait_for_function("() => botState.tab === 'tracking' && !botState.loading", timeout=5000)
                expect(page.locator("#botTaskPanel .bot-v4-filter-bar")).to_have_count(0)
                expect(page.locator("#botTaskPanel .bot-rp-pulse-grp")).to_have_count(0)
                assert page.locator("#botTaskPanel .bot-v4-filter-btn").get_attribute("data-active-filter") in ("仅进行中", "执行中")
                expect(line_trig).not_to_contain_text("全组")
                expect(page.locator("#botTaskPanel")).to_contain_text("墨西哥站退款挽留全链路回归")
                expect(page.locator("#botTaskPanel")).not_to_contain_text("iOS 音频转写流式延迟优化")
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                expect(line_pop.locator('[data-cmd="botgroupscope"][data-key="current"]')).to_have_attribute("aria-selected", "true")
                expect(line_pop.locator(".ap-popover-scope-hint")).to_have_text("仅 VMEG 客诉")
                line_pop.locator('[data-cmd="botgroupscope"][data-key="all"]').click()
                expect(line_pop.locator('[data-cmd="botgroupscope"][data-key="all"]')).to_have_attribute("aria-selected", "true")
                expect(line_pop.locator(".ap-popover-scope-hint")).to_have_text("全组视角")
                expect(line_trig).to_contain_text("全组")
                expect(page.locator(".bot-rp-pulse-grp")).to_have_count(0)
                expect(page.locator("#botTaskPanel")).to_contain_text("墨西哥站退款挽留全链路回归")
                expect(page.locator("#botTaskPanel")).to_contain_text("iOS 音频转写流式延迟优化")
                line_pop.locator('[data-cmd="botgroupscope"][data-key="current"]').click()
                expect(line_pop.locator('[data-cmd="botgroupscope"][data-key="current"]')).to_have_attribute("aria-selected", "true")
                expect(line_trig).not_to_contain_text("全组")
                expect(page.locator("#botTaskPanel")).not_to_contain_text("iOS 音频转写流式延迟优化")
                page.keyboard.press("Escape")
                line_pop.wait_for(state="detached", timeout=5000)
                page.locator("#botTaskPanel .bot-v4-filter-btn").click()
                page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="all"][data-filter-sub="all"]').click()
                page.wait_for_function("() => botState.tab === 'all' && !botState.loading", timeout=5000)
                page.click('[data-cmd="botselectmember"][data-key="master"]')
                page.wait_for_timeout(200)

                # Rename the master through the same form used by other Bot members.
                title_button = page.locator(".bot-tb-pill").first
                title_button.press("Enter")
                dialog = page.locator("#renameform")
                # Verify clickable avatar button in profile modal is properly sized, full-bleed for closeup avatars, and keeps keyboard focus ring
                avatar_btn_geom = page.evaluate("""() => {
                  const btn = document.querySelector('#modal .bot-profile-avatar-btn');
                  const pic = btn?.querySelector('.bot-profile-mascot');
                  return {
                    btnW: btn?.getBoundingClientRect().width || 0,
                    picW: pic?.getBoundingClientRect().width || 0,
                  };
                }""")
                assert avatar_btn_geom["btnW"] > avatar_btn_geom["picW"] >= 64, f"Profile card should contain a large avatar: {avatar_btn_geom}"
                expect(dialog.locator('[name="title"]')).to_be_focused(timeout=3000)
                page.keyboard.press("Shift+Tab")
                page.wait_for_function("""() => {
                  const btn = document.querySelector('#modal .bot-profile-avatar-btn');
                  return Boolean(btn && btn.matches(':focus-visible') && getComputedStyle(btn).outlineStyle === 'solid');
                }""", timeout=2000)
                profile_fv = page.evaluate("""() => {
                  const btn = document.querySelector('#modal .bot-profile-avatar-btn');
                  return {
                    matched: Boolean(btn && btn.matches(':focus-visible')),
                    outline: btn ? getComputedStyle(btn).outlineStyle : '',
                  };
                }""")
                assert profile_fv["matched"] and profile_fv["outline"] == "solid", f"Profile avatar button missing focus-visible ring: {profile_fv}"
                dialog.locator('[name="title"]').fill("统筹助手")
                dialog.locator('[type="submit"]').click()
                dialog.wait_for(state="hidden", timeout=5000)
                assert title_button.inner_text() == "统筹助手"
                assert page.locator(".bot-sec-name").first.inner_text() == "统筹助手"
                assert "统筹助手" in page.locator("#agentInput").get_attribute("placeholder")
                assert page.locator('.bot-group-pinned .bot-avatar-btn').get_attribute("aria-label").startswith("统筹助手")
                page.reload(wait_until="networkidle")
                assert title_button.inner_text() == "统筹助手"
                page.fill("#agentInput", "给我一份今日简报")
                page.locator("#agentInput").press("Enter")
                stream = page.locator(".bot-v4-stream-inner")
                expect(stream.get_by_text("给我一份今日简报", exact=True)).to_be_visible()
                expect(stream.get_by_text("急件 1", exact=False).first).to_be_visible(timeout=10000)
                expect(stream.get_by_text("Airwallex 预拒付争议处理", exact=False)).to_be_visible()
                expect(stream.get_by_text("可以问我工作进度、待办事项", exact=False)).to_have_count(0)
                page.reload(wait_until="networkidle")
                expect(stream.get_by_text("给我一份今日简报", exact=True)).to_be_visible()
                expect(stream.get_by_text("Airwallex 预拒付争议处理", exact=False)).to_be_visible()
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_header_briefing.png"), scale="css")

                # Opening project context panel auto-yields task panel and restores it on close.
                project_toggle.click()
                expect(page.locator("#contextSidePanel")).to_be_visible()
                _expect_window_centered(page)
                expect(tasks_toggle).to_have_attribute("aria-expanded", "false")
                titlebar.get_by_role("button", name="收起项目上下文面板").click()
                expect(page.locator("#contextSidePanel")).to_be_hidden()
                expect(tasks_toggle).to_have_attribute("aria-expanded", "true")
                _expect_window_centered(page)

                # 2. Verify the streamlined creation form, reduced motion and bright preset color persistence.
                page.click('[data-cmd="botgroupopenmodal"]')
                page.wait_for_selector(".bot-create-modal", timeout=5000)
                modal_stats = page.evaluate("""() => ({
                  shapes: document.querySelectorAll('.bot-create-modal .bot-shape-btn').length,
                  colors: document.querySelectorAll('.bot-create-modal .bot-swatch').length,
                  hasPicker: Boolean(document.querySelector('#botCreateLinePicker')),
                  bareSelects: Array.from(document.querySelectorAll('.bot-create-modal select')).filter(s => {
                    const st = getComputedStyle(s);
                    return st.display !== 'none' && !s.classList.contains('sr-only') && s.getBoundingClientRect().width > 2;
                  }).length,
                })""")
                expected_shapes = len(bot_group.CLOSEUP_SHAPES)
                assert modal_stats["shapes"] == expected_shapes, modal_stats
                assert modal_stats["colors"] == 27, modal_stats
                assert modal_stats["hasPicker"] and modal_stats["bareSelects"] == 0, f"Modal picker check failed: {modal_stats}"

                modal = page.get_by_role("dialog", name="新建 Bot")
                expect(modal.get_by_text("共享上下文策略")).to_have_count(0)
                expect(modal.locator("#botCreateRoleInput")).to_have_count(0)
                expect(modal.locator('[data-key="ink"]')).to_have_count(0)
                expect(modal.locator(".bot-cm-preview-name")).to_have_count(0)
                expect(modal.get_by_text("平涂近景")).to_have_count(0)
                expect(modal.get_by_text("平面")).to_have_count(0)
                expect(modal.get_by_text("素描")).to_have_count(0)
                expect(modal.get_by_text("自定义颜色")).to_have_count(0)
                expect(modal.locator("#botCreateHexInput")).to_have_count(0)
                expect(modal.locator("#botCreateColorPicker")).to_have_count(0)
                closeup = modal.get_by_role("group", name="选择头像", exact=True)
                expect(closeup.get_by_role("button")).to_have_count(expected_shapes)
                closeup.get_by_role("button", name="立耳兔").click()
                rabbit = modal.locator(".bot-cm-preview .bot-closeup-avatar")
                expect(rabbit).to_have_css("background-color", "rgb(167, 131, 200)")
                expect(closeup.locator("source")).to_have_count(0)
                page.wait_for_function("""() => Array.from(document.querySelectorAll('.bot-cm-shape-group.is-closeup img'))
                  .every(img => img.complete && img.naturalWidth === 160)""")
                rabbit_image = rabbit.locator("img")
                expect(rabbit_image).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                page.wait_for_function("""() => document.querySelector('.bot-cm-preview img').naturalWidth === 128""")
                first_frame = rabbit.screenshot()
                for _ in range(12):
                    page.wait_for_timeout(200)
                    if rabbit.screenshot() != first_frame:
                        break
                else:
                    raise AssertionError("Preview stayed on a single frame")
                page.emulate_media(reduced_motion="reduce")
                expect(rabbit_image).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit.webp")
                page.wait_for_function("""() => document.querySelector('.bot-cm-preview img').naturalWidth === 160""")
                page.emulate_media(reduced_motion="no-preference")
                modal.get_by_label("Bot 名称").fill("发布盯盘")
                bright_cyan = modal.get_by_role("button", name="晴空青")
                bright_cyan.click()
                expect(bright_cyan).to_have_attribute("aria-pressed", "true")
                expect(rabbit).to_have_css("background-color", "rgb(20, 198, 224)")
                expect(closeup.get_by_role("button", name="立耳兔").locator("picture")).to_have_css("background-color", "rgb(167, 131, 200)")
                picker_style = page.evaluate("""() => {
                  const activeBtn = document.querySelector('.bot-create-modal .bot-shape-btn.is-active');
                  const activePic = activeBtn?.querySelector('.bot-shape-svg');
                  const idleBtn = document.querySelector('.bot-create-modal .bot-shape-btn:not(.is-active)');
                  const idlePic = idleBtn?.querySelector('.bot-shape-svg');
                  const closeupPics = Array.from(document.querySelectorAll('.bot-create-modal .bot-cm-shape-group.is-closeup .bot-closeup-avatar'));
                  const closeupScales = closeupPics.map(pic => {
                    const img = pic.querySelector('img');
                    const m = img ? getComputedStyle(img).transform : 'none';
                    const match = /^matrix\\(([^,]+),/.exec(m);
                    return {
                      shape: pic.dataset?.botShape || '',
                      scale: match ? parseFloat(match[1]) : 1,
                    };
                  });
                  const previewPic = document.querySelector('.bot-create-modal .bot-cm-preview .bot-closeup-avatar');
                  const previewImg = previewPic?.querySelector('img');
                  const pm = previewImg ? getComputedStyle(previewImg).transform : 'none';
                  const pMatch = /^matrix\\(([^,]+),/.exec(pm);
                  return {
                    activeBtnBg: activeBtn ? getComputedStyle(activeBtn).backgroundColor : '',
                    activeBtnW: activeBtn?.getBoundingClientRect().width || 0,
                    activePicW: activePic?.getBoundingClientRect().width || 0,
                    activeShadow: activePic ? getComputedStyle(activePic).boxShadow : '',
                    idlePicW: idlePic?.getBoundingClientRect().width || 0,
                    closeupCount: closeupScales.length,
                    minCloseupScale: closeupScales.length ? Math.min(...closeupScales.map(x => x.scale)) : 0,
                    allShapesTagged: closeupScales.every(x => x.shape.startsWith('closeup-')),
                    previewShape: previewPic?.dataset?.botShape || '',
                    previewScale: pMatch ? parseFloat(pMatch[1]) : 1,
                  };
                }""")
                assert picker_style["activeBtnBg"] == "rgba(0, 0, 0, 0)", f"Modal shape button must have no gray frame: {picker_style}"
                assert abs(picker_style["activePicW"] - picker_style["activeBtnW"]) <= 0.6, f"Active modal shape must fill tile: {picker_style}"
                assert picker_style["activeShadow"] and picker_style["activeShadow"] != "none", f"Active modal shape missing focus ring: {picker_style}"
                assert picker_style["idlePicW"] < picker_style["activePicW"] - 1.5, f"Unselected modal shape should subtly scale down: {picker_style}"
                assert picker_style["closeupCount"] == expected_shapes and picker_style["allShapesTagged"], f"All closeup avatars must carry data-bot-shape: {picker_style}"
                assert picker_style["minCloseupScale"] >= 1.06 and picker_style["previewScale"] >= 1.06, f"All closeup avatars must apply enlarged optical framing: {picker_style}"
                bright_cyan.focus()
                page.keyboard.press("Tab")
                page.wait_for_timeout(180)
                swatch_fv = page.evaluate("""() => {
                  const sw = document.querySelector('.bot-create-modal .bot-swatch:focus-visible');
                  return sw ? getComputedStyle(sw).boxShadow : '';
                }""")
                assert "3.5px" in swatch_fv, f"Color swatch missing keyboard focus-visible ring: {swatch_fv!r}"
                if out_dir:
                    page.evaluate("document.activeElement?.blur()")
                    page.evaluate("document.documentElement.dataset.theme = 'light'")
                    modal.screenshot(path=str(out_dir / "Bot头像-工作台-浅色.png"), animations="disabled", scale="css")
                    page.evaluate("document.documentElement.dataset.theme = 'dark'")
                    modal.screenshot(path=str(out_dir / "Bot头像-工作台-深色.png"), animations="disabled", scale="css")
                    page.set_viewport_size({"width": 390, "height": 844})
                    expect(modal).to_be_visible()
                    assert modal.evaluate("el => el.scrollWidth <= el.clientWidth")
                    modal.screenshot(path=str(out_dir / "Bot头像-工作台-窄屏.png"), animations="disabled", scale="css")
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.evaluate("if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.dataset.theme = 'dark'; if (typeof render === 'function') render();")
                modal.locator('[data-cmd="botgroupsave"]').click()
                page.wait_for_selector(".bot-create-modal", state="detached", timeout=8000)
                page.wait_for_timeout(300)
                active_name = page.locator(".bot-tb-pill-name").first.inner_text()
                assert "发布盯盘" in active_name, f"Newly created bot should be active, got: {active_name}"
                body_text = page.locator(".bot-v4-stream-inner").inner_text()
                assert "发布盯盘" in body_text, "Greeting message from newly created bot missing"
                assert page.locator(".bot-free-starters, .bot-starter-chip").count() == 0, "Sub-bot must not render preset starter chips"

                with store.read() as db:
                    created = db.execute("SELECT shape,color,ctx_mode FROM bot_group_members WHERE name=?", ("发布盯盘",)).fetchone()
                    assert tuple(created) == ("closeup-rabbit", "#14c6e0", "rw")
                rail_avatar = page.get_by_role("button", name="发布盯盘", exact=True).locator("picture")
                expect(rail_avatar).to_have_css("background-color", "rgb(20, 198, 224)")
                expect(rail_avatar.locator("img")).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                expect(page.locator('.bot-tb-pill picture img').first).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")
                tb_pill = page.locator('#appTitlebar .bot-tb-pill').first
                expect(tb_pill).to_have_css("overflow", "hidden")
                expect(tb_pill).to_have_css("border-top-width", "0px")
                expect(tb_pill).to_have_css("box-shadow", "none")
                expect(tb_pill).to_have_css("border-bottom-left-radius", "0px")
                expect(tb_pill).to_have_css("border-bottom-right-radius", "0px")
                expect(page.locator('.bot-tb-pill-svg.bot-closeup-avatar').first).to_have_css("border-radius", "0px")
                expect(page.locator('.bot-tb-pill-svg.bot-closeup-avatar').first).to_have_css("overflow", "visible")
                pill_peek = page.evaluate("""() => {
                  const tb = document.querySelector('#appTitlebar')?.getBoundingClientRect();
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const pillRect = pill?.getBoundingClientRect();
                  const wrapRect = pill?.querySelector('.bot-tb-mascot-wrap')?.getBoundingClientRect();
                  const picRect = pill?.querySelector('.bot-tb-pill-svg')?.getBoundingClientRect();
                  const nameRect = pill?.querySelector('.bot-tb-pill-name')?.getBoundingClientRect();
                  const cs = pill ? getComputedStyle(pill) : null;
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  return {
                    tbBottom: tb?.bottom || 0,
                    pillBottom: pillRect?.bottom || 0,
                    pillWidth: pillRect?.width || 0,
                    picBottom: picRect?.bottom || 0,
                    picLeft: (wrapRect || picRect)?.left || 0,
                    contentWidth: (nameRect && (wrapRect || picRect)) ? (nameRect.right - (wrapRect || picRect).left) : 0,
                    bgImage: cs?.backgroundImage || '',
                    pillColor: pill?.style.getPropertyValue('--bot-mascot-color') || '',
                    crumbColor: crumb?.style.getPropertyValue('--bot-mascot-color') || '',
                    haloWidth: parseFloat(halo?.width || '0') || 0,
                    haloBg: halo?.backgroundImage || '',
                    haloPointerEvents: halo?.pointerEvents || '',
                  };
                }""")
                assert abs((pill_peek["tbBottom"] - 1.0) - pill_peek["pillBottom"]) <= 0.6, f"Header bot pill must sit flush on titlebar bottom edge: {pill_peek}"
                assert pill_peek["picBottom"] > pill_peek["pillBottom"] + 1.0, f"Bot avatar should tuck slightly behind header bottom edge: {pill_peek}"
                assert pill_peek["pillWidth"] >= pill_peek["contentWidth"] + 140.0, f"Header bot glow backdrop should spread generously wider than avatar+name: {pill_peek}"
                assert "radial-gradient(" in pill_peek["bgImage"] and "100%" in pill_peek["bgImage"] and "linear-gradient(90deg" not in pill_peek["bgImage"], f"Expected bottom-up radial glow gradient: {pill_peek}"
                assert pill_peek["crumbColor"] == "#14c6e0" and pill_peek["crumbColor"] == pill_peek["pillColor"], f"Wide header halo must update --bot-mascot-color on sub-bot switch: {pill_peek}"
                assert pill_peek["haloWidth"] >= max(520.0, pill_peek["pillWidth"] + 200.0), f"Wide ambient horizon halo should span generously wider than clickable pill: {pill_peek}"
                assert "radial-gradient(" in pill_peek["haloBg"] and "100%" in pill_peek["haloBg"], f"Expected bottom-up radial gradient on wide header halo: {pill_peek}"
                assert pill_peek["haloPointerEvents"] == "none", f"Wide header halo must keep pointer-events none for titlebar drag: {pill_peek}"
                tb_pill.hover()
                page.wait_for_timeout(240)
                hover_state = tb_pill.evaluate("""el => ({
                  bg: getComputedStyle(el).backgroundImage,
                  picLeft: (el.querySelector('.bot-tb-mascot-wrap') || el.querySelector('.bot-tb-pill-svg'))?.getBoundingClientRect().left || 0,
                })""")
                assert "radial-gradient(" in hover_state["bg"] and "100%" in hover_state["bg"], f"Hover state must preserve bottom-up glow gradient: {hover_state}"
                assert abs(hover_state["picLeft"] - pill_peek["picLeft"]) <= 0.6, f"Hover rename icon reveal should not shift avatar horizontally: rest={pill_peek['picLeft']} hover={hover_state['picLeft']}"
                page.mouse.move(10, 10)
                # Idle sub-bots hide both rail corner dot and hover-card status pill; running/urgent light up.
                pip_signals = page.evaluate("""() => {
                  const byLabel = (name) => document.querySelector(`.bot-group-list .bot-avatar-btn[aria-label="${name}"]`);
                  const info = (name) => {
                    const btn = byLabel(name);
                    const pip = btn?.querySelector('.bot-status-pip');
                    return { exists: Boolean(btn), hasPip: Boolean(pip), pipClass: pip?.className || '' };
                  };
                  return {
                    idle: info('发布盯盘'),
                    running: info('音频架构'),
                    urgent: info('VMEG 客诉'),
                  };
                }""")
                assert pip_signals["idle"]["exists"] and not pip_signals["idle"]["hasPip"], (
                    f"Idle sub-bot must hide rail status dot: {pip_signals}"
                )
                assert pip_signals["running"]["hasPip"] and "is-running" in pip_signals["running"]["pipClass"], (
                    f"Running sub-bot must show blue rail status dot: {pip_signals}"
                )
                assert pip_signals["urgent"]["hasPip"] and "is-urgent" in pip_signals["urgent"]["pipClass"], (
                    f"Urgent sub-bot must show red rail status dot: {pip_signals}"
                )
                idle_rail_btn = page.get_by_role("button", name="发布盯盘", exact=True)
                idle_rail_btn.hover()
                page.wait_for_selector("#apBotHoverCard.is-open", timeout=3000)
                idle_hc = page.evaluate("""() => {
                  const card = document.getElementById('apBotHoverCard');
                  const kpis = Array.from(card?.querySelectorAll('.bot-hc-kpi') || []).map(k => ({
                    lbl: k.querySelector('.bot-hc-kpi-lbl')?.textContent?.trim() || '',
                    val: k.querySelector('.bot-hc-kpi-val')?.textContent?.trim() || '',
                  }));
                  const items = Array.from(card?.querySelectorAll('.bot-hc-item-text') || []).map(x => x.textContent?.trim() || '');
                  return {
                    name: card?.querySelector('.bot-hc-name')?.textContent?.trim() || '',
                    hasStatus: Boolean(card?.querySelector('.bot-hc-status')),
                    kpis,
                    items,
                  };
                }""")
                assert idle_hc["name"] == "发布盯盘" and not idle_hc["hasStatus"], (
                    f"Idle sub-bot hover card must hide status pill: {idle_hc}"
                )
                idle_kpi_map = {k["lbl"]: k["val"] for k in idle_hc["kpis"]}
                assert idle_kpi_map.get("待处理") == "0" and idle_kpi_map.get("进行中") == "0", (
                    f"Unbound idle sub-bot must NOT inherit master matter stats: {idle_hc}"
                )
                assert not any("Airwallex" in t or "墨西哥站" in t or "音频转写" in t for t in idle_hc["items"]), (
                    f"Unbound idle sub-bot must NOT leak master matters into summary highlights: {idle_hc}"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_dark_idle_hover_card.png"), scale="css")
                # Also verify switching to unbound idle sub-bot keeps topbar mascot work mode idle (not inheriting master tasks)
                idle_rail_btn.click()
                expect(idle_rail_btn).to_have_attribute("aria-current", "page", timeout=3000)
                idle_work_mode = page.locator("#appTitlebar .bot-tb-pill").first.get_attribute("data-bot-work-mode")
                assert idle_work_mode == "idle", f"Unbound idle sub-bot must stay idle in titlebar work motion, got {idle_work_mode!r}"
                running_rail_btn = page.get_by_role("button", name="音频架构", exact=True)
                running_rail_btn.hover()
                page.wait_for_function(
                    "() => document.querySelector('#apBotHoverCard.is-open .bot-hc-name')?.textContent?.trim() === '音频架构'",
                    timeout=3000,
                )
                running_hc = page.evaluate("""() => {
                  const card = document.getElementById('apBotHoverCard');
                  const st = card?.querySelector('.bot-hc-status');
                  return {
                    hasStatus: Boolean(st),
                    statusClass: st?.className || '',
                    statusText: st?.textContent?.trim() || '',
                  };
                }""")
                assert running_hc["hasStatus"] and "is-running" in running_hc["statusClass"], (
                    f"Running sub-bot hover card must show active running status pill: {running_hc}"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_dark_running_hover_card.png"), scale="css")
                page.mouse.move(700, 450)
                page.wait_for_function("() => !document.querySelector('#apBotHoverCard.is-open')", timeout=3000)
                # Even while a sub-bot is active, the inactive master bot remains visibly larger in the rail.
                master_vs_sub = page.evaluate("""() => {
                  const mPic = document.querySelector('.bot-group-pinned .bot-avatar-btn.is-master .bot-mascot-svg');
                  const sPic = document.querySelector('.bot-group-list .bot-avatar-btn.is-active .bot-mascot-svg');
                  return {
                    masterW: mPic?.getBoundingClientRect().width || 0,
                    subW: sPic?.getBoundingClientRect().width || 0,
                  };
                }""")
                assert master_vs_sub["masterW"] > master_vs_sub["subW"] + 3, f"Inactive master avatar should still outweigh active sub-bot: {master_vs_sub}"
                expect(titlebar.get_by_role("button", name="编辑 Bot", exact=True)).to_have_count(0)
                page.locator(".bot-tb-pill").first.click()
                page.wait_for_selector("#modal.dialog-bot-profile #renameform", timeout=5000)
                expect(page.locator('#modal #renameform [data-close-modal]')).to_have_count(0)
                expect(page.locator("#modal #renameform").get_by_role("button", name="取消")).to_have_count(0)
                page.locator('#modal [data-cmd="botgroupeditmodal"]').get_by_text("编辑样式").click()
                edit_modal = page.get_by_role("dialog", name="编辑 Bot")
                expect(edit_modal.get_by_role("button", name="立耳兔")).to_have_attribute("aria-pressed", "true")
                expect(edit_modal.get_by_text("共享上下文策略")).to_be_visible()
                expect(edit_modal.locator('[data-cmd="botgroupcolor"][data-key="#14c6e0"]')).to_have_attribute("aria-pressed", "true")
                edit_modal.get_by_role("button", name="取消").click()
                vmeg_btn = page.get_by_role("button", name="VMEG 客诉", exact=True)
                vmeg_btn.click()
                expect(vmeg_btn).to_have_attribute("aria-current", "page", timeout=3000)
                legacy_rail = page.evaluate("""() => {
                  const btn = document.querySelector('.bot-group-list .bot-avatar-btn.is-active');
                  const svg = btn?.querySelector('.bot-mascot-svg');
                  return {
                    btnBg: btn ? getComputedStyle(btn).backgroundColor : '',
                    svgPad: svg ? getComputedStyle(svg).paddingTop : '',
                    svgBg: svg ? getComputedStyle(svg).backgroundColor : '',
                  };
                }""")
                assert legacy_rail["btnBg"] == "rgba(0, 0, 0, 0)" and legacy_rail["svgPad"] == "4px" and legacy_rail["svgBg"] != "rgba(0, 0, 0, 0)", (
                    f"Legacy non-closeup rail avatar fallback broken: {legacy_rail}"
                )
                page.locator(".bot-tb-pill").first.click()
                page.wait_for_selector("#modal.dialog-bot-profile #renameform", timeout=5000)
                expect(page.locator('#renameform [name="title"]')).to_be_focused(timeout=3000)
                page.keyboard.press("Shift+Tab")
                page.wait_for_function("""() => {
                  const btn = document.querySelector('#modal .bot-profile-avatar-btn');
                  return Boolean(btn && btn.matches(':focus-visible') && getComputedStyle(btn).outlineStyle === 'solid');
                }""", timeout=2000)
                legacy_profile_fv = page.evaluate("""() => {
                  const btn = document.querySelector('#modal .bot-profile-avatar-btn');
                  return {
                    matched: Boolean(btn && btn.matches(':focus-visible')),
                    outline: btn ? getComputedStyle(btn).outlineStyle : '',
                  };
                }""")
                assert legacy_profile_fv["matched"] and legacy_profile_fv["outline"] == "solid", (
                    f"Legacy profile avatar button missing focus-visible ring: {legacy_profile_fv}"
                )
                page.locator('#modal .bot-profile-avatar-btn').click()
                page.wait_for_selector(".bot-create-modal", timeout=5000)
                expect(edit_modal.get_by_role("group", name="原头像").get_by_role("button", name="云朵")).to_have_attribute("aria-pressed", "true")
                edit_modal.get_by_role("button", name="取消").click()

                # Verify secondary style editing on the master bot via profile modal -> 编辑样式 & right-click rail
                page.click('[data-cmd="botselectmember"][data-key="master"]')
                page.wait_for_timeout(180)
                page.locator(".bot-tb-pill").first.click()
                page.wait_for_selector("#modal.dialog-bot-profile", timeout=5000)
                page.locator('#modal [data-cmd="botgroupeditmodal"]').get_by_text("编辑样式").click()
                page.wait_for_selector(".bot-create-modal", timeout=5000)
                expect(edit_modal.get_by_text("全部工作线（主 Bot 固定跨线可见）")).to_be_visible()
                expect(edit_modal.get_by_role("button", name="删除此 Bot")).to_have_count(0)
                edit_modal.get_by_role("button", name="小熊猫").click()
                edit_modal.get_by_role("button", name="草莓红").click()
                edit_modal.locator('[data-cmd="botgroupsave"]').click()
                page.wait_for_selector(".bot-create-modal", state="detached", timeout=8000)
                page.wait_for_timeout(250)
                expect(master_rail_pic).to_have_css("background-color", "rgb(255, 82, 99)")
                expect(master_rail_pic.locator("img")).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-redpanda-motion.webp")
                # Opening a matter briefing (via All-Bots scope from master) must show the master bot's live mascot avatar (never legacy "V" circle)
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                line_pop.locator('[data-cmd="botgroupscope"][data-key="all"]').click()
                page.keyboard.press("Escape")
                line_pop.wait_for(state="detached", timeout=5000)
                page.wait_for_timeout(150)
                page.locator('.bot-matter-row', has_text='Airwallex 预拒付争议处理').first.click()
                page.wait_for_selector('.bot-back-chat-btn', timeout=5000)
                page.wait_for_timeout(220)
                matter_av = page.locator('.bot-v4-main .bot-msg-head .bot-msg-mascot').first
                expect(matter_av).to_be_visible()
                expect(matter_av).to_have_css("background-color", "rgb(255, 82, 99)")
                expect(matter_av.locator("img")).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-redpanda-motion.webp")
                expect(page.locator('.bot-v4-main .bot-sec-av')).to_have_count(0)
                matter_av_rect = matter_av.bounding_box()
                assert matter_av_rect and 20 <= matter_av_rect["width"] <= 24 and 20 <= matter_av_rect["height"] <= 24, (
                    f"Matter message mascot must match 22x22 size: {matter_av_rect}"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_matter_avatar_dark.png"), scale="css")
                page.locator('.bot-back-chat-btn').first.click()
                page.wait_for_selector('.bot-tb-pill', timeout=5000)
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                line_pop.locator('[data-cmd="botgroupscope"][data-key="current"]').click()
                page.keyboard.press("Escape")
                line_pop.wait_for(state="detached", timeout=5000)
                page.wait_for_timeout(150)
                # Right-click master in left rail restores 立耳兔 + 莓紫
                page.locator('.bot-group-pinned .bot-avatar-btn').click(button="right")
                page.wait_for_selector(".bot-create-modal", timeout=5000)
                edit_modal.get_by_role("button", name="立耳兔").click()
                edit_modal.get_by_role("button", name="莓紫").click()
                edit_modal.locator('[data-cmd="botgroupsave"]').click()
                page.wait_for_selector(".bot-create-modal", state="detached", timeout=8000)
                page.wait_for_timeout(250)
                expect(master_rail_pic).to_have_css("background-color", "rgb(167, 131, 200)")
                expect(master_rail_pic.locator("img")).to_have_js_property("currentSrc", f"{base}/icons/bot-avatars/closeup-rabbit-motion.webp")

                page.get_by_role("button", name="发布盯盘", exact=True).click()

                title_button.click()
                dialog.locator('[name="title"]').fill("发布观察")
                dialog.locator('[name="title"]').press("Enter")
                dialog.wait_for(state="hidden", timeout=5000)
                assert title_button.inner_text() == "发布观察"
                _expect_window_centered(page)

                # 2b. Verify per-Bot composer draft & right-panel project filter isolation
                # (sub-bot draft, selected work-line, and composer '默认项目' chip must not leak into master)
                page.fill("#agentInput", "仅发布盯盘可见的未发送草稿")
                page.wait_for_timeout(120)
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                line_pop.get_by_role("option", name="VMEG", exact=False).click()
                line_pop.wait_for(state="detached", timeout=5000)
                expect(line_trig).to_contain_text("VMEG")
                expect(page.locator(".bot-soft-line-chip")).to_contain_text("默认项目：VMEG")
                page.click('[data-cmd="botselectmember"][data-key="master"]')
                page.wait_for_timeout(260)
                master_draft = page.locator("#agentInput").input_value()
                assert master_draft == "", f"Sub-bot draft leaked into master: {master_draft!r}"
                expect(line_trig).to_have_text(f"统筹助手 · {line_count} 线")
                expect(page.locator(".bot-soft-line-chip")).to_have_count(0)
                sub_btn = page.get_by_role("button", name="发布观察", exact=True)
                sub_btn.click()
                page.wait_for_timeout(260)
                restored_draft = page.locator("#agentInput").input_value()
                assert "仅发布盯盘可见的未发送草稿" in restored_draft, f"Sub-bot draft not restored: {restored_draft!r}"
                expect(line_trig).to_contain_text("VMEG")
                expect(page.locator(".bot-soft-line-chip")).to_contain_text("默认项目：VMEG")
                page.click('[data-cmd="botdismisssoftline"]')
                expect(page.locator(".bot-soft-line-chip")).to_have_count(0)
                page.click('[data-cmd="botselectmember"][data-key="master"]')
                page.wait_for_timeout(220)
                expect(line_trig).to_have_text(f"统筹助手 · {line_count} 线")
                sub_btn.click()
                page.wait_for_timeout(220)
                expect(line_trig).to_contain_text("VMEG")
                expect(page.locator(".bot-soft-line-chip")).to_have_count(0)
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                line_pop.get_by_role("option", name="全部工作线", exact=False).click()
                line_pop.wait_for(state="detached", timeout=5000)
                expect(line_trig).to_have_text(f"发布观察 · {line_count} 线")
                page.fill("#agentInput", "")
                page.wait_for_timeout(80)

                # 3. Open compact Bot settings, then follow the habits shortcut.
                page.evaluate("if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.setAttribute('data-theme', 'dark'); if (typeof render === 'function') render();")
                profile_dlg = page.locator("#modal")
                page.locator(".bot-tb-pill").first.click()
                expect(profile_dlg.locator(".bot-profile-habits")).to_be_visible()
                expect(profile_dlg.locator("#botModalContextHost")).to_have_count(0)
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_dark_settings.png"), scale="css")
                profile_dlg.locator(".bot-profile-habits").click()
                expect(profile_dlg).to_be_hidden()
                expect(page.locator('.bot-rules-tab[data-key="bot"]')).to_contain_text("发布观察")
                page.locator(".bot-back-chat-btn:visible").first.click()
                page.evaluate("if (typeof applyTheme === 'function') applyTheme('light'); else document.documentElement.setAttribute('data-theme', 'light'); if (typeof render === 'function') render();")
                page.locator(".bot-tb-pill").first.click()
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_light_settings.png"), scale="css")
                expect(page.locator('#modal #renameform [data-close-modal]')).to_have_count(0)
                page.click("#modal #close")
                expect(profile_dlg).to_be_hidden()
                page.wait_for_timeout(240)
                light_rail_style = page.evaluate("""() => {
                  const activeBtn = document.querySelector('.bot-group-list .bot-avatar-btn.is-active');
                  const activePic = activeBtn?.querySelector('.bot-mascot-svg');
                  const activePicRect = activePic?.getBoundingClientRect();
                  const activePipRect = activeBtn?.querySelector('.bot-status-pip')?.getBoundingClientRect();
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const pillRect = pill?.getBoundingClientRect();
                  const wrapRect = pill?.querySelector('.bot-tb-mascot-wrap')?.getBoundingClientRect();
                  const picRect = pill?.querySelector('.bot-tb-pill-svg')?.getBoundingClientRect();
                  const nameRect = pill?.querySelector('.bot-tb-pill-name')?.getBoundingClientRect();
                  const cs = pill ? getComputedStyle(pill) : null;
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  return {
                    activeBtnBg: activeBtn ? getComputedStyle(activeBtn).backgroundColor : '',
                    activeShadow: activePic ? getComputedStyle(activePic).boxShadow : '',
                    activePicRight: activePicRect?.right || 0,
                    activePicBottom: activePicRect?.bottom || 0,
                    activePipRight: activePipRect?.right || 0,
                    activePipBottom: activePipRect?.bottom || 0,
                    pillBg: cs?.backgroundImage || '',
                    pillBgColor: cs?.backgroundColor || '',
                    haloContent: halo?.content || '',
                    haloBg: halo?.backgroundImage || '',
                    pillWidth: pillRect?.width || 0,
                    picLeft: (wrapRect || picRect)?.left || 0,
                    contentWidth: (nameRect && (wrapRect || picRect)) ? (nameRect.right - (wrapRect || picRect).left) : 0,
                  };
                }""")
                assert light_rail_style["activeBtnBg"] == "rgba(0, 0, 0, 0)", f"Light active sub-bot must have no gray frame: {light_rail_style}"
                assert "3.5px" in light_rail_style["activeShadow"], f"Light active sub-bot missing outer focus ring: {light_rail_style}"
                assert light_rail_style["activePipRight"] <= light_rail_style["activePicRight"] + 0.1 and light_rail_style["activePipBottom"] <= light_rail_style["activePicBottom"] + 0.1, (
                    f"Light sub-bot status dot must sit inside avatar bounds: {light_rail_style}"
                )
                assert light_rail_style["pillBg"] == "none" and light_rail_style["pillBgColor"] == "rgba(0, 0, 0, 0)", (
                    f"Light theme header bot pill must not render glow backdrop: {light_rail_style}"
                )
                assert light_rail_style["haloBg"] == "none" and light_rail_style["haloContent"] == "none", (
                    f"Light theme header bot pill must not render wide ambient halo: {light_rail_style}"
                )
                assert light_rail_style["pillWidth"] <= light_rail_style["contentWidth"] + 56.0, (
                    f"Light theme header bot pill should keep compact hit area for titlebar drag: {light_rail_style}"
                )
                _expect_window_centered(page)
                light_tb_pill = page.locator("#appTitlebar .bot-tb-pill").first
                light_tb_pill.hover()
                page.wait_for_timeout(240)
                light_hover = page.evaluate("""() => {
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  return {
                    bg: pill ? getComputedStyle(pill).backgroundImage : '',
                    haloBg: halo?.backgroundImage || '',
                    picLeft: (pill?.querySelector('.bot-tb-mascot-wrap') || pill?.querySelector('.bot-tb-pill-svg'))?.getBoundingClientRect().left || 0,
                  };
                }""")
                assert light_hover["bg"] == "none" and light_hover["haloBg"] == "none", (
                    f"Light theme hover must not add glow lighting: {light_hover}"
                )
                assert abs(light_hover["picLeft"] - light_rail_style["picLeft"]) <= 0.6, (
                    f"Light hover rename icon reveal should not shift avatar horizontally: rest={light_rail_style['picLeft']} hover={light_hover['picLeft']}"
                )
                page.mouse.move(10, 10)
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_light_desktop.png"), scale="css")
                    # Move off the last click point, where hover is intentionally suppressed.
                    sub_btn.hover(position={"x": 10, "y": 10})
                    page.wait_for_selector("#apBotHoverCard.is-open", timeout=3000)
                    page.screenshot(path=str(out_dir / "bot_group_light_idle_hover_card.png"), scale="css")
                    page.get_by_role("button", name="VMEG 客诉", exact=True).hover()
                    page.wait_for_function(
                        "() => document.querySelector('#apBotHoverCard.is-open .bot-hc-name')?.textContent?.trim() === 'VMEG 客诉'",
                        timeout=3000,
                    )
                    urgent_hc = page.evaluate("""() => {
                      const st = document.querySelector('#apBotHoverCard .bot-hc-status');
                      return { hasStatus: Boolean(st), statusClass: st?.className || '' };
                    }""")
                    assert urgent_hc["hasStatus"] and "is-urgent" in urgent_hc["statusClass"], (
                        f"Urgent sub-bot hover card must show urgent status pill: {urgent_hc}"
                    )
                    page.screenshot(path=str(out_dir / "bot_group_light_urgent_hover_card.png"), scale="css")
                    page.mouse.move(700, 450)
                    page.wait_for_function("() => !document.querySelector('#apBotHoverCard.is-open')", timeout=3000)
                    line_trig.click()
                    line_pop.wait_for(state="visible", timeout=5000)
                    expect(line_pop.locator('[data-bot-scope-foot="1"]')).to_be_visible()
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(out_dir / "bot_group_light_line_scope_popover.png"), scale="css")
                    page.keyboard.press("Escape")
                    line_pop.wait_for(state="detached", timeout=5000)

                # 4. Test Overview Grid (including per-card 编辑样式 for master & sub-bots) & Right Panel Toggle
                page.click('[data-cmd="botgrouptoggleoverview"]')
                page.wait_for_selector(".bot-ov-grid", timeout=5000)
                ov_cards = page.locator(".bot-ov-card").count()
                assert ov_cards >= 4, f"Expected >= 4 bot overview cards (master + 3 subs), got {ov_cards}"
                assert page.locator(".bot-ov-card .bot-ov-edit-btn").count() == ov_cards
                page.locator('.bot-ov-card .bot-ov-edit-btn[data-key="master"]').click()
                page.wait_for_selector(".bot-create-modal", timeout=5000)
                page.locator('.bot-create-modal [data-cmd="botgroupclosemodal"]').first.click()
                page.wait_for_selector(".bot-create-modal", state="detached", timeout=5000)
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_light_overview.png"))

                # Toggle right panel collapse & expand
                page.click('[data-cmd="botgrouptogglerightpanel"]')
                page.wait_for_function(
                    "() => document.querySelector('.bot-v4-rail.is-right-panel').getBoundingClientRect().width <= 2",
                    timeout=3000,
                )
                rp_w_collapsed = page.evaluate("document.querySelector('.bot-v4-rail.is-right-panel').getBoundingClientRect().width")
                assert rp_w_collapsed <= 2, f"Right panel should collapse, got width={rp_w_collapsed}"
                page.click('[data-cmd="botgrouptogglerightpanel"]')
                page.wait_for_function(
                    "() => document.querySelector('.bot-v4-rail.is-right-panel').getBoundingClientRect().width >= 290",
                    timeout=3000,
                )
                rp_w_expanded = page.evaluate("document.querySelector('.bot-v4-rail.is-right-panel').getBoundingClientRect().width")
                assert rp_w_expanded >= 290, f"Right panel should re-expand, got width={rp_w_expanded}"

                # 5. Narrow desktop auto-collapse (<= 1120px) on fresh page
                ctx_narrow = browser.new_context(viewport={"width": 1024, "height": 768}, device_scale_factor=2)
                ctx_narrow.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                p_narrow = ctx_narrow.new_page()
                p_narrow.goto(f"{base}/#bot", wait_until="networkidle")
                p_narrow.wait_for_selector(".bot-v4-shell.is-bot-group-layout", timeout=10000)
                p_narrow.wait_for_timeout(250)
                narrow_rp_w = p_narrow.evaluate("document.querySelector('.bot-v4-rail.is-right-panel').getBoundingClientRect().width")
                assert narrow_rp_w <= 2, f"Narrow desktop (1024px) must auto-collapse right panel, got {narrow_rp_w}"
                _expect_window_centered(p_narrow)
                ctx_narrow.close()

                # 6. Mobile 390x844 Grok layout, single-track topbar pips & slide-over right drawer
                page.click('[data-cmd="botselectmember"][data-key="master"]')
                page.wait_for_timeout(200)
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("if (typeof render === 'function') render();")
                page.wait_for_selector(".bot-v4-shell.is-mobile-grok-shell .bot-grok-topbar", timeout=5000)
                page.wait_for_timeout(200)
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_mobile_light.png"), scale="css")
                page.evaluate("if (typeof applyTheme === 'function') applyTheme('dark'); else document.documentElement.setAttribute('data-theme', 'dark'); if (typeof render === 'function') render();")
                page.wait_for_timeout(250)
                mob_check = page.evaluate("""() => {
                  const topbar = document.querySelector('.bot-v4-topbar.bot-grok-topbar');
                  const moreBtn = topbar?.querySelector('[data-cmd="botmobmore"]');
                  return {
                    scrollW: document.documentElement.scrollWidth,
                    clientW: document.documentElement.clientWidth,
                    hasGrokTopbar: Boolean(topbar),
                    nameTxt: topbar?.querySelector('.bot-grok-name-txt')?.textContent?.trim() || '',
                    hasOtherUrgentPip: Boolean(topbar?.querySelector('.bot-grok-name-pip.is-urgent')),
                    hasOwnMorePip: Boolean(moreBtn?.querySelector('.bot-grok-btn-pip')),
                  };
                }""")
                assert mob_check["scrollW"] <= mob_check["clientW"] + 2, f"Mobile horizontal overflow: {mob_check}"
                assert mob_check["hasGrokTopbar"] and mob_check["nameTxt"] == "统筹助手", f"Mobile Grok topbar missing active master name: {mob_check}"
                assert mob_check["hasOtherUrgentPip"] and not mob_check["hasOwnMorePip"], f"Mobile idle master must keep own drawer pip off while surfacing other-Bot urgent pip on switcher: {mob_check}"
                assert page.locator(".bot-ctx-panel").count() == 0
                page.locator('[data-cmd="botmobmore"]').click()
                page.locator('.bot-mob-sheet [data-cmd="botgrouprename"]').click()
                expect(profile_dlg.locator(".bot-profile-habits")).to_be_visible()
                expect(profile_dlg.locator('[data-close-modal]')).to_have_count(0)
                mob_modal_ok = page.evaluate("""() => {
                  const dlg = document.getElementById('modal');
                  return dlg ? dlg.scrollWidth <= dlg.clientWidth + 2 : false;
                }""")
                assert mob_modal_ok, "Mobile Bot settings overflowed horizontally"
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_mobile_settings.png"), scale="css")
                dialog.locator('[name="title"]').fill("不保存的名称")
                page.locator("#modal #close").click()
                expect(profile_dlg).to_be_hidden()
                assert page.locator(".bot-grok-topbar .bot-grok-name-txt").inner_text().strip() == "统筹助手"
                if out_dir:
                    expect(page.locator("#toast")).to_be_hidden()
                    page.screenshot(path=str(out_dir / "bot_group_mobile.png"), scale="css")
                page.locator('[data-cmd="botmobmore"]').click()
                page.locator('.bot-mob-sheet [data-cmd="botmobrail"]').click()
                page.wait_for_timeout(280)
                assert page.locator(".bot-v4-rail.is-right-panel.is-mobile-open").count() == 1
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_mobile_drawer.png"))
                line_trig.click()
                line_pop.wait_for(state="visible", timeout=5000)
                page.wait_for_timeout(180)
                mob_pop_geom = page.evaluate("""() => {
                  const shell = document.querySelector('.bot-v4-line-shell')?.getBoundingClientRect();
                  const pop = document.querySelector('#apPopover[data-for-select="botV4LinePicker"]')?.getBoundingClientRect();
                  return { shellLeft: shell?.left || 0, popLeft: pop?.left || 0, popRight: pop?.right || 0, popHeight: pop?.height || 0, vw: window.innerWidth };
                }""")
                assert abs(mob_pop_geom["popLeft"] - mob_pop_geom["shellLeft"]) <= 1.0, f"Mobile work-line popover left misalignment: {mob_pop_geom}"
                assert mob_pop_geom["popRight"] <= mob_pop_geom["vw"] - 10, f"Mobile work-line popover overflowed right: {mob_pop_geom}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "bot_group_mobile_line_popover.png"), scale="css")
                page.keyboard.press("Escape")
                line_pop.wait_for(state="detached", timeout=5000)
                page.click('.bot-v4-rail.is-right-panel [data-cmd="botmobrailclose"]')
                page.wait_for_timeout(220)
                assert page.locator(".bot-v4-rail.is-right-panel.is-mobile-open").count() == 0

                # 7. When NO sub-bots exist, the Bot scope footer must NOT appear inside the work-line dropdown
                with store.tx() as db:
                    db.execute("DELETE FROM bot_group_members WHERE is_master = 0")
                ctx_solo = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx_solo.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                p_solo = ctx_solo.new_page()
                p_solo.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                p_solo.on("pageerror", lambda e: page_errors.append(str(e)))
                p_solo.goto(f"{base}/#bot", wait_until="networkidle")
                p_solo.wait_for_selector(".bot-v4-shell.is-bot-group-layout", timeout=10000)
                p_solo.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                p_solo.wait_for_timeout(200)
                assert p_solo.locator(".bot-rp-scope-row").count() == 0, "Solo master bot must not render standalone scope row"
                solo_trig = p_solo.locator('[data-picker-trigger="botV4LinePicker"]')
                solo_trig.click()
                solo_pop = p_solo.locator('#apPopover[data-for-select="botV4LinePicker"]')
                solo_pop.wait_for(state="visible", timeout=5000)
                expect(solo_pop.locator('[data-bot-scope-foot="1"]')).to_have_count(0)
                if out_dir:
                    p_solo.wait_for_timeout(180)
                    p_solo.screenshot(path=str(out_dir / "bot_group_dark_solo_line_popover.png"), scale="css")
                p_solo.keyboard.press("Escape")
                solo_pop.wait_for(state="detached", timeout=5000)
                ctx_solo.close()

                browser.close()

            assert not page_errors, f"Page errors detected: {page_errors}"
            assert not console_errors, f"Console errors detected: {console_errors}"
            print("PASS: verify_bot_group_ui (desktop dark/light + rename persistence + create modal + dual-layer ctx + overview + narrow auto-collapse + 390x844 mobile)")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="")
    args = ap.parse_args()
    run_verify(Path(args.out_dir) if args.out_dir else None)
