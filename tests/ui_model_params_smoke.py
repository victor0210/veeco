"""Dedicated Playwright E2E verification for regular model parameters (Model, Effort, Speed, Context)."""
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


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_GROKBOT_ADAPTER": "",
            "APLIOT_CUA_DRIVER": "",
            "APLIOT_GROK_ROUTINES": "",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"), \
         sync_playwright() as p:
        providers._CLI_MODEL_CACHE.pop("antigravity", None)
        s = Store(folder)
        with s.tx() as db:
            providers.save_cli_settings(db, s.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "claude", "enabled": True})
            providers.save_cli_settings(db, s.root, {"agent": "antigravity", "enabled": True})
            providers.save_provider(db, s.root, {"id": "gemini", "api_key": "sk-smoke-gem", "model": "gemini-2.5-flash", "worker_enabled": True, "set_active": False})
            providers._save_persisted_cli_models(db, "antigravity", [
                {"id": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
                {"id": "gemini-4-neon-xhigh", "label": "Gemini 4 Neon (XHigh)"},
                {"id": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
                {"id": "gemini-4-neon-low", "label": "Gemini 4 Neon (Low)"},
                {"id": "gemini-4-carbon-high", "label": "Gemini 4 Carbon (High)"},
                {"id": "gemini-4-carbon-medium", "label": "Gemini 4 Carbon (Medium)"},
                {"id": "gemini-4-carbon-low", "label": "Gemini 4 Carbon (Low)"},
                {"id": "gemini-pro-orchestrator-neon", "label": "Orchestrator (Neon)"},
                {"id": "claude-opus-5-5-high", "label": "Claude Opus 5.5 (High)"},
                {"id": "claude-opus-5-5-medium", "label": "Claude Opus 5.5 (Medium)"},
                {"id": "claude-opus-5-5-low", "label": "Claude Opus 5.5 (Low)"},
                {"id": "gpt-oss-120b-medium", "label": "GPT-OSS 120B (Medium)"},
            ])
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        screenshots = os.environ.get("APLIOT_UI_SCREENSHOTS")

        def capture(page, name):
            if screenshots:
                path = Path(screenshots)
                path.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(path / (name + ".png")))

        def device(width, code):
            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            page = browser.new_page(viewport={"width": width, "height": 900})
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
            page.goto(url + "/#pair=" + code)
            page.locator(".mc-home-page" if width <= 760 else "#officeCanvas").wait_for()
            return page

        def pick_option(page, select_id, value):
            page.locator(f'[data-picker-trigger="{select_id}"]').click()
            pop = page.locator("#apPopover")
            pop.wait_for(state="visible")
            pop.locator(f'.ap-popover-opt[data-value="{value}"]').click()
            pop.wait_for(state="detached")

        try:
            a, b = device(390, "phone-mparams"), device(1440, "desktop-mparams")

            # 1. Settings (#set-sec-ai and #set-sec-models)
            b.get_by_role("button", name="接入与设置", exact=True).click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            b.locator("#settingsModalRoot #set-sec-ai .lw-agent-params-row").first.wait_for()
            assert b.locator("#settingsModalRoot #set-sec-ai [data-picker-trigger^='cliCtx_']").count() == 0
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(b, "124-desktop-settings-model-params")

            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
            open_form_btn = b.locator('#settingsModalRoot [data-cmd="openmodelform"]').first
            if open_form_btn.count() > 0:
                open_form_btn.click()
            pick_option(b, "standaloneProviderPicker", "openai")
            adv_fold = b.locator("#settingsModalRoot #set-sec-models .lw-model-adv")
            if adv_fold.count() > 0 and not adv_fold.evaluate("el => el.open"):
                adv_fold.locator("> summary").click()
            b.locator("#settingsModalRoot #set-sec-models [data-picker-trigger='standaloneEffort']").wait_for()
            b.locator("#settingsModalRoot #set-sec-models [data-picker-trigger='standaloneContext']").wait_for()
            b.locator("#settingsModalRoot #set-sec-models [data-picker-trigger='standaloneSpeed']").wait_for()
            pick_option(b, "standaloneProviderPicker", "deepseek")
            if adv_fold.count() > 0 and not adv_fold.evaluate("el => el.open"):
                adv_fold.locator("> summary").click()
            assert b.locator("#settingsModalRoot #set-sec-models [data-picker-trigger='standaloneSpeed']").count() == 0
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator('#settingsModalRoot').wait_for(state="hidden")

            # 2. Unified 3-mode cascading selector on New Session (light & dark):
            #    default empty "自定义调度模式" -> guided CTA -> wider/taller/tighter panels -> custom strategies & composite hover pipeline preview
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            assert b.locator("#agentModelParams").count() == 0
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop = b.locator("#apPopover.is-exec-cascade")
            pop.wait_for(state="visible")
            l1_panel = pop.locator(".ap-cascade-panel.is-level-1")
            pop_txt = l1_panel.inner_text()
            assert "调度模式与执行引擎" not in pop_txt and "直连三方" not in pop_txt and "直连模型" not in pop_txt, pop_txt
            assert "agent" in pop_txt.lower() and "model" in pop_txt.lower(), pop_txt
            l1_box = l1_panel.bounding_box()
            assert l1_box and l1_box["width"] >= 328, l1_box

            # Hover Codex -> Level 2 & Level 3 wider panel + tighter spacing
            pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
            l2_panel = pop.locator(".ap-cascade-panel.is-level-2")
            l2_panel.wait_for(state="visible")
            l2_box = l2_panel.bounding_box()
            assert l2_box and l2_box["width"] >= 296, l2_box
            l1_row_box = pop.locator('.ap-cascade-l1-opt[data-value="codex"]').bounding_box()
            assert l1_row_box and l1_row_box["height"] <= 38, l1_row_box
            pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="__default__"]').hover()
            pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            assert pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-ctx]').count() == 0
            pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-speed]').click()
            pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-effort="high"]').click()
            pop.wait_for(state="detached")
            lbl = b.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text()
            assert "Codex" in lbl and "高" in lbl and "1.5×" in lbl and "400K" not in lbl, lbl
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop.wait_for(state="visible")
            pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
            pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="__default__"]').hover()
            pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            b.wait_for_timeout(180)
            capture(b, "125-desktop-agent-model-params-light")
            b.keyboard.press("Escape")
            pop.wait_for(state="detached")

            # Seed 2 custom routing strategies + 1 composite strategy and verify compact name-only list + hover pipeline diagram!
            b.evaluate("""async () => {
              await api('/api/providers/routing', {
                save_profile: {
                  id: 'code_flow',
                  name: '代码精研流水线',
                  kind: 'pipeline',
                  mode: 'role',
                  stages: [
                    { id: 'p1', name: '方案拆解', role: 'plan', duty: '梳理上下文', agent: 'claude' },
                    { id: 'p2', name: '编码实现', role: 'execute', duty: '编写与单测', agent: 'codex' },
                    { id: 'p3', name: '交叉验收', role: 'review', duty: '独立复核', agent: 'antigravity' },
                  ]
                }
              });
              await api('/api/providers/routing', {
                save_profile: {
                  id: 'quick_brief',
                  name: '极速文稿直出',
                  kind: 'pipeline',
                  mode: 'role',
                  stages: [
                    { id: 'q1', name: '快速成稿', role: 'execute', duty: '结构化总结', agent: 'model:gemini' }
                  ]
                }
              });
              const res = await api('/api/providers/routing', {
                save_profile: {
                  id: 'combo_smart',
                  name: '研发与文稿组合引导',
                  kind: 'composite',
                  compose_mode: 'route',
                  compose_items: [
                    { profile_id: 'code_flow', domain: 'code', condition: '修复,代码,单测' },
                    { profile_id: 'quick_brief', domain: 'any', condition: '' }
                  ]
                }
              });
              if (res?.state) data = res.state;
            }""")
            b.locator("#themeToggle").click()
            b.wait_for_timeout(140)
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop_dark = b.locator("#apPopover.is-exec-cascade.is-dark")
            pop_dark.wait_for(state="visible")
            # Level 1 strategy items show ONLY strategy name (single line, no desc element)
            assert pop_dark.locator('.ap-cascade-l1-opt[data-value="route:code_flow"]').inner_text().strip() == "代码精研流水线"
            assert pop_dark.locator('.ap-cascade-l1-opt[data-value="route:code_flow"] .ap-opt-desc').count() == 0
            pop_dark.locator('.ap-cascade-l1-opt[data-value="route:code_flow"]').hover()
            pipe_l2 = pop_dark.locator(".ap-cascade-panel.is-level-2.is-pipeline-preview")
            pipe_l2.wait_for(state="visible")
            assert pipe_l2.locator(".ap-pipe-node").count() == 3
            b.wait_for_timeout(160)
            capture(b, "130-desktop-custom-routing-pipeline-hover-dark")

            pop_dark.locator('.ap-cascade-l1-opt[data-value="route:combo_smart"]').hover()
            pipe_l2.locator(".ap-pipe-node", has_text="代码精研流水线").wait_for(state="visible")
            b.wait_for_timeout(160)
            capture(b, "131-desktop-composite-routing-hover-dark")

            pop_dark.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
            pop_dark.locator(".ap-cascade-panel.is-level-2:not(.is-pipeline-preview)").wait_for(state="visible")
            pop_dark.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="__default__"]').hover()
            pop_dark.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            pop_dark_box = pop_dark.locator(".ap-cascade-panel.is-level-1").bounding_box()
            pop_dark_l2_box = pop_dark.locator(".ap-cascade-panel.is-level-2").bounding_box()
            pop_dark_l3_box = pop_dark.locator(".ap-cascade-panel.is-level-3").bounding_box()
            assert pop_dark_box and pop_dark_box["width"] >= 328, pop_dark_box
            assert pop_dark_l2_box and pop_dark_box["x"] + pop_dark_box["width"] <= pop_dark_l2_box["x"] + 1, (pop_dark_box, pop_dark_l2_box)
            assert pop_dark_l3_box and pop_dark_l2_box["x"] + pop_dark_l2_box["width"] <= pop_dark_l3_box["x"] + 1, (pop_dark_l2_box, pop_dark_l3_box)
            b.wait_for_timeout(200)
            capture(b, "126-desktop-agent-model-params-dark")
            pop_dark.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-effort="xhigh"]').click()
            pop_dark.wait_for(state="detached")
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)

            b.locator("#agentInput").fill("验证会话级模型参数与默认值持久化")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200) as mp_run:
                b.locator("#agentSend").click()
            tid = mp_run.value.json()["id"]
            b.wait_for_function(
                """(taskId) => {
                  const t = (data.tasks || []).find(x => x.id === taskId);
                  return Boolean(t && t.model_params && t.model_params.effort === 'xhigh');
                }""",
                arg=tid,
            )
            detail = b.evaluate("""async (taskId) => api('/api/task/' + encodeURIComponent(taskId))""", tid)
            assert detail["model_params"]["effort"] == "xhigh", detail

            # Paused/active task bar (#officeComposerForm) must show unified #sessionActiveAgent and allow anytime switching
            with s.tx() as db:
                db.execute("UPDATE tasks SET status='paused', updated=? WHERE id=?", (now(), tid))
            b.evaluate("refresh()")
            b.locator('[data-picker-trigger="sessionActiveAgent"]').wait_for(state="visible")
            with b.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                b.locator('[data-picker-trigger="sessionActiveAgent"]').click()
                pop.wait_for(state="visible")
                pop.locator('[data-cascade-pick-route="auto"]').click()
                pop.wait_for(state="detached")
            assert "自动" in b.locator('[data-picker-trigger="sessionActiveAgent"] .ap-picker-label').inner_text()
            capture(b, "129-desktop-paused-session-cascade")

            # Mark task done (with auto agent + concrete step output) to verify #sessionFollowupAgent preserves 'auto'
            with s.tx() as db:
                db.execute("INSERT OR REPLACE INTO steps(task,stage,output,agent,created) VALUES(?,0,'ok','codex',?)", (tid, now()))
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))
            b.evaluate("refresh()")
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').wait_for(state="visible")
            assert "自动" in b.locator('[data-picker-trigger="sessionFollowupAgent"] .ap-picker-label').inner_text()
            # Open Settings multi-strategy/composite editor via popover footer button
            b.locator('[data-picker-trigger="sessionFollowupAgent"]').click()
            pop.wait_for(state="visible")
            pop.locator('[data-cmd="opensettings"][data-key="set-sec-routing"]').click()
            pop.wait_for(state="detached")
            b.locator("#settingsModalRoot #set-sec-routing .rc-profiles-card").wait_for(state="visible")
            b.locator('#settingsModalRoot .rc-prof-row [data-cmd="editroutingprofile"][data-key="combo_smart"]').click()
            b.locator("dialog#modal.routing-profile-modal .rc-compose-list").wait_for(state="visible")
            raw_sel_count = b.locator("dialog#modal select:not(.select-pill.is-custom-picker > select)").count()
            assert raw_sel_count == 0, f"Unexpected raw <select> in routing profile modal: {raw_sel_count}"
            assert b.locator("dialog#modal .rc-compose-list .ap-picker-btn").count() >= 2
            b.wait_for_timeout(120)
            capture(b, "132-desktop-routing-multi-compose")
            b.locator('dialog#modal [data-cmd="closemodal"]').click()
            b.locator("dialog#modal").wait_for(state="hidden")
            b.locator("#settingsModalRoot .set-modal-close").click()
            b.locator("#settingsModalRoot").wait_for(state="hidden")

            # Clean up test task & custom profiles
            b.evaluate("""async (taskId) => {
              await api('/api/item/delete', { kind: 'task', id: taskId });
              await api('/api/providers/routing', { delete_profile: 'combo_smart' });
              await api('/api/providers/routing', { delete_profile: 'code_flow' });
              await api('/api/providers/routing', { delete_profile: 'quick_brief' });
              await refresh();
            }""", tid)

            # 2b. Verify Antigravity model -> thinking depth 3-level cascade in dark mode (collapsed families, no flat effort suffixes)
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            b.locator("#themeToggle").click()
            b.wait_for_timeout(140)
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop_agy = b.locator("#apPopover.is-exec-cascade.is-dark")
            pop_agy.wait_for(state="visible")
            pop_agy.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
            pop_agy.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            assert pop_agy.locator('.ap-cascade-panel.is-level-2 [data-cascade-fam="v:gemini-4-neon"]').count() == 1
            assert pop_agy.locator('.ap-cascade-panel.is-level-2 .ap-cascade-l2-opt:has-text("(High)")').count() == 0
            assert pop_agy.locator('.ap-cascade-panel.is-level-2 .ap-cascade-l2-opt:has-text("Orchestrator (Neon)")').count() == 1
            pop_agy.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="v:gemini-4-neon"]').hover()
            pop_agy.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            assert pop_agy.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-variant]').count() == 4
            b.wait_for_timeout(180)
            capture(b, "128-desktop-antigravity-cascade-dark")
            pop_agy.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-variant="gemini-4-neon-xhigh"]').click()
            pop_agy.wait_for(state="detached")
            agy_lbl = b.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text()
            assert "Antigravity" in agy_lbl and "Gemini 4 Neon · 超高" in agy_lbl, agy_lbl
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)

            # 2c. Verify Routing Canvas stage nodes (`分工画布`) can switch specific models + effort via 3-level cascade
            b.get_by_role("button", name="接入与设置", exact=True).click()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for(state="visible")
            b.locator('#settingsModalRoot .lw-routing-box [data-cmd="setroutingmode"][data-key="role"]').click()
            b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"]').wait_for(state="visible")
            b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"]').click()
            rc_pop = b.locator("#apPopover.is-exec-cascade")
            rc_pop.wait_for(state="visible")
            assert "自定义调度模式" not in rc_pop.locator(".ap-cascade-panel.is-level-1").inner_text()
            rc_pop.locator('.ap-cascade-l1-opt[data-value="codex"]').hover()
            rc_pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            rc_pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="p:gpt-6.2-sol"]').hover()
            rc_pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                rc_pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-effort="high"]').click()
            rc_pop.wait_for(state="detached")
            exec_lbl = b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"] .ap-picker-label').inner_text()
            assert "Codex" in exec_lbl and "高" in exec_lbl, exec_lbl
            b.locator('#settingsModalRoot [data-picker-trigger="routingPlanner"]').click()
            rc_pop.wait_for(state="visible")
            rc_pop.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
            rc_pop.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            rc_pop.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="v:gemini-4-neon"]').hover()
            rc_pop.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                rc_pop.locator('.ap-cascade-panel.is-level-3 [data-cascade-l3-variant="gemini-4-neon-high"]').click()
            rc_pop.wait_for(state="detached")
            plan_lbl = b.locator('#settingsModalRoot [data-picker-trigger="routingPlanner"] .ap-picker-label').inner_text()
            assert "Antigravity" in plan_lbl and "Gemini 4 Neon" in plan_lbl, plan_lbl

            # Dark mode visual capture of routing canvas 3-level model cascade
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"]').click()
            rc_pop_dark = b.locator("#apPopover.is-exec-cascade.is-dark")
            rc_pop_dark.wait_for(state="visible")
            rc_pop_dark.locator('.ap-cascade-l1-opt[data-value="antigravity"]').hover()
            rc_pop_dark.locator(".ap-cascade-panel.is-level-2").wait_for(state="visible")
            rc_pop_dark.locator('.ap-cascade-panel.is-level-2 [data-cascade-hover-l2="v:gemini-4-neon"]').hover()
            rc_pop_dark.locator(".ap-cascade-panel.is-level-3").wait_for(state="visible")
            b.wait_for_timeout(180)
            capture(b, "133-desktop-routing-canvas-model-cascade-dark")
            b.keyboard.press("Escape")
            rc_pop_dark.wait_for(state="detached")
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            # Reset routing back to clean auto so subsequent checks start cleanly
            b.evaluate("() => api('/api/providers/routing', { mode: 'auto', reset_stages: true }).then(r => { if (r?.state) data = r.state; render(); })")
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator('#settingsModalRoot').wait_for(state="hidden")

            # 3. Office Omni Dock (height <= 42.5px + unified cascade popover)
            b.locator('#nav [data-key="office"]').click()
            b.locator("#officeOmniDock .omni-bar").wait_for()
            omni_box = b.locator("#officeOmniDock .omni-bar").bounding_box()
            assert omni_box and omni_box["height"] <= 42.5, omni_box
            assert b.locator("#officeOmniParams").count() == 0
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            pop.locator(".ap-cascade-panel.is-level-1").wait_for(state="visible")
            pop_box = pop.locator(".ap-cascade-panel.is-level-1").bounding_box()
            vp_w = b.evaluate("window.innerWidth")
            assert pop_box and pop_box["x"] >= 0 and (pop_box["x"] + pop_box["width"]) <= vp_w, pop_box
            b.keyboard.press("Escape")
            pop.wait_for(state="detached")

            # 4. Mobile 390px compose modal & single-panel drill-down popover
            a.locator('[data-cmd="mopencompose"]:visible').first.click()
            assert a.locator('.mc-ctx-row').count() == 3
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            a.locator('[data-picker-trigger="mcCtxAgent"]').wait_for(state="visible")
            capture(a, "59-mobile-codex-compose")
            a.locator('[data-picker-trigger="mcCtxAgent"]').click()
            mpop = a.locator("#apPopover.is-exec-cascade.is-mobile-drill")
            mpop.wait_for(state="visible")
            mpop.locator('[data-cascade-drill-l1="antigravity"]').click()
            mpop.locator('[data-cascade-drill-l2="v:gemini-4-neon"]').click()
            mpop.locator('[data-cascade-l3-variant="gemini-4-neon-high"]').wait_for(state="visible")
            a.wait_for_timeout(180)
            mob_box = mpop.bounding_box()
            assert mob_box and mob_box["x"] >= 0 and (mob_box["x"] + mob_box["width"]) <= 390.5, mob_box
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "127-mobile-model-params")
            a.keyboard.press("Escape")
            mpop.wait_for(state="detached")
            a.locator('.mc-compose-head [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()

            assert not errors, errors
            print("模型常规参数（思考深度 / 速度 / 上下文 / 模型）双端 E2E 回归通过。")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
