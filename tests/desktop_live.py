"""Open the plain desktop URL with an empty browser profile and no bootstrap secret."""
import tempfile
import threading
from http.server import ThreadingHTTPServer
from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, create_candidate


def main():
    with tempfile.TemporaryDirectory() as folder, sync_playwright() as pw:
        store=Store(folder)
        with store.tx() as db:
            create_candidate(db,{"line":"personal","title":"本机免配对验收"})
        with ThreadingHTTPServer(("127.0.0.1",0),handler(store,local_desktop=True)) as srv:
            threading.Thread(target=srv.serve_forever,daemon=True).start()
            try:
                with pw.chromium.launch(channel="chrome") as browser:
                    ctx=browser.new_context()
                    assert not ctx.cookies()
                    page=ctx.new_page()
                    page.goto(f"http://127.0.0.1:{srv.server_port}/")
                    page.get_by_role("heading",name="本机免配对验收").wait_for(timeout=10000)
                    page.reload()
                    page.get_by_role("heading",name="本机免配对验收").wait_for(timeout=10000)
                    with store.tx() as db:
                        assert db.execute("SELECT count(*) FROM sessions WHERE name='本机桌面'").fetchone()[0]==1
                        assert db.execute("SELECT count(*) FROM meta WHERE key LIKE 'pair:%'").fetchone()[0]==0
                        assert db.execute("SELECT count(*) FROM tasks").fetchone()[0]==0
                print("全新桌面浏览器：直接打开、刷新复用会话、零配对码、零任务提交，均通过。")
            finally:
                srv.shutdown()


if __name__=="__main__":
    main()
