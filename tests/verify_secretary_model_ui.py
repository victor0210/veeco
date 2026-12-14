"""Secretary model selection against a real Workbench API and a stubbed provider."""
import json
import os
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, providers
from workbench.server import handler
from workbench.store import Store, confirm, digest, line_last_exec_map, now, task_params_map


def verify(page, url, store, calls):
    page.goto(url)
    response = page.request.post(url + "/api/pair", data={"code": "secretary-model-ui", "device": "playwright"})
    assert response.ok, response.text()
    page.reload()
    trigger = page.locator('[data-picker-trigger="agentExecAgent"]')
    picker = page.locator('#apPopover.is-exec-cascade')
    expect(trigger).to_have_attribute("title", re.compile("跟随工作台"))

    shots = os.environ.get("VEECO_SECRETARY_MODEL_SHOTS")

    def check_session_composer():
        row = page.locator("#agentForm .bot-pill-row")
        expect(row.locator("[data-composer-depth]")).to_have_count(0)
        input_box = row.locator("textarea").bounding_box()
        send_box = row.locator("#agentSend").bounding_box()
        picker_box = trigger.bounding_box()
        assert input_box["y"] + input_box["height"] <= send_box["y"]
        assert input_box["x"] < picker_box["x"] < send_box["x"]
        assert abs(picker_box["y"] + picker_box["height"] / 2 - send_box["y"] - send_box["height"] / 2) <= 1.5

    def pick_model(model, button=trigger):
        button.click()
        option = picker.locator(f'[data-cascade-l2-pick="model:{model}"]')
        picker.wait_for()
        if not option.is_visible():
            picker.locator('[data-cascade-drill-l1="model:conn_secretary_test"]').click()
        option.click()

    def star(model):
        return picker.locator(f'[data-model-default="model:{model}"]')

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

    check_session_composer()
    if shots:
        page.locator("#agentForm").screenshot(path=str(Path(shots) / "输入框布局.png"), animations="disabled")
    pick_model("o3-mini")
    expect(trigger).to_have_attribute("title", re.compile("当前对话"))
    effort = picker.locator('.ap-effort-stop[data-cascade-l3-effort="high"]')
    effort.click()
    expect(trigger).to_have_text(re.compile("高"))
    if shots:
        page.screenshot(path=str(Path(shots) / "秘书模型选择-浅色.png"), animations="disabled")
    page.keyboard.press('Escape')
    sent = submit("你好", "/api/agent/chat")
    assert sent.request.post_data_json["model_params"] == {"model": "o3-mini", "effort": "high"}
    # The secretary routes at the provider's lowest effort, independently of the composer setting.
    assert calls[-1]["model"] == "o3-mini" and calls[-1]["_effort"] == "minimal"
    reply = page.locator(".bot-chat-msg.is-sec").last
    expect(reply.locator(".bot-msg-body")).to_have_text("测试回复")
    expect(reply.locator(".bot-msg-mascot")).to_be_visible()
    expect(reply.locator(".bot-sec-name")).to_have_text("Vixi")
    expect(reply.locator(".bot-msg-ts")).to_have_text(re.compile(r"^\d{2}:\d{2}$"))
    expect(reply).not_to_contain_text("o3-mini")
    expect(reply.locator(".bot-msg-body:last-child")).to_be_visible()
    expect(trigger).to_have_attribute("title", re.compile("当前对话"))
    submit("谢谢", "/api/agent/chat")
    assert calls[-1]["model"] == "o3-mini"

    trigger.click()
    expect(picker).to_be_visible()
    expect(picker.locator('[data-composer-rule="save"]')).to_have_count(0)
    page.mouse.move(0, 0)
    expect(star("o3")).to_have_css("opacity", "0")
    expect(star("o3-mini")).to_have_css("opacity", "0")
    picker.locator('[data-cascade-l2-pick="model:o3"]').hover()
    expect(star("o3")).to_have_css("opacity", "1")
    expect(star("o3-mini")).to_have_css("opacity", "0")
    expect(star("o3").get_by_text("设为默认")).to_be_visible()
    star("o3").hover()
    page.wait_for_timeout(260)
    expect(star("o3")).not_to_have_attribute("title", re.compile(".*"))
    expect(star("o3")).not_to_have_attribute("data-tip", re.compile(".*"))
    expect(star("o3")).to_have_attribute("aria-label", re.compile("默认"))
    expect(page.locator("#apTooltip.is-open")).to_have_count(0)
    if shots:
        picker.locator(".ap-cascade-panel.is-level-2").screenshot(
            path=str(Path(shots) / "秘书模型选择-悬停设为默认.png"), animations="disabled",
        )
    with page.expect_response(lambda r: r.url.endswith("/api/bot/config") and r.ok):
        star("o3").click()
    expect(star("o3")).to_have_attribute("aria-pressed", "true")
    star("o3").hover()
    page.wait_for_timeout(260)
    expect(page.locator("#apTooltip.is-open")).to_have_count(0)
    expect(picker.locator('[data-cascade-l2-pick="model:o3"]')).to_have_attribute("aria-checked", "true")
    expect(picker.locator('[data-cascade-l2-pick="model:o3-mini"]')).to_have_attribute("aria-checked", "false")
    expect(trigger).to_have_text(re.compile(r"\bo3(?!-mini)\b"))
    expect(trigger).to_have_attribute("title", re.compile("Bot 快答"))
    expect(picker.locator('[data-cascade-bot-default="reset"]')).to_have_count(0)
    page.mouse.move(0, 0)
    expect(star("o3")).to_have_css("opacity", "1")
    expect(star("o3-mini")).to_have_css("opacity", "0")
    picker.locator('[data-cascade-l2-pick="model:o3-mini"]').focus()
    page.keyboard.press("ArrowDown")
    expect(star("o3-mini")).to_be_focused()
    expect(star("o3-mini")).to_have_css("opacity", "1")
    with page.expect_response(lambda r: r.url.endswith("/api/bot/config") and r.ok):
        page.keyboard.press("Enter")
    expect(star("o3-mini")).to_have_attribute("aria-pressed", "true")
    expect(star("o3")).to_have_attribute("aria-pressed", "false")
    expect(picker.locator('[data-cascade-l2-pick="model:o3-mini"]')).to_have_attribute("aria-checked", "true")
    expect(picker.locator('[data-cascade-l2-pick="model:o3"]')).to_have_attribute("aria-checked", "false")
    expect(trigger).to_have_text(re.compile("o3-mini"))
    page.keyboard.press("Escape")
    submit("继续", "/api/agent/chat")
    assert calls[-1]["model"] == "o3-mini"
    page.reload()
    expect(trigger).to_have_attribute("title", re.compile("Bot 快答"))
    expect(reply.locator(".bot-msg-body:last-child")).to_have_text("测试回复")
    expect(reply).not_to_contain_text("o3-mini")
    submit("你好", "/api/agent/chat")
    assert calls[-1]["model"] == "o3-mini"

    pick_model("o3")
    page.keyboard.press("Escape")
    task = submit("创建一个任务，整理测试材料", "/api/agent/chat")
    assert task.request.post_data_json["provider_id"] == "conn_secretary_test"
    assert task.request.post_data_json["model_params"]["model"] == "o3"
    card = task.json()["assistant_message"]["cards"][0]
    assert card["kind"] == "candidate"
    task_id = card["id"]
    with store.tx() as db:
        confirm(db, [{"id": task_id, "version": 1}])
        assert task_params_map(db)[task_id]["model"] == "o3"
        assert not line_last_exec_map(db)
    expect(trigger).to_have_attribute("title", re.compile("当前对话"))

    page.evaluate("document.documentElement.dataset.theme = 'dark'")
    trigger.click()
    expect(picker).to_have_class(re.compile("is-dark"))
    page.mouse.move(0, 0)
    expect(star("o3")).to_have_css("opacity", "0")
    expect(star("o3-mini")).to_have_css("opacity", "1")
    if shots:
        page.screenshot(path=str(Path(shots) / "秘书模型选择-深色.png"), animations="disabled")
    with page.expect_response(lambda response: response.url.endswith("/api/bot/config") and response.ok):
        star("o3-mini").click()
    expect(star("o3-mini")).to_have_attribute("aria-pressed", "false")
    expect(picker.locator('[data-cascade-l2-pick="model:o3"]')).to_have_attribute("aria-checked", "true")
    page.keyboard.press("Escape")

    page.evaluate("document.getElementById('toast')?.classList.remove('show')")
    page.set_viewport_size({"width": 390, "height": 844})
    check_session_composer()
    pick_model("o3-mini")
    expect(picker).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if shots:
        page.screenshot(path=str(Path(shots) / "秘书模型选择-窄屏.png"), animations="disabled")
    page.keyboard.press("Escape")
    expect(trigger).to_have_text(re.compile("o3-mini"))
    page.set_viewport_size({"width": 1280, "height": 900})
    task_picker = page.locator('[data-picker-trigger="sessionActiveAgent"]')
    for scene, phase, target_model, other_model in (
        ("execute", "研发与实现", "o3-mini", "o3"),
        ("review", "独立验收", "o3", "o3-mini"),
    ):
        with store.tx() as db:
            db.execute("UPDATE tasks SET status='paused' WHERE id=?", (task_id,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:" + task_id, json.dumps([phase])))
        page.evaluate("async id=>{await refresh();await openSession('task',id)}", task_id)
        task_picker.click()
        expect(picker).to_be_visible()
        assert page.evaluate("_apCascadeState.scene") == scene
        expect(picker.locator('[data-composer-rule]')).to_have_count(0)
        picker.locator(f'[data-cascade-l2-pick="model:{target_model}"]').hover()
        with (
            page.expect_response(lambda r: r.url.endswith("/api/line/context") and r.ok) as saved,
            page.expect_response(lambda r: r.url.endswith("/api/task/action") and r.ok) as switched,
        ):
            star(target_model).click()
        assert saved.value.request.post_data_json["model_scene"] == scene
        assert switched.value.request.post_data_json["action"] == "config"
        assert switched.value.request.post_data_json["model_params"]["model"] == target_model
        expect(star(target_model)).to_have_attribute("aria-pressed", "true")
        expect(picker.locator(f'[data-cascade-l2-pick="model:{target_model}"]')).to_have_attribute("aria-checked", "true")
        expect(picker.locator(f'[data-cascade-l2-pick="model:{other_model}"]')).to_have_attribute("aria-checked", "false")
        pattern = re.compile(r"\bo3(?!-mini)\b") if target_model == "o3" else re.compile("o3-mini")
        expect(task_picker).to_have_text(pattern)
        if shots:
            page.mouse.move(0, 0)
            expect(star(other_model)).to_have_css("opacity", "0")
            expect(star(target_model)).to_have_css("opacity", "1")
            picker.locator(".ap-cascade-panel.is-level-2").screenshot(
                path=str(Path(shots) / f"任务模型-{scene}.png"), animations="disabled",
            )
        page.keyboard.press("Escape")

    with page.expect_response(lambda r: r.url.endswith("/api/task/action") and r.ok):
        pick_model("o3-mini", task_picker)
    expect(task_picker).to_have_text(re.compile("o3-mini"))
    expect(picker).to_be_visible()
    expect(picker.locator('[data-composer-rule="save"]')).to_have_count(0)
    page.keyboard.press("Escape")
    page.set_viewport_size({"width": 390, "height": 844})
    page.context.new_cdp_session(page).send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    task_picker.click()
    expect(picker.locator('.is-mobile-panel [role="menu"]')).to_be_visible()
    expect(picker.locator('[data-composer-rule]')).to_have_count(0)
    picker.locator('[data-cascade-drill-l1="model:conn_secretary_test"]').click()
    expect(star("o3")).to_have_attribute("aria-pressed", "true")
    expect(picker.locator('[data-cascade-l2-pick="model:o3-mini"]')).to_have_attribute("aria-checked", "true")
    assert page.evaluate("matchMedia('(hover: none)').matches")
    expect(star("o3-mini")).to_have_css("opacity", "1")
    with page.expect_response(lambda r: r.url.endswith("/api/line/context") and r.ok):
        star("o3").click()
    expect(star("o3")).to_have_attribute("aria-pressed", "false")
    expect(picker.locator('[data-cascade-l2-pick="model:o3-mini"]')).to_have_attribute("aria-checked", "true")
    with (
        page.expect_response(lambda r: r.url.endswith("/api/line/context") and r.ok),
        page.expect_response(lambda r: r.url.endswith("/api/task/action") and r.ok),
    ):
        star("o3").click()
    expect(star("o3")).to_have_attribute("aria-pressed", "true")
    expect(picker.locator('[data-cascade-l2-pick="model:o3"]')).to_have_attribute("aria-checked", "true")
    expect(picker.locator('[data-cascade-l2-pick="model:o3-mini"]')).to_have_attribute("aria-checked", "false")
    if shots:
        page.screenshot(path=str(Path(shots) / "任务模型-窄屏.png"), animations="disabled")
    with page.expect_response(lambda r: r.url.endswith("/api/line/context") and r.ok) as cleared:
        star("o3").click()
    rules = cleared.value.json()["scene_models"]
    assert "review" not in rules and rules["execute"]["params"]["model"] == "o3-mini"
    expect(picker.locator('[data-cascade-l2-pick="model:o3"]')).to_have_attribute("aria-checked", "true")


def main():
    calls = []

    def reply(_provider, payload):
        calls.append(payload)
        decision = {"intent": "chat", "answer": "测试回复"}
        request = "创建一个任务，整理测试材料"
        if request in payload["messages"][-1]["content"]:
            decision = {"intent": "execute", "request": request, "summary": "整理测试材料", "flow": "brief"}
        return {"choices": [{"message": {"content": json.dumps(decision)}}]}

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
            bot_group.update_member(db, "master", {"name": "Vixi", "shape": "closeup-calico"}, store_root=store.root)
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
