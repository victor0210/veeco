"""Real touch input against an isolated workbench. All task IDs are synthetic."""
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from tests.verify_mobile_redesign_ui import _seed_store
from workbench.server import handler
from workbench.store import Store, digest, now


def verify(browser, store, url, ids, shots):
    with store.tx() as db:
        db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("swipe-demo"), now() + 900))
    ctx = browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
    page = ctx.new_page()
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(error.stack or str(error)))
    page.goto(url + "/#pair=swipe-demo", wait_until="networkidle", timeout=30000)
    cdp = ctx.new_cdp_session(page)

    def swipe(target, dx, dy=0, refresh=False):
        target.wait_for(state="visible")
        rect = target.evaluate("el => el.getBoundingClientRect().toJSON()")
        x = rect["x"] + rect["width"] * (0.8 if dx < 0 else 0.2)
        y = rect["y"] + rect["height"] / 2
        for i in range(9):
            cdp.send("Input.dispatchTouchEvent", {
                "type": "touchMove" if i else "touchStart",
                "touchPoints": [{"x": x + dx * i / 8, "y": y + dy * i / 8}],
            })
            if refresh and i == 5:
                page.evaluate("() => render({quietPoll:true})")
            page.wait_for_timeout(18)
        cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        page.wait_for_timeout(250)

    recent = page.locator(".mc-swipe", has_text="Q4 竞品调研").first
    recent.wait_for()
    opened = page.locator(".mc-swipe.is-open")
    swipe(recent, -26)
    assert not opened.count()
    swipe(recent, -185)
    assert opened.count() == 1
    page.screenshot(path=shots / "web-swipe.png")
    assert not page.locator("dialog[open]").count()
    swipe(recent, 150)
    assert not opened.count()
    question = page.locator(".mc-swipe", has_text="确认海外落地页").first
    swipe(question, -180)
    assert not opened.locator('[data-cmd="mackdelivery"]').count()
    swipe(recent, -175)
    assert opened.count() == 1
    opened.locator('[data-cmd="mackdelivery"]').tap()
    recent.locator('[data-cmd="mackdelivery"]').wait_for(state="detached")
    with store.tx() as db:
        assert db.execute("SELECT 1 FROM meta WHERE key=?", ("ack:done:" + ids["t_done"],)).fetchone()

    # The same pending task can appear both in the action deck and in the grouped list.
    page.locator('.mc-filter-pill[data-key="attention"]').tap()
    grouped = page.locator(".mc-group .mc-swipe", has_text="确认海外落地页").first
    grouped.evaluate("el => el.scrollIntoView({block:'center'})")
    swipe(grouped, -165, refresh=True)
    assert opened.count() == 1 and opened.locator(".mc-feed-row").count() == 1
    page.locator('.mc-filter-pill[data-key="all"]').tap()
    question.evaluate("el => el.scrollIntoView({block:'center'})")
    swipe(question, -180)
    opened.locator('[data-cmd="deleteitem"]').tap()
    confirm = page.locator('[data-cmd="deleteitemconfirm"]')
    confirm.wait_for()
    page.screenshot(path=shots / "web-confirm.png")
    page.locator('dialog[open] [data-close-modal="1"]').last.tap()
    assert question.is_visible()
    swipe(question, -180)
    opened.locator('[data-cmd="deleteitem"]').tap()
    confirm.tap()
    question.wait_for(state="detached")
    with store.tx() as db:
        assert not db.execute("SELECT 1 FROM tasks WHERE id=?", (ids["t_q"],)).fetchone()

    page.set_viewport_size({"width": 320, "height": 480})
    page.evaluate("() => command('settheme','dark')")
    swipe(recent, -168, refresh=True)
    assert opened.count() == 1
    # A later poll must keep the action under the finger, even in the first frame.
    edges = page.evaluate("""() => {
        const button = () => document.querySelector('.mc-swipe.is-open [data-cmd="deleteitem"]');
        const before = button().getBoundingClientRect().right;
        render({quietPoll: true});
        const after = button().getBoundingClientRect().right;
        return {before, after, viewport: innerWidth};
    }""")
    assert abs(edges["before"] - edges["after"]) <= 1 and edges["after"] <= edges["viewport"], edges
    page.screenshot(path=shots / "web-dark.png")
    recent.locator(".mc-feed-row").tap(position={"x": 8, "y": 20})
    assert not opened.count()
    feed = page.locator(".mc-feed-scroll")
    swipe(page.locator(".mc-action-card").first, -15, -145)
    assert feed.evaluate("el => el.scrollTop") > 0
    assert not opened.count()

    page.set_viewport_size({"width": 390, "height": 844})
    page.locator('#mobileTabbarHost [data-key="bot"]').tap()
    stream = page.locator('.bot-v4-stream-scroll[data-scroll-scope^="bot:"]')
    stream.wait_for()
    swipe(stream, 45)
    swipe(stream, 20, -145)
    assert stream.is_visible()
    swipe(stream, 190)
    recent.wait_for()
    recent.locator(".mc-feed-row").tap()
    page.wait_for_function("() => page === 'session'")
    assert not errors, errors
    ctx.close()


def main():
    shots = Path(os.environ.get("VEECO_MOBILE_SHOTS", "/tmp/veeco-swipe-shots"))
    shots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        store = Store(Path(tmp))
        ids = _seed_store(store)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(store, False, local_desktop=True)) as srv:
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            browser = p.chromium.launch()
            try:
                verify(browser, store, f"http://127.0.0.1:{srv.server_port}", ids, shots)
            finally:
                browser.close()
                srv.shutdown()


if __name__ == "__main__":
    main()
