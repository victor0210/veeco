"""Playwright E2E & visual verification for Per-Bot Single-Track Status, Hover Card & Task Rail.

Reproduces and verifies the exact user screenshot scenario in Dark & Light themes:
1. Master Bot `Vixi` initiates a running task on `vmeg-tkp`; Sub-Bot `Tiki` is bound to `vmeg-tkp` (with `ctx_mode='rw'`).
   - `Vixi` displays `.bot-status-pip.is-running`, `[Vixi | ● 1 运行中]` titlebar cluster, and its task in `#botTaskPanel`.
   - `Tiki` displays NO `.bot-status-pip`, hover card `#apBotHoverCard` shows `推进中 = 0` (no `推进中 · 1` badge, no `Vixi` task highlight, while preserving `共享进展`), clean `[Tiki]` titlebar pill without `1 运行中`, and `Tiki`'s default single-track `#botTaskPanel` (`仅当前 Bot`) excludes `Vixi`'s task.
2. Sub-Bot `Tiki` initiates its own running task on `vmeg-tkp` while `Vixi`'s task finishes:
   - `Tiki` displays `.bot-status-pip.is-running`, `[Tiki | ● 1 运行中]` titlebar cluster, and `Tiki`'s task in `#botTaskPanel`.
   - `Vixi` returns to idle/online (NO `.bot-status-pip`, clean `[Vixi]` titlebar pill without `1 运行中`, while its all-lines panel includes Tiki's tasks unless explicitly narrowed).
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
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, bot_hub, providers, secretary_prep, uploads
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def _pair_cookie(base_url: str) -> tuple[str, str]:
    req = Request(
        f"{base_url}/api/pair",
        data=json.dumps({"code": "single-track-ui", "device": "pw-single-track"}).encode("utf-8"),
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
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td, patch.dict(
        os.environ, {"APLIOT_AGENT_MODE": "local"}
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ):
        store = Store(Path(td))
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "vmeg-tkp"}, local_desktop=True)
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('vmeg-tkp', 'vmeg-tkp', 1)")
            db.execute("INSERT OR IGNORE INTO lines(id, name, share) VALUES('veeco', 'veeco', 1)")
            db.executemany(
                "INSERT OR IGNORE INTO lines(id, name, share) VALUES(?, ?, 1)",
                [("design", "Design"), ("ops", "Operations"), ("shop", "Shop")],
            )
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("single-track-ui"), now() + 3600))

            bot_group.ensure_master_member(db, store_root=store.root)
            bot_group.update_member(db, "master", {"name": "Vixi"}, store_root=store.root)
            master_th = bot_group.ensure_member_thread(db, "master", store_root=store.root)
            tiki = bot_group.create_member(
                db,
                {
                    "name": "Tiki",
                    "shape": "closeup-monkey",
                    "color": "amber",
                    "line": "vmeg-tkp",
                    "ctx_mode": "rw",
                    "role": "全部工作线单线专项助手",
                },
                store_root=store.root,
            )
            tiki_th = bot_group.ensure_member_thread(db, tiki["id"], store_root=store.root)
            bot_group.add_shared_memory(
                db,
                bot_id=tiki["id"],
                bot_name="Tiki",
                line="vmeg-tkp",
                summary="前期墨西哥、菲律宾区新版寄样白名单验证无异常",
                kind="auto_turn",
            )

            # Phase 1: Master (`Vixi`) initiates a `vmeg-tkp` running task
            vixi_cid = create_candidate(
                db,
                {
                    "line": "vmeg-tkp",
                    "title": "在 vmeg-tkp 项目中停用/下线老寄样入口、相关爬虫及审批流程",
                    "body": "关闭或移除后续不再需要的基于浏览器自动化的整套寄样与审批链路",
                    "flow": "build",
                    "agent": "codex",
                    "owner_bot_id": "master",
                },
            )
            confirm(db, [{"id": vixi_cid, "version": 1}])
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (vixi_cid,))
            bot_hub.record_task_in_bot_thread(
                db,
                thread_id=master_th["id"],
                bot_id="master",
                user_text="tkp里面 老寄样的入口和爬虫都停了吧，还有审批也停了",
                target_line="vmeg-tkp",
                candidate_id=vixi_cid,
                task_id=vixi_cid,
                confirmed=True,
                store_root=store.root,
            )
            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(store))
        port = httpd.server_address[1]
        base_url = f"http://127.0.0.1:{port}"
        srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        srv_thread.start()

        try:
            ck_name, ck_val = _pair_cookie(base_url)
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, color_scheme="dark")
                ctx.add_cookies([{"name": ck_name, "value": ck_val, "domain": "127.0.0.1", "path": "/"}])
                page = ctx.new_page()
                errors: list[str] = []
                page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

                page.goto(base_url, wait_until="networkidle")
                page.wait_for_function("() => typeof botState !== 'undefined' && botState.loaded", timeout=10000)

                vixi_btn = page.locator(f'.bot-avatar-btn[data-key="master"]')
                tiki_btn = page.locator(f'.bot-avatar-btn[data-key="{tiki["id"]}"]')
                expect(vixi_btn.locator(".bot-status-pip.is-running")).to_have_count(1)
                expect(tiki_btn.locator(".bot-status-pip")).to_have_count(0)

                # Titlebar in Vixi shows running cluster, right rail shows Vixi's vmeg-tkp task
                expect(page.locator("#appTitlebar #apTaskIslandTrigger")).to_contain_text("1")
                expect(page.locator("#botTaskPanel")).to_contain_text("停用/下线老寄样入口")

                trigger = page.locator('[data-picker-trigger="botV4LinePicker"]')
                popup = page.locator('#apPopover[data-for-select="botV4LinePicker"]')
                line_count = page.evaluate("botState.workspace.lines.length")
                assert line_count == 6
                expect(trigger).to_have_text(f"全组 · {line_count} 线")

                # Hover Tiki: MUST NOT show `推进中 · 1` or Vixi's task!
                tiki_btn.hover()
                hover_card = page.locator("#apBotHoverCard.is-open")
                expect(hover_card).to_be_visible(timeout=5000)
                expect(hover_card).to_contain_text("Tiki")
                expect(hover_card.locator(".bot-hc-status")).to_have_count(0)
                expect(hover_card).not_to_contain_text("停用/下线老寄样入口")
                expect(hover_card).to_contain_text("新版寄样白名单验证无异常")
                if out_dir:
                    page.screenshot(path=str(out_dir / "single_track_dark_vixi_running_tiki_hover.png"), scale="css")

                # Switch to Tiki: titlebar has NO `1 运行中` attached to Tiki, and `#botTaskPanel` is clean single-track!
                tiki_btn.click()
                page.wait_for_function(f"() => botState.activeBotId === '{tiki['id']}'", timeout=5000)
                expect(page.locator("#appTitlebar .bot-tb-pill-name")).to_have_text("Tiki")
                expect(page.locator("#appTitlebar #apTaskIslandTrigger")).to_have_count(0)
                expect(page.locator("#botTaskPanel")).not_to_contain_text("停用/下线老寄样入口")
                expect(page.locator("#botTaskPanel")).to_contain_text("「Tiki」暂无待处理或进行中任务")

                expect(trigger).to_have_text("vmeg-tkp")
                page.wait_for_function("() => botState.workspace.line === 'vmeg-tkp'")
                trigger.click()
                expect(popup.get_by_role("option")).to_have_count(1)
                expect(popup.get_by_role("option", selected=True)).to_contain_text("vmeg-tkp")
                if out_dir:
                    page.screenshot(path=out_dir / "bound-dark.png", animations="disabled")
                popup.locator('[data-cmd="botgroupscope"][data-key="all"]').click()
                expect(trigger).to_have_text(f"全组 · {line_count} 线")
                expect(popup.get_by_role("option")).to_have_count(line_count + 1)
                expect(popup.get_by_role("option", selected=True)).to_contain_text("全部工作线")
                expect(page.locator("#botTaskPanel")).to_contain_text("停用/下线老寄样入口")
                assert page.evaluate("botState.dispatchLine") == "vmeg-tkp"
                if out_dir:
                    page.screenshot(path=out_dir / "group-dark.png", animations="disabled")
                popup.get_by_role("option", name="veeco").click()
                page.wait_for_function("() => botState.workspace.line === 'veeco'")
                expect(trigger).to_have_text("全组 · veeco")
                trigger.click()
                popup.locator('[data-cmd="botgroupscope"][data-key="current"]').click()
                expect(trigger).to_have_text("vmeg-tkp")
                expect(popup.get_by_role("option")).to_have_count(1)
                expect(page.locator("#botTaskPanel")).not_to_contain_text("停用/下线老寄样入口")
                page.keyboard.press("Escape")

                # Phase 2: Complete Vixi's task and start a running task inside Tiki
                with store.tx() as db:
                    db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), vixi_cid))
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{vixi_cid}", str(now())))
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{vixi_cid}", str(now())))
                    tiki_cid = create_candidate(
                        db,
                        {
                            "line": "vmeg-tkp",
                            "title": "在 vmeg-tkp 项目中，将所有区域的寄样功能与配置统一切换到最新版本",
                            "body": "全量切换所有区至新版寄样",
                            "flow": "build",
                            "agent": "codex",
                            "owner_bot_id": tiki["id"],
                        },
                    )
                    confirm(db, [{"id": tiki_cid, "version": 1}])
                    db.execute("UPDATE tasks SET status='running' WHERE id=?", (tiki_cid,))
                    bot_hub.record_task_in_bot_thread(
                        db,
                        thread_id=tiki_th["id"],
                        bot_id=tiki["id"],
                        user_text="vmeg-tkp 把所有区的寄样都切到最新的版本",
                        target_line="vmeg-tkp",
                        candidate_id=tiki_cid,
                        task_id=tiki_cid,
                        confirmed=True,
                        preserve_active_thread=True,
                        store_root=store.root,
                    )
                    # Seed a pending multi-item candidate draft owned by Tiki with 4 PNG attachments
                    # matching the exact 100-char legacy title edge case to verify the redesigned Bot v4 draft view.
                    cand_body = (
                        "1. 这句描述删了；2. BD提了新需求，希望在群组管理里面添加店铺的时候：这个店铺不一定有寄样，"
                        "只要是在我们合作接口里有的都可以搜索出来并录入；3. 这个页面查询太慢了；4. 商务数据看板这里："
                        "然后BD的达人名单导出的时候文件名能设置成BD的名字么\n\n"
                        "结合上文：在 vmeg-tkp（OneDay Platform）中完成以下 4 项修改与优化：1. 删除「寄样列表」页标题下方的描述文案"
                        "「基于官方活动 Open API 自动发现与回读，商家同意后进入待后台审批清单手动同步」；2. 扩展「商家管理」中新建/编辑群组时的"
                        "「绑定店铺」搜索数据源，接入合作接口使尚未产生寄样记录但存在于合作接口中的店铺也能被搜索出来并录入绑定；"
                        "3. 排查并优化「达人 -> 合作达人」列表页查询过慢导致失败的性能问题；"
                        "4. 修改「商务数据看板」中导出 BD 达人名单的文件名逻辑，将导出文件名设置为对应 BD 的名字。"
                    )
                    tiki_draft_cid = create_candidate(
                        db,
                        {
                            "line": "vmeg-tkp",
                            "title": "在 vmeg-tkp（OneDay Platform）中完成以下 4 项修改与优化：1. 删除「寄样列表」页标题下方的描述文案「基于官方活动 Open API 自动发现与回读，商家同意后进入待后台审批",
                            "body": cand_body,
                            "criteria": "寄样列表页顶部旧描述已移除；商家管理可搜索并绑定合作接口中无寄样记录的店铺；合作达人查询提速不再报错；BD 达人名单导出文件名包含对应 BD 姓名。",
                            "flow": "build",
                            "agent": "codex",
                            "owner_bot_id": tiki["id"],
                        },
                    )
                    sample_png = Path(__file__).resolve().parent.parent / "static" / "icon-180.png"
                    png_bytes = sample_png.read_bytes() if sample_png.is_file() else b"\x89PNG\r\n\x1a\n"
                    att_ids: list[str] = []
                    for idx in range(4):
                        saved_att = uploads.save_upload_bytes(
                            db,
                            store.root,
                            "vmeg-tkp",
                            png_bytes,
                            f"image-{idx + 1}.png",
                        )
                        att_ids.append(saved_att["id"])
                    uploads.bind_attachments(db, tiki_draft_cid, "vmeg-tkp", att_ids)
                    secretary_prep.sync_matters_from_sources(db, store_root=store.root)

                page.evaluate("async () => { data = await api('/api/state'); await loadBotWorkspace(true, { fresh: true }); render(); }")
                expect(tiki_btn.locator(".bot-status-pip.is-running")).to_have_count(1)
                expect(vixi_btn.locator(".bot-status-pip")).to_have_count(0)
                expect(page.locator("#appTitlebar #apTaskIslandTrigger")).to_contain_text("1")
                # A compact display title may omit the trailing clause. Check the actual task ID.
                running = page.evaluate(
                    "tid => botState.workspace.matters.find(m => m.source_fingerprint === 'task:' + tid)", tiki_cid
                )
                assert running and "统一切换到最新版本" in running["title"]
                tiki_row = page.locator(f'#botTaskPanel .bot-matter-row[data-matter="{running["id"]}"]')
                expect(tiki_row).to_be_visible()
                expect(page.locator("#botTaskPanel")).to_contain_text("完成以下 4 项修改与优化")
                expect(page.locator("#botTaskPanel")).not_to_contain_text("停用/下线老寄样入口")

                trigger.click()
                selected_line = popup.get_by_role("option", selected=True)
                expect(selected_line.locator(".ap-opt-title")).to_have_text("vmeg-tkp")
                expect(selected_line.locator(".ap-opt-badge")).to_have_text("1")
                page.keyboard.press("Escape")

                # Phase 3: Open Tiki's embedded pending candidate draft view and verify Bot v4 native stage (Dark & Light & Mobile)
                page.locator("#botTaskPanel .bot-matter-row", has_text="完成以下 4 项修改与优化").first.click()
                page.wait_for_selector(".bot-draft-stage", timeout=8000)
                page.mouse.move(16, 16)
                page.wait_for_timeout(120)
                expect(page.locator(".focus-stage")).to_have_count(0)
                expect(page.locator(".bot-draft-title")).to_have_text("在 vmeg-tkp中完成以下 4 项修改与优化")
                expect(page.locator(".bot-draft-points li")).to_have_count(4)
                expect(page.locator(".bot-draft-crit-list li")).to_have_count(4)
                expect(page.locator(".bot-draft-atts .cf-user-att")).to_have_count(4)
                expect(page.locator(".bot-draft-stage")).to_contain_text("文件名设置为对应 BD 的名字")
                draft_geom = page.evaluate("""() => {
                  const head = document.querySelector('.bot-draft-head')?.getBoundingClientRect();
                  const title = document.querySelector('.bot-draft-title')?.getBoundingClientRect();
                  const editBtn = document.querySelector('.bot-draft-edit-btn')?.getBoundingClientRect();
                  const pts = Array.from(document.querySelectorAll('.bot-draft-points li')).map(li => ({
                    h: li.getBoundingClientRect().height,
                    text: li.textContent?.trim() || '',
                  }));
                  const imgs = Array.from(document.querySelectorAll('.bot-draft-atts img')).map(im => im.complete && im.naturalWidth > 0);
                  const bareSelects = Array.from(document.querySelectorAll('select:not(.ap-picker-native)')).filter(s => {
                    const st = getComputedStyle(s);
                    return st.display !== 'none' && st.visibility !== 'hidden' && parseFloat(st.opacity || '1') > 0 && s.offsetParent !== null;
                  }).length;
                  return { head, title, editBtn, pts, imgs, bareSelects };
                }""")
                assert draft_geom["head"] and draft_geom["title"] and draft_geom["editBtn"], f"Missing draft header geometry: {draft_geom}"
                assert draft_geom["editBtn"]["left"] > draft_geom["title"]["left"] + 40, f"Edit button wrapped under title: {draft_geom}"
                assert abs(draft_geom["editBtn"]["top"] - draft_geom["title"]["top"]) <= 12, f"Edit button misaligned vertically from title row: {draft_geom}"
                assert all(draft_geom["imgs"]) and len(draft_geom["imgs"]) == 4, f"Expected 4 loaded image thumbnails: {draft_geom}"
                assert all(p["h"] > 0 for p in draft_geom["pts"]), f"Draft points collapsed: {draft_geom}"
                assert draft_geom["bareSelects"] == 0, f"Found bare select in draft view: {draft_geom}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "single_track_dark_draft_detail.png"), scale="css")

                # Light theme check on the candidate draft view
                page.evaluate("() => { document.documentElement.setAttribute('data-theme', 'light'); if (typeof render === 'function') render(); }")
                page.wait_for_timeout(150)
                if out_dir:
                    page.screenshot(path=str(out_dir / "single_track_light_draft_detail.png"), scale="css")

                # Mobile 390x844 horizontal overflow check on the candidate draft view
                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(150)
                mob_overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
                assert mob_overflow <= 1, f"Mobile draft detail horizontal overflow: {mob_overflow}"
                if out_dir:
                    page.screenshot(path=str(out_dir / "single_track_mobile_draft_detail.png"), scale="css")
                page.set_viewport_size({"width": 1440, "height": 900})
                page.wait_for_timeout(120)

                # Return to Tiki chat and capture Dark & Light single-track overview
                page.locator(".bot-back-chat-btn:visible").first.click()
                page.wait_for_selector("#botTaskPanel", timeout=5000)

                # Light theme check on Tiki running + Vixi idle
                page.evaluate("() => { document.documentElement.setAttribute('data-theme', 'light'); if (typeof render === 'function') render(); }")
                page.wait_for_timeout(150)
                if out_dir:
                    page.screenshot(path=str(out_dir / "single_track_light_tiki_running_vixi_idle.png"), scale="css")

                # The master overview shows both Tiki items without claiming Tiki's running status.
                vixi_btn.click()
                page.wait_for_function("() => botState.activeBotId === 'master'", timeout=5000)
                expect(page.locator("#appTitlebar .bot-tb-pill-name")).to_have_text("Vixi")
                expect(page.locator("#appTitlebar #apTaskIslandTrigger")).to_have_count(0)
                panel = page.locator("#botTaskPanel")
                count = panel.locator('[data-key="matters"] .bgt-rail-tab-cnt')
                expect(trigger).to_have_text(f"全组 · {line_count} 线")
                expect(tiki_row).to_be_visible()
                expect(panel).to_contain_text("完成以下 4 项修改与优化")
                expect(count).to_have_text("2")
                if out_dir:
                    panel.screenshot(path=out_dir / "master-all-light.png", animations="disabled")

                # A specific line retains the original owner filter, even on the same project.
                trigger.click()
                popup.get_by_role("option", name="vmeg-tkp").click()
                page.wait_for_function("() => botState.workspace.line === 'vmeg-tkp'")
                expect(tiki_row).to_have_count(0)
                expect(count).to_have_count(0)
                trigger.click()
                popup.get_by_role("option", name="全部工作线").click()
                page.wait_for_function("() => botState.workspace.line === ''")
                expect(count).to_have_text("2")

                # An explicit master-only selection still works. Switching back to all
                # must not broaden Tiki's panel on the next member switch.
                trigger.click()
                popup.locator('[data-cmd="botgroupscope"][data-key="current"]').click()
                expect(tiki_row).to_have_count(0)
                expect(panel).not_to_contain_text("完成以下 4 项修改与优化")
                expect(count).to_have_count(0)
                popup.locator('[data-cmd="botgroupscope"][data-key="all"]').click()
                expect(count).to_have_text("2")
                page.keyboard.press("Escape")

                # Switch back to Tiki: verify `编辑草案` syncs right-rail title & `忽略` exits to chat cleanly (`P1-R2-1`)
                tiki_btn.click()
                page.wait_for_function("() => botState.activeBotId !== 'master'", timeout=5000)
                expect(trigger).to_have_text("vmeg-tkp")
                page.locator("#botTaskPanel .bot-matter-row", has_text="完成以下 4 项修改与优化").first.click()
                page.wait_for_selector(".bot-draft-stage", timeout=8000)
                page.locator(".bot-draft-edit-btn").click()
                page.wait_for_selector("#editform", timeout=5000)
                page.locator("#editform input[name=title]").fill("TKP 寄样与导出优化已编辑")
                page.locator("#editform button.primary").click()
                page.wait_for_selector("#editform", state="hidden", timeout=5000)
                expect(page.locator(".bot-draft-title")).to_have_text("TKP 寄样与导出优化已编辑")
                expect(page.locator("#botTaskPanel")).to_contain_text("TKP 寄样与导出优化已编辑")

                page.locator(".bot-draft-actions button[data-cmd='ignore']").click()
                page.wait_for_function("() => botState.rightMode === 'chat'", timeout=5000)
                expect(page.locator(".bot-draft-stage")).to_have_count(0)
                expect(page.locator(".bot-embedded-card button", has_text="确认并启动")).to_have_count(0)
                expect(page.locator("#botTaskPanel")).not_to_contain_text("TKP 寄样与导出优化已编辑")

                # Rebind through the editor, then inspect the same picker on a narrow screen.
                tiki_btn.click(button="right")
                page.locator('[data-picker-trigger="botCreateLinePicker"]').click()
                page.locator('#apPopover[data-for-select="botCreateLinePicker"] [data-value="veeco"]').click()
                page.locator('.bot-create-modal [data-cmd="botgroupsave"]').click()
                page.wait_for_function("() => botState.workspace.line === 'veeco'")
                expect(trigger).to_have_text("veeco")
                expect(tiki_row).to_have_count(0)
                page.set_viewport_size({"width": 390, "height": 844})
                page.locator('[data-cmd="botmobmore"]').click()
                page.locator('.bot-mob-sheet [data-cmd="botmobrail"]').click()
                trigger.click()
                expect(popup.get_by_role("option")).to_have_count(1)
                expect(popup.get_by_role("option", selected=True)).to_have_text("veeco")
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                if out_dir:
                    page.screenshot(path=out_dir / "bound-mobile.png", animations="disabled")
                page.keyboard.press("Escape")

                # A remote unbind received on a refresh also clears the old line.
                with store.tx() as db:
                    bot_group.update_member(db, tiki["id"], {"line": ""}, store_root=store.root)
                page.evaluate("() => loadBotWorkspace(true, { fresh: true })")
                expect(trigger).to_have_text(f"Tiki · {line_count} 线")
                expect(tiki_row).to_be_visible()
                expect(page.locator("#botV4LinePicker option")).to_have_count(line_count + 1)

                # Verify zero visible bare <select> (excluding richPicker hidden backing select) and zero page errors
                raw_selects = page.evaluate(
                    "() => Array.from(document.querySelectorAll('select:not(.ap-picker-native)')).filter(s => getComputedStyle(s).display !== 'none' && getComputedStyle(s).visibility !== 'hidden' && parseFloat(getComputedStyle(s).opacity || '1') > 0 && s.offsetParent !== null).length"
                )
                assert raw_selects == 0, f"Found visible raw <select>: {raw_selects}"
                assert not errors, f"Page errors detected: {errors}"
                browser.close()
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", default="")
    args = parser.parse_args()
    run_verify(Path(args.out_dir) if args.out_dir else None)
    print("VERIFY_BOT_SINGLE_TRACK_UI_OK")
