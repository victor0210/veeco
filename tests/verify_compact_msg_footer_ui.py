"""Playwright E2E & visual geometry verification for compact message action bar & inline metadata."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now, uid


def main() -> None:
    out_dir = Path(os.environ.get("APLIOT_COMPACT_FOOTER_SHOTS", "/tmp/veeco-compact-footer-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ), sync_playwright() as p:
        st = Store(tmp)
        with st.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding:done','1')")
            tid = create_candidate(db, {
                "line": "personal",
                "title": "hello",
                "body": "hello",
                "flow": "quick",
                "agent": "codex",
            })
            confirm(db, [{"id": tid, "version": 1}])
            j0 = claim(db, {"codex"})
            finish(db, j0, {"output": "你好，我准备好了。你想在 apliot 里做什么？"})

            th_id = uid()
            ts_now = now()
            db.execute(
                "INSERT INTO agent_threads(id,line,title,model,created,updated) VALUES(?,?,?,?,?,?)",
                (th_id, "personal", "hello", "deepseek-chat", ts_now - 30, ts_now),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), th_id, "user", "hello", "user", "", "[]", "[]", ts_now - 10),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), th_id, "assistant", "你好，我准备好了。你想在 apliot 里做什么？", "deepseek", "deepseek-chat", "[]", "[]", ts_now),
            )
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 820}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on("console", lambda msg: errors.append(f"console-err: {msg.text}") if msg.type == "error" or "Content Security Policy" in msg.text else None)
            page.goto(base_url + "/#pair=desk-code")
            page.locator("#officeCanvas, .agent-workspace").first.wait_for()

            page.evaluate("""async (tid) => {
              document.documentElement.setAttribute('data-theme', 'dark');
              localStorage.setItem('apliot.theme.v1', 'dark');
              localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
              await refresh();
              await openSession('task', tid);
            }""", tid)
            page.locator(".session-workspace .session-msg-actions").wait_for()
            page.wait_for_timeout(180)
            page.screenshot(path=str(out_dir / "01_dark_session.png"))

            m_dark = page.evaluate("""() => {
              const ws = document.querySelector('.session-workspace');
              const stream = ws.querySelector('.session-stream').getBoundingClientRect();
              const comp = ws.querySelector('.session-composer-box').getBoundingClientRect();
              const body = ws.querySelector('.theater-msg-body').getBoundingClientRect();
              const footer = ws.querySelector('.session-answer-footer').getBoundingClientRect();
              const btns = [...ws.querySelectorAll('.session-msg-actions .icon-btn')];
              const b0 = btns[0].getBoundingClientRect();
              const b1 = btns[1].getBoundingClientRect();
              const bLast = btns[btns.length - 1].getBoundingClientRect();
              const ico0 = btns[0].querySelector('.icon').getBoundingClientRect();
              const meta = ws.querySelector('.cf-trace-line.is-inline-meta').getBoundingClientRect();
              const vIco = ws.querySelector('.cf-trace-line.is-inline-meta .vendor-ico-img, .cf-trace-line.is-inline-meta .icon')?.getBoundingClientRect();
              const visibleSelects = [...document.querySelectorAll('select')].filter(el => {
                const cs = getComputedStyle(el);
                const r = el.getBoundingClientRect();
                return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2 && !el.classList.contains('sr-only');
              });
              return {
                diffL: Math.abs(stream.left - comp.left),
                diffR: Math.abs(stream.right - comp.right),
                iconLeftAlignDiff: Math.abs(ico0.left - body.left),
                vertGapFooter: footer.top - body.bottom,
                btnW: b0.width,
                btnH: b0.height,
                btnGap: b1.left - b0.right,
                icoW: ico0.width,
                actsToMetaGap: meta.left - bLast.right,
                vendorIcoW: vIco ? vIco.width : 0,
                bareSelects: visibleSelects.length,
              };
            }""")
            assert m_dark["diffL"] <= 1.5 and m_dark["diffR"] <= 1.5, m_dark
            assert m_dark["iconLeftAlignDiff"] <= 1.5, m_dark
            assert 21 <= m_dark["btnW"] <= 23 and 21 <= m_dark["btnH"] <= 23, m_dark
            assert 0 <= m_dark["btnGap"] <= 1, m_dark
            assert 12.5 <= m_dark["icoW"] <= 13.5, m_dark
            assert 3 <= m_dark["actsToMetaGap"] <= 5.5, m_dark
            assert 10.5 <= m_dark["vendorIcoW"] <= 12, m_dark
            assert 3 <= m_dark["vertGapFooter"] <= 9, m_dark
            assert m_dark["bareSelects"] == 0, m_dark

            # Verify <=3 primary actions outside + "..." overflow popover containing secondary actions
            inline_cmds = page.evaluate("""() => {
              return [...document.querySelectorAll('.session-workspace .session-msg-actions .icon-btn')].map(b => b.dataset.cmd);
            }""")
            assert inline_cmds == ["copy", "quoteturn", "feedback", "msgmoremenu"], inline_cmds

            more_btn = page.locator('.session-workspace .session-msg-actions [data-cmd="msgmoremenu"]')
            more_btn.click()
            page.locator('#apMsgActionsMenu').wait_for(state="visible")
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "02_dark_msg_more_menu.png"))
            menu_info = page.evaluate("""() => {
              const m = document.getElementById('apMsgActionsMenu');
              const r = m.getBoundingClientRect();
              const cmds = [...m.querySelectorAll('[data-cmd]')].map(b => b.dataset.cmd);
              const trigger = document.querySelector('.session-workspace .session-msg-actions [data-cmd="msgmoremenu"]');
              return {
                cmds,
                expanded: trigger?.getAttribute('aria-expanded'),
                active: trigger?.classList.contains('is-active'),
                inBounds: r.left >= 0 && r.top >= 0 && r.right <= window.innerWidth && r.bottom <= window.innerHeight,
              };
            }""")
            assert menu_info["cmds"] == ["forkturn", "download", "uploadartifact", "schedfromsession"], menu_info
            assert menu_info["expanded"] == "true" and menu_info["active"] is True, menu_info
            assert menu_info["inBounds"] is True, menu_info
            page.keyboard.press("Escape")
            page.wait_for_timeout(80)
            assert page.locator('#apMsgActionsMenu').count() == 0

            # Verify direct outside feedback action opens modal even after closing another modal
            page.locator('.session-workspace .session-msg-actions [data-cmd="feedback"]').click()
            page.locator('dialog[open] #feedbackform').wait_for(state="visible")
            page.keyboard.press("Escape")
            page.wait_for_timeout(80)

            # Verify clicking an item inside overflow menu executes and closes menu
            more_btn.click()
            page.locator('#apMsgActionsMenu [data-cmd="schedfromsession"]').click()
            page.wait_for_timeout(180)
            assert page.locator('#apMsgActionsMenu').count() == 0
            if page.locator('dialog[open]').count() > 0:
                page.keyboard.press("Escape")
                page.wait_for_timeout(80)
            # Re-open task session if schedfromsession navigated to schedules page
            page.evaluate("async (tid) => { await openSession('task', tid); }", tid)
            page.locator(".session-workspace .session-msg-actions").wait_for()

            page.locator('[data-picker-trigger="sessionFollowupAgent"]').click()
            page.locator('#apPopover').wait_for(state="visible")
            page.screenshot(path=str(out_dir / "02b_dark_popover.png"))
            page.keyboard.press("Escape")

            page.evaluate("""() => {
              document.documentElement.setAttribute('data-theme', 'light');
              localStorage.setItem('apliot.theme.v1', 'light');
              localStorage.setItem('apliot.bubbleSkin.v1', 'auto');
              render();
            }""")
            page.wait_for_timeout(150)
            page.screenshot(path=str(out_dir / "03_light_session.png"))
            page.locator('.session-workspace .session-msg-actions [data-cmd="msgmoremenu"]').click()
            page.locator('#apMsgActionsMenu').wait_for(state="visible")
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "03b_light_msg_more_menu.png"))
            page.keyboard.press("Escape")
            assert page.locator('#apMsgActionsMenu').count() == 0

            mob = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
            mob.on("pageerror", lambda err: errors.append(f"mob-pageerror: {err}"))
            mob.goto(base_url + "/#pair=mob-code")
            mob.wait_for_timeout(300)
            mob.evaluate("""async (tid) => {
              await refresh();
              await openSession('task', tid);
            }""", tid)
            mob.locator(".session-workspace .session-msg-actions").wait_for()
            mob.wait_for_timeout(180)
            mob.screenshot(path=str(out_dir / "04_mobile_session.png"))
            mob.locator('.session-workspace .session-msg-actions [data-cmd="msgmoremenu"]').click()
            mob.locator('#apMsgActionsMenu').wait_for(state="visible")
            mob.wait_for_timeout(120)
            mob.screenshot(path=str(out_dir / "04b_mobile_msg_more_menu.png"))
            m_mob_menu = mob.evaluate("""() => {
              const r = document.getElementById('apMsgActionsMenu').getBoundingClientRect();
              return { inBounds: r.left >= 0 && r.right <= window.innerWidth && r.top >= 0 && r.bottom <= window.innerHeight };
            }""")
            assert m_mob_menu["inBounds"] is True, m_mob_menu
            mob.keyboard.press("Escape")
            m_mob = mob.evaluate("""() => {
              const f = document.querySelector('.session-answer-footer')?.getBoundingClientRect();
              return {
                sw: document.documentElement.scrollWidth,
                iw: window.innerWidth,
                btnW: document.querySelector('.session-msg-actions .icon-btn')?.getBoundingClientRect().width || 0,
                footerH: f ? f.height : 0,
              };
            }""")
            assert m_mob["sw"] <= m_mob["iw"], m_mob
            assert 23 <= m_mob["btnW"] <= 25, m_mob
            assert m_mob["footerH"] <= 30, m_mob
            assert not errors, errors
            print("OK verify_compact_msg_footer_ui passed")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
