"""Playwright E2E + visual verification for Smart Local Model One-Click Setup & streamlined manual form."""
import json
import os
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now


def _start_fake_openai_server(models_ref: list[str]):
    class FakeLLMHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path.endswith("/models"):
                body = json.dumps({"object": "list", "data": [{"id": m, "object": "model"} for m in models_ref]}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                req = json.loads(raw.decode("utf-8", errors="replace"))
            except Exception:
                req = {}
            model = req.get("model") or (models_ref[0] if models_ref else "local-model")
            body = json.dumps({
                "id": "chatcmpl-local-smoke",
                "object": "chat.completion",
                "model": model,
                "choices": [{"index": 0, "message": {"role": "assistant", "content": "pong"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeLLMHandler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def main():
    omlx_models = ["MiniCPM5-15B-A2.5B-MLX"]
    ollama_models = ["qwen3.6:latest", "qwen3.5:latest", "qwen3:4b-instruct"]
    fake_omlx = _start_fake_openai_server(omlx_models)
    fake_ollama = _start_fake_openai_server(ollama_models)

    def fake_scan_local_models():
        return [
            {
                "preset": "omlx",
                "label": "本机 oMLX",
                "base_url": f"http://127.0.0.1:{fake_omlx.server_port}/v1",
                "protocol": "openai",
                "models": list(omlx_models),
                "installed": True,
                "running": True,
                "auth_required": False,
                "key_optional": True,
                "detected_port": fake_omlx.server_port,
                "configured_port": 8000,
            },
            {
                "preset": "ollama",
                "label": "本机 Ollama",
                "base_url": f"http://127.0.0.1:{fake_ollama.server_port}/v1",
                "protocol": "openai",
                "models": list(ollama_models),
                "installed": True,
                "running": True,
                "auth_required": False,
                "key_optional": True,
            },
            {
                "preset": "lmstudio",
                "label": "LM Studio",
                "base_url": "http://127.0.0.1:1234/v1",
                "protocol": "openai",
                "models": [],
                "installed": True,
                "running": False,
                "auth_required": False,
                "key_optional": True,
            },
        ]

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
         patch("workbench.custom_agents.scan_local_model_runtimes_unlocked", side_effect=fake_scan_local_models), \
         sync_playwright() as p:
        s = Store(folder)
        with s.tx() as db:
            providers.save_cli_settings(db, s.root, {"agent": "codex", "enabled": True})
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (providers.ONBOARDING_KEY, json.dumps({"completed": True, "dismissed": False, "step": 2})))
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
            page.locator(".mc-home-page, #agentInput" if width <= 760 else "#officeCanvas, #agentInput").first.wait_for()
            return page

        try:
            b = device(1440, "desktop-smart-models")
            b.get_by_role("button", name="接入与设置", exact=True).click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()

            # 1. Jump to 独立模型 -> auto-discovers oMLX (dynamic port), Ollama (multi-model), LM Studio (stopped)
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
            b.locator("#settingsModalRoot #set-sec-models .lw-smart-local-box").wait_for()
            b.locator('#settingsModalRoot [data-cmd="quickconnectlocalmodel"][data-key="omlx"]').wait_for()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            # Verify manual form is collapsed by default (clean first screen!)
            assert b.locator("#settingsModalRoot .lw-model-form").count() == 0
            # Verify live detected port chip + model shown
            smart_txt = b.locator("#settingsModalRoot .lw-smart-local-box").inner_text()
            assert "MiniCPM5-15B-A2.5B-MLX" in smart_txt, smart_txt
            assert f"实测端口 {fake_omlx.server_port}" in smart_txt, smart_txt
            assert "LM Studio" in smart_txt and "未启动" in smart_txt, smart_txt
            capture(b, "01-desktop-smart-models-initial-light")

            # 2. One-click connect oMLX -> saves + tests + shows in 已接入模型 + switches row to ✓ 已接入
            with b.expect_response(lambda res: res.url.endswith("/api/providers/test") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="quickconnectlocalmodel"][data-key="omlx"]').click()
            b.locator("#settingsModalRoot .lw-model-active-list").wait_for()
            active_txt = b.locator("#settingsModalRoot .lw-model-active-list").inner_text()
            assert "本机 oMLX" in active_txt and "MiniCPM5-15B-A2.5B-MLX" in active_txt and "已验通" in active_txt, active_txt
            assert "✓ 已接入" in b.locator("#settingsModalRoot .lw-smart-local-box").inner_text()

            # 3. Pick a non-default model on Ollama via richPicker -> one-click connect mounts remaining models
            b.locator('#settingsModalRoot [data-picker-trigger="smartLocalModel_ollama"]').click()
            b.locator('#apPopover .ap-popover-opt[data-value="qwen3.5:latest"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/test") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="quickconnectlocalmodel"][data-key="ollama"]').click()
            active_txt2 = b.locator("#settingsModalRoot .lw-model-active-list").inner_text()
            assert "本机 Ollama" in active_txt2 and "qwen3.5:latest" in active_txt2 and "+2 模型" in active_txt2, active_txt2
            capture(b, "02-desktop-smart-models-connected-light")

            # 4. Simulate new model installed on oMLX -> rescan -> shows 一键同步 +1 模型
            omlx_models.append("Qwen3.5-27B-MLX-4bit")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/agents/custom") and res.status == 200):
                b.locator('#settingsModalRoot .set-pane-head-acts [data-cmd="scanlocalmodels"]').click()
            sync_btn = b.locator('#settingsModalRoot [data-cmd="quickconnectlocalmodel"][data-key="omlx"]')
            sync_btn.wait_for()
            assert "一键同步 +1 模型" in sync_btn.inner_text()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/save") and res.status == 200):
                sync_btn.click()
            assert "+1 模型" in b.locator("#settingsModalRoot .lw-model-active-list").inner_text()

            # 4b. Toggle oMLX switch OFF -> card stays visible as 已停用, enabled=False & active cleared
            omlx_switch = b.locator('#settingsModalRoot .lw-model-active-list [data-cmd="togglemodelworker"][data-key^="conn_omlx:"]')
            assert omlx_switch.get_attribute("aria-checked") == "true"
            with b.expect_response(lambda res: res.url.endswith("/api/providers/save") and res.status == 200):
                omlx_switch.click()
            b.locator('#settingsModalRoot .lw-model-active-list [data-cmd="togglemodelworker"][data-key="conn_omlx:1"]').wait_for()
            assert "已停用" in b.locator("#settingsModalRoot .lw-model-active-list").inner_text()
            omlx_state = b.evaluate("() => (data?.providers?.items || []).find(p => p.id === 'conn_omlx')")
            assert omlx_state and omlx_state["manually_configured"] and not omlx_state["enabled"] and not omlx_state["worker_enabled"] and not omlx_state["ready"], omlx_state
            # Toggle back ON so subsequent visual capture matches enabled state
            with b.expect_response(lambda res: res.url.endswith("/api/providers/save") and res.status == 200):
                b.locator('#settingsModalRoot .lw-model-active-list [data-cmd="togglemodelworker"][data-key="conn_omlx:1"]').click()
            b.locator('#settingsModalRoot .lw-model-active-list [data-cmd="togglemodelworker"][data-key="conn_omlx:0"]').wait_for()

            # 5. Open manual form -> verify clean 3-step order (Base URL & API Key ABOVE Model ID),
            #    single close button in form, advanced <details> collapsed, and fetch replaces local-model
            b.locator('#settingsModalRoot [data-cmd="startnewmodelconn"][data-key="openrouter"]').click()
            b.locator("#settingsModalRoot .lw-model-form").wait_for()
            assert b.locator("#settingsModalRoot .lw-model-form [data-cmd='closemodelform']").count() == 1
            assert b.locator("#settingsModalRoot #standaloneModelPreset").count() == 0
            assert not b.locator("#settingsModalRoot .lw-model-adv").evaluate("el => el.open")
            base_box = b.locator("#settingsModalRoot #standaloneBaseUrl").bounding_box()
            key_box = b.locator("#settingsModalRoot #standaloneApiKey").bounding_box()
            model_box = b.locator("#settingsModalRoot #standaloneModelInput").bounding_box()
            assert base_box and key_box and model_box
            assert base_box["y"] < model_box["y"] and key_box["y"] < model_box["y"], (base_box, key_box, model_box)
            # Test fetchprovidermodels replacing placeholder 'local-model'
            b.locator("#settingsModalRoot #standaloneBaseUrl").fill(f"http://127.0.0.1:{fake_omlx.server_port}/v1")
            b.locator("#settingsModalRoot #standaloneModelInput").fill("local-model")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/models/fetch") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="fetchprovidermodels"]').click()
            assert b.locator("#settingsModalRoot #standaloneModelInput").input_value() == "MiniCPM5-15B-A2.5B-MLX"
            capture(b, "03-desktop-manual-form-light")

            # 6. Dark theme visual capture
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.locator('#settingsModalRoot .lw-model-form [data-cmd="closemodelform"]').click()
            b.wait_for_timeout(120)
            capture(b, "04-desktop-smart-models-dark")
            b.locator('#settingsModalRoot [data-cmd="openmodelform"]').first.click()
            b.wait_for_timeout(120)
            capture(b, "05-desktop-manual-form-dark")

            # 7. Mobile 390px visual + zero horizontal overflow check
            a = device(390, "phone-smart-models")
            a.evaluate("page='settings'; settingsSection='set-sec-models'; render(); refreshLocalModelDiscovery(false);")
            a.locator(".settings-page .lw-smart-local-box").wait_for()
            a.wait_for_timeout(200)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert a.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(a, "06-mobile-smart-models-light")
            a.evaluate("document.documentElement.dataset.theme = 'dark'")
            a.wait_for_timeout(120)
            capture(a, "07-mobile-smart-models-dark")

            assert not errors, f"Console/page errors: {errors}"
            print("verify_smart_local_models_ui OK")
        finally:
            browser.close()
            server.shutdown()
            fake_omlx.shutdown()
            fake_ollama.shutdown()


if __name__ == "__main__":
    main()
