"""Exercise both desktop island entry points against an isolated store and mock Electron host."""
from __future__ import annotations

import argparse
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests.verify_browser_project_scope_ui import MOCK_ELECTRON_SCOPE_SCRIPT, start_server
from tests.verify_in_app_task_island_ui import _pair_cookie, _seed_store
from workbench.store import Store, now


def verify(out: Path | None) -> None:
    if out:
        out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td, sync_playwright() as pw:
        store = Store(Path(td))
        ids = _seed_store(store)
        results = {
            ids["done1"]: "已完成滚动修复，长会话可直接查看最新回复。",
            ids["done2"]: "已去掉胶囊边框，深色主题下的文字对比度已提高。",
        }
        with store.tx() as db:
            db.execute("INSERT INTO lines(id, name) VALUES('reading', '阅读')")
            for table in ("tasks", "candidates"):
                db.execute(f"UPDATE {table} SET line='reading' WHERE id=?", (ids["run1"],))
            for task_id, body in results.items():
                db.execute("INSERT INTO deliveries(task,body,created) VALUES(?,?,?)", (task_id, body, now()))
                db.execute("INSERT INTO events(task,kind,body,created) VALUES(?, 'turn_assistant', ?, ?)",
                           (task_id, body, now()))
        server, base = start_server(store)
        try:
            browser = pw.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            name, value = _pair_cookie(base)
            ctx.add_cookies([{"name": name, "value": value, "url": base}])
            ctx.add_init_script(MOCK_ELECTRON_SCOPE_SCRIPT)
            page = ctx.new_page()
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto(base)
            expect(page.locator("#appTitlebar")).to_be_visible()
            page.evaluate("""async id => {
                applyTheme('light');
                localStorage.setItem('apliot.ctxBrowserWidth.v1', '900');
                await openSession('task', id);
                Object.assign(window.__VEECO_MOCK_SCOPE__.state.tabs[0], {
                    line: 'reading', title: '阅读资料', url: 'https://example.org/reading',
                    group_id: '', group_name: ''
                });
                await openBrowserLive('__native__', {forceInline:true, preferNative:true});
            }""", ids["run1"])
            panel = page.locator("#contextSidePanel")
            expect(panel).to_be_visible()
            assert panel.bounding_box()["width"] > 720
            expect(page.locator("#apLiveUrlInput")).to_have_value("https://example.org/reading")
            tabs = page.evaluate("window.__VEECO_MOCK_SCOPE__.state.tabs")
            page.evaluate("""id => window.__VEECO_MOCK_SCOPE__.emit(
                'navigate-task', {taskId:id, kind:'task'})""", ids["done1"])
            page.wait_for_function("id => getBotEmbeddedTaskId() === id", arg=ids["done1"])
            expect(page.locator("#root").get_by_text(results[ids["done1"]], exact=True).first).to_be_in_viewport()
            expect(panel).to_be_hidden()
            assert page.evaluate("""() => !isCtxPanelOpen() && ctxBrowserOpen &&
                !document.querySelector('#workspace').matches('.has-ctx-panel,.has-ctx-browser,.ctx-maximized') &&
                window.__VEECO_MOCK_SCOPE__.state.syncCalls.at(-1).paneVisible === false""")
            assert page.evaluate("window.__VEECO_MOCK_SCOPE__.state.tabs") == tabs
            if out:
                page.screenshot(path=out / "delivery-light.png")

            # Manual reopen still respects project isolation. Jump again from the empty, maximized panel.
            page.locator('#appTitlebar [data-cmd="tbrightpanel"]').first.click()
            expect(panel).to_be_visible()
            expect(panel).to_contain_text("「veeco」暂无打开的网页")
            page.evaluate("() => { applyTheme('dark'); setCtxMaximized(true); }")
            assert page.evaluate("isCtxMaximized()")
            page.evaluate("id => jumpToTaskIslandItem(id, 'task')", ids["done2"])
            assert page.evaluate("getBotEmbeddedTaskId()") == ids["done2"]
            expect(panel).to_be_hidden()
            expect(page.locator("#root").get_by_text(results[ids["done2"]], exact=True).first).to_be_in_viewport()
            assert page.evaluate("!isCtxMaximized() && !isCtxPanelOpen()")
            if out:
                page.screenshot(path=out / "delivery-dark.png")

            # Returning to the original project restores the same tab. Non-browser panels stay open.
            page.evaluate("id => openSession('task', id)", ids["run1"])
            page.locator('#appTitlebar [data-cmd="tbrightpanel"]').first.click()
            expect(page.locator("#apLiveUrlInput")).to_have_value("https://example.org/reading")
            assert panel.bounding_box()["width"] > 720
            page.evaluate("id => window.__apliotNativeNavigateTask(id, 'task')", ids["run1"])
            expect(panel).to_be_visible()
            page.evaluate("() => setCtxPanelMode('home')")
            page.evaluate("id => window.__apliotNativeNavigateTask(id, 'task')", ids["done1"])
            expect(panel).to_be_visible()
            assert page.evaluate("ctxPanelMode === 'home'")
            assert page.evaluate("window.__VEECO_MOCK_SCOPE__.state.tabs") == tabs
            assert not errors, errors
            browser.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path)
    verify(parser.parse_args().out_dir)
    print("ISLAND_BROWSER_FOCUS_OK")
