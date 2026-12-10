"""Headless Playwright E2E + visual verification for:
1. Zero default-rabbit flash on refresh (both warm localStorage and cold incognito with delayed /api/bot/workspace).
2. Varied, GPU-composited mascot working animations across titlebar work modes & chat thinking phases.
"""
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

from workbench import bot_group, bot_hub, providers
from workbench.server import handler
from workbench.store import Store, digest, now


def _pair_cookie(base: str) -> tuple[str, str]:
    req = Request(
        f"{base}/api/pair",
        data=json.dumps({"code": "mascot-motion-check", "device": "pw-mascot"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


_RABBIT_WATCH_INIT_SCRIPT = """
window.__rabbitFlashLog = { sawRabbit: false, sawDefaultName: false, events: [] };
(function() {
  const checkNode = (node) => {
    if (!node || node.nodeType !== 1) return;
    const scan = (el) => {
      const sh = el.getAttribute && el.getAttribute('data-bot-shape');
      if (sh === 'closeup-rabbit') {
        window.__rabbitFlashLog.sawRabbit = true;
        window.__rabbitFlashLog.events.push('shape:' + el.className);
      }
      const src = (el.getAttribute && (el.getAttribute('src') || el.getAttribute('srcset'))) || '';
      if (src.includes('closeup-rabbit')) {
        window.__rabbitFlashLog.sawRabbit = true;
        window.__rabbitFlashLog.events.push('src:' + src);
      }
      if (el.classList && el.classList.contains('bot-tb-pill-name') && (el.textContent || '').trim() === 'Veeco Bot') {
        window.__rabbitFlashLog.sawDefaultName = true;
        window.__rabbitFlashLog.events.push('name:Veeco Bot');
      }
    };
    scan(node);
    if (node.querySelectorAll) {
      node.querySelectorAll('[data-bot-shape], img, source, .bot-tb-pill-name').forEach(scan);
    }
  };
  const mo = new MutationObserver((muts) => {
    for (const m of muts) {
      if (m.type === 'childList') {
        m.addedNodes.forEach(checkNode);
      } else if (m.type === 'attributes') {
        checkNode(m.target);
      }
    }
  });
  mo.observe(document, {
    childList: true,
    subtree: true,
    attributes: true,
    attributeFilter: ['data-bot-shape', 'src', 'srcset'],
  });
})();
"""


def _seed_store(store: Store) -> None:
    ts = now()
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mascot-motion-check"), ts + 3600))
        bot_hub.ensure_bot_thread(db, store_root=store.root)
        bot_group.ensure_master_member(db, store_root=store.root)
        bot_group.update_member(
            db,
            "master",
            {"name": "Vixi", "shape": "closeup-calico", "color": "coral"},
            store_root=store.root,
        )
        bot_group.create_member(
            db,
            {
                "name": "Tiki",
                "shape": "closeup-otter",
                "color": "#8eb36e",
                "line": "veeco",
                "ctx_mode": "rw",
                "role": "单线助手",
            },
            store_root=store.root,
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

                # 1. Cold context (empty localStorage) + 850ms delayed /api/bot/workspace -> ZERO rabbit flash!
                cold_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                cold_ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                cold_ctx.add_init_script(_RABBIT_WATCH_INIT_SCRIPT)
                page = cold_ctx.new_page()
                page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errors.append(str(e)))

                def _delay_workspace(route):
                    time.sleep(0.85)
                    route.continue_()

                page.route("**/api/bot/workspace*", _delay_workspace)
                page.goto(base, wait_until="domcontentloaded")
                expect(page.locator("#appTitlebar .bot-tb-pill")).to_be_visible(timeout=15000)

                # Before /api/bot/workspace returns, first paint must ALREADY show Vixi + closeup-calico!
                early_snap = page.evaluate("""() => ({
                  wsLoaded: Boolean(botState && botState.loaded),
                  pillShape: document.querySelector('#appTitlebar .bot-tb-pill picture')?.dataset?.botShape || '',
                  pillName: (document.querySelector('#appTitlebar .bot-tb-pill-name')?.textContent || '').trim(),
                  railMasterShape: document.querySelector('.bot-avatar-btn.is-master picture')?.dataset?.botShape || '',
                  flashLog: window.__rabbitFlashLog,
                })""")
                assert early_snap["pillShape"] == "closeup-calico", early_snap
                assert early_snap["pillName"] == "Vixi", early_snap
                assert early_snap["railMasterShape"] == "closeup-calico", early_snap
                assert early_snap["flashLog"]["sawRabbit"] is False, f"Rabbit flashed on cold load! {early_snap}"
                assert early_snap["flashLog"]["sawDefaultName"] is False, f"Default name flashed on cold load! {early_snap}"

                # Wait until /api/bot/workspace resolves and re-check flash log
                page.wait_for_function("() => Boolean(botState && botState.loaded)", timeout=10000)
                page.wait_for_timeout(150)
                cold_after = page.evaluate("() => window.__rabbitFlashLog")
                assert cold_after["sawRabbit"] is False and cold_after["sawDefaultName"] is False, cold_after

                # 2. Warm reload (localStorage populated + 850ms delayed /api/bot/workspace) -> ZERO rabbit flash!
                page.reload(wait_until="domcontentloaded")
                expect(page.locator("#appTitlebar .bot-tb-pill")).to_be_visible(timeout=15000)
                page.wait_for_function("() => Boolean(botState && botState.loaded)", timeout=10000)
                warm_after = page.evaluate("""() => ({
                  pillShape: document.querySelector('#appTitlebar .bot-tb-pill picture')?.dataset?.botShape || '',
                  pillName: (document.querySelector('#appTitlebar .bot-tb-pill-name')?.textContent || '').trim(),
                  cachedRoster: JSON.parse(localStorage.getItem('veeco.botGroupRoster.v1') || '[]'),
                  flashLog: window.__rabbitFlashLog,
                })""")
                assert warm_after["pillShape"] == "closeup-calico" and warm_after["pillName"] == "Vixi", warm_after
                assert len(warm_after["cachedRoster"]) >= 2 and warm_after["cachedRoster"][0]["shape"] == "closeup-calico", warm_after
                assert warm_after["flashLog"]["sawRabbit"] is False and warm_after["flashLog"]["sawDefaultName"] is False, warm_after

                page.unroute("**/api/bot/workspace*")
                page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); render(); }")
                page.wait_for_timeout(120)

                # 3. Idle state: data-bot-work-mode === 'idle' and ZERO running mascot CSS keyframe animations
                page.wait_for_timeout(250)
                idle_info = page.evaluate("""() => {
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const svg = pill?.querySelector('.bot-tb-pill-svg');
                  const anims = document.getAnimations().filter(a => pill && a.effect?.target && pill.contains(a.effect.target) && a.playState === 'running' && Boolean(a.animationName));
                  return {
                    mode: pill?.dataset?.botWorkMode || '',
                    animName: svg ? getComputedStyle(svg).animationName : '',
                    runningAnims: anims.map(a => a.animationName),
                  };
                }""")
                assert idle_info["mode"] == "idle", idle_info
                assert idle_info["animName"] == "none", idle_info
                assert idle_info["runningAnims"] == [], idle_info

                # 4. Distinct titlebar working animations per semantic work type + DOM picture preservation
                page.evaluate("() => { window.__origPillPic = document.querySelector('#appTitlebar .bot-tb-pill picture'); }")
                work_cases = [
                    ("code", "修复后端 sqlite 接口报错", "bot-tb-work-code"),
                    ("search", "排查渲染热路径原因调研", "bot-tb-work-search"),
                    ("browser", "优化页面样式与截图视觉布局", "bot-tb-work-browser"),
                    ("verify", "独立验收与回归测试核对", "bot-tb-work-verify"),
                    ("think", "制定架构设计与产品方案规划", "bot-tb-work-think"),
                ]
                seen_anim_names: set[str] = set()
                for expected_mode, title, expected_anim in work_cases:
                    res = page.evaluate(
                        """([title]) => {
                          data.tasks = [{
                            id: 't_mode_' + title.slice(0, 4),
                            line: 'veeco',
                            status: 'running',
                            title,
                            current_title: title,
                            flow: 'direct',
                            phases: ['执行'],
                            stage: 0,
                            archived_at: 0,
                          }];
                          botState.workspace.matters = [];
                          render();
                          const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                          const pic = pill?.querySelector('picture');
                          const svg = pill?.querySelector('.bot-tb-pill-svg');
                          const fx = pill?.querySelector('.bot-tb-work-fx > i');
                          return {
                            mode: pill?.dataset?.botWorkMode || '',
                            svgAnim: svg ? getComputedStyle(svg).animationName : '',
                            fxAnim: fx ? getComputedStyle(fx).animationName : '',
                            samePicNode: pic === window.__origPillPic,
                          };
                        }""",
                        [title],
                    )
                    assert res["mode"] == expected_mode, (expected_mode, res)
                    assert res["svgAnim"] == expected_anim, (expected_anim, res)
                    assert res["fxAnim"] != "none", (expected_mode, res)
                    assert res["samePicNode"] is True, f"Mode switch recreated <picture> DOM node: {res}"
                    seen_anim_names.add(res["svgAnim"])
                assert len(seen_anim_names) == 5, seen_anim_names

                # 5. Multi-task burst (4 concurrent tasks) populates multiple modes including 'dispatch'
                multi_res = page.evaluate("""() => {
                  data.tasks = [
                    { id: 'tm1', line: 'veeco', status: 'running', title: '修复后端接口报错', current_title: '修复后端接口报错', flow: 'dev', phases: ['研发'], stage: 0, archived_at: 0 },
                    { id: 'tm2', line: 'veeco', status: 'running', title: '排查渲染热路径原因调研', current_title: '排查渲染热路径原因调研', flow: 'research', phases: ['调研'], stage: 0, archived_at: 0 },
                    { id: 'tm3', line: 'veeco', status: 'running', title: '优化页面视觉与样式布局', current_title: '优化页面视觉与样式布局', flow: 'ui', phases: ['界面'], stage: 0, archived_at: 0 },
                    { id: 'tm4', line: 'veeco', status: 'running', title: '独立验收与回归测试核对', current_title: '独立验收与回归测试核对', flow: 'verify', phases: ['验收'], stage: 0, archived_at: 0 },
                  ];
                  render();
                  const wm = _resolveBotWorkMotionState(_getActiveBotMember());
                  return { mode: wm.mode, modes: wm.modes, activeCount: wm.activeCount };
                }""")
                assert multi_res["activeCount"] == 4, multi_res
                assert set(["code", "search", "browser", "verify", "dispatch"]).issubset(set(multi_res["modes"])), multi_res

                # 5b. Anti-clip / anti-seam geometry audit across ALL 8 work modes (rest + hover, 25 sampled frames each)
                # Switch to Tiki (closeup-otter, full-width bottom edge) inside .tb-island-cluster to match real UI
                tiki_btn = page.locator('.bot-avatar-btn:not(.is-master)').first
                if tiki_btn.is_visible():
                    tiki_btn.click()
                    page.wait_for_timeout(160)

                def _audit_all_work_modes(hovered: bool) -> dict:
                    return page.evaluate(
                        """([hovered]) => {
                          const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                          const wrap = pill?.querySelector('.bot-tb-mascot-wrap.is-closeup');
                          const svg = pill?.querySelector('.bot-tb-pill-svg.bot-closeup-avatar');
                          const img = svg?.querySelector('img');
                          const fx = wrap?.querySelector('.bot-tb-work-fx');
                          if (!pill || !wrap || !svg || !img) {
                            return { ok: false, reason: 'missing_elements' };
                          }
                          const modes = ['code', 'search', 'browser', 'verify', 'think', 'dispatch', 'celebrate', 'attention'];
                          const origMode = pill.dataset.botWorkMode || 'idle';
                          const pillRect = pill.getBoundingClientRect();
                          const wrapRect = wrap.getBoundingClientRect();
                          const fxRect = fx ? fx.getBoundingClientRect() : null;
                          const clipPath = getComputedStyle(img).clipPath || '';
                          const w = svg.offsetWidth;
                          const h = svg.offsetHeight;
                          const worst = {
                            minBottomMargin: Infinity,
                            minTopMargin: Infinity,
                            minLeftMargin: Infinity,
                            worstMode: '',
                            worstPct: 0,
                          };
                          const violations = [];
                          for (const mode of modes) {
                            pill.dataset.botWorkMode = mode;
                            void svg.offsetWidth;
                            const anims = svg.getAnimations().filter(a => a.animationName && a.animationName.startsWith('bot-tb-work-'));
                            if (!anims.length) {
                              violations.push({ mode, reason: 'no_animation' });
                              continue;
                            }
                            const anim = anims[0];
                            const timing = anim.effect.getTiming();
                            const dur = Number(timing.duration) || 4000;
                            anim.pause();
                            const origOrigin = getComputedStyle(svg).transformOrigin.split(' ').map(v => parseFloat(v) || 0);
                            const ox = origOrigin[0] ?? (w / 2);
                            const oy = origOrigin[1] ?? h;
                            for (let i = 0; i <= 24; i++) {
                              const pct = i / 24;
                              anim.currentTime = dur * pct;
                              const tf = getComputedStyle(svg).transform;
                              const mat = tf && tf !== 'none' ? new DOMMatrix(tf) : new DOMMatrix();
                              const mapPt = (lx, ly) => {
                                const p = new DOMPoint(lx - ox, ly - oy).matrixTransform(mat);
                                return { x: wrapRect.left + ox + p.x, y: wrapRect.top + oy + p.y };
                              };
                              // Check torso bottom corners (12%..88% width covers widest animal silhouettes) AND full box corners
                              const bl = mapPt(w * 0.10, h);
                              const br = mapPt(w * 0.90, h);
                              const tl = mapPt(w * 0.04, h * 0.02);
                              const tr = mapPt(w * 0.96, h * 0.02);
                              const bottomMargin = Math.min(bl.y, br.y) - pillRect.bottom;
                              const topMargin = Math.min(tl.y, tr.y) - pillRect.top;
                              const leftMargin = Math.min(tl.x, bl.x) - pillRect.left;
                              if (bottomMargin < worst.minBottomMargin) {
                                worst.minBottomMargin = bottomMargin;
                                worst.worstMode = mode;
                                worst.worstPct = Math.round(pct * 100);
                              }
                              if (topMargin < worst.minTopMargin) worst.minTopMargin = topMargin;
                              if (leftMargin < worst.minLeftMargin) worst.minLeftMargin = leftMargin;
                              if (bottomMargin < 0.8) {
                                violations.push({ mode, pct: Math.round(pct * 100), hovered, bottomMargin: Number(bottomMargin.toFixed(2)) });
                              }
                              if (topMargin < -0.5) {
                                violations.push({ mode, pct: Math.round(pct * 100), hovered, topMargin: Number(topMargin.toFixed(2)) });
                              }
                              if (leftMargin < -0.5) {
                                violations.push({ mode, pct: Math.round(pct * 100), hovered, leftMargin: Number(leftMargin.toFixed(2)) });
                              }
                            }
                            anim.play();
                          }
                          pill.dataset.botWorkMode = origMode;
                          return {
                            ok: violations.length === 0,
                            hovered,
                            clipPath,
                            fxClearOfEar: fxRect ? (fxRect.left >= wrapRect.right - 2.5) : true,
                            worst: {
                              minBottomMargin: Number(worst.minBottomMargin.toFixed(2)),
                              minTopMargin: Number(worst.minTopMargin.toFixed(2)),
                              minLeftMargin: Number(worst.minLeftMargin.toFixed(2)),
                              worstMode: worst.worstMode,
                              worstPct: worst.worstPct,
                            },
                            violations: violations.slice(0, 6),
                          };
                        }""",
                        [hovered],
                    )

                rest_audit = _audit_all_work_modes(False)
                assert rest_audit["ok"] is True, f"Mascot seam/clip violation at rest: {rest_audit}"
                assert rest_audit["fxClearOfEar"] is True, f"Work fx dot overlaps mascot ear: {rest_audit}"
                assert "0%" in rest_audit["clipPath"] or "0px" in rest_audit["clipPath"], rest_audit

                page.locator("#appTitlebar .bot-tb-pill").first.hover()
                page.wait_for_timeout(260)
                hover_audit = _audit_all_work_modes(True)
                assert hover_audit["ok"] is True, f"Mascot seam/clip violation on hover: {hover_audit}"
                page.mouse.move(10, 10)
                page.wait_for_timeout(240)

                # Visual screenshots of Dark / Light / Mobile 390x844 while working (including zoomed peak-tilt crop)
                if out_dir:
                    # Capture Tiki at exact peak tilt of 'search' (22%) and 'celebrate' (35%) to verify zero seam visually
                    for mode_name, frac, fname in [
                        ("search", 0.22, "mascot-otter-search-peak-dark.png"),
                        ("celebrate", 0.35, "mascot-otter-celebrate-peak-dark.png"),
                    ]:
                        page.evaluate(
                            """([modeName, frac]) => {
                              const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                              const svg = pill?.querySelector('.bot-tb-pill-svg');
                              if (!pill || !svg) return;
                              pill.dataset.botWorkMode = modeName;
                              void svg.offsetWidth;
                              const anim = svg.getAnimations().find(a => a.animationName && a.animationName.startsWith('bot-tb-work-'));
                              if (anim) {
                                anim.pause();
                                anim.currentTime = (Number(anim.effect.getTiming().duration) || 4000) * frac;
                              }
                            }""",
                            [mode_name, frac],
                        )
                        page.wait_for_timeout(60)
                        page.locator("#appTitlebar").screenshot(path=str(out_dir / fname))
                    # Resume normal master Vixi & live playback for standard screenshots
                    page.evaluate("""() => {
                      const svg = document.querySelector('#appTitlebar .bot-tb-pill-svg');
                      if (svg) svg.getAnimations().forEach(a => a.play());
                    }""")
                    master_btn = page.locator('.bot-avatar-btn.is-master').first
                    if master_btn.is_visible():
                        master_btn.click()
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(out_dir / "mascot-work-dark.png"))
                else:
                    master_btn = page.locator('.bot-avatar-btn.is-master').first
                    if master_btn.is_visible():
                        master_btn.click()
                        page.wait_for_timeout(120)

                # 6. T3 celebrate flash switches titlebar mascot to celebrate mode
                cel_res = page.evaluate("""() => {
                  window.__veecoTaskIslandTest.triggerFlash({ taskId: 'tm1', title: '后端接口修复', tone: 'ok', durationMs: 5000 });
                  const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                  const svg = pill?.querySelector('.bot-tb-pill-svg');
                  return {
                    mode: pill?.dataset?.botWorkMode || '',
                    svgAnim: svg ? getComputedStyle(svg).animationName : '',
                  };
                }""")
                assert cel_res["mode"] == "celebrate" and cel_res["svgAnim"] == "bot-tb-work-celebrate", cel_res
                page.evaluate("() => window.__veecoTaskIslandTest.clearFlash()")

                # 7. Chat thinking phases produce distinct animations in BOTH thinking row and titlebar
                phase_cases = [
                    ("route_vision", "bot-mascot-think-hop-vision", "search"),
                    ("upload", "bot-mascot-think-hop-upload", "browser"),
                    ("dispatch", "bot-mascot-think-hop-dispatch", "dispatch"),
                    ("followup", "bot-mascot-think-hop-followup", "verify"),
                    ("chat", "bot-mascot-think-hop", "think"),
                ]
                for ph, expected_bob_anim, expected_tb_mode in phase_cases:
                    ph_res = page.evaluate(
                        """([ph]) => {
                          isChatSending = true;
                          setBotThinkingPhase(ph, { targetBotId: 'master', targetMatterId: '' });
                          render();
                          const bob = document.querySelector('.bot-thinking-bob');
                          const shadow = document.querySelector('.bot-thinking-shadow');
                          const pill = document.querySelector('#appTitlebar .bot-tb-pill');
                          return {
                            bobAnim: bob ? getComputedStyle(bob).animationName : '',
                            shadowAnim: shadow ? getComputedStyle(shadow).animationName : '',
                            tbMode: pill?.dataset?.botWorkMode || '',
                          };
                        }""",
                        [ph],
                    )
                    assert ph_res["bobAnim"] == expected_bob_anim, (ph, ph_res)
                    assert "bot-mascot-think-shadow" in ph_res["shadowAnim"], (ph, ph_res)
                    assert ph_res["tbMode"] == expected_tb_mode, (ph, ph_res)
                if out_dir:
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(out_dir / "mascot-thinking-dark.png"))

                # 8. Unfocused window pauses all mascot working animations
                unfocused_res = page.evaluate("""() => {
                  document.documentElement.classList.add('is-win-unfocused');
                  const svg = document.querySelector('#appTitlebar .bot-tb-pill-svg');
                  const bob = document.querySelector('.bot-thinking-bob');
                  const st = {
                    tbState: svg ? getComputedStyle(svg).animationPlayState : '',
                    bobState: bob ? getComputedStyle(bob).animationPlayState : '',
                  };
                  document.documentElement.classList.remove('is-win-unfocused');
                  return st;
                }""")
                assert unfocused_res == {"tbState": "paused", "bobState": "paused"}, unfocused_res

                # 9. prefers-reduced-motion: reduce disables mascot work animations
                page.emulate_media(reduced_motion="reduce")
                page.wait_for_timeout(80)
                rm_res = page.evaluate("""() => {
                  const svg = document.querySelector('#appTitlebar .bot-tb-pill-svg');
                  const fx = document.querySelector('#appTitlebar .bot-tb-work-fx');
                  const bob = document.querySelector('.bot-thinking-bob');
                  return {
                    tbAnim: svg ? getComputedStyle(svg).animationName : '',
                    fxOpacity: fx ? getComputedStyle(fx).opacity : '',
                    bobAnim: bob ? getComputedStyle(bob).animationName : '',
                  };
                }""")
                assert rm_res == {"tbAnim": "none", "fxOpacity": "0", "bobAnim": "none"}, rm_res
                page.emulate_media(reduced_motion="no-preference")

                # Clear thinking state and check Light + Mobile 390x844 layout & screenshots
                page.evaluate("() => { isChatSending = false; clearBotThinkingState(); applyTheme('light'); render(); }")
                page.wait_for_timeout(150)
                light_overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
                assert not light_overflow, "Horizontal overflow in light mode"
                if out_dir:
                    page.screenshot(path=str(out_dir / "mascot-work-light.png"))

                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { applyTheme('dark'); render(); }")
                page.wait_for_timeout(150)
                mob_info = page.evaluate("""() => ({
                  overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
                  mobWorkMode: document.querySelector('.bot-v4-topbar .bot-tb-pill')?.dataset?.botWorkMode || '',
                })""")
                assert not mob_info["overflow"] and mob_info["mobWorkMode"] != "idle", mob_info
                if out_dir:
                    page.screenshot(path=str(out_dir / "mascot-work-mobile.png"))

                assert not console_errors, f"Console errors: {console_errors}"
                assert not page_errors, f"Page errors: {page_errors}"
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    print("PASS: verify_bot_mascot_work_motion_and_no_flash_ui")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()
    run_verify(args.out_dir)


if __name__ == "__main__":
    main()
