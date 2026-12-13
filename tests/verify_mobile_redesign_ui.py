"""End-to-end verification for Wave 4 mobile redesign, dual-channel pairing, and 390px light/dark visual check."""
from __future__ import annotations

import json
import os
import tempfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

from workbench import my_workflows
from workbench.lan_tls import ensure_lan_cert, read_lan_cert_fingerprint
from workbench.server import handler, set_lan_listener_status
from workbench.store import Store, confirm, create_candidate, digest, now


def _seed_store(store: Store) -> dict:
    with store.tx() as db:
        cand_id = create_candidate(
            db,
            {
                "line": "personal",
                "title": "审核并发布本周公众号草稿",
                "body": "核对排版与配图链接后确认执行",
                "flow": "brief",
                "criteria": "链接可用且无错别字",
                "agent": "auto",
                "reviewer": "auto",
            },
        )
        t_q = create_candidate(
            db,
            {
                "line": "personal",
                "title": "确认海外落地页首屏主标",
                "body": "两版主标待拍板",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
            },
        )
        confirm(db, [{"id": t_q, "version": 1}])
        db.execute("UPDATE tasks SET status='waiting', reason='agent_question', updated=? WHERE id=?", (now() - 30, t_q))

        t_blk = create_candidate(
            db,
            {
                "line": "personal",
                "title": "登录后台核对寄样审批",
                "body": "遇到二次验证需人工接管",
                "flow": "brief",
                "agent": "antigravity",
                "reviewer": "antigravity",
            },
        )
        confirm(db, [{"id": t_blk, "version": 1}])
        db.execute("UPDATE tasks SET status='blocked', reason='需要登录验证接管', updated=? WHERE id=?", (now() - 20, t_blk))

        t_done = create_candidate(
            db,
            {
                "line": "personal",
                "title": "Q4 竞品调研与功能矩阵报告",
                "body": "已完成竞品功能对比与行动建议，附交互原型。",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
            },
        )
        confirm(db, [{"id": t_done, "version": 1}])
        body_md = "# Q4 竞品调研报告\n\n已完成核心对比，推荐优先落地双通道移动端 App。"
        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now() - 10, t_done))
        db.execute(
            "INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
            (t_done, body_md, digest(body_md), now() - 10),
        )

        # Create a custom workflow and pause a run on a human gate
        wf = my_workflows.save_my_workflow(
            db,
            {
                "name": "外发日报审批流",
                "line": "personal",
                "definition": {
                    "nodes": [
                        {"id": "n_trig", "type": "trigger.manual", "title": "手动触发", "config": {}},
                        {"id": "n_gate", "type": "gate.approval", "title": "人工审核放行", "config": {"prompt": "请确认日报数据无脱敏遗漏后放行。"}},
                    ],
                    "edges": [{"from": "n_trig", "to": "n_gate"}],
                },
            },
        )
        run_res = my_workflows.start_workflow_run(db, store.root, wf["id"], {"trigger_input": "今日数据已汇总", "dry_run": True})
        run_id = run_res["id"]

    return {"cand_id": cand_id, "t_q": t_q, "t_blk": t_blk, "t_done": t_done, "wf_id": wf["id"], "run_id": run_id}


def main():
    shot_dir = Path(os.getenv("VEECO_MOBILE_SHOTS", "/tmp/veeco-mobile-redesign-shots"))
    shot_dir.mkdir(parents=True, exist_ok=True)
    os.environ["APLIOT_DISABLE_BONJOUR"] = "1"
    os.environ["APLIOT_TAILSCALE_URL"] = "https://veeco-demo.tail1234.ts.net"

    with tempfile.TemporaryDirectory(prefix="veeco-mob-ui-") as td:
        root = Path(td)
        store = Store(root)
        seeded = _seed_store(store)

        # Test LAN cert fingerprint helper & dual-channel status
        _, fp, _, _ = ensure_lan_cert(root, "192.168.1.88")
        assert len(fp) == 64
        assert read_lan_cert_fingerprint(root) == fp
        set_lan_listener_status(True, "https://192.168.1.88:8766", 8766, "", cert_sha256=fp)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, False, local_desktop=True))
        port = srv.server_port
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()

        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()

                def open_paired_page(width: int, height: int, code: str):
                    with store.tx() as db:
                        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
                    c = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
                    pg = c.new_page()
                    pg.goto(f"{base}/#pair={code}", wait_until="networkidle")
                    return c, pg

                # 1. Mobile 390x844 verification
                ctx, page = open_paired_page(390, 844, "mob-redesign-test")
                console_errs = []
                page_errs = []
                page.on("console", lambda m: console_errs.append(m.text) if m.type == "error" else None)
                page.on("pageerror", lambda e: page_errs.append(str(e)))
                page.locator(".mc-home-page").wait_for(state="visible", timeout=10000)

                # Verify /api/device/pair returns dual-channel app_pair_uri + cert_sha256
                pair_data = page.evaluate("() => api('/api/device/pair', {})")
                assert pair_data.get("code"), "missing pair code"
                app_uri = pair_data.get("app_pair_uri", "")
                assert app_uri.startswith("veeco://pair?"), f"unexpected app_pair_uri: {app_uri}"
                assert "ts=https%3A%2F%2Fveeco-demo.tail1234.ts.net" in app_uri
                assert f"fp={fp}" in app_uri
                assert pair_data["terminal"]["lan_cert_sha256"] == fp
                assert pair_data["terminal"]["bonjour_service"] == "_veeco._tcp"

                def assert_mobile_invariants(label: str):
                    metrics = page.evaluate(
                        """() => {
                            const visibleBareSelects = Array.from(document.querySelectorAll('select')).filter(el => {
                                const cs = getComputedStyle(el);
                                const r = el.getBoundingClientRect();
                                return cs.display !== 'none' && cs.visibility !== 'hidden' && !el.classList.contains('sr-only') && r.width > 4 && r.height > 4;
                            }).length;
                            return {
                                scrollWidth: document.documentElement.scrollWidth,
                                innerWidth: window.innerWidth,
                                visibleBareSelects,
                            };
                        }"""
                    )
                    assert metrics["scrollWidth"] <= metrics["innerWidth"] + 1, f"{label} overflow: {metrics}"
                    assert metrics["visibleBareSelects"] == 0, f"{label} bare select: {metrics}"

                # Verify Scheme A 3-tab bar (看板 / Bot / 工作台) + legacy #mobileNav hidden
                assert not page.locator("#mobileNav").is_visible()
                assert page.locator("#mobileTabbarHost.mc-tabbar").is_visible()
                assert page.locator("#mobileTabbarHost .mc-tab-btn").count() == 3
                assert page.locator("#mobileTabbarHost .mc-tab-badge").inner_text().strip() == "4"
                board_tab = page.locator("#mobileTabbarHost .mc-tab-btn").nth(0)
                bot_tab = page.locator("#mobileTabbarHost .mc-tab-btn").nth(1)
                wb_tab = page.locator("#mobileTabbarHost .mc-tab-btn").nth(2)
                assert bot_tab.inner_text().strip() == "Bot"
                for tab_el, icon_key in [
                    (board_tab, "mobileBoardTabActive"),
                    (bot_tab, "mobileBotTab"),
                    (wb_tab, "mobileWorkbenchTab"),
                ]:
                    tab_svg = tab_el.locator('.mc-tab-ico svg[aria-hidden="true"]')
                    assert tab_svg.evaluate(
                        """(svg, key) => {
                            const template = document.createElement('template');
                            template.innerHTML = ICONS[key];
                            return svg.isEqualNode(template.content.firstElementChild);
                        }""",
                        icon_key,
                    )
                    tbox = tab_svg.bounding_box()
                    assert tbox and tbox["width"] == tbox["height"] == 20
                icon_box = bot_tab.locator('.mc-tab-ico svg[aria-hidden="true"]').bounding_box()
                assert abs(icon_box["x"] + icon_box["width"] / 2 - page.viewport_size["width"] / 2) <= 1.5

                # The overview must show deliveries before decisions without duplicating the action deck.
                assert page.locator(".mc-board-segs .mc-filter-pill").all_text_contents() == ["全部", "已完成", "待确认", "进行中", "专项"]
                assert page.locator(".mc-board-segs .is-active").get_attribute("data-key") == "all"
                assert page.locator(".mc-deck-title").all_text_contents()[0] == "近期完成"
                assert page.locator(".mc-feed-row", has_text="Q4 竞品调研").is_visible()
                assert page.locator(".mc-feed-row", has_text="外发日报审批流").count() == 0
                assert page.locator('.mc-action-deck[aria-label="待确认"]').is_visible()
                assert page.locator(".mc-action-card", has_text="外发日报审批流").is_visible()
                assert page.locator(".mc-action-card", has_text="确认海外落地页首屏主标").is_visible()
                assert page.locator(".mc-action-card", has_text="登录后台核对寄样审批").is_visible()
                assert_mobile_invariants("mhome-light")
                page.screenshot(path=str(shot_dir / "mobile_home_light.png"))

                # The project picker replaces the duplicate board title.
                header = page.locator(".is-board-topbar")
                assert header.inner_text().strip() == "全部项目"
                project = header.locator('[data-cmd="mprojectmenu"]')
                project.click()
                menu = page.locator(".mc-pop-menu.is-board-menu")
                assert menu.get_by_text("筛选项目", exact=True).is_visible()
                menu.locator('[data-cmd="msetline"][data-key="personal"]').click()
                assert project.inner_text().strip() not in ("", "全部项目")
                assert not menu.is_visible()
                assert_mobile_invariants("mhome-project")
                project.click()
                menu.get_by_role("button", name="全部项目").click()
                assert header.inner_text().strip() == "全部项目"
                assert page.locator(".mc-board-segs .is-active").get_attribute("data-key") == "all"

                # Test attention filter includes workflow gate in feed rows & approve gate from Action Deck
                page.locator('.mc-filter-pill[data-cmd="mhomefilter"][data-key="attention"]').click()
                assert page.locator('.mc-feed-row', has_text="外发日报审批流").is_visible()
                page.locator('.mc-action-card', has_text="外发日报审批流").locator('[data-cmd="todowfgateapprove"]').click()
                page.locator('.mc-action-card', has_text="外发日报审批流").wait_for(state="detached", timeout=6000)

                # Board Segment 2: Inline Deliveries & Quick Ack
                page.locator('.mc-filter-pill[data-cmd="mhomefilter"][data-key="deliveries"]').click()
                page.locator(".mc-deliv-card", has_text="Q4 竞品调研与功能矩阵报告").wait_for(state="visible")
                assert_mobile_invariants("mdeliveries-light")
                page.screenshot(path=str(shot_dir / "mobile_deliveries_light.png"))

                page.locator('.mc-deliv-card [data-cmd="mackdelivery"]').first.click()
                page.locator('.mc-deliv-card .mc-deliv-foot').first.wait_for(state="detached", timeout=6000)
                page.locator('.mc-deliv-card .mc-row-tag').first.wait_for(state="visible", timeout=6000)

                # Board Segment 5: Goal Tree
                page.locator('.mc-filter-pill[data-cmd="mhomefilter"][data-key="goals"]').click()
                assert_mobile_invariants("mgoals-light")

                # Tab 3: Workbench & Embedded Quick Settings (Light -> Dark)
                page.locator('#mobileTabbarHost .mc-tab-btn[data-cmd="mterminal"]').click()
                page.locator(".mc-terminal-page").wait_for(state="visible")
                assert page.locator(".mc-term-hero", has_text="veeco-demo.tail1234.ts.net").is_visible()
                assert page.locator(".mc-term-hero", has_text=fp[:16]).is_visible()
                assert page.locator(".mc-tool-grid .mc-tool-tile").count() == 4
                assert page.locator(".mc-quick-settings-card").is_visible()
                assert_mobile_invariants("mterminal-light")
                page.screenshot(path=str(shot_dir / "mobile_terminal_light.png"))

                # Toggle Dark theme via embedded Quick Settings segmented switcher
                page.locator('.mc-quick-settings-card [data-cmd="settheme"][data-key="dark"]').click()
                assert page.evaluate("document.documentElement.dataset.theme") == "dark"
                assert_mobile_invariants("mterminal-dark")
                page.screenshot(path=str(shot_dir / "mobile_terminal_dark.png"))

                page.locator('#mobileTabbarHost .mc-tab-btn[data-cmd="mhome"]').click()
                page.locator(".mc-home-page").wait_for(state="visible")
                page.locator('.mc-filter-pill[data-cmd="mhomefilter"][data-key="attention"]').click()
                assert_mobile_invariants("mhome-dark")
                page.screenshot(path=str(shot_dir / "mobile_home_dark.png"))

                # Tab 2: Grok Full-Screen Bot (Zero Left Rail, Auto-Hidden Bottom Tabbar, >=220px Input, '+' Engine Menu)
                page.locator('#mobileTabbarHost .mc-tab-btn[data-cmd="page"][data-key="bot"]').click()
                page.locator(".bot-grok-topbar").wait_for(state="visible")
                assert not page.locator("#mobileTabbarHost").is_visible(), "Bottom Tabbar must auto-hide in full-screen Grok Bot mode"
                assert page.locator(".bot-group-rail").count() == 0, "Mobile Bot must have zero left rail"
                inp_w = page.evaluate("Math.round(document.getElementById('agentInput').getBoundingClientRect().width)")
                assert inp_w >= 220, f"Expected spacious Grok composer input width >= 220px, got {inp_w}px"
                assert_mobile_invariants("bot-grok-dark")
                page.screenshot(path=str(shot_dir / "mobile_bot_grok_dark.png"))

                # Open Multi-Bot Switcher Sheet & '+' Menu, then tap '<' back to Board
                page.locator(".bot-grok-hero-btn").click()
                page.locator(".bot-mob-sheet").wait_for(state="visible")
                page.locator(".bot-mob-sheet-backdrop").click(position={"x": 20, "y": 40})
                page.locator(".bot-mob-sheet").wait_for(state="detached")
                page.locator("#agentForm .bot-pill-plus-btn").click()
                page.locator('#apAgentPlusMenu [data-cmd="botmobexecpicker"]').wait_for(state="visible")
                page.locator('#apAgentPlusMenu [data-cmd="botmobexecpicker"]').click()
                page.locator('#apPopover.is-exec-cascade').wait_for(state="visible")
                page.evaluate("() => closeApPicker()")
                page.locator('.bot-grok-topbar [data-cmd="mhome"]').click()
                page.locator(".mc-home-page").wait_for(state="visible")
                assert page.locator("#mobileTabbarHost.mc-tabbar").is_visible()

                # Test QR encoder for long dual-channel URI (Version 9-12)
                qr_ok = page.evaluate(
                    "(uri) => Boolean(window.__encodeQrMatrix && window.__encodeQrMatrix(uri))",
                    app_uri,
                )
                assert qr_ok, f"QR encoder failed for dual-channel URI len={len(app_uri)}"

                assert not console_errs, f"Mobile console errors: {console_errs}"
                assert not page_errs, f"Mobile page errors: {page_errs}"
                ctx.close()

                # 2. Desktop Connect Mobile dual-QR modal verification
                dctx, dpage = open_paired_page(1440, 900, "desk-connect-test")
                d_errs = []
                dpage.on("pageerror", lambda e: d_errs.append(str(e)))
                dpage.locator("#settingsTriggerBtn").wait_for(state="visible", timeout=10000)
                dpage.locator("#settingsTriggerBtn").click()
                dpage.locator('[data-cmd="connectmobile"]:visible').first.wait_for(state="visible", timeout=10000)
                dpage.locator('[data-cmd="connectmobile"]:visible').first.click()
                dpage.locator('#mobilePairQrCanvas').wait_for(state="visible", timeout=8000)
                assert dpage.locator('.connect-qr-tab[data-qr-mode="app"]').is_visible()
                dpage.locator('.connect-qr-tab[data-qr-mode="app"]').click()
                assert dpage.locator('#mobilePairQrCaption', has_text="Veeco App").is_visible()
                dpage.screenshot(path=str(shot_dir / "desktop_connect_mobile.png"))
                assert not d_errs, f"Desktop page errors: {d_errs}"
                dctx.close()
                browser.close()

            print(f"MOBILE_REDESIGN_UI_OK shots={shot_dir}")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    main()
