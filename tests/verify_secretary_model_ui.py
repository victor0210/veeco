"""Secretary model selection against a real Workbench API and a stubbed provider."""
import os
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, line_last_exec_map, now, task_params_map


def verify(page, url, store, calls):
    page.goto(url)
    response = page.request.post(url + "/api/pair", data={"code": "secretary-model-ui", "device": "playwright"})
    assert response.ok, response.text()
    page.reload()
    page.locator('.sb-bot-pin, [data-cmd="page"][data-key="bot"]').first.click()
    trigger = page.locator('[data-picker-trigger="agentExecAgent"]')
    picker = page.locator('#apPopover.is-exec-cascade')
    expect(trigger).to_have_attribute("title", re.compile("跟随工作台"))

    def pick_model(model):
        trigger.click()
        option = picker.locator(f'[data-cascade-l2-pick="model:{model}"]')
        picker.wait_for()
        if not option.is_visible():
            picker.locator('[data-cascade-drill-l1="model:conn_secretary_test"]').click()
        option.click()
        expect(trigger).to_have_attribute("title", re.compile("仅本轮"))

    def submit(text, path):
        page.locator("#agentInput").fill(text)
        with page.expect_response(lambda response: response.url.endswith(path) and response.request.method == "POST") as sent:
            page.locator("#agentSend").click()
        response = sent.value
        assert response.ok, response.text()
        expect(trigger).to_be_enabled()
        return response

    page.locator('.bot-pill-plus-btn').click()
    expect(page.locator('#apAgentPlusMenu [data-key="agent:files"]')).to_be_visible()
    expect(page.locator('#apAgentPlusMenu [data-cmd="botturnmodel"]')).to_have_count(0)
    page.keyboard.press('Escape')

    pick_model("o3-mini")
    effort = picker.locator('.ap-effort-stop[data-cascade-l3-effort="high"]')
    effort.click()
    shots = os.environ.get("VEECO_SECRETARY_MODEL_SHOTS")
    if shots:
        page.screenshot(path=str(Path(shots) / "秘书模型选择-浅色.png"), animations="disabled")
    page.keyboard.press('Escape')
    sent = submit("你好", "/api/agent/chat")
    assert sent.request.post_data_json["model_params"] == {"model": "o3-mini", "effort": "high"}
    assert calls[-1]["model"] == "o3-mini" and calls[-1]["_effort"] == "high", calls[-1]
    expect(page.locator(".bot-reply-model").last).to_have_text("o3-mini")
    expect(trigger).to_have_attribute("title", re.compile("跟随工作台"))
    submit("谢谢", "/api/agent/chat")
    assert calls[-1]["model"] == "o3"

    pick_model("o3-mini")
    with page.expect_response(lambda response: response.url.endswith("/api/bot/config") and response.ok):
        picker.get_by_role("button", name="设为 Bot 默认").click()
    expect(trigger).to_have_attribute("title", re.compile("Bot 默认"))
    page.reload()
    expect(trigger).to_have_attribute("title", re.compile("Bot 默认"))
    submit("你好", "/api/agent/chat")
    assert calls[-1]["model"] == "o3-mini"

    pick_model("o3")
    page.keyboard.press("Escape")
    task = submit("创建一个任务，整理测试材料", "/api/candidate/run")
    assert task.request.post_data_json["agent"] == "model:conn_secretary_test"
    task_id = task.json()["id"]
    with store.read() as db:
        assert task_params_map(db)[task_id]["model"] == "o3"
        assert not line_last_exec_map(db)
    expect(trigger).to_have_attribute("title", re.compile("Bot 默认"))

    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    trigger.click()
    expect(picker).to_have_class(re.compile("is-dark"))
    if shots:
        page.screenshot(path=str(Path(shots) / "秘书模型选择-深色.png"), animations="disabled")
    with page.expect_response(lambda response: response.url.endswith("/api/bot/config") and response.ok):
        picker.get_by_role("button", name="恢复跟随工作台").click()
    expect(trigger).to_have_attribute("title", re.compile("跟随工作台"))

    page.evaluate("document.getElementById('toast')?.classList.remove('show')")
    page.set_viewport_size({"width": 390, "height": 844})
    trigger.click()
    expect(picker).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if shots:
        page.screenshot(path=str(Path(shots) / "秘书模型选择-窄屏.png"), animations="disabled")


def main():
    calls = []

    def reply(_provider, payload):
        calls.append(payload)
        return {"choices": [{"message": {"content": "测试回复"}}]}

    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_AGENT_MODE": "auto", "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1", "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_BROWSER_POOL_DIR": str(Path(folder) / "browser-pool"),
        "APLIOT_SKILLS_HOME": str(Path(folder) / "skills-home"),
    }), patch("workbench.providers._find_cli_binary", return_value=None), patch(
        "workbench.providers.call_provider_chat", side_effect=reply,
    ):
        store = Store(folder)
        with store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("secretary-model-ui"), now() + 900))
            providers.save_provider(db, store.root, {
                "id": "conn_secretary_test", "create_custom": True, "label": "测试模型",
                "base_url": "http://127.0.0.1:1/v1", "model": "o3", "pinned_models": ["o3", "o3-mini"],
                "effort": "medium", "worker_enabled": True, "agent_core": True, "set_active": True,
            })
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True)
                    page = browser.new_page(viewport={"width": 1440, "height": 900})
                    page.set_default_timeout(7000)
                    verify(page, f"http://127.0.0.1:{server.server_port}", store, calls)
            finally:
                server.shutdown()
    print("Secretary shared model picker E2E passed.")


if __name__ == "__main__":
    main()
