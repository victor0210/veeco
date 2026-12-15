"""Exercise the real language pickers without rewriting page text or starting workers."""
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub
from workbench.server import handler
from workbench.store import Store, digest, now


def check(page, url):
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.set_default_timeout(10000)

    def choose(picker, locale):
        page.locator(f'[data-picker-trigger="{picker}"]:visible').first.click()
        with page.expect_response(
            lambda r: r.url.endswith("/api/ui/prefs") and r.request.method == "POST"
        ) as response:
            page.locator(f'#apPopover [data-value="{locale}"]:visible').last.click()
        assert response.value.status == 200
        expect(page.locator("html")).to_have_attribute("lang", locale)

    page.goto(url + "/#pair=locale-test")
    page.wait_for_function("() => Boolean(data?.tasks)")
    page.evaluate("() => {onboardingUi.hasScanned=true; openLaunchWizard(1)}")
    choose("wizardLocalePicker", "en")
    expect(page.locator("#modalTitle")).to_have_text("Welcome to Veeco")
    page.reload(wait_until="networkidle")
    expect(page.locator("html")).to_have_attribute("lang", "en")
    page.evaluate("() => command('page', 'bot')")
    page.wait_for_function("() => botState.threadLoaded && botState.loaded")
    expect(page.locator("#botTaskPanel")).to_contain_text("Tasks")
    # Accessible names and hover text are not covered by checking visible text.
    expect(page.locator("#botTaskPanel")).to_have_attribute("aria-label", "Tasks and progress")
    expect(page.locator('#botTaskPanel [data-cmd="botv4filterpopover"]').first).to_have_attribute(
        "aria-label", "Filter tasks"
    )
    page.locator("#settingsTriggerBtn").first.click()
    quick = page.locator("#apSettingsQuickMenu")
    expect(quick).to_contain_text("Available engines")
    expect(quick).to_contain_text("Version and updates")
    page.keyboard.press("Escape")
    # This is a user message identical to a translated status, not a UI label.
    expect(page.locator(".bot-chat-msg").filter(has_text="已完成").first).to_be_visible()

    page.evaluate("() => command('page', 'settings')")
    panel = page.locator("#settingsModalRoot")
    panel.locator('.set-nav-item[data-key="set-sec-appearance"]').click()
    expect(panel).to_contain_text("Interface Language")
    choose("uiLocalePicker", "zh-CN")
    expect(panel).to_contain_text("外观与界面")
    choose("uiLocalePicker", "en")
    expect(panel).to_contain_text("Appearance")
    page.keyboard.press("Escape")

    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("() => {command('page', 'mterminal'); render()}")
    expect(page.locator("body")).to_contain_text("Quick settings")
    choose("mobileLocalePicker", "zh-CN")
    expect(page.locator("body")).to_contain_text("快捷设置")
    choose("mobileLocalePicker", "en")
    assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
        "HOME": tmp,
        "APLIOT_BROWSER_POOL_DIR": str(Path(tmp) / "browser"),
        "APLIOT_AGENT_MODE": "local",
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
    }):
        store = Store(tmp)
        with store.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("locale-test"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding:state',?)",
                       (json.dumps({"completed": True, "dismissed": True}),))
            db.execute("INSERT OR REPLACE INTO meta VALUES('onboarding:done','1')")
            thread = bot_hub.ensure_bot_thread(db, store_root=store.root)["id"]
            db.execute("""INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created)
                          VALUES('example',?,'user','已完成','','','[]','[]',?)""", (thread, now()))
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                with sync_playwright() as pw:
                    endpoint = os.environ.get("VEECO_TEST_CDP_URL")
                    browser = (pw.chromium.connect_over_cdp(endpoint) if endpoint
                               else pw.chromium.launch(headless=True))
                    context = browser.new_context(viewport={"width": 1344, "height": 792})
                    try:
                        check(context.new_page(), f"http://127.0.0.1:{server.server_port}")
                    finally:
                        context.close()
                        if not endpoint:
                            browser.close()
            finally:
                server.shutdown()


if __name__ == "__main__":
    main()
