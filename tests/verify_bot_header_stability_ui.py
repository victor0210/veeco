"""Playwright verification: zero header / left-rail jitter when switching between Agent and Bot windows."""
from __future__ import annotations

import argparse
import json
import os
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


def _pair_cookie(base: str) -> tuple[str, str]:
    req = Request(
        f"{base}/api/pair",
        data=json.dumps({"code": "header-stab", "device": "pw-header-stab"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _seed_store(store: Store) -> None:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('demo', 'Demo')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("header-stab"), now() + 3600))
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


def _measure_chrome(page) -> dict:
    return page.evaluate("""() => {
      const r = el => {
        if (!el) return null;
        const b = el.getBoundingClientRect();
        return { left: b.left, top: b.top, right: b.right, bottom: b.bottom, width: b.width, height: b.height };
      };
      const vis = el => {
        if (!el) return false;
        const cs = getComputedStyle(el);
        const b = el.getBoundingClientRect();
        return cs.display !== 'none' && cs.visibility !== 'hidden' && b.width > 0 && b.height > 0;
      };
      const tb = document.querySelector('#appTitlebar');
      const rail = document.querySelector('.sb-rail');
      const leftCmds = ['togglesidebar', 'navback', 'navforward', 'jump'];
      const rightCmds = ['artifacts', 'tbrightpanel'];
      const leftBtns = {};
      for (const cmd of leftCmds) {
        const el = document.querySelector(`#appTitlebar .tb-nav-group [data-cmd="${cmd}"]`);
        leftBtns[cmd] = vis(el) ? r(el) : null;
      }
      const rightBtns = {};
      for (const cmd of rightCmds) {
        const el = document.querySelector(`#appTitlebar .tb-right [data-cmd="${cmd}"]`);
        rightBtns[cmd] = vis(el) ? r(el) : null;
      }
      const navBtns = Array.from(document.querySelectorAll('.sb-rail-nav .sb-rail-btn'))
        .filter(vis)
        .map(el => ({ key: el.dataset.key || el.dataset.cmd || el.id, rect: r(el) }));
      const footBtns = Array.from(document.querySelectorAll('.sb-rail-foot .sb-rail-btn'))
        .filter(vis)
        .map(el => ({ key: el.dataset.key || el.dataset.cmd || el.id, rect: r(el) }));
      const pill = document.querySelector('#appTitlebar .bot-tb-pill');
      return {
        vw: window.innerWidth,
        titlebar: r(tb),
        rail: r(rail),
        leftBtns,
        rightBtns,
        navBtns,
        footBtns,
        botPill: vis(pill) ? r(pill) : null,
        sbPaneVisible: vis(document.querySelector('.sb-pane')),
      };
    }""")


def _assert_rect_close(label: str, a: dict | None, b: dict | None, tol: float = 0.5) -> None:
    assert a is not None and b is not None, f"{label}: missing element (agent={a}, bot={b})"
    for k in ("left", "top", "right", "bottom", "width", "height"):
        diff = abs(float(a[k]) - float(b[k]))
        assert diff <= tol, f"{label}.{k} drifted by {diff:.2f}px (agent={a[k]}, bot={b[k]})"


def _assert_chrome_identical(ctx_label: str, agent_m: dict, bot_m: dict) -> None:
    _assert_rect_close(f"{ctx_label}:titlebar", agent_m["titlebar"], bot_m["titlebar"])
    _assert_rect_close(f"{ctx_label}:sb-rail", agent_m["rail"], bot_m["rail"])
    for cmd in ("togglesidebar", "navback", "navforward", "jump"):
        _assert_rect_close(f"{ctx_label}:leftBtn[{cmd}]", agent_m["leftBtns"][cmd], bot_m["leftBtns"][cmd])
    for cmd in ("artifacts", "tbrightpanel"):
        _assert_rect_close(f"{ctx_label}:rightBtn[{cmd}]", agent_m["rightBtns"][cmd], bot_m["rightBtns"][cmd])
    assert len(agent_m["navBtns"]) == len(bot_m["navBtns"]) and len(agent_m["navBtns"]) >= 4, (
        f"{ctx_label}: nav rail button count changed: {agent_m['navBtns']} vs {bot_m['navBtns']}"
    )
    for a_btn, b_btn in zip(agent_m["navBtns"], bot_m["navBtns"]):
        assert a_btn["key"] == b_btn["key"], f"{ctx_label}: nav key mismatch {a_btn} vs {b_btn}"
        _assert_rect_close(f"{ctx_label}:nav[{a_btn['key']}]", a_btn["rect"], b_btn["rect"])
    assert len(agent_m["footBtns"]) == len(bot_m["footBtns"]) and len(agent_m["footBtns"]) >= 4, (
        f"{ctx_label}: foot rail button count changed: {agent_m['footBtns']} vs {bot_m['footBtns']}"
    )
    for a_btn, b_btn in zip(agent_m["footBtns"], bot_m["footBtns"]):
        assert a_btn["key"] == b_btn["key"], f"{ctx_label}: foot key mismatch {a_btn} vs {b_btn}"
        _assert_rect_close(f"{ctx_label}:foot[{a_btn['key']}]", a_btn["rect"], b_btn["rect"])
    assert bot_m["botPill"] is not None, f"{ctx_label}: Bot centered title pill missing"
    pill_center = (bot_m["botPill"]["left"] + bot_m["botPill"]["right"]) / 2.0
    win_center = bot_m["vw"] / 2.0
    assert abs(pill_center - win_center) <= 1.5, (
        f"{ctx_label}: Bot pill not window-centered (pill={pill_center}, win={win_center})"
    )


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td, patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}):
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
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                page.goto(f"{base}/#agent", wait_until="networkidle")
                page.wait_for_selector("#appTitlebar", state="visible", timeout=10000)

                def check_pair(label: str, shot_prefix: str = "") -> None:
                    page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
                    page.wait_for_selector(".agent-workspace, .session-shell", timeout=8000)
                    page.wait_for_timeout(160)
                    agent_m = _measure_chrome(page)
                    if out_dir and shot_prefix:
                        page.screenshot(path=str(out_dir / f"{shot_prefix}_agent.png"), scale="css")

                    page.locator('#nav [data-cmd="page"][data-key="bot"]').click()
                    page.wait_for_selector(".bot-v4-shell", timeout=8000)
                    page.wait_for_timeout(160)
                    bot_m = _measure_chrome(page)
                    if out_dir and shot_prefix:
                        page.screenshot(path=str(out_dir / f"{shot_prefix}_bot.png"), scale="css")

                    _assert_chrome_identical(label, agent_m, bot_m)

                # 1. Dark mode (1440x900)
                page.evaluate("applyTheme('dark'); render();")
                page.wait_for_timeout(120)
                check_pair("dark-1440", "01_dark_1440")
                dark_glow = page.evaluate("""() => {
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  return {
                    pillBg: pill ? getComputedStyle(pill).backgroundImage : '',
                    haloBg: halo?.backgroundImage || '',
                  };
                }""")
                assert "radial-gradient(" in dark_glow["pillBg"] and "radial-gradient(" in dark_glow["haloBg"], (
                    f"Dark mode header bot pill must preserve glow lighting: {dark_glow}"
                )

                # 2. Toggle sidebar on Bot (expands .sb-pane cleanly, keeps pill centered, collapses cleanly back)
                assert page.locator("#workspace.sidebar-collapsed").count() == 1
                page.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
                page.wait_for_timeout(140)
                exp_m = _measure_chrome(page)
                assert exp_m["sbPaneVisible"], "Clicking togglesidebar on Bot should open .sb-pane"
                assert abs((exp_m["botPill"]["left"] + exp_m["botPill"]["right"]) / 2.0 - exp_m["vw"] / 2.0) <= 1.5
                if out_dir:
                    page.screenshot(path=str(out_dir / "02_dark_1440_bot_sidebar_open.png"), scale="css")
                page.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
                page.wait_for_timeout(140)
                assert not _measure_chrome(page)["sbPaneVisible"], "Second togglesidebar click should re-collapse .sb-pane"

                # 3. Search button works on Bot
                page.locator('#appTitlebar [data-cmd="jump"]').click()
                page.locator("dialog#modal[open]").wait_for(state="visible", timeout=5000)
                page.keyboard.press("Escape")
                page.locator("dialog#modal").wait_for(state="hidden", timeout=5000)

                # 4. Light mode (1440x900) — no header pet glow/halo at rest or hover, zero hover avatar shift
                page.evaluate("applyTheme('light'); render();")
                page.wait_for_timeout(120)
                check_pair("light-1440", "03_light_1440")
                light_rest = page.evaluate("""() => {
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const pic = pill?.querySelector('.bot-tb-pill-svg');
                  const name = pill?.querySelector('.bot-tb-pill-name');
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  const pillRect = pill?.getBoundingClientRect();
                  const picRect = pic?.getBoundingClientRect();
                  const nameRect = name?.getBoundingClientRect();
                  return {
                    pillBg: pill ? getComputedStyle(pill).backgroundImage : '',
                    pillBgColor: pill ? getComputedStyle(pill).backgroundColor : '',
                    haloContent: halo?.content || '',
                    haloBg: halo?.backgroundImage || '',
                    pillWidth: pillRect?.width || 0,
                    contentWidth: (nameRect && picRect) ? (nameRect.right - picRect.left) : 0,
                    picLeft: picRect?.left || 0,
                  };
                }""")
                assert light_rest["pillBg"] == "none" and light_rest["pillBgColor"] == "rgba(0, 0, 0, 0)", (
                    f"Light mode header bot pill must not render glow backdrop: {light_rest}"
                )
                assert light_rest["haloBg"] == "none" and light_rest["haloContent"] == "none", (
                    f"Light mode header bot pill must not render wide ambient halo: {light_rest}"
                )
                assert light_rest["pillWidth"] <= light_rest["contentWidth"] + 56.0, (
                    f"Light mode header bot pill should keep compact drag-friendly width: {light_rest}"
                )
                page.locator("#appTitlebar .bot-tb-pill").first.hover()
                page.wait_for_timeout(240)
                light_hover = page.evaluate("""() => {
                  const crumb = document.querySelector('#appTitlebar .tb-crumb');
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const halo = crumb ? getComputedStyle(crumb, '::before') : null;
                  return {
                    pillBg: pill ? getComputedStyle(pill).backgroundImage : '',
                    haloBg: halo?.backgroundImage || '',
                    picLeft: pill?.querySelector('.bot-tb-pill-svg')?.getBoundingClientRect().left || 0,
                  };
                }""")
                assert light_hover["pillBg"] == "none" and light_hover["haloBg"] == "none", (
                    f"Light mode hover must not render glow lighting: {light_hover}"
                )
                assert abs(light_hover["picLeft"] - light_rest["picLeft"]) <= 0.6, (
                    f"Light mode hover rename reveal must not shift avatar: rest={light_rest['picLeft']} hover={light_hover['picLeft']}"
                )
                page.mouse.move(10, 10)

                # 5. Narrow desktop (1024x768) & wide desktop (2048x900)
                page.evaluate("applyTheme('dark'); render();")
                page.set_viewport_size({"width": 1024, "height": 768})
                page.wait_for_timeout(120)
                check_pair("dark-1024")
                page.set_viewport_size({"width": 2048, "height": 900})
                page.wait_for_timeout(120)
                check_pair("dark-2048")

                # 6. Native macOS windowed (100%, 75%, 125% zoom) and fullscreen
                page.set_viewport_size({"width": 1440, "height": 900})
                page.evaluate("document.documentElement.classList.add('is-native-app', 'is-native-macos');")
                for zoom in ("100", "75", "125"):
                    page.evaluate(f"document.documentElement.dataset.webZoom = '{zoom}'; document.documentElement.dataset.zoomPct = '{zoom}'; render();")
                    page.wait_for_timeout(100)
                    check_pair(f"macos-windowed-zoom-{zoom}")
                page.evaluate("delete document.documentElement.dataset.webZoom; delete document.documentElement.dataset.zoomPct; document.documentElement.classList.add('is-native-fullscreen'); render();")
                page.wait_for_timeout(100)
                check_pair("macos-fullscreen")
                page.evaluate("document.documentElement.classList.remove('is-native-app', 'is-native-macos', 'is-native-fullscreen'); render();")

                # 7. Mobile 390x844 sanity (dark keeps glow; light removes glow)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(140)
                overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
                mob_dark_glow = page.evaluate("""() => {
                  const host = document.querySelector('.bot-v4-topbar.is-bot-chat-topbar .bot-v4-top-left');
                  const pill = host?.querySelector('.bot-tb-pill');
                  const halo = host ? getComputedStyle(host, '::before') : null;
                  return {
                    pillBg: pill ? getComputedStyle(pill).backgroundImage : '',
                    haloBg: halo?.backgroundImage || '',
                  };
                }""")
                assert "radial-gradient(" in mob_dark_glow["pillBg"] and "radial-gradient(" in mob_dark_glow["haloBg"], (
                    f"Mobile dark mode header bot pill must preserve glow lighting: {mob_dark_glow}"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "04_mobile_390_bot.png"), scale="css")
                page.evaluate("applyTheme('light'); render();")
                page.wait_for_timeout(140)
                mob_light_glow = page.evaluate("""() => {
                  const host = document.querySelector('.bot-v4-topbar.is-bot-chat-topbar .bot-v4-top-left');
                  const pill = host?.querySelector('.bot-tb-pill');
                  const halo = host ? getComputedStyle(host, '::before') : null;
                  return {
                    pillBg: pill ? getComputedStyle(pill).backgroundImage : '',
                    haloBg: halo?.backgroundImage || '',
                    haloContent: halo?.content || '',
                  };
                }""")
                assert mob_light_glow["pillBg"] == "none" and mob_light_glow["haloBg"] == "none" and mob_light_glow["haloContent"] == "none", (
                    f"Mobile light mode header bot pill must not render glow lighting: {mob_light_glow}"
                )
                if out_dir:
                    page.screenshot(path=str(out_dir / "05_mobile_390_light_bot.png"), scale="css")

                browser.close()

            assert not page_errors, f"Page errors: {page_errors}"
            assert not console_errors, f"Console errors: {console_errors}"
            print("PASS: verify_bot_header_stability_ui (0.0px header/rail/controls delta across dark/light/1024/1440/2048/macOS-zoom/fullscreen)")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="")
    args = ap.parse_args()
    run_verify(Path(args.out_dir) if args.out_dir else None)
