#!/usr/bin/env python3
"""E2E & visual verification: L1/L2 cascade menu uses dedicated selected highlight (no reserved checkmark column), distinct from hover, and renders Codex credits fallback cleanly."""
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
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS") or "/tmp/veeco-cascade-clean-shots")
    out_dir.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    base = f"http://127.0.0.1:{port}"

    with tempfile.TemporaryDirectory() as folder:
        bin_dir = Path(folder) / "bin"
        bin_dir.mkdir()
        for exe in ("codex", "claude", "agy", "hermes", "cursor-agent"):
            sh = bin_dir / exe
            sh.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
            sh.chmod(0o755)

        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_DISABLE_BACKGROUND_LOOPS": "1",
            "APLIOT_QUOTA_DISABLE_PROBE": "1",
        }

        from workbench import agent_quota, providers
        from workbench.store import Store, digest, now, uid

        st = Store(Path(folder))
        tok = "tok-cascade-clean"
        with st.tx() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(tok), now() + 3600, uid(), "本机桌面"))
            db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding:state',?)", (json.dumps({"completed": True, "dismissed": True}),))
            db.execute("INSERT OR REPLACE INTO meta VALUES('wf_hub:onboarding_completed','1')")
            agent_quota._save_persisted_snapshot(db, {
                "items": [],
                "by_agent": {
                    "codex": {
                        "agent_id": "codex",
                        "label": "Codex",
                        "kind": "cli",
                        "supported": True,
                        "status": "exhausted",
                        "plan": "Pro",
                        "summary_text": "0%",
                        "min_remaining_pct": 0,
                        "groups": [
                            {
                                "name": "Codex 额度",
                                "windows": [{"id": "codex:primary", "label": "周限额", "remaining_pct": 0, "used_pct": 100}],
                            }
                        ],
                        "credits": {
                            "label": "Credits",
                            "display": "29,246 credits",
                            "amount": 29246,
                            "unit": "credits",
                            "unlimited": False,
                        },
                        "manage_url": "https://chatgpt.com/codex/settings/usage",
                        "source": "codex_app_server",
                        "note": "",
                        "updated_at": int(time.time()),
                        "error": "",
                    },
                    "antigravity": {
                        "agent_id": "antigravity",
                        "label": "Antigravity",
                        "kind": "cli",
                        "supported": True,
                        "status": "exhausted",
                        "plan": "",
                        "summary_text": "0%",
                        "min_remaining_pct": 0,
                        "groups": [
                            {
                                "name": name,
                                "windows": [
                                    {"label": "周限额", "short_label": "周", "remaining_pct": week},
                                    {"label": "5h 限额", "short_label": "5h", "remaining_pct": short},
                                ],
                            }
                            for name, week, short in [
                                ("Claude and GPT models", 35, 0),
                                ("Gemini Models", 39, 93),
                            ]
                        ],
                        "credits": None,
                        "manage_url": "",
                        "source": "agy_cli",
                        "note": "",
                        "updated_at": int(time.time()),
                        "error": "",
                    },
                },
                "updated_at": int(time.time()),
                "ttl_seconds": 3600,
                "refreshing": False,
            })
            for ag in ("codex", "claude", "antigravity"):
                providers.save_cli_settings(db, st.root, {"agent": ag, "enabled": True, "binary": str(bin_dir / ("agy" if ag == "antigravity" else ag))})
            providers._save_persisted_cli_models(db, "antigravity", [
                {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
                {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
                {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
                {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
                {"id": "gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon)"},
                {"id": "claude-opus-5-5", "label": "Claude Opus 5.5"},
                {"id": "gemini-4-carbon-high", "label": "Gemini 4 Carbon (High)"},
                {"id": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
                {"id": "gemini-4-carbon-low", "label": "Gemini 4 Carbon (Low)"},
            ])
            providers._save_persisted_cli_models(db, "codex", [
                {"id": "gpt-5.4", "label": "GPT-5.4", "efforts": ["low", "medium", "high", "xhigh"], "default_effort": "medium"},
            ])

        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py"), "serve", "--data", folder, "--host", "127.0.0.1", "--port", str(port), "--no-worker"],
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
                page.evaluate("() => command('newthread')")
                page.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")

                # 1. Open cascade BEFORE selecting Antigravity -> select Antigravity / Gemini 4 Neon / 高
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop = page.locator("#apPopover.is-exec-cascade")
                pop.wait_for(state="visible")
                page.wait_for_timeout(160)
                pop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
                pop.locator(".ap-cascade-panel.is-level-2.is-fused-panel").wait_for(state="visible")
                pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-fam="v:gemini-4-neon"]').click()
                pop.locator('.ap-effort-stop[data-cascade-l3-variant="gemini-4-neon-high"]').click()
                page.keyboard.press("Escape")
                pop.wait_for(state="detached")

                # Trigger button itself shows chosen model + effort
                trig_lbl = page.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text().strip()
                assert "Gemini 4 Neon" in trig_lbl and "高" in trig_lbl, trig_lbl

                # 2. Re-open cascade AFTER selecting Antigravity Gemini 4 Neon 高 -> verify L1, L2, L3 pure core subjects!
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop.wait_for(state="visible")
                page.wait_for_timeout(180)
                page.screenshot(path=str(out_dir / "01-cascade-l1-after-select-dark.png"))

                agy_row_info = page.evaluate("""() => {
                  const opt = document.querySelector('#apPopover .ap-cascade-l1-opt[data-value="antigravity"]');
                  const codexOpt = document.querySelector('#apPopover .ap-cascade-l1-opt[data-value="codex"]');
                  if (!opt || !codexOpt) return null;
                  const wrap = opt.closest('.ap-cascade-row-wrap');
                  const title = opt.querySelector('.ap-opt-title');
                  const badges = [...opt.querySelectorAll('.ap-opt-badge')].map(b => b.textContent.trim());
                  const codexQuota = codexOpt.querySelector('.ap-opt-quota');
                  const drill = opt.parentElement.querySelector('.ap-cascade-drill-btn');
                  const tr = title.getBoundingClientRect();
                  const dr = drill ? drill.getBoundingClientRect() : null;
                  const cr = codexQuota ? codexQuota.getBoundingClientRect() : null;
                  const codexDrill = codexOpt.parentElement.querySelector('.ap-cascade-drill-btn');
                  const cdr = codexDrill ? codexDrill.getBoundingClientRect() : null;
                  return {
                    titleText: title.textContent.trim(),
                    badges,
                    titleWidth: tr.width,
                    checkCount: document.querySelectorAll('#apPopover .ap-opt-check').length,
                    selected: opt.classList.contains('is-selected') && Boolean(wrap && wrap.classList.contains('is-selected')),
                    selectedBg: wrap ? getComputedStyle(wrap).backgroundColor : '',
                    selectedShadow: wrap ? getComputedStyle(wrap).boxShadow : '',
                    gapToDrill: dr ? (dr.left - tr.right) : 0,
                    codexQuotaText: codexQuota ? codexQuota.textContent.trim() : '',
                    codexQuotaExhausted: Boolean(codexQuota && codexQuota.classList.contains('is-exhausted')),
                    codexQuotaGapToDrill: (cr && cdr) ? (cdr.left - cr.right) : -1,
                  };
                }""")
                assert pop.locator('[data-value="antigravity"] .ap-opt-quota').inner_text() == "39%"
                assert pop.locator('.ap-cascade-usage-btn .ap-opt-quota').inner_text() == "周 39% · 5h 93%"
                assert not page.locator('[data-picker-trigger="agentExecAgent"] .ap-quota-alert-dot').count()
                for model, summary in [
                    ("gemini-pro-orchestrator-neon", "39%"),
                    ("orchestrator-neon-high-preview", "39%"),
                    ("claude-opus-5-5-high", "0%"),
                    ("gpt-5", "0%"),
                    ("unknown", ""),
                ]:
                    quota = page.evaluate("""model => {
                      const view = effectiveQuotaView(getAgentQuota('antigravity'), model);
                      return [view.summary, quotaLowAlertFor('antigravity', model)?.level || ''];
                    }""", model)
                    assert quota == [summary, "exhausted" if summary == "0%" else ""], (model, quota)
                assert agy_row_info and agy_row_info["selected"], agy_row_info
                assert agy_row_info["titleText"] == "Antigravity", agy_row_info
                assert agy_row_info["badges"] == [], agy_row_info
                assert agy_row_info["checkCount"] == 0, agy_row_info
                assert agy_row_info["titleWidth"] >= 60 and agy_row_info["gapToDrill"] >= 4, agy_row_info
                assert agy_row_info["codexQuotaText"] == "29,246 credits", agy_row_info
                assert not agy_row_info["codexQuotaExhausted"], agy_row_info
                assert 2 <= agy_row_info["codexQuotaGapToDrill"] <= 14, agy_row_info

                # Auto-opened fused panel -> verify L2 model subject & bottom effort slider stops!
                pop.locator(".ap-cascade-panel.is-level-2.is-fused-panel").wait_for(state="visible")
                page.wait_for_timeout(140)
                page.screenshot(path=str(out_dir / "02-cascade-l1-l2-l3-dark.png"))

                l2_l3_info = page.evaluate("""() => {
                  const l2 = document.querySelector('#apPopover .ap-cascade-l2-opt[data-cascade-fam="v:gemini-4-neon"]');
                  const l2Wrap = l2 ? l2.closest('.ap-cascade-row-wrap') : null;
                  const lbls = [...document.querySelectorAll('#apPopover .ap-effort-dock .ap-effort-lbl')];
                  return {
                    l2Text: l2 ? l2.innerText.trim() : '',
                    l2Badges: l2 ? [...l2.querySelectorAll('.ap-opt-badge')].map(b => b.textContent.trim()) : ['missing'],
                    l2Selected: Boolean(l2 && l2.classList.contains('is-selected') && l2Wrap && l2Wrap.classList.contains('is-selected')),
                    l2SelectedBg: l2Wrap ? getComputedStyle(l2Wrap).backgroundColor : '',
                    checkCount: document.querySelectorAll('#apPopover .ap-opt-check').length,
                    effortLabels: lbls.map(el => el.innerText.trim()),
                    l3PanelCount: document.querySelectorAll('#apPopover .ap-cascade-panel.is-level-3').length,
                  };
                }""")
                assert l2_l3_info["l2Text"] == "Gemini 4 Neon", l2_l3_info
                assert l2_l3_info["l2Badges"] == [] and l2_l3_info["l2Selected"], l2_l3_info
                assert l2_l3_info["checkCount"] == 0, l2_l3_info
                assert l2_l3_info["effortLabels"] == ["低", "中", "高", "超高"], l2_l3_info
                assert l2_l3_info["l3PanelCount"] == 0, l2_l3_info

                # Switch groups with the menu open. Both badges and the trigger must update.
                for model_label, badge, detail, exhausted in [
                    ("Claude Opus 5.5", "0%", "周 35% · 5h 0%", True),
                    ("Orchestrator (Neon)", "39%", "周 39% · 5h 93%", False),
                ]:
                    pop.get_by_role("menuitemradio", name=model_label, exact=True).click()
                    left = pop.locator('[data-value="antigravity"] .ap-opt-quota')
                    right = pop.locator('.ap-cascade-usage-btn .ap-opt-quota')
                    assert left.inner_text() == badge and right.inner_text() == detail
                    assert ("is-exhausted" in left.get_attribute("class")) == exhausted
                    assert bool(page.locator('[data-picker-trigger="agentExecAgent"] .ap-quota-alert-dot').count()) == exhausted
                panels = pop.locator(".ap-cascade-panel").all()
                boxes = [panel.bounding_box() for panel in panels]
                left = min(box["x"] for box in boxes)
                top = min(box["y"] for box in boxes)
                page.screenshot(path=str(out_dir / "antigravity-quota.png"), clip={
                    "x": left, "y": top,
                    "width": max(box["x"] + box["width"] for box in boxes) - left,
                    "height": max(box["y"] + box["height"] for box in boxes) - top,
                })

                # Hover Codex while Antigravity stays selected -> verify selected vs hover/expanded distinction!
                pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
                page.wait_for_timeout(160)
                page.screenshot(path=str(out_dir / "02b-cascade-selected-vs-hover-dark.png"))
                dark_contrast = page.evaluate("""() => {
                  const selWrap = document.querySelector('#apPopover .ap-cascade-l1-opt[data-value="antigravity"]')?.closest('.ap-cascade-row-wrap');
                  const hovWrap = document.querySelector('#apPopover .ap-cascade-l1-opt[data-value="codex"]')?.closest('.ap-cascade-row-wrap');
                  return {
                    selBg: selWrap ? getComputedStyle(selWrap).backgroundColor : '',
                    selShadow: selWrap ? getComputedStyle(selWrap).boxShadow : '',
                    hovBg: hovWrap ? getComputedStyle(hovWrap).backgroundColor : '',
                    hovShadow: hovWrap ? getComputedStyle(hovWrap).boxShadow : '',
                    hovExpanded: Boolean(hovWrap && hovWrap.classList.contains('is-expanded')),
                  };
                }""")
                assert dark_contrast["hovExpanded"], dark_contrast
                assert dark_contrast["selBg"] != dark_contrast["hovBg"], dark_contrast
                assert dark_contrast["selShadow"] != dark_contrast["hovShadow"], dark_contrast

                # 3. Light mode check (including selected vs hover contrast)
                page.keyboard.press("Escape")
                page.wait_for_timeout(80)
                page.evaluate("document.documentElement.dataset.theme = 'light'")
                page.wait_for_timeout(80)
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop.wait_for(state="visible")
                pop.locator(".ap-cascade-panel.is-level-2.is-fused-panel").wait_for(state="visible")
                page.wait_for_timeout(160)
                page.screenshot(path=str(out_dir / "03-cascade-l1-l2-l3-light.png"))
                pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
                page.wait_for_timeout(160)
                page.screenshot(path=str(out_dir / "03b-cascade-selected-vs-hover-light.png"))
                light_contrast = page.evaluate("""() => {
                  const selWrap = document.querySelector('#apPopover .ap-cascade-l1-opt[data-value="antigravity"]')?.closest('.ap-cascade-row-wrap');
                  const hovWrap = document.querySelector('#apPopover .ap-cascade-l1-opt[data-value="codex"]')?.closest('.ap-cascade-row-wrap');
                  return {
                    selBg: selWrap ? getComputedStyle(selWrap).backgroundColor : '',
                    selShadow: selWrap ? getComputedStyle(selWrap).boxShadow : '',
                    hovBg: hovWrap ? getComputedStyle(hovWrap).backgroundColor : '',
                    hovShadow: hovWrap ? getComputedStyle(hovWrap).boxShadow : '',
                    hovExpanded: Boolean(hovWrap && hovWrap.classList.contains('is-expanded')),
                  };
                }""")
                assert light_contrast["hovExpanded"], light_contrast
                assert light_contrast["selBg"] != light_contrast["hovBg"], light_contrast
                assert light_contrast["selShadow"] != light_contrast["hovShadow"], light_contrast

                # 4. Mobile 390x844 2-level drill-down check
                mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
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
                  command('newthread');
                }""")
                mob.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
                mob.locator('[data-picker-trigger="agentExecAgent"]').click()
                mpop = mob.locator("#apPopover.is-exec-cascade")
                mpop.wait_for(state="visible")
                mpop.locator('[data-cascade-drill-l1="antigravity"]').click()
                mpop.locator('[data-cascade-fam="v:gemini-4-neon"]').click()
                mpop.locator('.ap-effort-stop[data-cascade-l3-variant="gemini-4-neon-high"]').click()
                mob.keyboard.press("Escape")
                mpop.wait_for(state="detached")
                mob.locator('[data-picker-trigger="agentExecAgent"]').click()
                mpop.wait_for(state="visible")
                mob.wait_for_timeout(160)
                mob_agy_title = mpop.locator('.ap-cascade-l1-opt[data-value="antigravity"] .ap-opt-title').inner_text().strip()
                assert mpop.locator('[data-value="antigravity"] .ap-opt-quota').inner_text() == "39%"
                assert mob_agy_title == "Antigravity", mob_agy_title
                assert mpop.locator('.ap-opt-check').count() == 0
                assert mob.evaluate("() => document.documentElement.scrollWidth - window.innerWidth") <= 0
                mob.screenshot(path=str(out_dir / "04-mobile-cascade-l1.png"))

                browser.close()

            assert not console_errors, f"Console errors: {console_errors}"
            assert not page_errors, f"Page errors: {page_errors}"
            print("verify_cascade_clean_subject_ui: ALL CHECKS PASSED ->", out_dir)
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()


if __name__ == "__main__":
    main()
