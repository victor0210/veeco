"""Playwright E2E & visual verification for Bot matter action buttons redesign and ignore / ignore-with-note workflow."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import providers, secretary_prep
from workbench.server import handler
from workbench.store import Store, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
    }):
        store = Store(folder)
        stamp = now()
        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-ignore-ui"), stamp + 900))

            # Seed multi-message DM thread matching the real Feishu matter layout
            msgs = [
                ("fp_demo_1", "你分支合并了没呦？", stamp - 3600),
                ("fp_demo_2", "我想改吧改吧怕整出冲突来", stamp - 3540),
                ("fp_demo_3", "那就等他先再跑跑", stamp - 3480),
                ("fp_demo_4", "主要是这样好对齐", stamp - 3420),
                ("fp_demo_5", "你说的垂类优化是指的啥垂类", stamp - 300),
            ]
            for idx, (fid, txt, ts) in enumerate(msgs):
                db.execute(
                    """INSERT INTO feishu_proxy_items(
                        id, chat_id, chat_name, chat_type, target_line_id, item_kind, status,
                        summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (
                        fid,
                        "oc_dm_zhou",
                        "周夕航",
                        "p2p",
                        "personal",
                        "reply_draft" if idx == len(msgs) - 1 else "context_note",
                        "pending",
                        txt,
                        "收到，我看下具体情况后回复你。" if idx == len(msgs) - 1 else "",
                        txt,
                        '{"priority":"normal","key_points":["你说的垂类优化是指的啥垂类"]}',
                        "[]",
                        ts,
                        ts,
                    ),
                )
            # Second DM so ignoring one cleanly advances to the next
            db.execute(
                """INSERT INTO feishu_proxy_items(
                    id, chat_id, chat_name, chat_type, target_line_id, item_kind, status,
                    summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "fp_demo_6",
                    "oc_dm_nancy",
                    "Nancy",
                    "p2p",
                    "personal",
                    "reply_draft",
                    "pending",
                    "我这边应该OK，看看有几个页面可以先上dev测一下",
                    "好的，我这边同步核对下页面清单。",
                    "我这边应该OK，看看有几个页面可以先上dev测一下",
                    '{"priority":"normal"}',
                    "[]",
                    stamp - 200,
                    stamp - 200,
                ),
            )
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                console_errors: list[str] = []

                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "bot-ignore-ui", "device": "verify-ignore"})
                assert resp.ok, resp.status
                page.on("pageerror", lambda err: console_errors.append(str(err)))
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")

                # Click first Feishu matter (周夕航)
                zhou_row = page.locator(".bot-matter-row", has_text="周夕航").first
                expect(zhou_row).to_be_visible()
                zhou_row.click()
                page.wait_for_function("() => botState.rightMode === 'matter' && Boolean(botState.activeDetail?.matter)")

                # Verify 3-tier redesigned action buttons & icons & hairline divider
                act_row = page.locator(".bot-action-row").first
                expect(act_row).to_be_visible()
                expect(act_row.locator('.bot-act-btn.is-primary[data-action="send_feishu"]')).to_have_text("发送回复")
                expect(act_row.locator('.bot-act-btn.is-secondary[data-action="assign_research"]')).to_have_text("转任务跟进")
                expect(act_row.locator('.bot-act-btn.is-secondary[data-action="mark_done"]')).to_have_text("已完成")
                expect(act_row.locator('.bot-act-sep')).to_have_count(1)
                expect(act_row.locator('.bot-act-btn.is-ghost[data-action="snooze"]')).to_have_text("挂起")
                expect(act_row.locator('.bot-act-btn.is-ghost[data-action="ignore"]')).to_have_text("忽略")
                expect(act_row.locator('.bot-act-btn.is-ghost[data-cmd="botignorenoteopen"]')).to_have_text("备注忽略")

                # Verify ghost buttons are borderless (transparent border) and primary height is 28px
                styles = page.evaluate("""() => {
                    const row = document.querySelector('.bot-action-row');
                    const prim = row.querySelector('.bot-act-btn.is-primary');
                    const ghost = row.querySelector('.bot-act-btn.is-ghost[data-action="ignore"]');
                    return {
                        primH: Math.round(prim.getBoundingClientRect().height),
                        ghostBg: getComputedStyle(ghost).backgroundColor,
                        ghostBorder: getComputedStyle(ghost).borderTopColor,
                    };
                }""")
                assert styles["primH"] == 28, f"Expected 28px compact action button, got {styles}"
                assert styles["ghostBg"] in ("rgba(0, 0, 0, 0)", "transparent"), styles
                assert styles["ghostBorder"] in ("rgba(0, 0, 0, 0)", "transparent"), styles

                if out_dir:
                    page.screenshot(path=str(out_dir / "01_dark_actions.png"))

                # Open inline ignore-with-note bar
                act_row.locator('[data-cmd="botignorenoteopen"]').click()
                note_bar = page.locator(".bot-ignore-note-bar")
                expect(note_bar).to_be_visible()
                inp = page.locator("#botIgnoreNoteInput")
                expect(inp).to_be_visible()

                # Verify Clean Focus Contract (zero outline / box-shadow on focused input)
                inp.focus()
                focus_styles = page.evaluate("""() => {
                    const el = document.getElementById('botIgnoreNoteInput');
                    const cs = getComputedStyle(el);
                    return { outlineStyle: cs.outlineStyle, boxShadow: cs.boxShadow };
                }""")
                assert focus_styles["outlineStyle"] == "none", focus_styles
                assert focus_styles["boxShadow"] == "none", focus_styles

                # Click preset chip '已转他人处理' and append details
                note_bar.locator('.bot-ignore-chip', has_text="已转他人处理").click()
                expect(inp).to_have_value("已转他人处理")
                inp.fill("已转他人处理：已在飞书里交给小王跟进")

                if out_dir:
                    page.screenshot(path=str(out_dir / "02_dark_ignore_note_open.png"))

                # Also capture light theme screenshot before submitting
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); }")
                page.wait_for_timeout(120)
                if out_dir:
                    page.screenshot(path=str(out_dir / "03_light_ignore_note_open.png"))

                # Switch back to dark & submit ignore with note
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); }")
                page.wait_for_timeout(80)
                note_bar.locator('[data-cmd="botignorenotesubmit"]').click()

                # Advances to next active matter (Nancy) and Zhou moves to «已完成» with «已忽略» tag
                page.wait_for_function("() => (botState.workspace?.matters || []).length === 1")
                expect(page.locator(".bot-matter-row", has_text="Nancy").first).to_be_visible()

                # Inspect «已完成» (expanded by default) and archived ignored item with note banner + restore button
                comp_toggle = page.locator('[data-cmd="bottogglecompleted"]')
                expect(comp_toggle).to_be_visible()
                if comp_toggle.get_attribute("aria-expanded") != "true":
                    comp_toggle.click()
                arch_zhou = page.locator('.bot-matter-row.is-completed-row', has_text="周夕航").first
                expect(arch_zhou).to_be_visible()
                expect(arch_zhou.locator('.bot-verify-tag')).to_have_count(0)
                expect(arch_zhou.locator('.bot-matter-main')).to_have_attribute("data-tip-status", "已忽略")
                arch_zhou.click()
                page.wait_for_function("() => botState.activeDetail?.matter?.bucket === 'archived'")
                expect(page.locator('#appTitlebar .bot-verify-tag.is-ignored')).to_have_text("已忽略")
                banner = page.locator(".bot-dismiss-banner")
                expect(banner).to_be_visible()
                expect(banner).to_contain_text("已转他人处理：已在飞书里交给小王跟进")
                # Ensure switching from Nancy to archived Zhou does not leak stale text nodes during DOM patch
                brief_text = page.locator(".bot-msg-body").first.inner_text()
                assert "页面清单" not in brief_text, f"Stale text leaked across matters: {brief_text!r}"
                # Verify per-matter data-bot-key isolation & _botPatchElInPlace text/element transition matrix
                patch_ok = page.evaluate("""() => {
                    const msgEl = document.querySelector('.bot-chat-msg[data-bot-key^="msg:"]');
                    const actEl = document.querySelector('.bot-action-row[data-bot-key^="act-row:"]');
                    if (!msgEl || !actEl) return { ok: false, reason: 'missing data-bot-key on msg or act-row' };
                    const cases = [
                      ['<p>纯文本段落</p>', '<p><strong>Nancy</strong>：混合图文节点</p>', 'Nancy：混合图文节点'],
                      ['<p><strong>Nancy</strong>：混合图文节点</p>', '<p>纯文本段落</p>', '纯文本段落'],
                      ['<p><strong>Nancy</strong>：页面清单</p>', '<p><strong>周夕航</strong>：垂类优化</p>', '周夕航：垂类优化'],
                      ['<div><p>第一段</p></div>', '<div><p><strong>第二段</strong>补充</p></div>', '第二段补充'],
                    ];
                    for (const [fromHtml, toHtml, expectedText] of cases) {
                      const a = document.createElement('div');
                      const b = document.createElement('div');
                      a.innerHTML = fromHtml;
                      b.innerHTML = toHtml;
                      _botPatchElInPlace(a.firstElementChild, b.firstElementChild, { quietPoll: false, composerPreserved: false, graphDirty: false });
                      const got = (a.firstElementChild.textContent || '').trim();
                      if (got !== expectedText) {
                        return { ok: false, reason: `mismatch: ${fromHtml} -> ${toHtml}, got=${got}` };
                      }
                    }
                    return { ok: true, msgKey: msgEl.dataset.botKey, actKey: actEl.dataset.botKey };
                }""")
                assert patch_ok.get("ok"), f"DOM patch regression failed: {patch_ok}"
                restore_btn = page.locator('[data-cmd="botmatteract"][data-action="restore_matter"]')
                expect(restore_btn).to_have_text("恢复待处理")

                if out_dir:
                    page.screenshot(path=str(out_dir / "04_dark_archived_ignored_note.png"))

                # Test 1-click restore back to 待处理
                restore_btn.click()
                page.wait_for_function("() => botState.activeDetail?.matter?.bucket === 'todo'")
                expect(page.locator(".bot-dismiss-banner")).to_have_count(0)
                expect(page.locator('.bot-act-btn[data-action="mark_done"]')).to_be_visible()
                expect(page.locator('.bot-act-btn[data-action="ignore"]')).to_be_visible()

                # Test independent 1-click «已完成» (distinct from «已忽略») and verify green done tag + banner + restore
                page.locator('.bot-act-btn[data-action="mark_done"]').click()
                page.wait_for_function("() => (botState.workspace?.matters || []).length === 1")
                arch_done_zhou = page.locator('.bot-matter-row.is-completed-row', has_text="周夕航").first
                expect(arch_done_zhou).to_be_visible()
                expect(arch_done_zhou.locator('.bot-verify-tag')).to_have_count(0)
                expect(arch_done_zhou.locator('.bot-matter-main')).to_have_attribute("data-tip-status", "已完成")
                arch_done_zhou.click()
                page.wait_for_function("() => botState.activeDetail?.matter?.verify_source === 'manual_done'")
                expect(page.locator('#appTitlebar .bot-verify-tag.is-done')).to_have_text("已完成")
                done_banner = page.locator(".bot-dismiss-banner.is-done")
                expect(done_banner).to_be_visible()
                expect(done_banner).to_contain_text("已标记完成")
                expect(page.locator('[data-cmd="botmatteract"][data-action="restore_matter"]')).to_have_text("恢复待处理")
                if out_dir:
                    page.screenshot(path=str(out_dir / "04b_dark_archived_mark_done.png"))

                # Restore back to 待处理, then test direct 1-click ignore (without note)
                page.locator('[data-cmd="botmatteract"][data-action="restore_matter"]').click()
                page.wait_for_function("() => botState.activeDetail?.matter?.bucket === 'todo'")
                page.locator('.bot-act-btn[data-action="ignore"]').click()
                page.wait_for_function("() => (botState.workspace?.matters || []).length === 1")

                # Mobile narrow viewport check (390x844, zero horizontal overflow)
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(150)
                page.locator('[data-cmd="botignorenoteopen"]').click()
                expect(page.locator(".bot-ignore-note-bar")).to_be_visible()
                overflow = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
                assert overflow <= 1, f"Mobile horizontal overflow: {overflow}px"
                if out_dir:
                    page.screenshot(path=str(out_dir / "05_mobile_390_ignore_note.png"))

                # Zero console/page errors & zero non-empty inline styles inside our new widgets
                inline_cnt = page.evaluate("""() => {
                    return Array.from(document.querySelectorAll('.bot-action-row [style], .bot-ignore-note-bar [style], .bot-dismiss-banner [style]'))
                      .filter(el => (el.getAttribute('style') || '').trim().length > 0).length;
                }""")
                assert inline_cnt == 0, f"Found {inline_cnt} inline style attributes in Bot action widgets"
                assert not console_errors, f"Console/page errors: {console_errors}"

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    run_verify(out)
    print("verify_bot_ignore_and_actions_ui OK")
