"""Check queue text and controls fit in the Bot node composer and mobile session."""

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import providers, secretary_graph, secretary_store, task_queue
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, now


LONG_TEXT = "核对排队指令卡片的布局，确保长文字不会把右侧的操作按钮挤出卡片。" * 20
LONG_PATH = "logs/" + "x" * 600 + ".txt"


def seed(store):
    with store.tx() as db:
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("queue-layout-fixture"), now() + 900))
        tid = create_candidate(db, {
            "line": "personal", "title": "研发与实现", "body": "验证排队指令卡片布局",
            "flow": "quick", "agent": "codex",
        })
        confirm(db, [{"id": tid, "version": 1}])
        claim(db, {"codex"})
        task_queue.enqueue_message(db, tid, LONG_TEXT)
        task_queue.enqueue_message(db, tid, LONG_PATH, attachment_ids=["demo-attachment"])
        matter = secretary_store.upsert_matter(
            db, source_fingerprint="dag:queue-layout", line="personal", title="排队指令布局回归",
            bucket="tracking", sub_bucket="running",
        )
        secretary_graph.upsert_matter_graph(db, matter["id"], nodes=[
            {"id": "build", "slug": "研发与实现", "stage_idx": 0, "status": "running", "linked_task_id": tid},
            {"id": "review", "slug": "独立验收", "stage_idx": 1, "status": "waiting"},
        ], edges=[{"from_node": "build", "to_node": "review"}], replace=True)
    return tid, matter["id"]


def assert_queue_layout(page):
    bar = page.locator(".ap-queue-bar")
    expect(bar.locator(".ap-queue-item")).to_have_count(2)
    expect(bar.locator(".ap-queue-att-badge")).to_have_text("1 附件")
    for text, row in zip((LONG_TEXT, LONG_PATH), bar.locator(".ap-queue-item").all()):
        expect(row.locator(".ap-queue-txt")).to_have_attribute("title", text)
        assert row.evaluate("""row => {
            const bounds = row.closest('.ap-queue-bar').getBoundingClientRect();
            const text = row.querySelector('.ap-queue-txt');
            const controls = row.querySelector('.ap-queue-acts').getBoundingClientRect();
            return row.getBoundingClientRect().right <= bounds.right
                && controls.right <= bounds.right
                && text.clientWidth > 0 && text.scrollWidth > text.clientWidth
                && getComputedStyle(text).textOverflow === 'ellipsis';
        }"""), "Long queue text or controls did not fit inside the card"
    bar_box = bar.bounding_box()
    composer_box = page.locator("#officeComposerForm").bounding_box()
    assert abs(bar_box["x"] - composer_box["x"]) <= 1.5, (bar_box, composer_box)
    assert abs(bar_box["width"] - composer_box["width"]) <= 1.5, (bar_box, composer_box)


def verify(page, url, tid, matter_id, shots):
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(url + "/#pair=queue-layout-fixture")
    page.wait_for_function("() => Boolean(data)")
    page.evaluate("() => command('page', 'bot')")
    page.wait_for_function("() => botState.loaded && botState.threadLoaded")
    page.evaluate("id => handleBotCommand('botselectmatter', id)", matter_id)
    expect(page.locator(".is-dag-node-core #officeComposerForm")).to_be_visible()

    for mode, skin in (("dark", "codex"), ("light", "auto")):
        page.evaluate("([mode, skin]) => { applyTheme(mode); applyBubbleSkin(skin); render(); }", [mode, skin])
        assert_queue_layout(page)
        if shots:
            page.screenshot(path=shots / f"bot-queue-{mode}.png")

    page.locator('.ap-queue-bar [data-cmd="queuetoggle"]').click()
    expect(page.locator(".ap-queue-pill")).to_be_visible()
    page.locator(".ap-queue-pill").click()
    page.locator('.ap-queue-bar [data-cmd="queueedit"]').first.click()
    expect(page.locator("#queueeditform textarea")).to_have_value(LONG_TEXT)
    page.keyboard.press("Escape")
    expect(page.locator("#queueeditform")).to_be_hidden()

    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("async tid => { await openSession('task', tid); }", tid)
    assert_queue_layout(page)
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    if shots:
        page.screenshot(path=shots / "session-queue-390.png")


def main():
    shots_env = os.environ.get("APLIOT_QUEUE_LAYOUT_SHOTS")
    shots = Path(shots_env) if shots_env else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-queue-layout-") as tmp, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": str(Path(tmp) / "browser-pool"),
    }):
        store = Store(tmp)
        tid, matter_id = seed(store)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True)) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}"
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    context = browser.new_context()
                    try:
                        verify(context.new_page(), url, tid, matter_id, shots)
                    finally:
                        context.close()
                        browser.close()
            finally:
                server.shutdown()
    print("Bot queue layout passed (dark/Codex, light, 390px)")


if __name__ == "__main__":
    main()
