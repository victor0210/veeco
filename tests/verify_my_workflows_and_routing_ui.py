"""Playwright E2E + visual self-review for Default Engine Priority, Dual-Role Routing, and My Workflows (IR v2)."""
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
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-my-workflows-shots"))


def _assert_no_bare_selects(page, label=""):
    bad = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.closest('.select-pill.is-custom-picker')) return false;
        const st = getComputedStyle(s);
        if (st.display === 'none' || st.visibility === 'hidden') return false;
        const r = s.getBoundingClientRect();
        return r.width > 2 && r.height > 2;
    }).length""")
    assert bad == 0, f"[{label}] Found {bad} visible bare <select> element(s)"


def _assert_no_inline_styles_in_new_ui(page, label=""):
    bad = page.evaluate("""() => {
        const els = document.querySelectorAll('.mw-shell [style], .rpm-orch-card [style], .rc-default-strip [style]');
        // Allowed: transform positioned by JS on .mw-cnode
        return Array.from(els).filter(el => !el.classList.contains('mw-cnode')).length;
    }""")
    assert bad == 0, f"[{label}] Found {bad} unexpected inline style attribute(s)"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "auto",
            "DEEPSEEK_API_KEY": "",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_HOST_AGENT_SCAN": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), sync_playwright() as p:
        s = Store(folder)
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            providers.save_cli_settings(db, s.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "claude", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "antigravity", "enabled": True})
            providers.save_provider(db, s.root, {
                "create_custom": True,
                "slug": "ollama",
                "label": "本机 Ollama",
                "protocol": "openai",
                "base_url": "http://127.0.0.1:11434/v1",
                "model": "qwen3:4b-instruct-2507-q4_K_M",
                "key_optional": True,
                "enabled": True,
                "worker_enabled": False,
                "set_active": False,
            })
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-mw"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-mw"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        try:
            ctx_desk = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            ctx_mob = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            b = ctx_desk.new_page()
            a = ctx_mob.new_page()
            for pg, tag in ((b, "desktop"), (a, "mobile")):
                pg.set_default_timeout(12000)
                pg.on("pageerror", lambda err, t=tag: errors.append(f"{t}:pageerror:{err}"))
                pg.on("console", lambda msg, t=tag: errors.append(f"{t}:console:{msg.text}") if ("Content Security Policy" in msg.text or msg.type == "error") else None)

            # 1) Agent chat default engine must be first Agent (Codex), NOT local Ollama and NOT 对话助手
            b.goto(url + "/#pair=desk-mw", wait_until="domcontentloaded")
            b.locator("#agentInput").wait_for(state="visible")
            b.evaluate("applyTheme('dark'); render();")
            sb_colors = b.evaluate("""() => {
                const ico = document.querySelector('#sidebar .sb-newchat .sb-newchat-ico');
                const lbl = document.querySelector('#sidebar .sb-newchat .sb-newchat-label');
                return { ico: ico && getComputedStyle(ico).color, lbl: lbl && getComputedStyle(lbl).color };
            }""")
            assert sb_colors["ico"] and sb_colors["ico"] == sb_colors["lbl"], f"Sidebar newchat icon color must match label: {sb_colors}"
            trig_txt = b.locator('[data-picker-trigger="agentExecAgent"]').inner_text()
            assert "Ollama" not in trig_txt, f"Default composer engine must NOT be local Ollama, got: {trig_txt}"
            assert "对话助手" not in trig_txt, f"Default composer engine must NOT be 对话助手, got: {trig_txt}"
            assert "Codex" in trig_txt, f"Expected first Agent (Codex) selected by default, got: {trig_txt}"
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            b.locator("#apPopover").wait_for(state="visible")
            pop_txt = b.locator("#apPopover").inner_text()
            assert "工作台对话助手" not in pop_txt, f"工作台对话助手 must be removed from picker: {pop_txt}"
            assert b.locator('#apPopover .ap-cascade-l1-opt.is-selected[data-value="codex"]').count() == 1, "First enabled Agent must be selected"
            b.screenshot(path=str(OUT_DIR / "00-composer-dropdown-no-chat-dark.png"))
            b.keyboard.press("Escape")

            # 2) Settings -> Routing Policy & Dual-Role Orchestrator Modal
            b.get_by_role("button", name="接入与设置", exact=True).click()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .rc-default-strip").wait_for(state="visible")
            _assert_no_bare_selects(b, "settings-routing-dark")
            b.screenshot(path=str(OUT_DIR / "01-routing-default-strip-dark.png"))

            # Open New Routing Profile Modal -> verify Orchestrator + Executor dual-role default
            b.locator('#settingsModalRoot [data-cmd="newroutingprofile"]').first.click()
            b.locator("#routingProfileModalBody .rpm-orch-card").wait_for(state="visible")
            _assert_no_bare_selects(b, "routing-orch-modal")
            b.fill("#routingProfileName", "强统筹快执行")
            b.screenshot(path=str(OUT_DIR / "02-orchestrator-modal-dark.png"))
            b.locator('#routingProfileModalBody [data-cmd="saveroutingprofilemodal"]').click()
            b.locator("#settingsModalRoot .rc-prof-row", has_text="强统筹快执行").wait_for(state="visible")
            b.locator("#settingsModalRoot .set-modal-close").click()

            # 3) My Workflows: Empty Template Gallery icons (Dark + Light + Mobile) -> Prompt-create -> Canvas -> Schema Inspector -> Run & Human Gate Approve
            b.locator('#nav [data-cmd="page"][data-key="workflow"]').click()
            b.locator("#myWorkflowsShell .mw-empty-stage").wait_for(state="visible")
            assert b.locator("#myWorkflowsShell .mw-tpl-card .mw-tpl-ico svg").count() == 4, "Each of 4 workflow demo cards must render a paired icon"
            assert b.locator("#myWorkflowsShell .mw-tpl-card .mw-tpl-step .mw-tpl-step-ico svg").count() >= 18, "Each workflow demo step pill must render its node icon"
            _assert_no_inline_styles_in_new_ui(b, "mw-empty-gallery-dark")
            b.screenshot(path=str(OUT_DIR / "02b-my-workflows-empty-templates-dark.png"))
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "02c-my-workflows-empty-templates-light.png"))
            b.evaluate("applyTheme('dark'); render();")
            b.wait_for_timeout(100)

            # Mobile 390x844 empty gallery check before creating workflows
            a.goto(url + "/#pair=mob-mw", wait_until="domcontentloaded")
            a.wait_for_timeout(350)
            a.evaluate("page='workflow'; render();")
            a.locator("#myWorkflowsShell .mw-empty-stage").wait_for(state="visible")
            overflow_empty = a.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
            assert not overflow_empty, "Mobile My Workflows empty gallery must have zero horizontal overflow"
            a.screenshot(path=str(OUT_DIR / "02d-mobile-my-workflows-empty-390.png"))

            b.fill("#mwPromptInput", "每天工作日9点订阅飞书消息，用Python脚本去重清洗，任务分解，人工审核后派Codex执行并做结果Review")
            b.locator('#mwPromptForm button[type="submit"]').click()
            b.locator(".mw-plan-preview").wait_for(state="visible")
            b.locator('.mw-plan-acts [data-cmd="mwapplyplan"][data-key="new"]').click()
            b.locator(".mw-canvas-wrap .mw-cnode").first.wait_for(state="visible")
            node_count = b.locator(".mw-canvas-wrap .mw-cnode").count()
            assert node_count >= 5, f"Expected >=5 nodes from prompt compile, got {node_count}"

            # Click Python script node -> verify SchemaForm Inspector & zero bare <select>
            b.locator('.mw-cnode[data-mw-node-id] .mw-cnode-body').nth(1).click()
            b.locator("#mwInspectorBody .sf-form").wait_for(state="visible")
            _assert_no_bare_selects(b, "mw-inspector-dark")
            _assert_no_inline_styles_in_new_ui(b, "mw-canvas-dark")
            b.screenshot(path=str(OUT_DIR / "03-my-workflows-canvas-inspector-dark.png"))

            # Light theme check
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "04-my-workflows-canvas-inspector-light.png"))

            # Open Add Node Palette
            b.locator('[data-cmd="mwtoggleaddmenu"]').first.click()
            b.locator(".mw-node-palette").wait_for(state="visible")
            b.screenshot(path=str(OUT_DIR / "05-my-workflows-node-palette-light.png"))
            b.locator('.mw-node-palette [data-cmd="mwtoggleaddmenu"]').click()

            # Switch to Runs tab -> execute real Python script -> pause at Human Gate -> approve
            b.locator('[data-cmd="mwview"][data-key="runs"]').click()
            b.locator("#mwRunInput").wait_for(state="visible")
            b.fill("#mwRunInput", "修复登录超时\n同步飞书文档\n修复登录超时")
            b.locator('[data-cmd="mwrun"]').click()
            b.locator(".mw-gate-card").wait_for(state="visible")
            b.screenshot(path=str(OUT_DIR / "06-my-workflows-run-gate-light.png"))
            b.locator('[data-cmd="mwgateapprove"]').click()
            b.locator(".mw-run-detail .mw-status-pill.is-ok").first.wait_for(state="visible")

            # 4) Mobile 390x844 check: zero horizontal overflow + clean step list
            a.goto(url + "/#pair=mob-mw", wait_until="domcontentloaded")
            a.wait_for_timeout(400)
            a.evaluate("page='workflow'; render();")
            a.locator("#myWorkflowsShell").wait_for(state="visible")
            a.locator('[data-cmd="mwview"][data-key="list"]').click()
            a.locator(".mw-step-list-wrap").wait_for(state="visible")
            _assert_no_bare_selects(a, "mobile-my-workflows")
            overflow = a.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1")
            assert not overflow, "Mobile My Workflows view must have zero horizontal overflow"
            a.screenshot(path=str(OUT_DIR / "07-mobile-my-workflows-390.png"))

            # 5) Fresh Onboarding Optical Sonar Scan & 1-Step Default Engine Finish (Dark + Light)
            b.evaluate("applyTheme('dark'); openWorkflowOnboarding({ mode: 'live' });")
            b.locator("#workflowOnboardRoot .wf-ob-radar-stage .wf-sonar-field").wait_for(state="visible")
            assert b.locator("#workflowOnboardRoot .wf-ob-zero-badges").count() == 0, "Useless zero-count badges must be removed"
            assert b.locator("#workflowOnboardRoot .wf-ob-foot").count() == 0, "Bottom footer must stay hidden before scan"
            b.screenshot(path=str(OUT_DIR / "08-onboarding-radar-idle-dark.png"))
            # Trigger in-place radar scanning transition after idle spin and assert ZERO vertical layout shift (<= 0.5px) + beam/node phase lock
            b.wait_for_timeout(420)
            before_top = b.evaluate("document.querySelector('#workflowOnboardRoot .wf-sonar-field').getBoundingClientRect().top")
            b.evaluate("workflowHubState.ob.scanning = true; _wfTransitionRadarToScanning(workflowHubState.ob);")
            b.locator("#workflowOnboardRoot .wf-ob-radar-stage.is-scanning .wf-radar-live-msg").wait_for(state="visible")
            after_top = b.evaluate("document.querySelector('#workflowOnboardRoot .wf-sonar-field').getBoundingClientRect().top")
            assert abs(after_top - before_top) <= 0.5, f"Sonar field shifted vertically on scan start: {before_top} -> {after_top}"
            b.wait_for_timeout(180)
            phase_check = b.evaluate("""() => {
                const field = document.querySelector('#workflowOnboardRoot .wf-sonar-field');
                const beam = field.querySelector('.wf-sonar-beam');
                const ba = beam.getAnimations()[0];
                const beamDeg = ((((ba?.currentTime || 0) % 10000) + 10000) % 10000) / 10000 * 360;
                const fr = field.getBoundingClientRect();
                const cx = fr.left + fr.width / 2, cy = fr.top + fr.height / 2;
                const litBehind = [];
                field.querySelectorAll('.wf-sonar-node').forEach(n => {
                    const op = parseFloat(getComputedStyle(n).opacity || '0');
                    if (op > 0.70) {
                        const nr = n.getBoundingClientRect();
                        const ang = ((Math.atan2((nr.left + nr.width / 2) - cx, -((nr.top + nr.height / 2) - cy)) * 180) / Math.PI + 360) % 360;
                        const behind = ((beamDeg - ang) % 360 + 360) % 360;
                        litBehind.push({ cls: n.className, op: Number(op.toFixed(2)), behind: Number(behind.toFixed(1)) });
                    }
                });
                return { beamDeg: Number(beamDeg.toFixed(1)), litBehind };
            }""")
            for item in phase_check["litBehind"]:
                assert 0 <= item["behind"] <= 95, f"Lit sonar node out of phase with beam: {phase_check}"
            b.screenshot(path=str(OUT_DIR / "09-onboarding-radar-scanning-dark.png"))
            b.evaluate("applyTheme('light'); renderWorkflowOnboardingOverlay();")
            b.wait_for_timeout(80)
            b.screenshot(path=str(OUT_DIR / "10-onboarding-radar-scanning-light.png"))
            # Run real scan and check 1-step default engine picker + 立即开始使用 button
            b.evaluate("applyTheme('dark'); workflowHubState.ob.scanning = false; _wfObRunScan();")
            b.locator("#workflowOnboardRoot .wf-ob-split").wait_for(state="visible", timeout=15000)
            b.locator("#workflowOnboardRoot [data-picker-trigger='wfObDefaultEngine']").wait_for(state="visible")
            _assert_no_bare_selects(b, "onboarding-scanned-dark")
            assert b.locator("#workflowOnboardRoot [data-cmd='wfobcomplete']").is_visible(), "Expected direct 立即开始使用 button"
            b.screenshot(path=str(OUT_DIR / "11-onboarding-scanned-default-picker-dark.png"))
            # Open inline detail config for Antigravity (single sub-field + object models) & verify zero [object Object]
            b.evaluate("""() => {
                const agy = (workflowHubState.ob.discovery?.builtin_agents || []).find(a => a.id === 'antigravity');
                if (agy && (!agy.models || !agy.models.length)) {
                    agy.models = [
                        { id: 'gemini-4-neon-high', label: 'Gemini 4 Neon (High)' },
                        { id: 'gemini-4-neon-xhigh', label: 'Gemini 4 Neon (XHigh)' },
                    ];
                }
                renderWorkflowOnboardingOverlay();
            }""")
            b.locator('#workflowOnboardRoot [data-cmd="wfobtogglecfg"][data-key="builtin:antigravity"]').click()
            b.locator("#workflowOnboardRoot .wf-detail-cfg").wait_for(state="visible")
            _assert_no_bare_selects(b, "onboarding-agent-detail-cfg-dark")
            b.locator('#workflowOnboardRoot [data-picker-trigger="wfObCfgModel_antigravity"]').click()
            b.locator("#apPopover:not([hidden])").wait_for(state="visible")
            pop_txt = b.locator("#apPopover").inner_text()
            assert "[object Object]" not in pop_txt, f"Object model leaked into picker: {pop_txt}"
            assert "Gemini 4 Neon (High)" in pop_txt, f"Expected real model label in picker: {pop_txt}"
            b.wait_for_timeout(180)
            b.screenshot(path=str(OUT_DIR / "13-onboarding-agent-detail-cfg-dark.png"))
            b.keyboard.press("Escape")
            b.locator('#workflowOnboardRoot [data-cmd="wfobtogglecfg"][data-key="builtin:antigravity"]').first.click()
            # Verify inline oMLX Key setup & LM Studio guidance (no dead fake switches!)
            b.evaluate("""() => {
                workflowHubState.ob.discovery.local_models = [
                    { preset: 'omlx', label: '本机 oMLX', base_url: 'http://127.0.0.1:8000/v1', protocol: 'openai', models: ['qwen3-coder-30b'], installed: true, running: true, auth_required: true, key_optional: false },
                    { preset: 'lmstudio', label: 'LM Studio', base_url: 'http://127.0.0.1:1234/v1', protocol: 'openai', models: [], installed: true, running: false, auth_required: false, key_optional: true }
                ];
                renderWorkflowOnboardingOverlay();
            }""")
            b.locator('#workflowOnboardRoot .wf-eng-main[data-cmd="wfobpicklocalmodel"][data-key="omlx"]').click()
            b.locator('#workflowOnboardRoot .wf-local-inline-cfg #wfObLocalKey').wait_for(state="visible")
            b.screenshot(path=str(OUT_DIR / "12-onboarding-inline-omlx-key-dark.png"))
            b.locator('#workflowOnboardRoot [data-cmd="wfobcloselocalcfg"]').click()
            b.locator("#workflowOnboardRoot [data-cmd='wfobcomplete']").click()
            b.locator("#agentInput").wait_for(state="visible")
            # 6) Reload persistence: navigating to My Workflows and reloading must stay on My Workflows
            b.locator('#nav [data-cmd="page"][data-key="workflow"]').click()
            b.locator("#myWorkflowsShell").wait_for(state="visible")
            b.reload(wait_until="domcontentloaded")
            b.locator("#myWorkflowsShell").wait_for(state="visible")

            assert not errors, f"Console/page/CSP errors found: {errors}"
            print("ALL MY WORKFLOWS & DEFAULT ROUTING UI CHECKS PASSED!")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
