#!/usr/bin/env python3
"""E2E & visual verification: L1/L2/L3 cascade menu rows strictly show core subject + checkmark before and after selection."""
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
        }

        from workbench import providers
        from workbench.store import Store, digest, now, uid

        st = Store(Path(folder))
        tok = "tok-cascade-clean"
        with st.tx() as db:
            db.execute("INSERT INTO sessions VALUES(?,?,?,?)", (digest(tok), now() + 3600, uid(), "本机桌面"))
            db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding:state',?)", (json.dumps({"completed": True, "dismissed": True}),))
            db.execute("INSERT OR REPLACE INTO meta VALUES('wf_hub:onboarding_completed','1')")
            for ag in ("codex", "claude", "antigravity"):
                providers.save_cli_settings(db, st.root, {"agent": ag, "enabled": True, "binary": str(bin_dir / ("agy" if ag == "antigravity" else ag))})
            providers._save_persisted_cli_models(db, "antigravity", [
                {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
                {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
                {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
                {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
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
                page.locator('.sb-newchat[data-cmd="newthread"]').click()
                page.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")

                # 1. Open cascade BEFORE selecting Antigravity -> select Antigravity / Gemini 4 Neon / 高
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop = page.locator("#apPopover.is-exec-cascade")
                pop.wait_for(state="visible")
                page.wait_for_timeout(160)
                pop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
                pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
                pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-fam="v:gemini-4-neon"]').hover()
                pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
                pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-variant="gemini-4-neon-high"]').click()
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
                  if (!opt) return null;
                  const title = opt.querySelector('.ap-opt-title');
                  const check = opt.querySelector('.ap-opt-check');
                  const badges = [...opt.querySelectorAll('.ap-opt-badge')].map(b => b.textContent.trim());
                  const tr = title.getBoundingClientRect();
                  const cr = check.getBoundingClientRect();
                  return {
                    text: opt.innerText.trim(),
                    titleText: title.textContent.trim(),
                    badges,
                    titleWidth: tr.width,
                    gapToCheck: cr.left - tr.right,
                    selected: opt.classList.contains('is-selected'),
                  };
                }""")
                assert agy_row_info and agy_row_info["selected"], agy_row_info
                assert agy_row_info["text"] == "Antigravity", agy_row_info
                assert agy_row_info["badges"] == [], agy_row_info
                assert agy_row_info["titleWidth"] >= 60 and agy_row_info["gapToCheck"] >= 4, agy_row_info

                # Hover Antigravity -> L2 & L3 open -> verify L2 & L3 pure core subjects!
                pop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
                pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
                pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-fam="v:gemini-4-neon"]').hover()
                pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
                page.wait_for_timeout(140)
                page.screenshot(path=str(out_dir / "02-cascade-l1-l2-l3-dark.png"))

                l2_l3_info = page.evaluate("""() => {
                  const l2 = document.querySelector('#apPopover .ap-cascade-l2-opt[data-cascade-fam="v:gemini-4-neon"]');
                  const l3s = [...document.querySelectorAll('#apPopover .ap-cascade-panel.is-level-3 .ap-mp-depth-opt')];
                  return {
                    l2Text: l2 ? l2.innerText.trim() : '',
                    l2Badges: l2 ? [...l2.querySelectorAll('.ap-opt-badge')].map(b => b.textContent.trim()) : ['missing'],
                    l2Selected: Boolean(l2 && l2.classList.contains('is-selected')),
                    l3Texts: l3s.map(el => el.innerText.trim()),
                    l3SmallCount: document.querySelectorAll('#apPopover .ap-cascade-panel.is-level-3 .ap-mp-depth-main small').length,
                  };
                }""")
                assert l2_l3_info["l2Text"] == "Gemini 4 Neon", l2_l3_info
                assert l2_l3_info["l2Badges"] == [] and l2_l3_info["l2Selected"], l2_l3_info
                assert l2_l3_info["l3Texts"] == ["低", "中", "高", "超高"], l2_l3_info
                assert l2_l3_info["l3SmallCount"] == 0, l2_l3_info

                # 3. Light mode check
                page.keyboard.press("Escape")
                page.wait_for_timeout(80)
                page.evaluate("document.documentElement.dataset.theme = 'light'")
                page.wait_for_timeout(80)
                page.locator('[data-picker-trigger="agentExecAgent"]').click()
                pop.wait_for(state="visible")
                pop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
                pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
                pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-fam="v:gemini-4-neon"]').hover()
                pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
                page.wait_for_timeout(160)
                page.screenshot(path=str(out_dir / "03-cascade-l1-l2-l3-light.png"))

                # 4. Mobile 390x844 drill-down check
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
                mpop.locator('[data-cascade-drill-l2="v:gemini-4-neon"]').click()
                mpop.locator('[data-cascade-l3-variant="gemini-4-neon-high"]').click()
                mpop.wait_for(state="detached")
                mob.locator('[data-picker-trigger="agentExecAgent"]').click()
                mpop.wait_for(state="visible")
                mob.wait_for_timeout(160)
                mob_agy_txt = mpop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').inner_text().strip()
                assert mob_agy_txt == "Antigravity", mob_agy_txt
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
