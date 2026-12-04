"""Playwright E2E & visual check for bounded scrollable .a2ui-tool-drawer and .a2ui-worked-body."""

from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import stream_bus
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-live-drawer-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            live_tid = create_candidate(db, {
                "line": "personal",
                "title": "发送按钮的icon也换一下？用这个",
                "body": "发送按钮的icon也换一下？用这个",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": live_tid, "version": 1}])
            _ = claim(db, {"codex"})

            done_tid = create_candidate(db, {
                "line": "personal",
                "title": "验证长过程已工作折叠块滚动",
                "body": "核对所有历史步骤",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": done_tid, "version": 1}])
            j_done = claim(db, {"codex"})

        stream_bus.start_stage(done_tid, phase="执行中", runner="codex", model="gpt-5.4")
        for i in range(1, 9):
            stream_bus.publish(done_tid, "text_delta", {"delta": f"第 {i} 步过程说明：检查模块 {i} 的布局、边距与滚动条行为。\n"})
            stream_bus.publish(done_tid, "tool_start", {"call_id": f"d{i}", "name": "read_file", "label": f"查看 static/module_{i}.js", "path": f"static/module_{i}.js"})
            stream_bus.publish(done_tid, "tool_end", {"call_id": f"d{i}", "name": "read_file", "ok": True, "output": "\n".join(f"{ln}: const line_{ln} = {i};" for ln in range(1, 14))})
        stream_bus.publish(done_tid, "text_delta", {"delta": "已完成全部模块核对，所有展开详情均已收敛到独立滚动块内。"})
        with st.tx() as db:
            finish(db, j_done, {"output": "已完成全部模块核对，所有展开详情均已收敛到独立滚动块内。"})
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-drawer"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-drawer"), now() + 900))

        # Populate live task with 6 verbose tool steps (simulating the user's long running detail drawer)
        stream_bus.start_stage(live_tid, phase="执行中", runner="codex", model="gpt-5.4")
        sample_tools = [
            ("c1", "read_file", "查看 uploads/6bb7a8f62b6799c09c117583.png", "", "Showing binary file of type image/png"),
            ("c2", "read_file", "查看 static/views.js #L1-120", "", "\n".join(f"{n}: const ICONS_{n} = '<svg viewBox=\"0 0 24 24\"></svg>';" for n in range(1, 18))),
            ("c3", "run_command", "核对 Git 变更状态", "git show --stat 545fdd5 && git status -s", "\n".join(f"M static/file_{n}.js | {n * 10} ++++--" for n in range(1, 12))),
            ("c4", "read_file", "查看 static/app.css #L16490-16560", "", "\n".join(f"{16490 + n}: .a2ui-tool-drawer {{ max-height: 280px; }}" for n in range(1, 14))),
            ("c5", "edit_file", "更新 static/app.css", "", "Updated .a2ui-tool-drawer and .a2ui-worked-body bounded scroll containers."),
        ]
        for cid, name, label, cmd, out in sample_tools:
            stream_bus.publish(live_tid, "tool_start", {"call_id": cid, "name": name, "label": label, "cmd": cmd})
            stream_bus.publish(live_tid, "tool_end", {"call_id": cid, "name": name, "label": label, "cmd": cmd, "ok": True, "output": out})
        stream_bus.publish(live_tid, "tool_start", {
            "call_id": "c6",
            "name": "run_command",
            "kind": "execute",
            "label": "自动化测试验证",
            "cmd": "PYTHONPATH=. python3 tests/verify_live_drawer_scroll_ui.py",
        })

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{port}"
        errors: list[str] = []

        try:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1366, "height": 860}, device_scale_factor=2)
            page = ctx.new_page()
            page.on("console", lambda m: errors.append(f"console: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

            page.goto(base_url + "/#pair=desk-drawer", wait_until="networkidle")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for(timeout=10000)
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await refresh();
                await openSession('task', tid);
            }""", live_tid)
            page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-tail-sum").wait_for(state="visible", timeout=10000)

            # Click to expand live running details
            page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-tail-sum").click()
            page.wait_for_timeout(180)

            drawer_metrics = page.evaluate("""() => {
                const det = document.querySelector('#sessionLiveDraft .a2ui-live-tail');
                const dr = det?.querySelector('.a2ui-tool-drawer');
                const r = dr?.getBoundingClientRect();
                const cs = dr ? getComputedStyle(dr) : null;
                return {
                    open: Boolean(det?.open),
                    height: r ? r.height : 0,
                    scrollHeight: dr ? dr.scrollHeight : 0,
                    clientHeight: dr ? dr.clientHeight : 0,
                    scrollTop: dr ? dr.scrollTop : 0,
                    overflowY: cs ? cs.overflowY : '',
                    borderRadius: cs ? cs.borderRadius : '',
                    itemCount: dr ? dr.querySelectorAll('.a2ui-tool-item').length : 0,
                };
            }""")
            assert drawer_metrics["open"], drawer_metrics
            assert drawer_metrics["itemCount"] >= 6, drawer_metrics
            assert 160 <= drawer_metrics["height"] <= 290, f"drawer height not bounded: {drawer_metrics}"
            assert drawer_metrics["scrollHeight"] > drawer_metrics["clientHeight"] + 80, f"drawer not scrollable: {drawer_metrics}"
            assert drawer_metrics["overflowY"] == "auto", drawer_metrics
            assert drawer_metrics["scrollTop"] > 0, f"drawer should auto-scroll to latest step on open: {drawer_metrics}"

            page.screenshot(path=str(out_dir / "01_live_drawer_dark_open.png"))

            # Scroll up manually, append a new tool, verify user scroll position is respected
            page.evaluate("""() => {
                const dr = document.querySelector('#sessionLiveDraft .a2ui-live-tail .a2ui-tool-drawer');
                if (dr) dr.scrollTop = 24;
            }""")
            stream_bus.publish(live_tid, "tool_end", {"call_id": "c6", "name": "run_command", "ok": True, "output": "All 6 steps verified cleanly."})
            stream_bus.publish(live_tid, "tool_start", {"call_id": "c7", "name": "run_command", "label": "运行收尾检查", "cmd": "node --check static/a2ui.js"})
            page.wait_for_timeout(250)
            kept_top = page.evaluate("() => document.querySelector('#sessionLiveDraft .a2ui-live-tail .a2ui-tool-drawer')?.scrollTop || 0")
            assert abs(kept_top - 24) <= 2, f"manual scroll position should be preserved, got {kept_top}"

            # Light theme screenshot
            page.evaluate("""() => {
                document.documentElement.setAttribute('data-theme', 'light');
                localStorage.setItem('apliot_bubble_skin', 'light');
            }""")
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "02_live_drawer_light_open.png"))

            # Verify completed turn .a2ui-worked-body is also bounded & scrollable
            page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                localStorage.setItem('apliot_bubble_skin', 'codex');
                await openSession('task', tid);
            }""", done_tid)
            page.locator(".a2ui-worked-fold .a2ui-worked-sum").wait_for(state="visible", timeout=10000)
            page.locator(".a2ui-worked-fold .a2ui-worked-sum").click()
            page.wait_for_timeout(160)
            worked_metrics = page.evaluate("""() => {
                const body = document.querySelector('.a2ui-worked-fold .a2ui-worked-body');
                const r = body?.getBoundingClientRect();
                const cs = body ? getComputedStyle(body) : null;
                return {
                    height: r ? r.height : 0,
                    scrollHeight: body ? body.scrollHeight : 0,
                    clientHeight: body ? body.clientHeight : 0,
                    overflowY: cs ? cs.overflowY : '',
                };
            }""")
            assert worked_metrics["height"] <= 350, f"worked body not bounded: {worked_metrics}"
            assert worked_metrics["scrollHeight"] > worked_metrics["clientHeight"] + 40, f"worked body should scroll: {worked_metrics}"
            assert worked_metrics["overflowY"] == "auto", worked_metrics
            page.screenshot(path=str(out_dir / "03_worked_fold_dark_open.png"))

            # Mobile 390x844 check
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mob_page = mob_ctx.new_page()
            mob_page.on("console", lambda m: errors.append(f"mob console: {m.text}") if m.type == "error" else None)
            mob_page.on("pageerror", lambda e: errors.append(f"mob pageerror: {e}"))
            mob_page.goto(base_url + "/#pair=mob-drawer", wait_until="networkidle")
            mob_page.wait_for_selector("#root", timeout=10000)
            mob_page.evaluate("""async (tid) => {
                document.documentElement.setAttribute('data-theme', 'dark');
                await refresh();
                await openSession('task', tid);
            }""", live_tid)
            mob_page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-tail-sum").wait_for(state="visible", timeout=10000)
            mob_page.locator("#sessionLiveDraft .a2ui-live-tail .a2ui-live-tail-sum").click()
            mob_page.wait_for_timeout(160)
            mob_metrics = mob_page.evaluate("""() => {
                const dr = document.querySelector('#sessionLiveDraft .a2ui-live-tail .a2ui-tool-drawer');
                const r = dr?.getBoundingClientRect();
                return {
                    height: r ? r.height : 0,
                    overflow: document.documentElement.scrollWidth > window.innerWidth,
                };
            }""")
            assert mob_metrics["height"] <= 245, mob_metrics
            assert not mob_metrics["overflow"], mob_metrics
            mob_page.screenshot(path=str(out_dir / "04_live_drawer_mobile_open.png"))

            assert not errors, errors
            print("OK: live tool drawer & worked fold bounded scroll verified across dark, light, and mobile.")
            browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
