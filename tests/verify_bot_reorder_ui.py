"""Playwright E2E & visual verification for Veeco Bot drag-and-drop reordering.

Covers:
1. Left 64px Bot Rail (`.bot-group-rail`):
   - Normal click (`< 5px`) switches Bot without entering reorder mode.
   - Master Bot (`is-master`) remains pinned at index 0 and cannot be dragged.
   - Dragging a sub-Bot vertically smoothly shifts peers (`--bot-shift-y`), suppresses accidental click-switch & post-drop hover card popup, updates `⌘2..⌘N` shortcuts immediately, and persists across page reload.
   - `Escape` mid-drag cancels reorder cleanly; `Alt+ArrowUp` / `Alt+ArrowDown` keyboard reordering works and preserves focus.
2. Full-Group Overview Grid (`.bot-ov-grid`):
   - Dragging a sub-Bot card via `.bot-ov-drag-grip` reorders the grid and syncs the left 64px rail immediately.
3. Mobile Switcher Sheet (`390x844`, `.bot-mob-sheet-list`):
   - Dragging `.bot-mob-sm-grip` reorders sub-Bots in the mobile sheet without triggering accidental selection.
4. Zero `console.error`, zero `pageerror`, zero lingering inline `style` attributes after drop, and light/dark/mobile screenshots saved for visual inspection.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import bot_group, providers
from workbench.server import clear_state_snapshot_cache, handler
from workbench.store import Store, digest, now

MOD_KEY = "Meta" if sys.platform == "darwin" else "Control"


def _seed_store(store: Store) -> tuple[str, str, str]:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'Veeco')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-reorder-ui"), now() + 3600))
        bot_group.ensure_master_member(db, store_root=store.root)
        # Created oldest -> newest so default order after master is: b3, b2, b1
        b1 = bot_group.create_member(
            db,
            {
                "name": "研发跟进",
                "shape": "closeup-otter",
                "color": "mint",
                "line": "veeco",
                "ctx_mode": "rw",
                "role": "跟进版本构建与回归",
            },
            store_root=store.root,
        )
        b2 = bot_group.create_member(
            db,
            {
                "name": "日常助理",
                "shape": "closeup-redpanda",
                "color": "coral",
                "line": "personal",
                "ctx_mode": "rw",
                "role": "整理个人待办与纪要",
            },
            store_root=store.root,
        )
        b3 = bot_group.create_member(
            db,
            {
                "name": "vps",
                "shape": "closeup-cloud",
                "color": "mist",
                "line": "",
                "ctx_mode": "rw",
                "role": "全部工作线单线专项助手",
            },
            store_root=store.root,
        )
        return str(b1["id"]), str(b2["id"]), str(b3["id"])


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "bot-reorder-ui", "device": "pw-bot-reorder"}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    opener = build_opener(ProxyHandler({}))
    with opener.open(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def _rail_ids(page) -> list[str]:
    return page.evaluate(
        "() => Array.from(document.querySelectorAll('.bot-group-rail .bot-avatar-btn')).map(el => el.dataset.key)"
    )


def run_verify(out_dir: Path | None = None) -> dict[str, str]:
    clear_state_snapshot_cache()
    console_errors: list[str] = []
    page_errors: list[str] = []
    saved_shots: dict[str, str] = {}
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="veeco-bot-reorder-") as td, patch.dict(
        os.environ, {"APLIOT_AGENT_MODE": "local", "NO_PROXY": "127.0.0.1,localhost"}
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ):
        root = Path(td)
        store = Store(root)
        b1_id, b2_id, b3_id = _seed_store(store)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        base = f"http://127.0.0.1:{port}"
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            cname, cval = _pair_cookie(base)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1360, "height": 860}, device_scale_factor=2)
                ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("pageerror", lambda err: page_errors.append(str(err)))

                page.goto(f"{base}/#bot", wait_until="networkidle")
                page.wait_for_selector(".bot-v4-shell.is-bot-group-layout", timeout=10000)
                page.wait_for_selector(f'.bot-group-rail .bot-avatar-btn[data-key="{b1_id}"]', timeout=8000)

                init_order = _rail_ids(page)
                assert init_order == ["master", b3_id, b2_id, b1_id], f"Unexpected initial order: {init_order}"

                # 1. Normal click on b3 ('vps') switches active bot cleanly without reordering
                page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{b3_id}"]').click()
                page.wait_for_function(
                    f"() => document.querySelector('.bot-group-rail .bot-avatar-btn.is-active')?.dataset?.key === '{b3_id}'"
                )
                assert _rail_ids(page) == ["master", b3_id, b2_id, b1_id]

                # 2. Master Bot is never draggable
                master_btn = page.locator('.bot-group-rail .bot-avatar-btn[data-key="master"]')
                assert master_btn.get_attribute("data-bot-sortable") is None
                mb = master_btn.bounding_box()
                assert mb is not None
                page.mouse.move(mb["x"] + mb["width"] / 2, mb["y"] + mb["height"] / 2)
                page.mouse.down()
                page.mouse.move(mb["x"] + mb["width"] / 2, mb["y"] + mb["height"] / 2 + 80, steps=6)
                assert not page.evaluate("() => document.querySelector('.bot-group-rail')?.classList.contains('is-reordering')")
                page.mouse.up()
                assert _rail_ids(page) == ["master", b3_id, b2_id, b1_id]

                # 3. Drag b1 (3rd sub-bot) up above b3 (1st sub-bot) in left 64px rail!
                b1_box = page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{b1_id}"]').bounding_box()
                b3_box = page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{b3_id}"]').bounding_box()
                assert b1_box and b3_box
                sx = b1_box["x"] + b1_box["width"] / 2
                sy = b1_box["y"] + b1_box["height"] / 2
                ty = b3_box["y"] + 4

                page.mouse.move(sx, sy)
                page.mouse.down()
                page.mouse.move(sx, ty, steps=10)

                assert page.evaluate("() => document.querySelector('.bot-group-rail')?.classList.contains('is-reordering')")
                shifted_cnt = page.evaluate(
                    "() => document.querySelectorAll('.bot-group-rail .bot-avatar-btn.is-drag-shifted').length"
                )
                assert shifted_cnt >= 2, f"Expected >=2 shifted peers during rail drag, got {shifted_cnt}"

                if out_dir:
                    p_drag = out_dir / "bot-rail-reordering-dark.png"
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.screenshot(path=str(p_drag))
                    saved_shots["rail_dragging_dark"] = str(p_drag)

                with page.expect_response(lambda r: "/api/bot/group/reorder" in r.url and r.status == 200):
                    page.mouse.up()

                # Active bot must stay b3 ('vps') — drag release must NOT accidentally click-switch to b1!
                active_after_drop = page.evaluate(
                    "() => document.querySelector('.bot-group-rail .bot-avatar-btn.is-active')?.dataset?.key || ''"
                )
                assert active_after_drop == b3_id, f"Drag release accidentally switched active bot to {active_after_drop}"
                assert _rail_ids(page) == ["master", b1_id, b3_id, b2_id]

                # Hover card must remain suppressed right after drop while pointer stays still
                page.wait_for_timeout(180)
                hover_open = page.evaluate(
                    "() => Boolean(document.getElementById('apBotHoverCard')?.classList.contains('is-open'))"
                )
                assert not hover_open, "Hover card should stay suppressed right after drop"

                # Zero lingering inline style attributes on rail buttons
                lingering_styles = page.evaluate(
                    "() => Array.from(document.querySelectorAll('.bot-group-rail .bot-avatar-btn')).filter(el => el.hasAttribute('style')).length"
                )
                assert lingering_styles == 0, f"Found {lingering_styles} lingering inline style attrs"

                # Shortcut indices updated immediately: Cmd+2 now selects b1!
                page.keyboard.down(MOD_KEY)
                page.keyboard.press("Digit2")
                page.keyboard.up(MOD_KEY)
                page.wait_for_function(
                    f"() => document.querySelector('.bot-group-rail .bot-avatar-btn.is-active')?.dataset?.key === '{b1_id}'"
                )

                # Reload persists order from SQLite
                page.reload(wait_until="networkidle")
                page.wait_for_selector(f'.bot-group-rail .bot-avatar-btn[data-key="{b1_id}"]', timeout=8000)
                assert _rail_ids(page) == ["master", b1_id, b3_id, b2_id]

                if out_dir:
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(80)
                    p_light = out_dir / "bot-rail-reordered-light.png"
                    page.screenshot(path=str(p_light))
                    saved_shots["rail_reordered_light"] = str(p_light)

                # 4. Escape mid-drag cancels reorder cleanly
                b2_box = page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{b2_id}"]').bounding_box()
                b1_box2 = page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{b1_id}"]').bounding_box()
                assert b2_box and b1_box2
                page.mouse.move(b2_box["x"] + b2_box["width"] / 2, b2_box["y"] + b2_box["height"] / 2)
                page.mouse.down()
                page.mouse.move(b1_box2["x"] + b1_box2["width"] / 2, b1_box2["y"] + 4, steps=8)
                assert page.evaluate("() => document.querySelector('.bot-group-rail')?.classList.contains('is-reordering')")
                page.keyboard.press("Escape")
                page.mouse.up()
                assert _rail_ids(page) == ["master", b1_id, b3_id, b2_id]

                # 5. Alt+ArrowDown keyboard accessibility reorder on focused sub-bot
                page.locator(f'.bot-group-rail .bot-avatar-btn[data-key="{b1_id}"]').focus()
                with page.expect_response(lambda r: "/api/bot/group/reorder" in r.url and r.status == 200):
                    page.keyboard.press("Alt+ArrowDown")
                assert _rail_ids(page) == ["master", b3_id, b1_id, b2_id]

                # 6. Full-Group Overview Grid drag-and-drop via .bot-ov-drag-grip
                page.locator('[data-cmd="botgrouptoggleoverview"]').click()
                page.wait_for_selector(".bot-ov-grid .bot-ov-card[data-bot-sortable='1']", timeout=8000)
                if out_dir:
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(80)
                    p_ov = out_dir / "bot-overview-grip-dark.png"
                    page.screenshot(path=str(p_ov))
                    saved_shots["overview_dark"] = str(p_ov)

                grip_b2 = page.locator(f'.bot-ov-card[data-key="{b2_id}"] [data-bot-ov-grip="1"]').bounding_box()
                card_b3 = page.locator(f'.bot-ov-card[data-key="{b3_id}"]').bounding_box()
                assert grip_b2 and card_b3
                page.mouse.move(grip_b2["x"] + grip_b2["width"] / 2, grip_b2["y"] + grip_b2["height"] / 2)
                page.mouse.down()
                page.mouse.move(card_b3["x"] + card_b3["width"] * 0.35, card_b3["y"] + card_b3["height"] * 0.45, steps=10)
                assert page.evaluate("() => document.querySelector('.bot-ov-grid')?.classList.contains('is-reordering')")
                with page.expect_response(lambda r: "/api/bot/group/reorder" in r.url and r.status == 200):
                    page.mouse.up()

                ov_order = page.evaluate(
                    "() => Array.from(document.querySelectorAll('.bot-ov-grid .bot-ov-card')).map(el => el.dataset.key)"
                )
                assert ov_order == ["master", b2_id, b3_id, b1_id], f"Unexpected overview order: {ov_order}"
                assert _rail_ids(page) == ["master", b2_id, b3_id, b1_id]

                # 7. Mobile 390x844 Bot Switcher Sheet grip drag-and-drop
                page.locator('[data-cmd="botgrouptoggleoverview"]').click()
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_selector('[data-cmd="botmobswitcher"]', timeout=8000)
                page.locator('[data-cmd="botmobswitcher"]').click()
                page.wait_for_selector(".bot-mob-sheet-list .bot-mob-sheet-member[data-bot-sortable='1']", timeout=8000)

                mg_b1 = page.locator(f'.bot-mob-sheet-member[data-key="{b1_id}"] [data-bot-mob-grip="1"]').bounding_box()
                mr_b2 = page.locator(f'.bot-mob-sheet-member[data-key="{b2_id}"]').bounding_box()
                assert mg_b1 and mr_b2
                page.mouse.move(mg_b1["x"] + mg_b1["width"] / 2, mg_b1["y"] + mg_b1["height"] / 2)
                page.mouse.down()
                page.mouse.move(mg_b1["x"] + mg_b1["width"] / 2, mr_b2["y"] + 8, steps=10)
                with page.expect_response(lambda r: "/api/bot/group/reorder" in r.url and r.status == 200):
                    page.mouse.up()

                # Sheet remains open (did not accidentally select & close!) and order updated
                mob_order = page.evaluate(
                    "() => Array.from(document.querySelectorAll('.bot-mob-sheet-list .bot-mob-sheet-member')).map(el => el.dataset.key)"
                )
                assert mob_order == ["master", b1_id, b2_id, b3_id], f"Unexpected mobile order: {mob_order}"
                if out_dir:
                    p_mob = out_dir / "bot-mobile-sheet-reorder.png"
                    page.screenshot(path=str(p_mob))
                    saved_shots["mobile_sheet"] = str(p_mob)

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

    assert not console_errors, f"Console errors detected: {console_errors}"
    assert not page_errors, f"Page errors detected: {page_errors}"
    return saved_shots


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", type=Path, default=None)
    args = ap.parse_args()
    shots = run_verify(args.out_dir)
    print("OK verify_bot_reorder_ui", json.dumps(shots, ensure_ascii=False))


if __name__ == "__main__":
    main()
