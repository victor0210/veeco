"""Playwright E2E & visual verification for sidebar quick Pin/Unpin buttons (projects & tasks)."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import agent_core, providers, work_tracks
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_QUICK_PIN_SHOTS", "/tmp/veeco-quick-pin-ui-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _seed_task(
    db,
    line: str,
    title: str,
    body: str,
    *,
    status: str = "done",
    delivery_body: str = "",
    acked: bool = True,
    ts_offset: int = 0,
) -> str:
    cid = create_candidate(
        db,
        dict(line=line, title=title, body=body, flow="quick", agent="codex", reviewer="codex"),
    )
    confirm(db, [dict(id=cid, version=1)])
    stamp = now() + ts_offset
    db.execute("UPDATE tasks SET status=?, created=?, updated=? WHERE id=?", (status, stamp - 30, stamp, cid))
    db.execute(
        "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_user', ?, ?)",
        (cid, json.dumps({"round": 1, "prompt": body, "at": stamp - 20}, ensure_ascii=False), stamp - 20),
    )
    if delivery_body:
        db.execute(
            "INSERT INTO events(task, kind, body, created) VALUES(?, 'turn_assistant', ?, ?)",
            (cid, json.dumps({"round": 1, "text": delivery_body, "at": stamp}, ensure_ascii=False), stamp),
        )
        db.execute(
            "INSERT OR REPLACE INTO deliveries(task, body, hash, created) VALUES(?, ?, ?, ?)",
            (cid, delivery_body, f"h-{cid}", stamp),
        )
    if acked:
        db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (f"ack:task:{cid}", str(stamp + 1)))
    return cid


def _assert_sidebar_invariants(page) -> None:
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
      const cs = getComputedStyle(s);
      const r = s.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
    }).length""")
    assert bare_selects == 0, f"Found visible bare <select>: {bare_selects}"

    inline_styles = page.evaluate("""() => Array.from(document.querySelectorAll(
      '#sidebar .sb-tree-row [style], #sidebar .sb-org-head [style]'
    )).length""")
    assert inline_styles == 0, f"Found inline style attributes inside sidebar rows: {inline_styles}"


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-quick-pin-") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ):
        store = Store(Path(tmp))
        ts_now = int(time.time())
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco-long-workspace-name')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vcrib', 'vcrib')")

                running_tid = _seed_task(
                    db,
                    "veeco",
                    "运行中：侧边栏性能优化与稳定性巡检",
                    "优化桌面端侧边栏渲染与流式输出性能",
                    status="running",
                    acked=False,
                    ts_offset=-30,
                )
                done_tid = _seed_task(
                    db,
                    "veeco",
                    "已完成：排查工作流门禁并发状态同步",
                    "核对门禁并给出明确结论",
                    status="done",
                    delivery_body="已核对并完成修复，所有状态同步回归测试通过。",
                    acked=True,
                    ts_offset=-180,
                )
                tracked_tid = _seed_task(
                    db,
                    "vcrib",
                    "未竟跟踪：补齐多端缓存一致性验收",
                    "检查本地缓存与移动端状态一致性",
                    status="done",
                    delivery_body="第一阶段排查已完成，下一步补齐剩余两项验收：",
                    acked=True,
                    ts_offset=-120,
                )
                work_tracks.enable_track(
                    db,
                    {
                        "entity_kind": "task",
                        "entity_id": tracked_tid,
                        "track_state": "active",
                        "auto_prefill": False,
                        "progress_summary": "已完成初轮排查",
                        "next_action": "验证端侧刷新一致性",
                        "items": [{"title": "核对移动端刷新", "status": "todo"}],
                    },
                )
                th = agent_core.create_thread(db, "vcrib", title="独立会话：整理本周发布清单")
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    ("m_pin_1", th["id"], "user", "帮我整理本周发布清单", "", "", "[]", "[]", ts_now - 90),
                )
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    ("m_pin_2", th["id"], "assistant", "已整理完成：共 3 项待确认发版事项。", "codex", "gpt-5", "[]", "[]", ts_now - 80),
                )
                db.execute("UPDATE agent_threads SET updated=?, created=? WHERE id=?", (ts_now - 80, ts_now - 90, th["id"]))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("qp-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("qp-mob"), now() + 900))

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1360, "height": 860}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.set_default_timeout(12000)
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if ("Content Security Policy" in m.text or m.type == "error") else None)

                    page.goto(base + "/#pair=qp-desk", wait_until="domcontentloaded")
                    page.locator('#nav [data-cmd="page"][data-key="agent"]').wait_for(state="visible")
                    page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
                    page.locator("#orgs .sb-feed").wait_for(state="visible")
                    _assert_sidebar_invariants(page)

                    # Switch to Project Tree mode first
                    page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
                    page.locator("#orgs .sb-org-group").first.wait_for(state="visible")

                    # 1) Project header outside pin button in #orgs (Light mode)
                    veeco_head = page.locator('#orgs .sb-org-head:has([data-cmd="org"][data-key="veeco"])')
                    veeco_head.hover()
                    page.wait_for_timeout(140)
                    proj_hover_geo = page.evaluate("""() => {
                      const head = document.querySelector('#orgs .sb-org-head:has([data-cmd="org"][data-key="veeco"])');
                      const btn = head?.querySelector('.sb-org-btn');
                      const name = head?.querySelector('.sb-org-name');
                      const acts = [...(head?.querySelectorAll('.sb-org-acts .sb-org-act') || [])];
                      const pinBtn = head?.querySelector('.sb-org-acts .sb-org-act.is-pin[data-cmd="togglepin"]');
                      const padRight = btn ? parseFloat(getComputedStyle(btn).paddingRight) : 0;
                      const actsRect = acts[0]?.getBoundingClientRect();
                      const nameRect = name?.getBoundingClientRect();
                      return {
                        count: acts.length,
                        hasPin: Boolean(pinBtn),
                        pinOpacity: pinBtn ? getComputedStyle(head.querySelector('.sb-org-acts')).opacity : '0',
                        padRight,
                        noOverlap: Boolean(nameRect && actsRect && nameRect.right <= actsRect.left + 2),
                      };
                    }""")
                    assert proj_hover_geo["count"] == 3 and proj_hover_geo["hasPin"], proj_hover_geo
                    assert proj_hover_geo["pinOpacity"] == "1", proj_hover_geo
                    assert proj_hover_geo["padRight"] >= 80, proj_hover_geo
                    assert proj_hover_geo["noOverlap"], proj_hover_geo
                    page.screenshot(path=str(OUT_DIR / "01-light-tree-project-hover.png"))

                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        veeco_head.locator('.sb-org-act.is-pin[data-cmd="togglepin"]').click()
                    page.locator('#sbPinned .sb-pin-projects .sb-org-group[data-org-group="veeco"]').wait_for(state="visible")
                    assert page.locator('#orgs .sb-org-group[data-org-group="veeco"]').count() == 0

                    # 2) Pinned project header shows .is-unpin.is-pinned (aria-pressed="true") and unpins on click
                    pinned_veeco_head = page.locator('#sbPinned .sb-pin-projects .sb-org-head:has([data-cmd="org"][data-key="veeco"])')
                    pinned_veeco_head.hover()
                    page.wait_for_timeout(120)
                    pin_org_btn = pinned_veeco_head.locator('.sb-org-act.is-unpin.is-pinned[data-cmd="togglepin"]')
                    assert pin_org_btn.get_attribute("aria-pressed") == "true"
                    assert pin_org_btn.get_attribute("data-tip") == "取消置顶"
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        pin_org_btn.click()
                    page.locator('#orgs .sb-org-group[data-org-group="veeco"]').wait_for(state="visible")
                    page.locator('#sbPinned .sb-pin-projects .sb-org-group[data-org-group="veeco"]').wait_for(state="detached")

                    # 3) Running task row in #orgs: 3 buttons (stop, pin, more), age hidden, toggle pin from #orgs row
                    run_row = page.locator(f'#orgs .sb-tree-row:has([data-key="task:{running_tid}"])')
                    run_row.hover()
                    page.wait_for_timeout(140)
                    run_geo = page.evaluate("""(tid) => {
                      const row = document.querySelector('#orgs .sb-tree-row:has([data-key="task:' + tid + '"])');
                      const acts = [...(row?.querySelectorAll('.sb-row-acts .sb-row-act') || [])];
                      const age = row?.querySelector('.sb-tree-age');
                      const item = row?.querySelector('.sb-tree-item');
                      return {
                        acts: acts.map(b => b.dataset.cmd),
                        ageDisplay: age ? getComputedStyle(age).display : '',
                        padRight: item ? parseFloat(getComputedStyle(item).paddingRight) : 0,
                      };
                    }""", running_tid)
                    assert run_geo["acts"] == ["stoptask", "togglepin", "itemmenu"], run_geo
                    assert run_geo["ageDisplay"] == "none", run_geo
                    assert run_geo["padRight"] >= 80, run_geo

                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        run_row.locator('.sb-row-act.is-pin[data-cmd="togglepin"]').click()
                    page.locator(f'#sbPinned .sb-pin-items .sb-tree-row:has([data-key="task:{running_tid}"])').wait_for(state="visible")
                    # Verify original row in #orgs flips to .is-unpin.is-pinned & unpins on click
                    run_unpin = run_row.locator('.sb-row-act.is-unpin.is-pinned[data-cmd="togglepin"]')
                    assert run_unpin.get_attribute("aria-pressed") == "true"
                    run_row.hover()
                    page.wait_for_timeout(120)
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        run_unpin.click()
                    page.locator(f'#sbPinned .sb-pin-items .sb-tree-row:has([data-key="task:{running_tid}"])').wait_for(state="detached")

                    # 4) Done task row in #orgs: 3 buttons (pin, archive, more), pin -> unpin from #sbPinned .sb-pin-items
                    done_row = page.locator(f'#orgs .sb-tree-row:has([data-key="task:{done_tid}"])')
                    done_row.hover()
                    page.wait_for_timeout(120)
                    done_cmds = done_row.locator(".sb-row-acts .sb-row-act").evaluate_all("els => els.map(e => e.dataset.cmd)")
                    assert done_cmds == ["togglepin", "archive", "itemmenu"], done_cmds
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        done_row.locator('.sb-row-act.is-pin[data-cmd="togglepin"]').click()
                    pinned_done = page.locator(f'#sbPinned .sb-pin-items .sb-tree-row:has([data-key="task:{done_tid}"])')
                    pinned_done.wait_for(state="visible")
                    pinned_done.hover()
                    page.wait_for_timeout(120)
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        pinned_done.locator('.sb-row-act.is-unpin[data-cmd="togglepin"]').click()
                    page.locator("#sbPinned .sb-pin-items").wait_for(state="detached")

                    # 5) Verify standalone #sbTracked section is removed (work_tracks handled inside Veeco Bot)
                    assert page.locator("#sbTracked").count() == 0, "#sbTracked must not exist in sidebar"

                    # 6) Thread row in #sbThreads .sb-nav: pin -> unpin
                    th_row = page.locator(f'#sbThreads .sb-nav .sb-tree-row:has([data-key="{th["id"]}"])')
                    th_row.wait_for(state="visible")
                    th_row.hover()
                    page.wait_for_timeout(120)
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        th_row.locator('.sb-row-act.is-pin[data-cmd="togglepin"]').click()
                    page.locator(f'#sbPinned .sb-pin-items .sb-tree-row:has([data-key="{th["id"]}"])').wait_for(state="visible")

                    # Capture Desktop Dark screenshots across Project Tree hovers (with a pinned item & pinned project)
                    veeco_head_dark = page.locator('#orgs .sb-org-head:has([data-cmd="org"][data-key="veeco"])')
                    veeco_head_dark.hover()
                    page.wait_for_timeout(120)
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        veeco_head_dark.locator('.sb-org-act.is-pin').click()
                    page.locator('#themeToggle').click()
                    page.wait_for_function("() => document.documentElement.dataset.theme === 'dark'")
                    page.wait_for_timeout(160)
                    page.locator('#sbPinned .sb-pin-projects .sb-org-head:has([data-cmd="org"][data-key="veeco"])').hover()
                    page.wait_for_timeout(140)
                    page.screenshot(path=str(OUT_DIR / "02-dark-tree-pinned-project-hover.png"))

                    page.locator(f'#sbPinned .sb-pin-projects .sb-tree-row:has([data-key="task:{running_tid}"])').hover()
                    page.wait_for_timeout(140)
                    page.screenshot(path=str(OUT_DIR / "03-dark-tree-running-task-hover.png"))

                    # Clean up pins before flat mode check
                    page.locator(f'#sbPinned .sb-pin-items .sb-tree-row:has([data-key="{th["id"]}"])').hover()
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        page.locator(f'#sbPinned .sb-pin-items .sb-tree-row:has([data-key="{th["id"]}"]) .sb-row-act.is-unpin').click()
                    page.locator('#sbPinned .sb-pin-projects .sb-org-head:has([data-cmd="org"][data-key="veeco"])').hover()
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        page.locator('#sbPinned .sb-pin-projects .sb-org-head:has([data-cmd="org"][data-key="veeco"]) .sb-org-act.is-unpin').click()

                    # 7) Switch back to Codex Recent Feed (flat) mode -> test outside pin on .sb-feed-row
                    page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
                    page.locator("#orgs .sb-feed").wait_for(state="visible")
                    feed_done = page.locator(f'#orgs .sb-feed-row:has([data-key="task:{done_tid}"])')
                    before_h = feed_done.bounding_box()["height"]
                    feed_done.hover()
                    page.wait_for_timeout(140)
                    after_h = feed_done.bounding_box()["height"]
                    assert abs(before_h - after_h) <= 1.5, f"Feed row hover height jumped: {before_h} -> {after_h}"
                    feed_cmds = feed_done.locator(".sb-row-acts .sb-row-act").evaluate_all("els => els.map(e => e.dataset.cmd)")
                    assert feed_cmds == ["togglepin", "archive", "itemmenu"], feed_cmds
                    page.screenshot(path=str(OUT_DIR / "05-dark-flat-feed-hover.png"))

                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        feed_done.locator('.sb-row-act.is-pin[data-cmd="togglepin"]').click()
                    prio_done = page.locator(f'#orgs .sb-feed-group[data-feed-group="priority"] .sb-feed-row:has([data-key="task:{done_tid}"])')
                    prio_done.wait_for(state="visible")
                    prio_done.hover()
                    page.wait_for_timeout(120)
                    with page.expect_response(lambda r: r.url.endswith("/api/pin") and r.status == 200):
                        prio_done.locator('.sb-row-act.is-unpin.is-pinned[data-cmd="togglepin"]').click()
                    prio_done.wait_for(state="detached")
                    page.locator(f'#orgs .sb-feed-group[data-feed-group="today"] .sb-feed-row:has([data-key="task:{done_tid}"])').wait_for(state="visible")

                    # Reload & verify final clean state + invariants
                    page.reload(wait_until="domcontentloaded")
                    page.locator("#orgs .sb-feed").wait_for(state="visible")
                    _assert_sidebar_invariants(page)
                    assert not errors, f"Desktop console/page errors: {errors}"

                    # 8) Mobile 390x844 check
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                    mpage = mctx.new_page()
                    merrors: list[str] = []
                    mpage.on("pageerror", lambda e: merrors.append(f"pageerror: {e}"))
                    mpage.on("console", lambda m: merrors.append(f"console.{m.type}: {m.text}") if ("Content Security Policy" in m.text or m.type == "error") else None)
                    mpage.goto(base + "/#pair=qp-mob", wait_until="domcontentloaded")
                    mpage.wait_for_timeout(350)
                    assert mpage.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    mpage.locator('[data-cmd="mopendrawer"]:visible').first.click()
                    mpage.locator(".mc-drawer-panel").wait_for(state="visible")
                    mpage.screenshot(path=str(OUT_DIR / "06-mobile-390-drawer.png"))
                    assert mpage.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    assert not merrors, f"Mobile console/page errors: {merrors}"

                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print(f"Quick pin UI verification passed! Shots saved in {OUT_DIR}")


if __name__ == "__main__":
    run()
