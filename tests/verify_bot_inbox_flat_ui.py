"""Playwright E2E & visual verification for flat Inbox digest layout + bottom muted section."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers, secretary_store as ss
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("VEECO_INBOX_UI_SHOTS", "/tmp/veeco-inbox-flat-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _seed_base(store: Store, *, include_digest: bool = True, include_muted: bool = False) -> None:
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('demo', 'Demo 业务')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("inbox-ui"), now() + 1800))
        ss.upsert_matter(
            db,
            line="personal",
            bucket="todo",
            sub_bucket="decision",
            title="主视图待拍板事项",
            one_line_meta="待拍板",
            priority_score=90,
        )
        if include_digest:
            for idx, (title, meta) in enumerate([
                ("RequestHeaders...", "232条"),
                ("邮箱助手 异常 报错告警", "12条"),
                ("漆鑫 · 发来文件：Demo-Live-语言清单.md", "5条"),
                ("接口异常，状态码405", "23h"),
            ]):
                ss.upsert_matter(
                    db,
                    line="personal",
                    bucket="info",
                    sub_bucket="digest",
                    title=title,
                    one_line_meta=meta,
                    priority_score=40 - idx,
                )
        if include_muted:
            ss.upsert_matter(
                db,
                line="demo",
                bucket="info",
                sub_bucket="muted",
                title="已静默：日常构建成功通知（18条）",
                one_line_meta="已静默",
                priority_score=10,
            )
            ss.upsert_matter(
                db,
                line="personal",
                bucket="info",
                sub_bucket="muted",
                title="已静默：常规监控巡检日志（9条）",
                one_line_meta="已静默",
                priority_score=8,
            )


def _run_case(browser, name: str, *, include_digest: bool = True, include_muted: bool, theme: str = "dark", viewport: dict | None = None) -> None:
    with tempfile.TemporaryDirectory(prefix=f"veeco-inbox-{name}-") as td, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(td, "skills-home"),
        },
    ), patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
        store = Store(Path(td))
        _seed_base(store, include_digest=include_digest, include_muted=include_muted)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            vp = viewport or {"width": 1360, "height": 840}
            ctx = browser.new_context(viewport=vp, device_scale_factor=2)
            page = ctx.new_page()
            try:
                page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                page.evaluate("""async () => {
                  await fetch('/api/pair', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ code: 'inbox-ui', device: 'inbox-pw' })
                  });
                }""")
                page.evaluate(f"() => {{ localStorage.setItem('apliot_theme', '{theme}'); document.documentElement.dataset.theme = '{theme}'; }}")
                page.reload(wait_until="networkidle")
                page.evaluate(f"() => {{ document.documentElement.dataset.theme = '{theme}'; }}")
                if vp["width"] <= 500:
                    page.locator('[data-cmd="mopendrawer"]').first.click()
                    page.locator('.mc-drawer-nav-item[data-cmd="page"][data-key="bot"]').first.click()
                else:
                    page.locator('.sb-bot-pin, [data-cmd="page"][data-key="bot"]').first.click()
                page.wait_for_selector('.bot-v4-shell', timeout=8000)

                if vp["width"] <= 500:
                    mob_btn = page.locator('.bot-mob-rail-btn').first
                    mob_btn.wait_for(state="visible", timeout=5000)
                    mob_btn.click()
                    page.wait_for_selector('#botTaskPanel.is-mobile-open', timeout=5000)

                page.locator('.bot-v4-inbox-btn').click()
                page.wait_for_selector('.bot-v4-inbox-bar', timeout=8000)
                page.wait_for_function("() => botState.tab === 'info' && botState.workspace?.tab === 'info' && !_botWsPromise", timeout=8000)
                page.wait_for_timeout(200)

                audit = page.evaluate("""() => {
                    const grps = Array.from(document.querySelectorAll('#botTaskPanel .bot-v4-grp[data-bot-key^="grp:"]')).map(el => ({
                        key: el.dataset.botKey,
                        headless: el.classList.contains('is-headless'),
                        mutedGrp: el.classList.contains('is-muted-grp'),
                        hasHead: Boolean(el.querySelector('.bot-v4-grp-head')),
                        headText: (el.querySelector('.bot-v4-grp-lbl')?.innerText || '').trim(),
                        borderTopWidth: parseFloat(getComputedStyle(el).borderTopWidth || '0'),
                        rows: el.querySelectorAll('.bot-matter-row').length,
                    }));
                    return {
                        grps,
                        inboxCount: (document.querySelector('.bot-v4-inbox-bar .bot-v4-mode-cnt')?.innerText || '').trim(),
                        overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                        bareSelects: Array.from(document.querySelectorAll('select')).filter(s => {
                            if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
                            const r = s.getBoundingClientRect();
                            return r.width > 2 && r.height > 2;
                        }).length,
                    };
                }""")
                assert audit["overflow"] <= 1, f"{name}: horizontal overflow {audit}"
                assert audit["bareSelects"] == 0, f"{name}: bare select found {audit}"

                grps = audit["grps"]
                if include_digest and include_muted:
                    assert [g["key"] for g in grps] == ["grp:digest", "grp:muted"], f"{name}: wrong group order {grps}"
                    assert grps[0]["headless"] and not grps[0]["hasHead"] and grps[0]["rows"] == 4, f"{name}: digest must be headless flat {grps[0]}"
                    assert grps[1]["mutedGrp"] and grps[1]["hasHead"] and "已静默过滤" in grps[1]["headText"] and grps[1]["rows"] == 2, f"{name}: muted must stay separated at bottom {grps[1]}"
                    assert grps[1]["borderTopWidth"] >= 1.0, f"{name}: muted below digest should show top divider {grps[1]}"
                    assert audit["inboxCount"] == "6", f"{name}: expected inbox count 6, got {audit['inboxCount']}"

                    # Programmatic collapse on digest must remain a no-op; muted collapse works
                    page.evaluate("() => { botState.collapsedGroups.digest = true; render(); }")
                    page.wait_for_timeout(120)
                    assert page.locator('[data-bot-key="grp:digest"] .bot-matter-row').count() == 4, f"{name}: digest must never collapse"
                    page.locator('[data-bot-key="grp:muted"] .bot-v4-grp-lbl').click()
                    page.wait_for_timeout(120)
                    assert page.locator('[data-bot-key="grp:muted"] .bot-matter-row').count() == 0, f"{name}: muted should collapse on click"
                    page.locator('[data-bot-key="grp:muted"] .bot-v4-grp-lbl').click()
                    page.wait_for_timeout(120)
                    assert page.locator('[data-bot-key="grp:muted"] .bot-matter-row').count() == 2, f"{name}: muted should expand back"
                elif include_digest:
                    assert [g["key"] for g in grps] == ["grp:digest"], f"{name}: expected only digest {grps}"
                    assert grps[0]["headless"] and not grps[0]["hasHead"] and grps[0]["rows"] == 4, f"{name}: digest-only must be flat headless {grps[0]}"
                    assert audit["inboxCount"] == "4", f"{name}: expected inbox count 4, got {audit['inboxCount']}"
                elif include_muted:
                    assert [g["key"] for g in grps] == ["grp:muted"], f"{name}: expected only muted {grps}"
                    assert grps[0]["mutedGrp"] and grps[0]["hasHead"] and "已静默过滤" in grps[0]["headText"] and grps[0]["rows"] == 2, f"{name}: muted-only must keep header {grps[0]}"
                    assert grps[0]["borderTopWidth"] == 0.0, f"{name}: muted as first child should have no redundant top border {grps[0]}"
                    assert audit["inboxCount"] == "2", f"{name}: expected inbox count 2, got {audit['inboxCount']}"

                page.screenshot(path=str(OUT_DIR / f"{name}.png"))
            finally:
                ctx.close()
        finally:
            srv.shutdown()
            srv.server_close()


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            _run_case(browser, "01-inbox-digest-only-dark", include_digest=True, include_muted=False, theme="dark")
            _run_case(browser, "02-inbox-digest-and-muted-dark", include_digest=True, include_muted=True, theme="dark")
            _run_case(browser, "03-inbox-digest-and-muted-light", include_digest=True, include_muted=True, theme="light")
            _run_case(browser, "04-inbox-muted-only-dark", include_digest=False, include_muted=True, theme="dark")
            _run_case(browser, "05-inbox-digest-and-muted-mobile", include_digest=True, include_muted=True, theme="dark", viewport={"width": 390, "height": 844})
        finally:
            browser.close()
    print("OK: inbox flat digest + bottom muted verification passed")


if __name__ == "__main__":
    main()
