"""Playwright E2E & visual verification for the New/Import Project action inside botV4LinePicker."""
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
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, providers
from workbench.server import handler
from workbench.store import Store, digest, now


def _pair_cookie(base_url: str, code: str, device: str = "pw-line-picker") -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": code, "device": device}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(req, timeout=10) as resp:
        sc = resp.headers.get("Set-Cookie") or ""
        kv = sc.split(";", 1)[0]
        name, val = kv.split("=", 1)
        return name.strip(), val.strip()


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        root = Path(td)
        import_dir = root / "external_projects" / "ImportedApp"
        import_dir.mkdir(parents=True, exist_ok=True)
        discovered_stub = [
            {
                "root_path": str(import_dir),
                "name": "ImportedApp",
                "source": "codex",
                "already_imported": False,
            }
        ]
        with patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local"}), patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), patch(
            "workbench.line_context.discover_external_projects",
            return_value=discovered_stub,
        ):
            store = Store(root / "data")
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
                extra_lines = [
                    ("veeco", "veeco"),
                    ("alpha", "alpha-core"),
                    ("beta", "beta-api"),
                    ("gamma", "gamma-web"),
                    ("delta", "delta-ios"),
                    ("epsilon", "epsilon-android"),
                    ("zeta", "zeta-docs"),
                    ("eta", "eta-infra"),
                    ("theta", "theta-data"),
                    ("iota", "iota-ops"),
                    ("kappa", "kappa-billing"),
                    ("lambda", "lambda-growth"),
                    ("mu", "mu-design"),
                    ("nu", "nu-qa"),
                ]
                db.executemany("INSERT OR IGNORE INTO lines(id, name, share) VALUES(?, ?, 1)", extra_lines)
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("lp-full"), now() + 3600))
                bot_group.ensure_master_member(db, store_root=store.root)
                bot_group.update_member(db, "master", {"name": "Vixi"}, store_root=store.root)
                tiki = bot_group.create_member(
                    db,
                    {
                        "name": "Tiki",
                        "shape": "closeup-monkey",
                        "color": "amber",
                        "line": "veeco",
                        "ctx_mode": "rw",
                        "role": "veeco 专属助手",
                    },
                    store_root=store.root,
                )
                ghost = bot_group.create_member(
                    db,
                    {
                        "name": "Ghost",
                        "shape": "closeup-cat",
                        "color": "slate",
                        "line": "veeco",
                        "ctx_mode": "rw",
                        "role": "失效绑定测试",
                    },
                    store_root=store.root,
                )
                # Force ghost.line to a missing line id so bot.js renders the single disabled option.
                db.execute("UPDATE bot_group_members SET line='missing-line' WHERE id=?", (ghost["id"],))
                # Create a line-scoped colleague session directly.
                scoped_tok = "scoped-colleague-token-xyz"
                db.execute(
                    "INSERT INTO sessions VALUES(?,?,?,?)",
                    (digest(scoped_tok), now() + 3600, "scoped-id", "Colleague"),
                )
                db.execute(
                    """INSERT INTO session_meta(
                         token, peer_device_id, client_kind, platform, access_scope,
                         allowed_lines_json, allow_host_exec, created_at, last_seen_at, ua_hash
                       ) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (digest(scoped_tok), "peer-1", "web", "mac", "lines", json.dumps(["veeco"]), 0, now(), now(), ""),
                )

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store))
            port = httpd.server_address[1]
            base = f"http://127.0.0.1:{port}"
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            errors: list[str] = []
            try:
                cname, cval = _pair_cookie(base, "lp-full")
                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    ctx.add_cookies([{"name": cname, "value": cval, "domain": "127.0.0.1", "path": "/"}])
                    page = ctx.new_page()
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)

                    page.goto(f"{base}/#bot", wait_until="networkidle")
                    page.wait_for_selector(".bot-v4-shell", timeout=10000)
                    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")

                    trigger = page.locator('[data-picker-trigger="botV4LinePicker"]')
                    pop = page.locator('#apPopover[data-for-select="botV4LinePicker"]')
                    action = pop.locator('[data-bot-line-action="new-project"]')
                    scope_foot = pop.locator('[data-bot-scope-foot="1"]')

                    # 1. Dark theme with sub-bots + 15 lines (overflow/scroll + pixel alignment + pinned footer)
                    trigger.click()
                    expect(pop).to_be_visible()
                    expect(action).to_be_visible()
                    expect(action).to_have_text("新建或导入项目")
                    expect(scope_foot).to_be_visible()
                    line_count = page.evaluate("botState.workspace.lines.length")
                    expect(pop.get_by_role("option")).to_have_count(line_count + 1)
                    page.wait_for_timeout(200)

                    geom_before = page.evaluate("""() => {
                      const pop = document.querySelector('#apPopover[data-for-select="botV4LinePicker"]');
                      const list = pop.querySelector('.ap-popover-list');
                      const opt = pop.querySelector('.ap-popover-opt');
                      const act = pop.querySelector('[data-bot-line-action="new-project"]');
                      const scope = pop.querySelector('[data-bot-scope-foot="1"]');
                      return {
                        popRect: pop.getBoundingClientRect().toJSON(),
                        listScrollH: list.scrollHeight,
                        listClientH: list.clientHeight,
                        optLeft: opt.getBoundingClientRect().left,
                        optIconLeft: opt.querySelector('.ap-opt-lead').getBoundingClientRect().left,
                        optTitleLeft: opt.querySelector('.ap-opt-title').getBoundingClientRect().left,
                        actLeft: act.getBoundingClientRect().left,
                        actTop: act.getBoundingClientRect().top,
                        actBottom: act.getBoundingClientRect().bottom,
                        actIconLeft: act.querySelector('.ap-opt-lead').getBoundingClientRect().left,
                        actTitleLeft: act.querySelector('.ap-opt-title').getBoundingClientRect().left,
                        actBeforeScope: act.getBoundingClientRect().bottom <= scope.getBoundingClientRect().top,
                        hasSvg: Boolean(act.querySelector('.ap-opt-lead svg')),
                      };
                    }""")
                    assert geom_before["hasSvg"], geom_before
                    assert geom_before["actBeforeScope"], geom_before
                    assert abs(geom_before["actLeft"] - geom_before["optLeft"]) <= 1.0, geom_before
                    assert abs(geom_before["actIconLeft"] - geom_before["optIconLeft"]) <= 1.0, geom_before
                    assert abs(geom_before["actTitleLeft"] - geom_before["optTitleLeft"]) <= 1.0, geom_before
                    assert geom_before["listScrollH"] > geom_before["listClientH"], f"Expected scrollable list: {geom_before}"
                    assert geom_before["actBottom"] <= geom_before["popRect"]["bottom"] + 1.0, geom_before

                    # Scroll list to bottom and verify action stays pinned
                    page.evaluate("""() => {
                      const list = document.querySelector('#apPopover .ap-popover-list');
                      list.scrollTop = list.scrollHeight;
                    }""")
                    act_top_after = page.evaluate("""() => document.querySelector('[data-bot-line-action="new-project"]').getBoundingClientRect().top""")
                    assert abs(act_top_after - geom_before["actTop"]) <= 1.0, (geom_before["actTop"], act_top_after)
                    if out_dir:
                        page.screenshot(path=str(out_dir / "workline_picker_dark_group_scroll.png"), animations="disabled")

                    # 2. Light theme
                    page.keyboard.press("Escape")
                    expect(pop).to_have_count(0)
                    page.evaluate("document.documentElement.setAttribute('data-theme', 'light')")
                    trigger.click()
                    expect(action).to_be_visible()
                    if out_dir:
                        page.screenshot(path=str(out_dir / "workline_picker_light_group.png"), animations="disabled")

                    # 3. Click action -> popover closes, modal opens -> create NovaLab -> switches & refreshes
                    action.click()
                    expect(pop).to_have_count(0)
                    modal = page.locator("#modal")
                    expect(modal).to_be_visible()
                    expect(page.locator("#modalTitle")).to_have_text("新建或导入项目")
                    page.locator('#lineform input[name="name"]').fill("NovaLab")
                    page.locator('#lineform button[type="submit"]').click()
                    expect(modal).to_be_hidden()
                    expect(page.locator("#toast")).to_contain_text("已创建项目")
                    expect(trigger).to_contain_text("NovaLab")
                    trigger.click()
                    expect(pop.get_by_role("option", name="NovaLab")).to_be_visible()

                    # 4. Import project flow -> switches & refreshes botState.workspace.lines
                    action.click()
                    expect(modal).to_be_visible()
                    page.locator('[data-cmd="linemodaltab"][data-key="import"]').click()
                    expect(page.locator("#lineImportPanel")).to_contain_text("ImportedApp")
                    page.locator('#lineImportPanel input[type="checkbox"]').first.check()
                    page.locator('[data-cmd="importprojects"]').click()
                    expect(modal).to_be_hidden()
                    expect(page.locator("#toast")).to_contain_text("已导入 1 个项目")
                    expect(trigger).to_contain_text("ImportedApp")
                    trigger.click()
                    expect(pop.get_by_role("option", name="ImportedApp")).to_be_visible()
                    page.keyboard.press("Escape")

                    # 5. Bound sub-bot (Tiki, bound to veeco) in current scope
                    page.locator(f'#sidebar [data-cmd="botselectmember"][data-key="{tiki["id"]}"]').click()
                    expect(trigger).to_have_text("veeco")
                    trigger.click()
                    expect(pop.get_by_role("option")).to_have_count(1)
                    expect(action).to_be_visible()
                    action.click()
                    page.locator('#lineform input[name="name"]').fill("HiddenFromBound")
                    page.locator('#lineform button[type="submit"]').click()
                    expect(modal).to_be_hidden()
                    expect(page.locator("#toast")).to_contain_text("当前 Bot 仅显示绑定项目")
                    expect(trigger).to_have_text("veeco")

                    # 6. Bound sub-bot in 'all' scope -> sees HiddenFromBound, create preserves dispatchLine='veeco'
                    trigger.click()
                    pop.locator('[data-cmd="botgroupscope"][data-key="all"]').click()
                    expect(pop.get_by_role("option", name="HiddenFromBound")).to_be_visible()
                    action.click()
                    page.locator('#lineform input[name="name"]').fill("AllScopeNew")
                    page.locator('#lineform button[type="submit"]').click()
                    expect(modal).to_be_hidden()
                    expect(trigger).to_contain_text("AllScopeNew")
                    dispatch_line = page.evaluate("botState.dispatchLine")
                    assert dispatch_line == "veeco", f"Expected dispatchLine='veeco', got {dispatch_line!r}"

                    # 7. Keyboard nav: ArrowDown to action + Enter opens modal; disabled-only boundLine ArrowUp doesn't throw
                    page.locator('#sidebar [data-cmd="botselectmember"][data-key="master"]').click()
                    trigger.click()
                    expect(pop).to_be_visible()
                    opt_total = pop.get_by_role("option").count()
                    for _ in range(opt_total + 5):
                        if page.evaluate("Boolean(document.querySelector('[data-bot-line-action=\"new-project\"]')?.classList.contains('is-highlighted'))"):
                            break
                        page.keyboard.press("ArrowDown")
                    assert page.evaluate("Boolean(document.querySelector('[data-bot-line-action=\"new-project\"]')?.classList.contains('is-highlighted'))"), "Failed to highlight action via ArrowDown"
                    page.keyboard.press("Enter")
                    expect(pop).to_have_count(0)
                    expect(modal).to_be_visible()
                    page.keyboard.press("Escape")
                    expect(modal).to_be_hidden()

                    page.locator(f'#sidebar [data-cmd="botselectmember"][data-key="{ghost["id"]}"]').click()
                    expect(trigger).to_have_text("绑定项目不可用")
                    trigger.click()
                    expect(pop).to_be_visible()
                    page.keyboard.press("ArrowUp")
                    assert page.evaluate("Boolean(document.querySelector('[data-bot-line-action=\"new-project\"]')?.classList.contains('is-highlighted'))"), "ArrowUp on disabled-only list should highlight action without throwing"
                    page.keyboard.press("Escape")

                    # 8. Mobile 390x844 (with sub-bots + many lines)
                    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                    page.locator('#sidebar [data-cmd="botselectmember"][data-key="master"]').click()
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.locator('[data-cmd="botmobmore"]').click()
                    page.locator('.bot-mob-sheet [data-cmd="botmobrail"]').click()
                    trigger.click()
                    expect(action).to_be_visible()
                    mob_ok = page.evaluate("""() => {
                      const pop = document.querySelector('#apPopover[data-for-select="botV4LinePicker"]').getBoundingClientRect();
                      const act = document.querySelector('[data-bot-line-action="new-project"]').getBoundingClientRect();
                      return {
                        noHScroll: document.documentElement.scrollWidth <= window.innerWidth,
                        popInView: pop.left >= 0 && pop.right <= window.innerWidth && pop.bottom <= window.innerHeight,
                        actVisible: act.bottom <= pop.bottom + 1 && act.height >= 28,
                      };
                    }""")
                    assert all(mob_ok.values()), mob_ok
                    if out_dir:
                        page.screenshot(path=str(out_dir / "workline_picker_mobile_390x844.png"), animations="disabled")
                    page.keyboard.press("Escape")

                    # 9. Solo master bot + English locale
                    with store.tx() as db:
                        db.execute("UPDATE bot_group_members SET archived=1 WHERE is_master=0")
                        db.execute("INSERT OR REPLACE INTO meta VALUES('ui:prefs', ?)", (json.dumps({"locale": "en"}),))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.evaluate("() => { localStorage.clear(); }")
                    page.reload(wait_until="networkidle")
                    page.wait_for_selector(".bot-v4-shell", timeout=10000)
                    page.wait_for_function("() => Array.isArray(botState.workspace?.bot_group?.members) && botState.workspace.bot_group.members.length === 1", timeout=5000)
                    page.evaluate("document.documentElement.setAttribute('data-theme', 'dark')")
                    trigger.click()
                    expect(pop).to_be_visible()
                    expect(scope_foot).to_have_count(0)
                    expect(action).to_be_visible()
                    expect(action).to_have_text("New or import project")
                    if out_dir:
                        page.screenshot(path=str(out_dir / "workline_picker_dark_solo_en.png"), animations="disabled")
                    ctx.close()

                    # 10. Scoped colleague session hides action
                    ctx_scoped = browser.new_context(viewport={"width": 1440, "height": 900})
                    ctx_scoped.add_cookies([{"name": cname, "value": scoped_tok, "domain": "127.0.0.1", "path": "/"}])
                    p_sc = ctx_scoped.new_page()
                    p_sc.goto(f"{base}/#bot", wait_until="networkidle")
                    p_sc.wait_for_selector('[data-picker-trigger="botV4LinePicker"]', timeout=10000)
                    p_sc.locator('[data-picker-trigger="botV4LinePicker"]').click()
                    sc_pop = p_sc.locator('#apPopover[data-for-select="botV4LinePicker"]')
                    expect(sc_pop).to_be_visible()
                    expect(sc_pop.locator('[data-bot-line-action="new-project"]')).to_have_count(0)
                    ctx_scoped.close()

                    browser.close()
                assert not errors, f"Unexpected browser errors: {errors}"
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default="")
    args = ap.parse_args()
    run_verify(Path(args.out_dir) if args.out_dir else None)
    print("VERIFY_BOT_LINE_PICKER_NEW_PROJECT_UI_OK")
