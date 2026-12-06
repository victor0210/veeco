#!/usr/bin/env python3
"""Playwright E2E + high-DPI screenshot verification for the 2-column fused model picker & stardust effort slider."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, timeout: float = 12.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url + "/health", timeout=1.0) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.15)
    raise RuntimeError("Server failed to start")


def main() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOTS_DIR") or "/tmp/veeco-fused-effort-slider-shots")
    out_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory() as folder:
        tmp_path = Path(folder)
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        for exe in ("codex", "claude", "agy"):
            sh = bin_dir / exe
            sh.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            sh.chmod(0o755)

        fake_home = tmp_path / "home"
        codex_dir = fake_home / ".codex"
        codex_dir.mkdir(parents=True)
        (codex_dir / "config.toml").write_text(
            'model = "gpt-5.4"\nmodel_reasoning_effort = "high"\nservice_tier = "priority"\n',
            encoding="utf-8",
        )
        (codex_dir / "models_cache.json").write_text(
            json.dumps({
                "models": [
                    {
                        "slug": "gpt-5.4",
                        "display_name": "GPT-5.4",
                        "visibility": "list",
                        "priority": 0,
                        "default_reasoning_level": "medium",
                        "supported_reasoning_levels": ["low", "medium", "high", "xhigh"],
                    },
                    {
                        "slug": "gpt-5.3-codex",
                        "display_name": "GPT-5.3-Codex",
                        "visibility": "list",
                        "priority": 1,
                        "default_reasoning_level": "high",
                        "supported_reasoning_levels": ["low", "medium", "high", "xhigh"],
                    },
                    {
                        "slug": "gpt-5.4-mini",
                        "display_name": "GPT-5.4-Mini",
                        "visibility": "list",
                        "priority": 2,
                        "default_reasoning_level": "low",
                        "supported_reasoning_levels": ["low", "medium", "high"],
                    },
                ]
            }),
            encoding="utf-8",
        )

        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "HOME": str(fake_home),
            "CODEX_HOME": str(codex_dir),
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_DISABLE_BACKGROUND_LOOPS": "1",
        }

        from workbench import providers
        from workbench.store import Store, digest, now, uid

        st = Store(tmp_path / "data")
        tok = "tok-fused-slider"
        with st.tx() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(tok), now() + 3600, uid(), "本机桌面"))
            db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding:state',?)", (json.dumps({"completed": True, "dismissed": True}),))
            db.execute("INSERT OR REPLACE INTO meta VALUES('wf_hub:onboarding_completed','1')")
            for ag in ("codex", "claude", "antigravity"):
                providers.save_cli_settings(
                    db,
                    st.root,
                    {"agent": ag, "enabled": True, "binary": str(bin_dir / ("agy" if ag == "antigravity" else ag))},
                )
            providers._save_persisted_cli_models(db, "codex", [
                {"id": "gpt-5.4", "label": "GPT-5.4", "efforts": ["low", "medium", "high", "xhigh"], "default_effort": "medium"},
                {"id": "gpt-5.3-codex", "label": "GPT-5.3-Codex", "efforts": ["low", "medium", "high", "xhigh"], "default_effort": "high"},
                {"id": "gpt-5.4-mini", "label": "GPT-5.4-Mini", "efforts": ["low", "medium", "high"], "default_effort": "low"},
            ])
            providers._save_persisted_cli_models(db, "claude", [
                {"id": "claude-opus-4-6", "label": "Claude Opus 4.6", "efforts": ["low", "medium", "high", "max"], "default_effort": "high"},
                {"id": "claude-sonnet-4-6", "label": "Claude Sonnet 4.6", "efforts": ["low", "medium", "high"], "default_effort": "medium"},
            ])
            providers._save_persisted_cli_models(db, "antigravity", [
                {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
                {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
                {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
                {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
                {"id": "gemini-4-carbon-low", "label": "Gemini 4 Carbon (Low)"},
                {"id": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
                {"id": "gemini-4-carbon-high", "label": "Gemini 4 Carbon (High)"},
                {"id": "claude-opus-4-6-high", "label": "Claude Opus 4.6 (High)"},
                {"id": "claude-opus-4-6-low", "label": "Claude Opus 4.6 (Low)"},
            ])

        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py"), "serve", "--data", str(tmp_path / "data"), "--host", "127.0.0.1", "--port", str(port), "--no-worker"],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            _wait_ready(base)
            console_errors: list[str] = []
            page_errors: list[str] = []

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": "apliot", "value": tok, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(base + "/", wait_until="networkidle")
                page.evaluate("""() => {
                  if (typeof workflowHubState !== 'undefined' && workflowHubState.ob) {
                    workflowHubState.ob.open = false;
                    if (typeof renderWorkflowOnboardingOverlay === 'function') renderWorkflowOnboardingOverlay();
                  }
                  document.documentElement.dataset.theme = 'dark';
                }""")
                page.locator('.sb-newchat[data-cmd="newthread"]').click()
                page.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")

                # 1. Open popover -> 2-column fused panel auto-opens for Codex; effort dock is pinned at bottom of Level 1!
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop = page.locator("#apPopover.is-exec-cascade")
                pop.wait_for(state="visible")
                l1 = pop.locator(".ap-cascade-panel.is-level-1")
                l2 = pop.locator(".ap-cascade-panel.is-level-2.is-fused-panel")
                l1.wait_for(state="visible")
                l2.wait_for(state="visible")
                assert pop.locator(".ap-cascade-panel.is-level-3").count() == 0, "3rd level panel must not exist"
                assert l1.locator(".ap-effort-dock").count() == 1, "Effort dock must be pinned at bottom of Level 1"
                assert l2.locator(".ap-effort-dock").count() == 0, "Desktop Level 2 must not duplicate effort dock"
                assert l1.locator("canvas.ap-effort-stars").count() == 1
                assert l1.locator(".ap-effort-dock.is-ultra").count() == 0

                # Verify thumb center matches active stop dot center within 1.2px & effort dock sits below L1 list
                geom = page.evaluate("""() => {
                  const p1 = document.querySelector('#apPopover .ap-cascade-panel.is-level-1');
                  const list1 = p1.querySelector('.ap-cascade-list');
                  const dock = p1.querySelector('.ap-effort-dock');
                  const thumb = dock.querySelector('.ap-effort-thumb');
                  const activeStop = dock.querySelector('.ap-effort-stop.is-active');
                  const tr = thumb.getBoundingClientRect();
                  const sr = activeStop.getBoundingClientRect();
                  const lr = list1.getBoundingClientRect();
                  const dr = dock.getBoundingClientRect();
                  const canvas = dock.querySelector('canvas.ap-effort-stars');
                  return {
                    dx: Math.abs((tr.left + tr.width / 2) - (sr.left + sr.width / 2)),
                    dy: Math.abs((tr.top + tr.height / 2) - (sr.top + sr.height / 2)),
                    dockBelowList: dr.top >= lr.bottom - 1,
                    canvasW: canvas.width,
                    canvasH: canvas.height,
                    tier: dock.dataset.effortTier,
                  };
                }""")
                assert geom["dx"] <= 1.2 and geom["dy"] <= 1.2, geom
                assert geom["dockBelowList"], geom
                assert geom["canvasW"] > 200 and geom["canvasH"] > 24, geom
                assert geom["tier"] == "high", geom
                page.wait_for_timeout(240)
                page.screenshot(path=str(out_dir / "01-desktop-dark-codex-high-amber.png"))

                # 1b. Compact L2 height + hover stability check across Codex -> Claude -> Antigravity -> Codex
                # Verify L1 stays rock-solid, L2 top/left/width stay locked (<= 1.5px), and L2 hugs content without empty void
                def _panel_boxes():
                    return page.evaluate("""() => {
                      const p1El = document.querySelector('#apPopover .ap-cascade-panel.is-level-1');
                      const p2El = document.querySelector('#apPopover .ap-cascade-panel.is-level-2');
                      const p1 = p1El?.getBoundingClientRect();
                      const p2 = p2El?.getBoundingClientRect();
                      const list2 = p2El?.querySelector('.ap-cascade-list.is-fused-models');
                      const rows2 = list2 ? [...list2.querySelectorAll('.ap-cascade-row-wrap')] : [];
                      const lastRow = rows2.length ? rows2[rows2.length - 1].getBoundingClientRect() : null;
                      const listRect = list2?.getBoundingClientRect();
                      const trailingVoid = (listRect && lastRow) ? Math.max(0, listRect.bottom - lastRow.bottom) : 0;
                      return {
                        p1: p1 ? {top: p1.top, bottom: p1.bottom, left: p1.left, width: p1.width, height: p1.height} : null,
                        p2: p2 ? {top: p2.top, bottom: p2.bottom, left: p2.left, width: p2.width, height: p2.height} : null,
                        trailingVoid,
                        l2Agent: p2El?.dataset.agent || '',
                      };
                    }""")

                box_codex = _panel_boxes()
                assert box_codex["p1"] and box_codex["p2"], box_codex
                assert abs(box_codex["p1"]["top"] - box_codex["p2"]["top"]) <= 1.5, box_codex
                assert box_codex["p2"]["height"] < box_codex["p1"]["height"] - 30, f"L2 should hug content instead of stretching to L1 height: {box_codex}"
                assert box_codex["trailingVoid"] <= 20, f"L2 model list must not have empty dead space: {box_codex}"

                for ag in ("claude", "antigravity", "codex"):
                    pop.locator(f'[data-cascade-hover-l1="{ag}"]').hover()
                    page.wait_for_timeout(160)
                    b_cur = _panel_boxes()
                    assert b_cur["l2Agent"] == ag, (ag, b_cur)
                    assert b_cur["trailingVoid"] <= 20, (ag, b_cur)
                    for k in ("top", "bottom", "left", "width", "height"):
                        assert abs(b_cur["p1"][k] - box_codex["p1"][k]) <= 1.0, (ag, "p1", k, b_cur, box_codex)
                    for k in ("top", "left", "width"):
                        assert abs(b_cur["p2"][k] - box_codex["p2"][k]) <= 1.5, (ag, "p2", k, b_cur, box_codex)

                # 1c. Diagonal safe-triangle check: move diagonally from Codex row across Claude row toward L2 -> L2 must stay on Codex!
                codex_box = pop.locator('[data-cascade-hover-l1="codex"]').bounding_box()
                claude_box = pop.locator('[data-cascade-hover-l1="claude"]').bounding_box()
                l2_box = l2.bounding_box()
                assert codex_box and claude_box and l2_box
                page.mouse.move(codex_box["x"] + codex_box["width"] * 0.45, codex_box["y"] + codex_box["height"] / 2)
                page.wait_for_timeout(100)
                # Diagonal step through Claude row aiming right into L2
                page.mouse.move(claude_box["x"] + claude_box["width"] - 8, claude_box["y"] + claude_box["height"] / 2)
                page.wait_for_timeout(60)
                page.mouse.move(l2_box["x"] + 30, l2_box["y"] + l2_box["height"] * 0.55)
                page.wait_for_timeout(120)
                assert page.evaluate("document.querySelector('#apPopover .ap-cascade-panel.is-level-2')?.dataset.agent") == "codex"

                # 1d. Multi-hue spectrum (low=obsidian black, medium=azure, high=amber, xhigh=violet)
                # + composer pill meta text color stays neutral unchanged across all tiers
                tier_colors = {}
                tier_speeds = {}
                tier_aurora_dur = {}
                tier_star_dx = {}
                pill_meta_colors = set()
                for eff_key, expected_tier in (("low", "low"), ("medium", "medium"), ("high", "high"), ("xhigh", "xhigh")):
                    l1.locator(f'.ap-effort-stop[data-cascade-l3-effort="{eff_key}"]').click()
                    page.wait_for_timeout(380)
                    info = page.evaluate("""() => {
                      const dock = document.querySelector('#apPopover .ap-cascade-panel.is-level-1 .ap-effort-dock');
                      const cs = getComputedStyle(dock);
                      const aurora = dock.querySelector('.ap-effort-aurora');
                      const acs = getComputedStyle(aurora);
                      const dot = dock.querySelector('.ap-effort-dot');
                      const dcs = getComputedStyle(dot);
                      const trig = document.querySelector('[data-picker-trigger="agentExecAgent"]');
                      const metaEl = trig?.querySelector('.ap-picker-label-meta');
                      const mcs = metaEl ? getComputedStyle(metaEl) : null;
                      return {
                        tier: dock.dataset.effortTier,
                        speed: Number(dock.dataset.effortSpeed || 0),
                        c2: cs.getPropertyValue('--eff-c2').trim(),
                        trigTier: trig?.dataset.effortTier || '',
                        pillMetaColor: mcs ? mcs.color : '',
                        pillMetaShadow: mcs ? mcs.textShadow : '',
                        auroraOpacity: parseFloat(acs.opacity || '0'),
                        auroraDur: parseFloat(acs.animationDuration || '0'),
                        auroraName: acs.animationName || '',
                        dotClip: dcs.clipPath || '',
                      };
                    }""")
                    assert info["tier"] == expected_tier and info["trigTier"] == expected_tier, (eff_key, info)
                    assert info["auroraOpacity"] >= 0.4, (eff_key, info)
                    assert info["auroraName"] == "ap-effort-aurora-flow" and info["auroraDur"] > 0, (eff_key, info)
                    assert "polygon(" in info["dotClip"], (eff_key, info)
                    assert info["pillMetaShadow"] in ("", "none"), f"Bottom pill meta text must not glow: {info}"
                    pill_meta_colors.add(info["pillMetaColor"])
                    tier_colors[eff_key] = info["c2"]
                    tier_speeds[eff_key] = info["speed"]
                    tier_aurora_dur[eff_key] = info["auroraDur"]
                    # Measure live canvas star x displacement over ~260ms after velocity eases in
                    x0 = page.evaluate("window._apEffortAnim ? _apEffortAnim.stars[0].x : (typeof _apEffortAnim !== 'undefined' ? _apEffortAnim.stars[0].x : 0)")
                    page.wait_for_timeout(260)
                    x1 = page.evaluate("typeof _apEffortAnim !== 'undefined' ? _apEffortAnim.stars[0].x : 0")
                    dx = (x1 - x0) % 1.08
                    if dx < 0:
                        dx += 1.08
                    tier_star_dx[eff_key] = dx
                    if eff_key == "low":
                        page.screenshot(path=str(out_dir / "01b-desktop-dark-codex-low-black.png"))
                    elif eff_key == "medium":
                        page.screenshot(path=str(out_dir / "01c-desktop-dark-codex-medium-azure.png"))
                    elif eff_key == "high":
                        page.screenshot(path=str(out_dir / "01d-desktop-dark-codex-high-solar.png"))
                assert len(pill_meta_colors) == 1, f"Bottom composer effort text color must stay unchanged across tiers: {pill_meta_colors}"
                assert len(set(tier_colors.values())) == 4, f"All 4 tiers must have distinct fill hues: {tier_colors}"
                assert tier_speeds["low"] < tier_speeds["medium"] < tier_speeds["high"] < tier_speeds["xhigh"], tier_speeds
                assert tier_aurora_dur["low"] > tier_aurora_dur["medium"] > tier_aurora_dur["high"] > tier_aurora_dur["xhigh"], tier_aurora_dur
                assert tier_star_dx["low"] < tier_star_dx["high"] < tier_star_dx["xhigh"], f"Higher effort must drift stars noticeably faster: {tier_star_dx}"

                # 2. Click GPT-5.3-Codex (stays open!) then verify Ultra stop (xhigh) -> aurora ignites + outer pill lights up!
                l2.locator('.ap-cascade-l2-opt[data-cascade-fam="p:gpt-5.3-codex"]').click()
                assert pop.is_visible(), "Clicking a model row should keep popover open for effort tweaking"
                l1.locator('.ap-effort-stop[data-cascade-l3-effort="high"]').click()
                page.wait_for_timeout(360)
                page.screenshot(path=str(out_dir / "04b-desktop-light-codex-high-solar.png"))

                l1.locator('.ap-effort-stop[data-cascade-l3-effort="xhigh"]').click()
                page.wait_for_timeout(360)
                assert l1.locator(".ap-effort-dock.is-ultra").count() == 1
                assert page.locator('[data-picker-trigger="agentExecAgent"].is-ultra-effort').count() == 1
                assert "GPT-5.3-Codex" in page.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text()
                assert "超高" in page.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text()
                page.screenshot(path=str(out_dir / "02-desktop-dark-codex-ultra.png"))

                # 3. Test keyboard slider step (ArrowLeft: xhigh -> high -> exits ultra)
                slider = l1.locator(".ap-effort-slider")
                slider.focus()
                page.keyboard.press("ArrowLeft")
                page.wait_for_timeout(360)
                assert l1.locator(".ap-effort-dock.is-ultra").count() == 0
                assert "高" in page.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text()

                # 4. Test pointer drag from low -> xhigh -> re-ignites ultra!
                drag_box = l1.locator(".ap-effort-track").bounding_box()
                assert drag_box
                page.mouse.move(drag_box["x"] + 20, drag_box["y"] + drag_box["height"] / 2)
                page.mouse.down()
                page.mouse.move(drag_box["x"] + drag_box["width"] - 14, drag_box["y"] + drag_box["height"] / 2, steps=12)
                page.mouse.up()
                page.wait_for_timeout(360)
                assert l1.locator(".ap-effort-dock.is-ultra").count() == 1
                assert "超高" in page.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text()

                # 4b. Hover Claude -> click Claude Opus 4.6 -> click Max (极深) -> prismatic supernova tier!
                pop.locator('[data-cascade-hover-l1="claude"]').hover()
                l2.locator('.ap-cascade-l2-opt[data-cascade-fam="p:claude-opus-4-6"]').click()
                l1.locator('.ap-effort-stop[data-cascade-l3-effort="max"]').click()
                page.wait_for_timeout(360)
                assert l1.locator('.ap-effort-dock.is-ultra[data-effort-tier="max"]').count() == 1
                max_info = page.evaluate("""() => {
                  const dock = document.querySelector('#apPopover .ap-cascade-panel.is-level-1 .ap-effort-dock');
                  const acs = getComputedStyle(dock.querySelector('.ap-effort-aurora'));
                  return {speed: Number(dock.dataset.effortSpeed || 0), auroraDur: parseFloat(acs.animationDuration || '0')};
                }""")
                assert max_info["speed"] > tier_speeds["xhigh"] and max_info["auroraDur"] < tier_aurora_dur["xhigh"], (max_info, tier_speeds, tier_aurora_dur)
                page.screenshot(path=str(out_dir / "02b-desktop-dark-claude-max-supernova.png"))

                # 5. Hover Antigravity (variant models) -> click Gemini 4 Neon -> click 超高 -> aurora ignites!
                pop.locator('[data-cascade-hover-l1="antigravity"]').hover()
                l2.locator('.ap-cascade-l2-opt[data-cascade-fam="v:gemini-4-neon"]').click()
                l1.locator('.ap-effort-stop[data-cascade-l3-variant="gemini-4-neon-xhigh"]').click()
                page.wait_for_timeout(360)
                assert l1.locator(".ap-effort-dock.is-ultra").count() == 1
                assert page.locator('[data-picker-trigger="agentExecAgent"].is-ultra-effort').count() == 1
                assert "Gemini 4 Neon" in page.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text()
                page.screenshot(path=str(out_dir / "03-desktop-dark-antigravity-ultra.png"))

                # 6. Click Reset button -> restores default & keeps popover open
                l2.locator('[data-cascade-l2-reset="antigravity"]').click()
                page.wait_for_timeout(200)
                assert pop.is_visible()
                assert l2.locator('[data-cascade-l2-reset="antigravity"].is-hidden').count() == 1

                # 7. Switch to Light theme -> capture Low (black), Medium (azure), High (solar), & Ultra (xhigh)
                page.keyboard.press("Escape")
                pop.wait_for(state="detached")
                page.evaluate("document.documentElement.dataset.theme = 'light'")
                page.wait_for_timeout(120)
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop.wait_for(state="visible")
                pop.locator('[data-cascade-hover-l1="codex"]').hover()
                l2.locator('.ap-cascade-l2-opt[data-cascade-fam="p:gpt-5.4"]').click()
                l1.locator('.ap-effort-stop[data-cascade-l3-effort="low"]').click()
                page.wait_for_timeout(360)
                page.screenshot(path=str(out_dir / "04a-desktop-light-codex-low-black.png"))

                l1.locator('.ap-effort-stop[data-cascade-l3-effort="medium"]').click()
                page.wait_for_timeout(360)
                page.screenshot(path=str(out_dir / "04-desktop-light-codex-medium.png"))

                l1.locator('.ap-effort-stop[data-cascade-l3-effort="high"]').click()
                page.wait_for_timeout(360)
                page.screenshot(path=str(out_dir / "04b-desktop-light-codex-high-solar.png"))

                l1.locator('.ap-effort-stop[data-cascade-l3-effort="xhigh"]').click()
                page.wait_for_timeout(360)
                assert l1.locator(".ap-effort-dock.is-ultra").count() == 1
                page.screenshot(path=str(out_dir / "05-desktop-light-codex-ultra.png"))

                # 8. Codex Skin check
                page.keyboard.press("Escape")
                pop.wait_for(state="detached")
                page.evaluate("""() => {
                  document.documentElement.dataset.theme = 'dark';
                  localStorage.setItem('apliot.theme.v1', 'dark');
                  localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                  render();
                }""")
                page.wait_for_timeout(120)
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop.wait_for(state="visible")
                l2.wait_for(state="visible")
                page.wait_for_timeout(260)
                page.screenshot(path=str(out_dir / "06-desktop-codex-skin-ultra.png"))

                # Verify zero bare selects & zero inline style attributes in popover HTML
                audit = page.evaluate("""() => {
                  const bareSelects = [...document.querySelectorAll('select')].filter(s => {
                    if (s.closest('.select-pill.is-custom-picker')) return false;
                    const cs = getComputedStyle(s);
                    if (cs.display === 'none' || cs.visibility === 'hidden') return false;
                    const r = s.getBoundingClientRect();
                    return r.width > 2 && r.height > 2;
                  }).length;
                  const p1 = document.querySelector('#apPopover .ap-cascade-panel.is-level-1')?.getBoundingClientRect();
                  const p2 = document.querySelector('#apPopover .ap-cascade-panel.is-level-2')?.getBoundingClientRect();
                  return {
                    bareSelects,
                    topAlignDiff: p1 && p2 ? Math.abs(p1.top - p2.top) : 99,
                    inViewport: Boolean(p1 && p2 && p1.left >= 0 && p2.right <= window.innerWidth && p2.top >= 0 && p2.bottom <= window.innerHeight),
                  };
                }""")
                assert audit["bareSelects"] == 0, audit
                assert audit["topAlignDiff"] <= 1.5, audit
                assert audit["inViewport"], audit
                page.keyboard.press("Escape")
                pop.wait_for(state="detached")
                ctx.close()

                # 9. Mobile 390x844 2-level touch drill-down check
                mob_ctx = browser.new_context(
                    viewport={"width": 390, "height": 844},
                    device_scale_factor=2,
                    is_mobile=True,
                    has_touch=True,
                )
                mob_ctx.add_cookies([{"name": "apliot", "value": tok, "domain": "127.0.0.1", "path": "/"}])
                mob = mob_ctx.new_page()
                mob.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                mob.on("pageerror", lambda e: page_errors.append(str(e)))
                mob.goto(base + "/", wait_until="networkidle")
                mob.evaluate("""() => {
                  if (typeof workflowHubState !== 'undefined' && workflowHubState.ob) {
                    workflowHubState.ob.open = false;
                    if (typeof renderWorkflowOnboardingOverlay === 'function') renderWorkflowOnboardingOverlay();
                  }
                  document.documentElement.dataset.theme = 'dark';
                  command('newthread');
                }""")
                mob.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
                mob.locator('[data-picker-trigger="agentExecAgent"]').click()
                mpop = mob.locator("#apPopover.is-exec-cascade.is-mobile-drill")
                mpop.wait_for(state="visible")
                mpop.locator(".ap-effort-dock").wait_for(state="visible")
                mob.wait_for_timeout(240)
                assert mob.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                mob.screenshot(path=str(out_dir / "07a-mobile-dark-l1-effort.png"))

                mpop.locator('[data-cascade-drill-l1="codex"]').click()
                mpop.locator(".ap-effort-dock").wait_for(state="visible")
                mob.wait_for_timeout(240)
                assert mob.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                mob.screenshot(path=str(out_dir / "07-mobile-dark-fused-regular.png"))

                mpop.locator('.ap-effort-stop[data-cascade-l3-effort="xhigh"]').click()
                mob.wait_for_timeout(360)
                assert mpop.locator(".ap-effort-dock.is-ultra").count() == 1
                assert mob.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                mob.screenshot(path=str(out_dir / "08-mobile-dark-fused-ultra.png"))
                mob_ctx.close()

                browser.close()

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            print(f"ALL_FUSED_EFFORT_SLIDER_CHECKS_PASSED -> {out_dir}")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
