"""Playwright E2E + screenshot verification for unified CLI agent model/effort data source between Settings and Composer."""

from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import custom_agents, providers
from workbench.server import handler
from workbench.store import Store


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_SHOTS_DIR", "/tmp/veeco-unified-agent-hub-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        fake_home = tmp_path / "home"
        codex_dir = fake_home / ".codex"
        codex_dir.mkdir(parents=True)
        (codex_dir / "config.toml").write_text(
            'model = "gpt-6.2-sol"\nmodel_reasoning_effort = "high"\nservice_tier = "priority"\n',
            encoding="utf-8",
        )
        (codex_dir / "models_cache.json").write_text(
            '{"models":['
            '{"slug":"gpt-6.2-sol","display_name":"GPT-6.2-Sol","visibility":"list","priority":0,"default_reasoning_level":"low","supported_reasoning_levels":["low","medium","high","xhigh"]},'
            '{"slug":"gpt-6.2-astra","display_name":"GPT-6.2-Astra","visibility":"list","priority":1,"default_reasoning_level":"medium","supported_reasoning_levels":["low","medium","high","xhigh"]}'
            ']}',
            encoding="utf-8",
        )
        hermes_dir = fake_home / ".hermes"
        hermes_dir.mkdir(parents=True)
        (hermes_dir / "config.yaml").write_text(
            "model:\n"
            "  provider: custom\n"
            "  model: Qwen3.6-35B-A3B-4bit\n"
            "providers:\n"
            "  cloud:\n"
            "    default_model: minimax-m2.7:cloud\n"
            "custom_providers:\n"
            "  - model: gemini-3-flash-preview\n"
            "  - model: deepseek-chat\n"
            "  - model: deepseek-v4-flash\n",
            encoding="utf-8",
        )
        fake_bin = tmp_path / "hermes"
        fake_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
        fake_bin.chmod(0o755)
        fake_cursor = tmp_path / "cursor-agent"
        fake_cursor.write_text("#!/bin/sh\necho err >&2; exit 1\n", encoding="utf-8")
        fake_cursor.chmod(0o755)

        store = Store(tmp_path / "store")
        with patch.dict(os.environ, {"CODEX_HOME": str(codex_dir), "APLIOT_AGENT_MODE": "auto"}, clear=False), \
             patch("workbench.custom_agents.Path.home", return_value=fake_home), \
             patch("workbench.providers.Path.home", return_value=fake_home), \
             patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude", "antigravity") else None), \
             patch("workbench.custom_agents._resolve_command", side_effect=lambda cmd: str(fake_bin) if "hermes" in cmd else (str(fake_cursor) if "cursor" in cmd else "")):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.save_cli_settings(db, store.root, {"agent": "claude", "enabled": True, "model": "deepseek-flash", "effort": "high"})
                providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True, "model": "gemini-4-neon", "effort": "high"})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)

                custom_agents.save_custom_agent(
                    db,
                    {
                        "slug": "hermes",
                        "name": "Hermes",
                        "command": str(fake_bin),
                        "args": ["chat", "-q", "{prompt}"],
                        "prompt_mode": "arg",
                        "enabled": True,
                        "health_status": "healthy",
                        "verified_at": 1700000000,
                    },
                )
                custom_agents.save_custom_agent(
                    db,
                    {
                        "slug": "cursor_agent",
                        "name": "Cursor",
                        "command": str(fake_cursor),
                        "args": ["-p", "{prompt}"],
                        "prompt_mode": "arg",
                        "enabled": True,
                        "health_status": "auth_required",
                        "health_summary": "尚未登录或缺少 API 密钥",
                        "fix_kind": "terminal_login",
                        "fix_label": "终端登录",
                        "fix_command": "cursor-agent login",
                    },
                )

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)

                    # 1) Desktop Dark & Light Settings -> 本机 Agent + Composer Cascade bidirectional sync
                    desk_ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    p = desk_ctx.new_page()
                    errs: list[str] = []
                    p.on("pageerror", lambda e: errs.append(str(e)))
                    p.on(
                        "console",
                        lambda m: errs.append(m.text)
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    p.goto(base)
                    p.locator("#sidebar").wait_for(state="visible")
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    p.get_by_role("button", name="接入与设置").click()
                    p.locator("#settingsModalRoot #set-sec-ai").wait_for(state="visible")

                    # Verify Hermes row in Settings has model picker, effort picker, and refresh button!
                    hermes_model_trig = p.locator('#settingsModalRoot [data-picker-trigger="cliModel_cli:hermes"]')
                    hermes_eff_trig = p.locator('#settingsModalRoot [data-picker-trigger="cliEffort_cli:hermes"]')
                    hermes_ref_btn = p.locator('#settingsModalRoot [data-cmd="refreshclimodels"][data-key="cli:hermes"]')
                    assert hermes_model_trig.count() == 1
                    assert hermes_eff_trig.count() == 1
                    assert hermes_ref_btn.count() == 1

                    # Verify initial label shows Hermes's real local_default_model ("Qwen3.6-35B-A3B-4bit") & effort ("中"), NOT blank or "默认模型"!
                    init_model_lbl = hermes_model_trig.locator(".ap-picker-label").inner_text().strip()
                    init_eff_lbl = hermes_eff_trig.locator(".ap-picker-label").inner_text().strip()
                    assert init_model_lbl == "Qwen3.6-35B-A3B-4bit", f"Expected Qwen3.6-35B-A3B-4bit, got {init_model_lbl}"
                    assert init_eff_lbl == "中", f"Expected 中, got {init_eff_lbl}"

                    # Verify unhealthy Cursor does NOT render model picker clutter, keeps login fix button
                    assert p.locator('#settingsModalRoot [data-picker-trigger="cliModel_cli:cursor_agent"]').count() == 0
                    assert p.locator('#settingsModalRoot [data-cmd="logincustomagent"][data-key="cli:cursor_agent"]').count() == 1

                    # Verify single separator on Hermes row (no double vertical divider)
                    sep_count = p.evaluate(
                        """() => {
                          const card = document.querySelector('#settingsModalRoot [data-picker-trigger="cliModel_cli:hermes"]').closest('.lw-agent-card');
                          return card.querySelectorAll('.lw-ctrl-sep').length;
                        }"""
                    )
                    assert sep_count == 1, f"Expected 1 separator on Hermes card, got {sep_count}"

                    p.wait_for_timeout(120)
                    p.screenshot(path=str(out_dir / "01-settings-agents-dark-initial.png"))

                    # Open Hermes model dropdown inside Settings -> screenshot & pick deepseek-chat
                    hermes_model_trig.click()
                    p.locator("#apPopover").wait_for(state="visible")
                    p.wait_for_timeout(100)
                    p.screenshot(path=str(out_dir / "02-settings-hermes-model-popover-dark.png"))
                    with p.expect_response(lambda r: r.url.endswith("/api/providers/cli") and r.status == 200):
                        p.locator('#apPopover .ap-popover-opt[data-value="deepseek-chat"]').click()
                    assert hermes_model_trig.locator(".ap-picker-label").inner_text().strip() == "deepseek-chat"

                    # Change Hermes effort to 高 inside Settings
                    hermes_eff_trig.click()
                    p.locator("#apPopover").wait_for(state="visible")
                    with p.expect_response(lambda r: r.url.endswith("/api/providers/cli") and r.status == 200):
                        p.locator('#apPopover .ap-popover-opt[data-value="high"]').click()
                    assert hermes_eff_trig.locator(".ap-picker-label").inner_text().strip() == "高"

                    # Verify unified resolveModelParamsContext('cli:hermes') reflects the exact saved defaults!
                    unified_ctx = p.evaluate("() => resolveModelParamsContext('cli:hermes')")
                    assert unified_ctx["defaults"]["model"] == "deepseek-chat", unified_ctx
                    assert unified_ctx["defaults"]["effort"] == "high", unified_ctx
                    assert unified_ctx["canSaveDefault"] is True, unified_ctx

                    # Switch to Light theme and screenshot Settings
                    p.evaluate("document.documentElement.dataset.theme = 'light'")
                    p.wait_for_timeout(100)
                    p.screenshot(path=str(out_dir / "03-settings-agents-light-updated.png"))

                    # Close Settings -> verify default Codex composer trigger IMMEDIATELY shows GPT-6.2-Sol + 高 1.5× (never bare "Codex")!
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    p.keyboard.press("Escape")
                    p.locator("#settingsModalRoot").wait_for(state="hidden")
                    p.locator('.sb-newchat[data-cmd="newthread"]').click()
                    p.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
                    cdx_main = p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text().strip()
                    cdx_meta = p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text().strip()
                    assert cdx_main == "GPT-6.2-Sol" and cdx_meta == "高 1.5×", (cdx_main, cdx_meta)
                    p.screenshot(path=str(out_dir / "03b-composer-codex-default-dark.png"))

                    p.evaluate("document.documentElement.dataset.theme = 'light'")
                    p.wait_for_timeout(80)
                    p.screenshot(path=str(out_dir / "03c-composer-codex-default-light.png"))
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")

                    # Create a real Agent thread, switch Codex -> GPT-6.2-Astra (超高), reload page, and verify preserved!
                    th_id = p.evaluate("""async () => {
                      const r = await api('/api/agent/thread', { ensure: true, line: 'personal' });
                      activeThread = r.thread;
                      data = r.state;
                      render();
                      recordNavSnapshot();
                      return r.thread.id;
                    }""")
                    assert th_id
                    p.locator('[data-picker-trigger="agentExecAgent"]').click()
                    pop = p.locator("#apPopover.is-exec-cascade")
                    pop.wait_for(state="visible")
                    # Auto-opens Codex fused panel -> pick GPT-6.2-Astra (stays open!) -> slide/click xhigh
                    pop.locator('.ap-cascade-panel.is-level-2.is-fused-panel').wait_for(state="visible")
                    with p.expect_response(lambda r: r.url.endswith("/api/agent/thread/exec") and r.status == 200):
                        pop.locator('.ap-cascade-l2-opt[data-cascade-fam="p:gpt-6.2-astra"]').click()
                    with p.expect_response(lambda r: r.url.endswith("/api/agent/thread/exec") and r.status == 200):
                        pop.locator('.ap-effort-stop[data-cascade-l3-effort="xhigh"]').click()
                    assert pop.locator('.ap-effort-dock.is-ultra').count() == 1
                    p.keyboard.press("Escape")
                    pop.wait_for(state="detached")
                    assert p.locator('[data-picker-trigger="agentExecAgent"].is-ultra-effort').count() == 1
                    assert p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text().strip() == "GPT-6.2-Astra"
                    assert "超高" in p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text().strip()

                    # Reload page -> saved thread selection MUST survive refresh!
                    p.reload()
                    p.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    rel_main = p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text().strip()
                    rel_meta = p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text().strip()
                    assert rel_main == "GPT-6.2-Astra" and "超高" in rel_meta, (rel_main, rel_meta)

                    # Check Content vs Composer horizontal alignment <= 1.5px
                    align_diff = p.evaluate("""() => {
                      const stream = document.querySelector('.chat-stream');
                      const comp = document.querySelector('.composer-inner');
                      if (!stream || !comp) return 0;
                      const sr = stream.getBoundingClientRect();
                      const cr = comp.getBoundingClientRect();
                      return Math.max(Math.abs(sr.left - cr.left), Math.abs(sr.right - cr.right));
                    }""")
                    assert align_diff <= 1.5, f"Alignment diff {align_diff}px > 1.5px"
                    p.screenshot(path=str(out_dir / "03d-composer-thread-reloaded-dark.png"))

                    # Draft thread -> Click Hermes in L1 -> trigger immediately shows deepseek-chat 高 AND survives reload!
                    p.locator('.sb-newchat[data-cmd="newthread"]').click()
                    p.locator('[data-picker-trigger="agentExecAgent"]').click()
                    pop.wait_for(state="visible")
                    pop.locator('.ap-cascade-l1-opt[data-value="cli:hermes"]').click()
                    p.wait_for_timeout(80)
                    assert p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text().strip() == "deepseek-chat"
                    assert p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text().strip() == "高"
                    p.reload()
                    p.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
                    p.evaluate("document.documentElement.dataset.theme = 'dark'")
                    assert p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text().strip() == "deepseek-chat"
                    assert p.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text().strip() == "高"

                    p.locator('[data-picker-trigger="agentExecAgent"]').click()
                    pop.wait_for(state="visible")
                    l2_sel = pop.locator('.ap-cascade-l2-opt[data-cascade-l2-pick="model:deepseek-chat"].is-selected')
                    l2_sel.wait_for(state="visible")
                    pop.locator('.ap-effort-stop[data-cascade-l3-effort="high"].is-active').wait_for(state="visible")
                    p.wait_for_timeout(120)
                    p.screenshot(path=str(out_dir / "04-composer-cascade-hermes-synced-dark.png"))

                    # Zero visible bare <select>
                    bare_selects = p.evaluate(
                        """() => Array.from(document.querySelectorAll('select')).filter(s => {
                          if (s.closest('.select-pill.is-custom-picker')) return false;
                          const st = getComputedStyle(s);
                          if (st.display === 'none' || st.visibility === 'hidden') return false;
                          const r = s.getBoundingClientRect();
                          return r.width > 2 && r.height > 2;
                        }).length"""
                    )
                    assert bare_selects == 0, f"Found {bare_selects} bare selects"
                    assert not errs, errs
                    desk_ctx.close()

                    # 2) Mobile 390x844 Settings -> 本机 Agent check
                    mob_ctx = browser.new_context(
                        viewport={"width": 390, "height": 844},
                        device_scale_factor=2,
                        is_mobile=True,
                        has_touch=True,
                    )
                    mp = mob_ctx.new_page()
                    mob_errs: list[str] = []
                    mp.on("pageerror", lambda e: mob_errs.append(str(e)))
                    mp.on(
                        "console",
                        lambda m: mob_errs.append(m.text)
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )
                    mp.goto(base)
                    mp.wait_for_load_state("networkidle")
                    mp.evaluate("() => { page = 'agent'; activeThread = makeDraftThread('personal'); render(); }")
                    mp.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mob_main = mp.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-main').inner_text().strip()
                    mob_meta = mp.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label-meta').inner_text().strip()
                    assert mob_main == "GPT-6.2-Sol" and mob_meta == "高 1.5×", (mob_main, mob_meta)
                    mp.screenshot(path=str(out_dir / "06-mobile-composer-codex-default.png"))
                    mp.evaluate("() => { settingsSection = 'set-sec-ai'; page = 'settings'; render(); }")
                    mp.locator('[data-picker-trigger="cliModel_cli:hermes"]').wait_for(state="visible")
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mp.locator('[data-picker-trigger="cliModel_cli:hermes"]').scroll_into_view_if_needed()
                    mp.wait_for_timeout(100)
                    mp.screenshot(path=str(out_dir / "05-mobile-settings-agents-hermes.png"))
                    assert not mob_errs, mob_errs
                    mob_ctx.close()

                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print("ALL_UNIFIED_CLI_AGENT_HUB_CHECKS_PASSED")


if __name__ == "__main__":
    run()
