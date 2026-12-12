"""Playwright E2E & visual verification for zero-modal Vixi progressive inline onboarding."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import custom_agents, providers
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("VEECO_PROGRESSIVE_OB_SHOTS", "/tmp/veeco-progressive-ob-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


class _MockOpenAIHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = {}
        model_name = str(body.get("model") or "mock-gpt")
        resp = {
            "id": "chatcmpl-mock",
            "object": "chat.completion",
            "model": model_name,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": f"你好！已通过 {model_name} 连通工作台。"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 8, "completion_tokens": 12, "total_tokens": 20},
        }
        payload = json.dumps(resp, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def _assert_clean_dom(page, label: str) -> None:
    bare_selects = page.evaluate(
        """() => Array.from(document.querySelectorAll('select')).filter(s => {
            if (s.closest('.select-pill.is-custom-picker')) return false;
            const st = getComputedStyle(s);
            if (st.display === 'none' || st.visibility === 'hidden') return false;
            const r = s.getBoundingClientRect();
            return r.width > 2 && r.height > 2;
        }).length"""
    )
    assert bare_selects == 0, f"[{label}] Found {bare_selects} visible bare <select> elements"
    inline_hits = page.evaluate(
        """() => Array.from(document.querySelectorAll('.bot-ob-card [style], .bot-ob-ready-strip [style], .bot-ob-sim-bar [style], #agentOnboardBody [style], .sk-migrate-banner [style], #skillmigrateform [style], #skillBlockingSyncRoot [style]'))
            .filter(el => Boolean((el.getAttribute('style') || '').trim()))
            .map(el => el.outerHTML.slice(0, 160))"""
    )
    assert not inline_hits, f"[{label}] Found disallowed inline style attributes: {inline_hits}"
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"[{label}] Horizontal overflow detected: {overflow}px"


def run() -> None:
    mock_llm = ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenAIHandler)
    threading.Thread(target=mock_llm.serve_forever, daemon=True).start()
    mock_base_url = f"http://127.0.0.1:{mock_llm.server_port}/v1"

    try:
        with tempfile.TemporaryDirectory(prefix="veeco-ob-ready-") as tmp_ready, tempfile.TemporaryDirectory(
            prefix="veeco-ob-empty-"
        ) as tmp_empty, patch.dict(
            os.environ,
            {
                "APLIOT_DISABLE_LARK_PROBE": "1",
                "APLIOT_DISABLE_REMOTE_ACCESS": "1",
                "APLIOT_DISABLE_UPDATE_CHECK": "1",
                "APLIOT_CEO_LLM_PLAN": "0",
                "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp_ready, "browser-pool"),
                "APLIOT_SKILLS_HOME": os.path.join(tmp_ready, "skills-home"),
                "NO_PROXY": "127.0.0.1,localhost",
                "no_proxy": "127.0.0.1,localhost",
            },
        ):
            skills_home = Path(tmp_ready) / "skills-home"
            for ext_root, slug, title in (
                (skills_home / ".cursor" / "skills", "cursor-helper", "Cursor Helper"),
                (skills_home / ".hermes" / "skills", "hermes-flow", "Hermes Flow"),
            ):
                sdir = ext_root / slug
                sdir.mkdir(parents=True, exist_ok=True)
                (sdir / "SKILL.md").write_text(
                    f"---\nname: {title}\ndescription: Migrated external skill {title}\n---\n# {title}\n",
                    encoding="utf-8",
                )

            store_ready = Store(Path(tmp_ready))
            store_empty = Store(Path(tmp_empty))
            with store_empty.tx() as db:
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-ob"), now() + 900))

            srv_ready = ThreadingHTTPServer(("127.0.0.1", 0), handler(store_ready, local_desktop=True))
            srv_empty = ThreadingHTTPServer(("127.0.0.1", 0), handler(store_empty, local_desktop=True))
            threading.Thread(target=srv_ready.serve_forever, daemon=True).start()
            threading.Thread(target=srv_empty.serve_forever, daemon=True).start()
            url_ready = f"http://127.0.0.1:{srv_ready.server_port}"
            url_empty = f"http://127.0.0.1:{srv_empty.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)

                    # ── 1. CLI Installed -> Zero-Click Auto-Ready + Skill Migration + Redesigned Agent Modal ──
                    eco_keywords = {"hermes", "pi", "openclaw", "opencode", "cursor-agent"}
                    def resolve_eco(command):
                        return f"/fixture/bin/{command}" if command in eco_keywords else ""

                    with patch("workbench.custom_agents._resolve_command", side_effect=resolve_eco):
                        mock_scanned_eco = custom_agents.discover_cli_presets()
                    mock_stopped_omlx = [
                        {
                            "preset": "omlx",
                            "label": "本机 oMLX",
                            "base_url": "http://127.0.0.1:8000/v1",
                            "protocol": "openai",
                            "models": [],
                            "installed": True,
                            "running": False,
                            "auth_required": False,
                            "key_optional": True,
                        }
                    ]
                    with patch(
                        "workbench.providers._find_cli_binary",
                        side_effect=lambda exe: f"/opt/homebrew/bin/{exe}" if exe in ("codex", "claude", "agy") else None,
                    ), patch("workbench.custom_agents._resolve_command", side_effect=resolve_eco), patch(
                        "workbench.custom_agents.scan_local_agent_candidates_unlocked",
                        return_value={"agents": mock_scanned_eco, "local_models": mock_stopped_omlx, "env_hints": []},
                    ), patch("workbench.custom_agents.scan_local_model_runtimes_unlocked", return_value=mock_stopped_omlx):
                        providers.clear_runtime_caches()
                        ctx1 = browser.new_context(viewport={"width": 1440, "height": 900})
                        p1 = ctx1.new_page()
                        errs1: list[str] = []
                        p1.on("pageerror", lambda e: errs1.append(str(e)))

                        p1.goto(url_ready + "/", wait_until="domcontentloaded")
                        p1.locator(".bot-ob-ready-strip").wait_for(state="visible", timeout=8000)
                        p1.locator(".bot-ob-skill-row").wait_for(state="visible", timeout=8000)
                        assert p1.locator("#workflowOnboardRoot").is_hidden(), "Full-screen sonar overlay must not open"
                        assert not p1.evaluate("() => Boolean(document.getElementById('modal')?.open)"), "Modal must stay closed"
                        p1.wait_for_function(
                            "() => Array.isArray(data?.providers?.enabled_cli_agents) && data.providers.enabled_cli_agents.includes('codex')",
                            timeout=5000,
                        )
                        strip_txt = p1.locator(".bot-ob-ready-strip").inner_text()
                        assert "Codex" in strip_txt and "一键同步本机 Skill" in strip_txt, strip_txt
                        assert "挑选来源" not in strip_txt
                        assert p1.locator(".bot-welcome-pulses .bot-pulse-chip").count() == 3
                        _assert_clean_dom(p1, "desktop-ready-light")
                        p1.screenshot(path=str(OUT_DIR / "01-desktop-cli-ready-light.png"))

                        p1.evaluate("applyTheme('dark')")
                        p1.wait_for_timeout(120)
                        p1.screenshot(path=str(OUT_DIR / "02-desktop-cli-ready-dark.png"))

                        # Test 8-CLI high-density 2-column full-width layout + shimmer loading state in Vixi preview
                        p1.evaluate("handleBotCommand('botobsimstart', '', null)")
                        p1.locator(".bot-ob-card .bot-ob-probe-banner").wait_for(state="visible", timeout=3000)
                        assert p1.locator(".bot-ob-card .bot-ob-tile-skel").count() >= 2
                        p1.screenshot(path=str(OUT_DIR / "17-desktop-cli-probe-loading-dark.png"))

                        p1.wait_for_function(
                            "() => !botState.ob.ecoProbeBusy && document.querySelectorAll('.bot-ob-card .bot-ob-tool-tile').length === 8",
                            timeout=6000,
                        )
                        card_clean_txt = p1.locator(".bot-ob-card").inner_text()
                        assert "自动检测 PATH" not in card_clean_txt
                        assert "服务未启动" not in card_clean_txt
                        assert "其他自定义 CLI" not in card_clean_txt
                        assert "挑选来源" not in card_clean_txt
                        assert "一键同步本机 Skill" in card_clean_txt
                        assert p1.locator(".bot-ob-tab .bot-ob-tab-ico svg").count() == 2

                        fit_metrics = p1.evaluate(
                            """() => {
                                const card = document.querySelector('.bot-ob-card').getBoundingClientRect();
                                const simBar = document.querySelector('.bot-ob-sim-bar').getBoundingClientRect();
                                const dock = document.querySelector('.bot-v4-composer-dock, #agentForm').getBoundingClientRect();
                                return {
                                    cardHeight: Math.round(card.height),
                                    cardBottom: Math.round(card.bottom),
                                    dockTop: Math.round(dock.top),
                                    rightDelta: Math.abs(Math.round(card.right - simBar.right)),
                                };
                            }"""
                        )
                        assert fit_metrics["cardHeight"] <= 360, f"8-tool card too tall: {fit_metrics}"
                        assert fit_metrics["cardBottom"] < fit_metrics["dockTop"], f"8-tool card collided with composer: {fit_metrics}"
                        assert fit_metrics["rightDelta"] <= 4, f"Card should span full chat message width: {fit_metrics}"
                        _assert_clean_dom(p1, "desktop-8-tools-dense-dark")
                        p1.screenshot(path=str(OUT_DIR / "15-desktop-sim-8-tools-dense-dark.png"))

                        p1.evaluate("applyTheme('light')")
                        p1.wait_for_timeout(100)
                        p1.screenshot(path=str(OUT_DIR / "16-desktop-sim-8-tools-dense-light.png"))
                        cli_writes = []
                        def track_cli_write(request):
                            if request.method == "POST" and request.url.endswith("/api/providers/cli"):
                                cli_writes.append(request.post_data_json)

                        p1.on("request", track_cli_write)
                        enable_all = p1.get_by_role("button", name="全部启用 CLI（8）", exact=True)
                        assert p1.locator('.bot-ob-tool-tile button').all_text_contents() == ["启用"] * 8
                        assert set(p1.locator('.bot-ob-tool-tile code').all_text_contents()) == eco_keywords | {"codex", "claude", "agy"}
                        enable_all.click()
                        connected = p1.locator(".bot-ob-ready-txt")
                        for name in ("Codex", "Claude Code", "Antigravity", "Cursor", "Pi Coding", "Hermes", "OpenCode", "OpenClaw"):
                            assert name in connected.inner_text()
                        assert not cli_writes, "Preview must leave provider settings untouched"
                        p1.locator('[data-cmd="botobsimexit"]').click()

                        # Return the isolated store to a previously configured, all-disabled state.
                        cli_ids = ("codex", "claude", "antigravity")
                        eco_slugs = [p["slug"] for p in mock_scanned_eco if p["installed"]]
                        with store_ready.tx() as db:
                            assert len(providers.list_providers(db, store_ready.root)["enabled_custom_agents"]) == 5
                            for slug in eco_slugs:
                                custom_agents.toggle_custom_agent(db, f"cli:{slug}", False)
                            providers.save_cli_settings(db, store_ready.root, {"enabled_agents": dict.fromkeys(cli_ids, False)})
                        p1.reload(wait_until="domcontentloaded")
                        p1.set_viewport_size({"width": 390, "height": 844})
                        enable_all.wait_for(state="visible")
                        _assert_clean_dom(p1, "mobile-cli-batch")
                        bounds = enable_all.bounding_box()
                        assert bounds and 0 <= bounds["x"] <= 390 - bounds["width"], bounds
                        p1.screenshot(path=str(OUT_DIR / "20-mobile-enable-all-cli.png"))
                        enable_all.click()
                        p1.set_viewport_size({"width": 1440, "height": 900})
                        p1.wait_for_function("() => data.providers.enabled_cli_agents.length === 3")
                        assert cli_writes == [{"enabled_agents": dict.fromkeys(cli_ids, True), "detected_presets": eco_slugs}]
                        with store_ready.tx() as db:
                            enabled = providers.list_providers(db, store_ready.root)["enabled_cli_agents"]
                            assert set(enabled) == set(cli_ids), enabled
                            assert set(providers.list_providers(db, store_ready.root)["enabled_custom_agents"]) == {f"cli:{s}" for s in eco_slugs}

                        # Test Redesigned Agent Onboarding Modal (auto-detect + native Codex recognition + folded external kit)
                        p1.evaluate("openAgentOnboardModal('scan')")
                        p1.wait_for_function(
                            "() => Boolean(typeof onboardingUi !== 'undefined' && onboardingUi.agentsScanned && !onboardingUi.scanBusy)",
                            timeout=6000,
                        )
                        p1.locator("#agentOnboardBody .oa-smart-list").wait_for(state="visible", timeout=6000)
                        modal_txt = p1.locator("#agentOnboardBody").inner_text()
                        assert "Codex" in modal_txt and "Cursor" in modal_txt, modal_txt
                        assert "cursor-agent" in modal_txt and "agy" in modal_txt
                        assert "派内置 Agent 深度扫描" not in modal_txt
                        _assert_clean_dom(p1, "agent-onboard-modal-scan")
                        p1.screenshot(path=str(OUT_DIR / "10-agent-onboard-modal-light.png"))

                        # Typing 'codex' recognizes native built-in engine instead of scraping `codex -p {prompt}`
                        p1.locator("#onboardCliKeyword").fill("codex")
                        p1.locator("#onboardCliKeyword").press("Enter")
                        p1.locator("#agentOnboardBody .oa-infer-card").wait_for(state="visible", timeout=5000)
                        infer_txt = p1.locator("#agentOnboardBody .oa-infer-card").inner_text()
                        assert "原生内置引擎" in infer_txt and "-p {prompt}" not in infer_txt, infer_txt
                        p1.screenshot(path=str(OUT_DIR / "11-agent-onboard-codex-native.png"))

                        # External Agent tab keeps #onboardPromptBox clean and folds raw API metadata
                        p1.locator('#agentOnboardBody [data-cmd="agentonboardtab"][data-key="external"]').click()
                        p1.locator("#agentOnboardBody #onboardPromptBox").wait_for(state="visible", timeout=5000)
                        assert "Authorization: Bearer" in p1.locator("#onboardPromptBox").input_value()
                        assert not p1.evaluate("() => Boolean(document.querySelector('.oa-kit-meta-fold')?.open)")
                        p1.evaluate("applyTheme('dark')")
                        p1.wait_for_timeout(100)
                        p1.screenshot(path=str(OUT_DIR / "12-agent-onboard-external-dark.png"))
                        p1.evaluate("applyTheme('light'); close()")

                        # Test Settings -> Skills Compact Banner & Blocking Scan-and-Sync Modal ("一键同步本机 Skill")
                        p1.evaluate("command('opensettings', 'set-sec-skills')")
                        p1.locator("#settingsModalRoot .sk-migrate-banner").wait_for(state="visible", timeout=6000)
                        _assert_clean_dom(p1, "settings-skills-migrate-banner")
                        p1.screenshot(path=str(OUT_DIR / "13-settings-skills-migrate-banner.png"))

                        p1.locator('#settingsModalRoot [data-cmd="skillblocksynclocal"]').first.click()
                        p1.locator("#skillBlockingSyncRoot").wait_for(state="visible", timeout=5000)
                        assert p1.evaluate("() => document.getElementById('modal')?.dataset.blockingSync === '1'")
                        p1.keyboard.press("Escape")
                        assert p1.evaluate("() => Boolean(document.getElementById('modal')?.open)"), "Blocking scan must ignore Escape while running"
                        p1.screenshot(path=str(OUT_DIR / "18-skill-blocking-sync-scanning.png"))

                        p1.locator("#skillBlockingSyncRoot.is-done").wait_for(state="visible", timeout=8000)
                        assert not p1.evaluate("() => Boolean(document.getElementById('modal')?.dataset.blockingSync)")
                        _assert_clean_dom(p1, "skill-blocking-sync-done")
                        p1.screenshot(path=str(OUT_DIR / "19-skill-blocking-sync-done.png"))

                        p1.locator('#skillBlockingSyncRoot [data-close-modal="1"]').click()
                        p1.wait_for_function(
                            "() => Array.isArray(skillsState?.items) && skillsState.items.some(x => x.slug === 'cursor-helper')",
                            timeout=6000,
                        )
                        p1.evaluate("command('closesettings', '')")

                        # Sending first message automatically dismisses the ready strip
                        p1.locator("#agentInput").fill("你好")
                        p1.locator("#agentInput").press("Enter")
                        p1.locator(".bot-ob-ready-strip").wait_for(state="hidden", timeout=8000)
                        assert not errs1, f"Page errors in CLI-ready scenario: {errs1}"
                        ctx1.close()

                    # ── 2. Zero-Engine Blank Machine -> Inline Card + Auto-Send Draft + Mobile ──
                    mock_ollama_list = [
                        {
                            "preset": "ollama",
                            "label": "本机 Ollama",
                            "base_url": "http://127.0.0.1:11434/v1",
                            "protocol": "openai",
                            "models": [],
                            "installed": True,
                            "running": False,
                            "auth_required": False,
                            "key_optional": True,
                        }
                    ]
                    with patch("workbench.custom_agents._resolve_command", return_value=""), patch("workbench.providers._find_cli_binary", return_value=None), patch(
                        "workbench.custom_agents.scan_local_agent_candidates_unlocked",
                        return_value={"agents": [], "local_models": mock_ollama_list, "env_hints": []},
                    ), patch(
                        "workbench.custom_agents.scan_local_model_runtimes_unlocked",
                        return_value=mock_ollama_list,
                    ):
                        providers.clear_runtime_caches()
                        ctx2 = browser.new_context(viewport={"width": 1440, "height": 900})
                        p2 = ctx2.new_page()
                        errs2: list[str] = []
                        p2.on("pageerror", lambda e: errs2.append(str(e)))

                        p2.goto(url_empty + "/", wait_until="domcontentloaded")
                        p2.locator(".bot-ob-card").wait_for(state="visible", timeout=8000)
                        assert p2.locator("#workflowOnboardRoot").is_hidden()
                        assert p2.locator(".bot-welcome-pulses").count() == 0, "Quick pulses hidden while zero-engine"
                        card_txt = p2.locator(".bot-ob-card").inner_text()
                        assert "连接第一个 AI 引擎" in card_txt and "自动检测 PATH" not in card_txt, card_txt
                        _assert_clean_dom(p2, "desktop-empty-light")
                        p2.screenshot(path=str(OUT_DIR / "03-desktop-zero-engine-light.png"))

                        p2.evaluate("applyTheme('dark')")
                        p2.wait_for_timeout(120)
                        p2.screenshot(path=str(OUT_DIR / "04-desktop-zero-engine-dark.png"))

                        p2.evaluate("document.documentElement.classList.add('skin-codex')")
                        p2.wait_for_timeout(100)
                        p2.screenshot(path=str(OUT_DIR / "09-desktop-zero-engine-codex.png"))
                        p2.evaluate("document.documentElement.classList.remove('skin-codex')")

                        # Check Local tab hides stopped services clutter and triggers shimmer skeleton on re-detect
                        p2.locator('.bot-ob-tab[data-key="local"]').click()
                        p2.wait_for_function("() => !botState.ob.detectBusy", timeout=5000)
                        assert "服务未启动" not in p2.locator(".bot-ob-card").inner_text()
                        p2.screenshot(path=str(OUT_DIR / "05-desktop-local-tab-dark.png"))

                        # Mobile 390x844 check on zero-engine store before connecting
                        ctx_mob = browser.new_context(
                            viewport={"width": 390, "height": 844},
                            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
                        )
                        pm = ctx_mob.new_page()
                        errs_m: list[str] = []
                        pm.on("pageerror", lambda e: errs_m.append(str(e)))
                        pm.goto(url_empty + "/#pair=mob-ob", wait_until="domcontentloaded")
                        pm.wait_for_timeout(450)
                        pm.evaluate("() => command('page', 'bot')")
                        pm.locator(".bot-v4-shell .bot-grok-topbar").wait_for(state="visible", timeout=8000)
                        pm.locator(".bot-grok-card-surface .bot-ob-card").wait_for(state="visible", timeout=8000)
                        _assert_clean_dom(pm, "mobile-empty-390x844")
                        pm.screenshot(path=str(OUT_DIR / "06-mobile-zero-engine-390x844.png"))
                        assert not errs_m, f"Mobile page errors: {errs_m}"
                        ctx_mob.close()

                        # Type message directly in bottom composer -> intercepted inline without modal!
                        p2.evaluate("applyTheme('light')")
                        p2.locator("#agentInput").fill("你好")
                        p2.locator("#agentInput").press("Enter")
                        p2.locator(".bot-ob-autosend-tip").wait_for(state="visible", timeout=4000)
                        assert not p2.evaluate("() => Boolean(document.getElementById('modal')?.open)"), "Must not pop modal"
                        assert p2.locator("#agentInput").input_value() == "你好"
                        p2.screenshot(path=str(OUT_DIR / "07-desktop-autosend-interception.png"))

                        # Connect via Custom OpenAI-compatible mock server -> auto-sends "你好"!
                        p2.locator('.bot-ob-preset-chip[data-key="custom_api"]').click()
                        p2.locator("#botObBaseUrl").wait_for(state="visible", timeout=3000)
                        p2.locator("#botObBaseUrl").fill(mock_base_url)
                        p2.locator("#botObApiKey").fill("sk-demo-progressive-key")
                        p2.locator('[data-picker-trigger="botObModelPicker"]').click()
                        p2.locator('#apPopover [data-value="gpt-4.1"]').click()
                        seen_res: list[str] = []
                        p2.on("response", lambda r: seen_res.append(f"{r.status} {r.url}") if "/api/" in r.url else None)
                        p2.locator('[data-cmd="botobconnectapi"]').click()
                        p2.wait_for_timeout(1500)
                        if p2.locator(".bot-ob-err").count():
                            raise AssertionError(f"bot-ob-err: {p2.locator('.bot-ob-err').inner_text()} | responses={seen_res}")
                        p2.locator(".bot-chat-msg.is-user").first.wait_for(state="visible", timeout=6000)
                        assert "你好" in p2.locator(".bot-chat-msg.is-user").first.inner_text()
                        assert p2.locator(".bot-ob-card").count() == 0

                        # Open Settings -> click "模拟新用户" -> verify non-destructive preview bar
                        p2.evaluate("command('opensettings', 'set-sec-ai')")
                        p2.locator('#settingsModalRoot [data-cmd="botobsimstart"]').wait_for(state="visible")
                        p2.locator('#settingsModalRoot [data-cmd="botobsimstart"]').click()
                        p2.locator(".bot-ob-sim-bar").wait_for(state="visible")
                        p2.locator(".bot-ob-card").wait_for(state="visible")
                        p2.screenshot(path=str(OUT_DIR / "08-desktop-sim-preview-bar.png"))
                        p2.locator('.bot-ob-sim-tab[data-key="ready"]').click()
                        p2.locator(".bot-ob-ready-strip").wait_for(state="visible")
                        p2.locator('[data-cmd="botobsimexit"]').click()
                        p2.locator(".bot-ob-sim-bar").wait_for(state="hidden")
                        p2.locator(".bot-chat-msg.is-user").first.wait_for(state="visible")

                        assert not errs2, f"Page errors in zero-engine scenario: {errs2}"
                        ctx2.close()

                    browser.close()
            finally:
                srv_ready.shutdown()
                srv_ready.server_close()
                srv_empty.shutdown()
                srv_empty.server_close()
    finally:
        mock_llm.shutdown()
        mock_llm.server_close()

    print(f"PROGRESSIVE_ONBOARDING_E2E_OK (screenshots in {OUT_DIR})")


if __name__ == "__main__":
    run()
