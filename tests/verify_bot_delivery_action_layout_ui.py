"""Compare routine delivery and DAG acceptance controls on the rendered Bot page."""
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from verify_bot_dag_pause_dedup_ui import _pair_cookie, _seed
from workbench import secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, now


def measure(row, final_action):
    expect(row.locator("button").last).to_have_attribute("data-action", final_action)
    rework = row.locator('[data-action="reject_rework"]')
    rework.focus()
    rework.press("Tab")
    expect(row.locator("button").last).to_be_focused()
    metrics = row.evaluate("""row => {
      const bar = row.getBoundingClientRect();
      const end = row.lastElementChild.getBoundingClientRect();
      return {
        top: bar.top - row.previousElementSibling.getBoundingClientRect().bottom,
        bottom: row.nextElementSibling.getBoundingClientRect().top - bar.bottom,
        right: row.closest('.session-stream').getBoundingClientRect().right - end.right,
        height: end.height,
        overflow: row.scrollWidth - row.clientWidth,
      };
    }""")
    assert abs(metrics["right"]) <= 1 and metrics["overflow"] <= 1, metrics
    assert abs(metrics["top"] - metrics["bottom"]) <= 1, metrics
    return metrics


def run():
    shots = os.environ.get("APLIOT_UI_SCREENSHOTS")
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as playwright:
        store = Store(Path(tmp))
        dag, task = _seed(store)
        with store.tx() as db:
            routine = create_candidate(db, {
                "line": "veeco", "title": "更新说明文字", "body": "微调说明文字",
                "flow": "quick", "agent": "codex",
            })
            confirm(db, [{"id": routine, "version": 1}])
            db.execute("UPDATE candidates SET body='做完等我验收' WHERE id=?", (task,))
            for tid in (task, routine):
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?,?,?,?)",
                           (tid, "交付结果已整理，可查看本轮记录。", "", now()))
            db.execute(
                "UPDATE bot_task_nodes SET status='done', progress_text='已完成', linked_task_id=? WHERE matter_id=?",
                (task, dag),
            )
            db.execute("UPDATE bot_matters SET source_fingerprint=? WHERE id=?", (f"task:{task}", dag))
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)
            ordinary = secretary_store.find_matter_by_link(db, "task", routine)["id"]

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            name, value = _pair_cookie(url)
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.context.add_cookies([{"name": name, "value": value, "url": url}])
            page.goto(url)
            page.wait_for_function("() => Boolean(data)")
            page.evaluate("() => command('page', 'bot')")
            page.wait_for_function("() => botState.loaded && botState.threadLoaded")
            for theme, skin, width in (("light", "auto", 1440), ("dark", "codex", 1440), ("dark", "auto", 390)):
                page.set_viewport_size({"width": width, "height": 844 if width == 390 else 900})
                page.evaluate("([t,s]) => { applyTheme(t); applyBubbleSkin(s); }", [theme, skin])
                sizes = []
                for mid, action in ((ordinary, "archive"), (dag, "accept")):
                    page.evaluate("id => loadBotMatterDetail(id, '', false)", mid)
                    scope = ".is-dag-node-workspace" if mid == dag else ".session-workspace:not(.is-dag-node-workspace)"
                    row = page.locator(f'{scope} .a2ui-turn-flow .bot-action-row[data-bot-key="act-row:{mid}"]')
                    expect(row).to_be_visible()
                    sizes.append(measure(row, action))
                    if shots:
                        page.screenshot(path=Path(shots) / f"{action}-{theme}-{width}.png")
                assert sizes[0] == sizes[1], sizes
                print(f"{theme}/{skin} {width}px — {sizes[1]}")
            page.locator('.is-dag-node-workspace [data-action="accept"]').click()
            expect(page.locator(f'[data-action="accept"][data-matter="{dag}"]')).to_have_count(0)
            with store.tx() as db:
                assert secretary_store.find_matter_by_link(db, "task", task)["bucket"] == "archived"
            browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    run()
