"""Playwright E2E & visual verification for team fold persistence and /api/state ETag stability."""
from __future__ import annotations

import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers, team, work_tracks
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_TEAM_FOLD_SHOTS", "/tmp/veeco-team-fold-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _assert_team_invariants(page) -> None:
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
      const cs = getComputedStyle(s);
      const r = s.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
    }).length""")
    assert bare_selects == 0, f"Found visible bare <select>: {bare_selects}"

    inline_styles = page.evaluate("""() => Array.from(document.querySelectorAll(
      '.team-recent-fold [style], .team-recent-fold[style], .team-adv-fold [style], .team-adv-fold[style]'
    )).length""")
    assert inline_styles == 0, f"Found inline style attributes inside team fold elements: {inline_styles}"


def _assert_proxy_reading_position(page) -> None:
    messages = [
        {"id": f"message-{i}", "ts": 1700000000 + i * 60, "sender": "测试同事",
         "text": f"测试消息 {i}", "isSelf": False}
        for i in range(70)
    ]
    page.route("**/api/feishu/proxy/thread?*", lambda route: route.fulfill(json={"messages": messages}))
    page.evaluate("""() => {
      teamState.section = 'proxy';
      teamState.overview.feishu_proxy = {
        stats: {total_chats: 1}, config: {last_scan_at: 1},
        pending_items: [{id: 'reading', chat_id: 'peer', chat_name: '测试同事', chat_type: 'p2p',
          item_kind: 'reply_draft', status: 'pending', revision: 1, source_msg_ids: ['message-18']}]
      };
      render();
    }""")
    page.locator('.fp-row[data-key="reading"]').click()
    page.locator('[data-message="message-69"]').wait_for(state="attached")
    pane = page.locator(".fp-thread-scroll")
    page.wait_for_function("""() => {
      const pane = document.querySelector('.fp-thread-scroll');
      return pane && pane.clientHeight > 0 && pane.scrollHeight - pane.clientHeight > 500;
    }""")
    bottom = page.evaluate("""() => {
      const pane = document.querySelector('.fp-thread-scroll');
      pane.scrollTop = pane.scrollHeight;
      return pane.scrollTop;
    }""")
    assert bottom > 500
    for _ in range(3):
        page.evaluate("render({quietPoll: true})")
        assert abs(pane.evaluate("el => el.scrollTop") - bottom) <= 1

    def reload_thread():
        page.evaluate("() => { teamState.overview.feishu_proxy.config.last_scan_at++; render() }")

    messages.append(dict(messages[-1], id="appended", text="新消息"))
    reload_thread()
    page.locator('[data-message="appended"]').wait_for(state="attached")
    assert pane.evaluate("el => el.scrollHeight - el.clientHeight - el.scrollTop") <= 1
    anchor = page.locator('[data-message="message-30"]')
    anchor.evaluate("el => el.scrollIntoView({block: 'start'})")
    offset = anchor.bounding_box()["y"]
    messages.insert(0, dict(messages[0], id="prepended", text="更早的记录"))
    reload_thread()
    page.locator('[data-message="prepended"]').wait_for(state="attached")
    assert abs(anchor.bounding_box()["y"] - offset) <= 1


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-team-fold-") as tmp, patch.dict(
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
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")

                cid = create_candidate(
                    db,
                    dict(line="veeco", title="持续跟进测试任务", body="检查状态轮询稳定性", flow="quick", agent="codex", reviewer="codex"),
                )
                confirm(db, [dict(id=cid, version=1)])
                stamp = now()
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 60, cid))
                work_tracks.enable_track(
                    db,
                    {
                        "entity_kind": "task",
                        "entity_id": cid,
                        "track_state": "active",
                        "auto_prefill": False,
                        "progress_summary": "已完成初轮排查",
                        "next_action": "等待下步验证",
                    },
                )

                team.save_org_membership(
                    db,
                    hub_url="http://127.0.0.1:8790",
                    org={"id": "org_demo", "slug": "veeco-team", "name": "Veeco 协作团队"},
                    member={"id": "mem_owner", "user_handle": "owner", "display_name": "测试负责人", "role": "owner"},
                    default_shared_line={"id": "sline_demo", "slug": "default", "name": "默认共享线"},
                )
                demo_inq = team.create_demo_inbound_inquiry(db, "org_demo")
                team.answer_inbound_inquiry(
                    db,
                    demo_inq["id"],
                    option_index=0,
                    answer_text="按原价 GMV 统计（含平台补贴）",
                    revision=demo_inq["revision"],
                )

                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("tf-desk"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("tf-mob"), now() + 900))

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.set_default_timeout(12000)
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on(
                        "console",
                        lambda m: errors.append(f"console.{m.type}: {m.text}")
                        if ("Content Security Policy" in m.text or m.type == "error")
                        else None,
                    )

                    page.goto(base + "/#pair=tf-desk", wait_until="domcontentloaded")
                    page.locator('#nav [data-cmd="page"][data-key="team"]').wait_for(state="visible")

                    # 1) Verify /api/state?lite=1 ETag stability across >1.2s interval with active work_track
                    r1_etag = page.evaluate("""async () => {
                      const res = await fetch('/api/state?lite=1');
                      return { status: res.status, etag: res.headers.get('ETag') || '' };
                    }""")
                    assert r1_etag["status"] == 200 and r1_etag["etag"], r1_etag
                    time.sleep(1.3)
                    r2_status = page.evaluate("""async (etag) => {
                      const res = await fetch('/api/state?lite=1', { headers: { 'If-None-Match': etag } });
                      return res.status;
                    }""", r1_etag["etag"])
                    assert r2_status == 304, f"Expected 304 Not Modified on second /api/state?lite=1 poll, got {r2_status}"

                    # 2) Open Team -> Inbox and verify team-recent-fold
                    page.locator('#nav [data-cmd="page"][data-key="team"]').click()
                    recent_fold = page.locator("details.team-recent-fold")
                    recent_fold.wait_for(state="visible")
                    recent_fold.scroll_into_view_if_needed()
                    assert not page.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)")
                    _assert_team_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "01-light-collapsed.png"))

                    # 3) Expand details.team-recent-fold and verify persistence across render(), refresh(), and wait
                    recent_fold.locator("> summary").click()
                    page.wait_for_function("() => Boolean(document.querySelector('details.team-recent-fold')?.open)")
                    recent_fold.scroll_into_view_if_needed()
                    page.screenshot(path=str(OUT_DIR / "02-light-expanded.png"))

                    for _ in range(3):
                        page.evaluate("""async () => {
                          if (typeof render === 'function') render();
                          if (typeof refresh === 'function') await refresh(true, { forceRender: true });
                        }""")
                    time.sleep(2.5)
                    assert page.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)"), (
                        "team-recent-fold collapsed after render()/refresh()/wait"
                    )

                    # 4) Switch section to members and back to inbox; confirm open state persists
                    page.locator('.team-side-pane [data-cmd="teamsection"][data-key="members"]').click()
                    page.locator("h3", has_text="团队成员").wait_for(state="visible")
                    page.locator('.team-side-pane [data-cmd="teamsection"][data-key="inbox"]').click()
                    recent_fold.wait_for(state="visible")
                    assert page.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)"), (
                        "team-recent-fold collapsed after switching team sections"
                    )

                    # 5) Toggle dark theme and verify expanded card stays open and looks clean
                    page.locator("#themeToggle").click()
                    page.wait_for_function("() => document.documentElement.dataset.theme === 'dark'")
                    assert page.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)"), (
                        "team-recent-fold collapsed after theme switch"
                    )
                    recent_fold.scroll_into_view_if_needed()
                    _assert_team_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "03-dark-expanded.png"))

                    # 6) Also verify team-tech-details in hub section persists across refresh
                    page.locator('.team-side-pane [data-cmd="teamsection"][data-key="hub"]').click()
                    tech_fold = page.locator("details.team-tech-details")
                    tech_fold.wait_for(state="visible")
                    tech_fold.locator("> summary").click()
                    page.wait_for_function("() => Boolean(document.querySelector('details.team-tech-details')?.open)")
                    page.evaluate("async () => { if (typeof refresh === 'function') await refresh(true, { forceRender: true }); }")
                    assert page.evaluate("() => Boolean(document.querySelector('details.team-tech-details')?.open)"), (
                        "team-tech-details collapsed after refresh"
                    )

                    # 7) Back to inbox, collapse team-recent-fold and verify it stays collapsed across render/refresh
                    page.locator('.team-side-pane [data-cmd="teamsection"][data-key="inbox"]').click()
                    recent_fold.wait_for(state="visible")
                    assert page.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)")
                    recent_fold.locator("> summary").click()
                    page.wait_for_function("() => !document.querySelector('details.team-recent-fold')?.open")
                    page.evaluate("""async () => {
                      if (typeof render === 'function') render();
                      if (typeof refresh === 'function') await refresh(true, { forceRender: true });
                    }""")
                    assert not page.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)"), (
                        "team-recent-fold reopened unexpectedly after collapsing"
                    )
                    assert not errors, f"Desktop console/page errors: {errors}"

                    # 8) Mobile 390x844 check
                    mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
                    mpage = mctx.new_page()
                    mpage.set_default_timeout(12000)
                    merrors: list[str] = []
                    mpage.on("pageerror", lambda e: merrors.append(f"pageerror: {e}"))
                    mpage.on(
                        "console",
                        lambda m: merrors.append(f"console.{m.type}: {m.text}")
                        if ("Content Security Policy" in m.text or m.type == "error")
                        else None,
                    )
                    mpage.goto(base + "/#pair=tf-mob", wait_until="domcontentloaded")
                    mpage.locator('[data-cmd="mopendrawer"]:visible').first.wait_for(state="visible")
                    mpage.locator('[data-cmd="mopendrawer"]:visible').first.click()
                    mpage.locator('.mc-drawer-panel [data-cmd="page"][data-key="team"]').click()
                    mfold = mpage.locator("details.team-recent-fold")
                    mfold.wait_for(state="visible")
                    mfold.locator("> summary").click()
                    mpage.wait_for_function("() => Boolean(document.querySelector('details.team-recent-fold')?.open)")
                    mpage.evaluate("async () => { if (typeof render === 'function') render(); if (typeof refresh === 'function') await refresh(true, { forceRender: true }); }")
                    assert mpage.evaluate("() => Boolean(document.querySelector('details.team-recent-fold')?.open)")
                    assert mpage.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    mfold.scroll_into_view_if_needed()
                    _assert_team_invariants(mpage)
                    mpage.screenshot(path=str(OUT_DIR / "04-mobile-390-expanded.png"))
                    assert not merrors, f"Mobile console/page errors: {merrors}"

                    _assert_proxy_reading_position(page)
                    _assert_proxy_reading_position(mpage)
                    browser.close()
            finally:
                httpd.shutdown()
                httpd.server_close()

    print(f"Team fold UI verification passed! Shots saved in {OUT_DIR}")


if __name__ == "__main__":
    run()
