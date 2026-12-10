"""Playwright E2E & visual verification for Veeco ⌘K full chat-history search."""
from __future__ import annotations

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import agent_core, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now, pack, set_archived


def _assert_jump_invariants(page) -> None:
    bare_selects = page.evaluate(
        """() => Array.from(document.querySelectorAll('#modal select')).filter(s => {
          if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
          const cs = getComputedStyle(s);
          const r = s.getBoundingClientRect();
          return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
        }).length"""
    )
    assert bare_selects == 0, f"Found bare <select> inside #modal: {bare_selects}"
    inline_styles = page.evaluate(
        """() => Array.from(document.querySelectorAll('#modal [style]')).length"""
    )
    assert inline_styles == 0, f"Found inline style attributes inside #modal: {inline_styles}"
    overflow = page.evaluate(
        """() => {
          const dlg = document.querySelector('dialog#modal.dialog-jump');
          const list = document.getElementById('jumpResults');
          if (!dlg) return null;
          return {
            dlgOverflow: dlg.scrollWidth > dlg.clientWidth + 2,
            listOverflow: list ? (list.scrollWidth > list.clientWidth + 2) : false,
          };
        }"""
    )
    assert overflow and not overflow["dlgOverflow"] and not overflow["listOverflow"], overflow


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_CHAT_SEARCH_SHOTS", "/tmp/veeco-chat-search-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
        },
    ):
        store = Store(Path(tmp))
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('rnd', '研发团队')")

                ts0 = now() - 3600
                # 1. Ordinary agent_thread (no track) with 6 messages so #chatScroll scrolls
                th = agent_core.create_thread(db, line="personal", title="Webhook 签名异常排查", store_root=store.root)
                thread_id = th["id"]
                target_msg_id = "msg_target_u1"
                msgs_seed = [
                    (target_msg_id, "user", "第1条历史提问：请排查 Webhook_Signature_Mismatch 签名失败问题，怀疑 HMAC 校验编码不对。", ts0),
                    ("msg_a1", "assistant", "已初步定位到 HMAC-SHA256 验签时使用了未去换行的原始密钥。\n\n" + "\n".join(f"- 排查步骤 {i}: 检查请求头与签名串规范化逻辑" for i in range(1, 10)), ts0 + 20),
                    ("msg_u2", "user", "把修复后的中间件代码也顺便贴一份，方便我核对。", ts0 + 60),
                    ("msg_a2", "assistant", "好的，以下是更新后的验签中间件要点：\n\n" + "\n".join(f"第 {i} 点：确保原始请求体 bytes 在 JSON 解析前先完成摘要比对。" for i in range(1, 12)), ts0 + 90),
                    ("msg_u3", "user", "测试环境验证通过了吗？", ts0 + 140),
                    ("msg_a3", "assistant", "测试环境已连续通过 20 组签名回归，均返回 200 OK。", ts0 + 160),
                ]
                for mid, role, content, mts in msgs_seed:
                    db.execute(
                        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                        (mid, thread_id, role, content, "deepseek", "deepseek-chat", "[]", "[]", mts),
                    )
                db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (ts0 + 160, thread_id))

                # 2. Multi-turn task where Round 1 has a buried keyword absent from Round 2 and title
                task_id = create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="容器镜像构建优化",
                        body="第2轮追问：把最终镜像体积压到 150MB 以下并确认健康检查",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=task_id, version=1)])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts0 + 500, task_id))
                long_pad = "\n".join(f"- 优化条目 {i}: 清理构建缓存与多余编译工具链" for i in range(1, 18))
                for k_ev, b_ev, ts_ev in (
                    ("turn_user", pack({"round": 1, "prompt": "第1轮提问：排查 Alpine_Mirror_Key 内网代理下载超时原因", "at": ts0 + 200}), ts0 + 200),
                    ("turn_assistant", pack({"round": 1, "text": "已检查 Alpine_Mirror_Key 指向的内网镜像源。\n\n" + long_pad, "at": ts0 + 240}), ts0 + 240),
                    ("turn_user", pack({"round": 2, "prompt": "第2轮追问：把最终镜像体积压到 150MB 以下并确认健康检查", "at": ts0 + 400}), ts0 + 400),
                    ("material", "用户补充要求：Supplement_Evidence_Token 必须包含多架构 manifest 验证结果。", ts0 + 450),
                    ("turn_assistant", pack({"round": 2, "text": "已完成多阶段构建优化，镜像体积 136MB。\n\n" + long_pad, "at": ts0 + 500}), ts0 + 500),
                ):
                    db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)", (task_id, k_ev, b_ev, ts_ev))
                db.execute(
                    "INSERT OR REPLACE INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                    (task_id, "已完成多阶段构建优化，镜像体积 136MB。\n\n" + long_pad, "h_task", ts0 + 500),
                )

                # 3. Archived task in another org line ('rnd')
                rnd_tid = create_candidate(
                    db,
                    dict(
                        line="rnd",
                        title="跨线归档灰度复盘",
                        body="核查 CrossLine_Archived_Token 跨项目灰度开关行为",
                        flow="quick",
                        agent="codex",
                        reviewer="codex",
                    ),
                )
                confirm(db, [dict(id=rnd_tid, version=1)])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (ts0 + 600, rnd_tid))
                db.execute(
                    "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                    (rnd_tid, "turn_assistant", pack({"round": 1, "text": "已确认 CrossLine_Archived_Token 开关按组织线隔离生效。", "at": ts0 + 600}), ts0 + 600),
                )
                set_archived(db, "task", rnd_tid, True)

                # 4. Pending candidate in personal
                create_candidate(
                    db,
                    dict(
                        line="personal",
                        title="待确认预算审批",
                        body="包含 Pending_Candidate_Token 待确认材料说明",
                        flow="brief",
                        agent="codex",
                        reviewer="codex",
                    ),
                )

                # 5. Realistic multi-hit & archived tasks matching "team" for visual & multi-match verification
                team_seeds = [
                    (
                        "我有一个想法，就是把veeco做成一个 team 版本，支持多人分支隔离协作",
                        "全屏双栏多菜单管理工作台（提交 05a0758，位于隔离分支 feat/team-federated-v1）。主菜单一级入口 + 实时角标，已在桌面端与移动端同步验证 team 协作流程。",
                        True,
                        4,
                        ts0 - 1200,
                    ),
                    (
                        "为什么手机灵动岛上面老显示待同步？不能自动同步最新状态吗",
                        "Apple Developer Program Enrollment Team Subject: Employment Verification and Authorization — Enrollment ID: SCLA5SZ，请确认 Team ID 与签名描述文件一致。",
                        True,
                        3,
                        ts0 - 3600,
                    ),
                    (
                        "对了，开发规范上面帮我看看如何可以适配多人协作流程和分支保护",
                        "全/发版四大域补全路径规则（阶段 A 个人维护者 -> 阶段 B 组织 Teams 注释就绪），PR 模板对齐 pr-governance 检查项，确保 team 成员分支独立。",
                        False,
                        2,
                        ts0 - 7200,
                    ),
                ]
                for idx_t, (t_title, t_reply, t_arch, t_hits, t_ts) in enumerate(team_seeds, start=1):
                    tid_m = create_candidate(
                        db,
                        dict(
                            line="personal",
                            title=t_title,
                            body=t_title,
                            flow="quick",
                            agent="codex",
                            reviewer="codex",
                        ),
                    )
                    confirm(db, [dict(id=tid_m, version=1)])
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (t_ts, tid_m))
                    for r_no in range(1, t_hits + 1):
                        db.execute(
                            "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
                            (
                                tid_m,
                                "turn_assistant",
                                pack({"round": r_no, "text": f"第 {r_no} 轮说明：{t_reply} (team-ref-{idx_t}-{r_no})", "at": t_ts + r_no}),
                                t_ts + r_no,
                            ),
                        )
                    if t_arch:
                        set_archived(db, "task", tid_m, True)

                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("search-desk-code"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("search-mob-code"), now() + 900))

            httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{httpd.server_port}"

            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)

                    # Desktop walkthrough (Idle, Light, Dark, Codex)
                    ctx = browser.new_context(viewport={"width": 1360, "height": 860}, device_scale_factor=2)
                    page = ctx.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" and "status of 401" not in m.text else None)

                    page.goto(base + "/#pair=search-desk-code", wait_until="domcontentloaded")
                    page.wait_for_selector("#sidebar:not([hidden])", timeout=10000)

                    # Switch to 'personal' line first so scope bar appears in ⌘K
                    page.evaluate("() => command('org', 'personal')")
                    page.wait_for_timeout(120)

                    jump_key = "Meta+k" if os.uname().sysname == "Darwin" else "Control+k"
                    page.keyboard.press(jump_key)
                    page.locator("dialog#modal.dialog-jump").wait_for(state="visible")
                    assert page.locator("dialog.dialog-jump .jump-footer").is_visible()
                    assert page.locator("#jumpClearBtn").is_hidden()
                    y_before = page.locator("#modal").bounding_box()["y"]
                    assert y_before <= 130, y_before

                    # Capture Dark Idle grouped palette screenshot first (caret="initial" avoids Playwright mutating style="" on focused input)
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(80)
                    assert page.locator('#jumpResults .jump-row-item[data-cmd="page"] .jump-row-badge').count() == 0
                    assert page.locator('#jumpResults .jump-row-item .jump-row-time').count() >= 1
                    _assert_jump_invariants(page)
                    page.screenshot(path=str(out_dir / "00-desktop-jump-idle-dark.png"), caret="initial")
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(60)

                    # Existing compatibility contract: get_by_label("搜索页面、流程或任务") + exact button "目标"
                    page.get_by_label("搜索页面、流程或任务").fill("目标")
                    page.wait_for_timeout(80)
                    assert page.locator("#jumpClearBtn").is_visible()
                    y_after = page.locator("#modal").bounding_box()["y"]
                    assert abs(y_after - y_before) < 1.5, (y_before, y_after)
                    assert page.get_by_role("dialog", name="快速跳转").get_by_role("button", name="目标", exact=True).count() == 1
                    _assert_jump_invariants(page)

                    # Clear button resets query & hides itself
                    page.locator("#jumpClearBtn").click()
                    page.wait_for_timeout(60)
                    assert page.locator("#jumpQuery").input_value() == ""
                    assert page.locator("#jumpClearBtn").is_hidden()

                    # Multi-hit & archived chat query ("team") for Light, Dark, and Codex visual parity
                    page.locator("#jumpQuery").fill("team")
                    page.wait_for_selector("#jumpResults .jump-chat-item mark.jump-hit-mark", timeout=5000)
                    page.wait_for_selector("#jumpResults .jump-meta-count", timeout=5000)
                    _assert_jump_invariants(page)
                    page.screenshot(path=str(out_dir / "01-desktop-jump-light.png"))

                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(80)
                    page.screenshot(path=str(out_dir / "02-desktop-jump-dark.png"))

                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; if (typeof applyBubbleSkin === 'function') applyBubbleSkin('codex', false); render(); }")
                    page.wait_for_timeout(100)
                    codex_bg = page.evaluate("() => getComputedStyle(document.querySelector('dialog#modal.dialog-jump')).backgroundColor")
                    assert codex_bg == "rgb(28, 29, 32)", f"Expected Codex dark surface under light theme, got {codex_bg}"
                    page.screenshot(path=str(out_dir / "03-desktop-jump-codex.png"))

                    # Restore light theme and verify agent_messages.content hit navigation
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; if (typeof applyBubbleSkin === 'function') applyBubbleSkin('auto', false); render(); }")
                    page.wait_for_timeout(80)
                    page.locator("#jumpQuery").fill("Webhook_Signature_Mismatch")
                    page.wait_for_selector(f'#jumpResults .jump-chat-item[data-cmd="thread"][data-key="{thread_id}"]', timeout=5000)
                    page.locator(f'#jumpResults .jump-chat-item[data-cmd="thread"][data-key="{thread_id}"]').click()
                    page.locator("dialog#modal").wait_for(state="hidden", timeout=5000)
                    page.wait_for_selector(f'#chatScroll [data-msg-id="{target_msg_id}"]', timeout=5000)

                    # Re-open ⌘K, search Round-1 buried keyword in multi-turn task -> click -> opens task at ses-r-1
                    page.keyboard.press(jump_key)
                    page.locator("dialog#modal.dialog-jump").wait_for(state="visible")
                    page.locator("#jumpQuery").fill("Alpine_Mirror_Key")
                    page.wait_for_selector(f'#jumpResults .jump-chat-item[data-cmd="session"][data-key="task:{task_id}"]', timeout=5000)
                    page.locator(f'#jumpResults .jump-chat-item[data-cmd="session"][data-key="task:{task_id}"]').click()
                    page.locator("dialog#modal").wait_for(state="hidden", timeout=5000)
                    page.wait_for_selector('#sessionScroll [data-turn-anchor="ses-r-1"]', timeout=5000)

                    # Re-open ⌘K, search user material supplement -> verifies "补充材料" badge renders
                    page.keyboard.press(jump_key)
                    page.locator("dialog#modal.dialog-jump").wait_for(state="visible")
                    page.locator("#jumpQuery").fill("Supplement_Evidence_Token")
                    page.wait_for_selector(f'#jumpResults .jump-chat-item[data-cmd="session"][data-key="task:{task_id}"] .jump-chat-meta', timeout=5000)
                    sup_meta = page.locator(f'#jumpResults .jump-chat-item[data-cmd="session"][data-key="task:{task_id}"] .jump-chat-meta').inner_text()
                    assert "补充材料" in sup_meta, sup_meta
                    page.keyboard.press("Escape")
                    page.locator("dialog#modal").wait_for(state="hidden", timeout=5000)

                    # Scope toggle test: personal line hides rnd archived hit until clicking inline empty-state switch or scope bar
                    page.keyboard.press(jump_key)
                    page.locator("dialog#modal.dialog-jump").wait_for(state="visible")
                    page.locator("#jumpQuery").fill("CrossLine_Archived_Token")
                    page.wait_for_selector("#jumpResults .jump-status-hint", timeout=5000)
                    assert page.locator("#jumpResults .jump-chat-item").count() == 0
                    page.locator('[data-jump-scope-switch="all"]').click()
                    page.wait_for_selector(f'#jumpResults .jump-chat-item[data-key="task:{rnd_tid}"]', timeout=5000)
                    assert page.locator('.jump-scope-btn[data-jump-scope="all"].is-active').count() == 1
                    page.wait_for_timeout(100)
                    _assert_jump_invariants(page)
                    page.screenshot(path=str(out_dir / "04-desktop-jump-scope-all.png"))

                    # Keyboard navigation: auto-highlights 1st item, ArrowDown advances/cycles, Enter opens hit
                    page.locator("#jumpQuery").fill("team")
                    page.wait_for_selector("#jumpResults .jump-chat-item mark.jump-hit-mark", timeout=5000)
                    first_key = page.locator("#jumpResults button.is-jump-active").get_attribute("data-key")
                    page.locator("#jumpQuery").focus()
                    page.keyboard.press("ArrowDown")
                    assert page.locator("#jumpResults button.is-jump-active").count() == 1
                    second_key = page.locator("#jumpResults button.is-jump-active").get_attribute("data-key")
                    assert second_key != first_key, (first_key, second_key)
                    page.keyboard.press("Enter")
                    page.locator("dialog#modal").wait_for(state="hidden", timeout=5000)
                    page.wait_for_selector("#sessionScroll", timeout=5000)

                    assert not errors, f"Desktop console/page errors: {errors}"
                    ctx.close()

                    # Mobile 390x844 walkthrough
                    mctx = browser.new_context(
                        viewport={"width": 390, "height": 844},
                        device_scale_factor=2,
                        is_mobile=True,
                        has_touch=True,
                    )
                    mp = mctx.new_page()
                    merrs: list[str] = []
                    mp.on("pageerror", lambda e: merrs.append(f"pageerror: {e}"))
                    mp.on("console", lambda m: merrs.append(f"console.{m.type}: {m.text}") if m.type == "error" and "status of 401" not in m.text else None)

                    mp.goto(base + "/#pair=search-mob-code", wait_until="domcontentloaded")
                    mp.wait_for_selector('.mc-topbar [data-cmd="jump"]', timeout=10000)
                    mp.locator('.mc-topbar [data-cmd="jump"]').click()
                    mp.locator("dialog#modal.dialog-jump").wait_for(state="visible")
                    assert not mp.locator("dialog.dialog-jump .jump-footer").is_visible()
                    assert not mp.locator("dialog.dialog-jump .jump-close-kbd").is_visible()
                    assert mp.locator("dialog.dialog-jump .jump-close-cancel").is_visible()
                    assert mp.locator("dialog.dialog-jump .jump-close-cancel").inner_text().strip() == "取消"
                    mp.locator("#jumpQuery").fill("team")
                    mp.wait_for_selector("#jumpResults .jump-chat-item mark.jump-hit-mark", timeout=5000)
                    assert mp.locator("#jumpClearBtn").is_visible()
                    assert mp.locator("#jumpToolbarMeta").is_visible()
                    _assert_jump_invariants(mp)
                    assert mp.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    mp.screenshot(path=str(out_dir / "05-mobile-jump-light.png"))

                    mp.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    mp.wait_for_timeout(80)
                    mp.screenshot(path=str(out_dir / "06-mobile-jump-dark.png"))

                    mp.locator("#jumpQuery").fill("Webhook_Signature_Mismatch")
                    mp.wait_for_selector(f'#jumpResults .jump-chat-item[data-cmd="thread"][data-key="{thread_id}"]', timeout=5000)
                    mp.locator(f'#jumpResults .jump-chat-item[data-cmd="thread"][data-key="{thread_id}"]').click()
                    mp.locator("dialog#modal").wait_for(state="hidden", timeout=5000)
                    mp.wait_for_selector(f'#chatScroll [data-msg-id="{target_msg_id}"]', timeout=5000)
                    assert not merrs, f"Mobile console/page errors: {merrs}"
                    mctx.close()
                    browser.close()
            finally:
                httpd.server_close()

    print(f"Playwright chat search UI verification PASSED. Screenshots: {out_dir}")


if __name__ == "__main__":
    run()
