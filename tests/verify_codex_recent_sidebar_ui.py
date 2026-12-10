import datetime
import json
import os
import tempfile
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright

from workbench import agent_core
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("APLIOT_UI_SCREENSHOTS", "/tmp/veeco-codex-sidebar-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def run():
    with tempfile.TemporaryDirectory(prefix="veeco-codex-sb-") as folder, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        s = Store(folder)
        ts_now = int(time.time())
        today_start = int(datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        ts_today_1 = max(today_start + 120, ts_now - 1200)
        ts_today_2 = max(today_start + 60, ts_now - 2400)
        ts_yesterday = today_start - 43200
        ts_day3 = today_start - 86400 * 3 + 43200
        ts_earlier = today_start - 86400 * 12
        with s.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-secret"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-secret"), now() + 900))

            for lid, name in [
                ("acme_web", "acme-web"),
                ("acme_core", "acme-core"),
                ("apliot_proj", "apliot"),
                ("acme_svc", "acme-service"),
            ]:
                db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", (lid, name))

            def add_task(tid, lid, title, body, status, ts, delivery="", reason="", pinned=False, acked=False):
                db.execute(
                    "INSERT INTO candidates(id,line,goal,title,body,criteria,flow,agent,reviewer,target,source,external,status,version,created) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, lid, "", title, body, "核对并给出明确结论", "auto", "codex", "local", None, "manual", tid, "confirmed", 1, ts - 120),
                )
                db.execute(
                    "INSERT INTO tasks(id,line,status,revision,stage,priority,wake,reason,lease,expires,tries,created,updated) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (tid, lid, status, 1, 1, 1, 0, reason, "", 0, 1, ts - 120, ts),
                )
                if delivery:
                    db.execute(
                        "INSERT INTO deliveries(task,body,hash,created) VALUES(?,?,?,?)",
                        (tid, delivery, f"h-{tid}", ts),
                    )
                if pinned:
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"pin:task:{tid}", str(ts)))
                if acked:
                    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{tid}", str(ts)))

            add_task(
                "t_prio_1", "acme_web",
                "排查 tongbu01 解锁隔离恢复失败",
                "BD 反馈解锁隔离无法启动人工恢复窗口",
                "blocked", ts_now - 300,
                reason="查的是截图里的「解锁隔离」。当前恢复服务已就绪，但还没验证 BD 现在能否完成解锁。",
                pinned=True,
            )
            add_task(
                "t_prio_2", "acme_core",
                "核查用户取消订阅反馈",
                "检查一次性付款是否误拦账号注销",
                "done", ts_now - 900,
                delivery="已修复一次性付款误拦账号注销的问题。一次性积分购买和历史 Agent Token 按量充值会跳过续费校验。",
                acked=False,
            )
            add_task(
                "t_prio_3", "apliot_proj",
                "设计官网 Branding 页面 UI 稿",
                "打开 Veeco 网页并整理折叠 V 标志、像素办公室原画、真实桌面和手机界面素材",
                "running", ts_now - 1200,
            )
            add_task(
                "t_today_1", "acme_svc",
                "部署到 Dev 环境测试",
                "验证飞书群消息读取与同步",
                "done", ts_today_1,
                delivery="「Acme AI Premium Members」的消息能读到，飞书也已有对应群。历史上成功同步过 125 条群消息。",
                acked=True,
            )
            add_task(
                "t_today_2", "acme_web",
                "排查 tongbu03 同步账号停用",
                "检查飞书授权与 TikTok 邮箱验证码状态",
                "done", ts_today_2,
                delivery="飞书授权已生效，但 tongbu03 仍停用。我向 TikTok 请求了一次邮箱验证码，等了 5 分钟。",
                acked=True,
            )
            th_yest = agent_core.create_thread(db, "acme_core", title="查找 Admin 后台代码位置")
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                ("m_yest_1", th_yest["id"], "user", "帮我找一下旧版 Admin 后台代码在哪", "", "", "[]", "[]", ts_yesterday - 400),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    "m_yest_2", th_yest["id"], "assistant",
                    "本机 `acme-skill` 已拉到最新 **main (57048bc)**，并补齐旧版 Admin 的前后端仓库、后台入口与部署说明。",
                    "codex", "gpt-5", "[]", "[]", ts_yesterday,
                ),
            )
            db.execute("UPDATE agent_threads SET updated=?, created=? WHERE id=?", (ts_yesterday, ts_yesterday - 400, th_yest["id"]))

            add_task(
                "t_week_1", "apliot_proj",
                "调研 xxx skill 搜索情况",
                "核对 Google Ads MCP 关键词历史量接口",
                "done", ts_day3,
                delivery="能用 Keyword Planner 查。当前配置的 Google Ads MCP 没有开放关键词历史量接口，网页端可直接导出。",
                acked=True,
            )
            add_task(
                "t_earlier_1", "personal",
                "整理月度个人复盘模板",
                "沉淀核心交付与下月优先级",
                "done", ts_earlier,
                delivery="已完成月度复盘模板，包含目标达成率、关键卡点复盘与下月重点事项三段结构。",
                acked=True,
            )

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{httpd.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        try:
            ctx = browser.new_context(viewport={"width": 1360, "height": 860}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_default_timeout(12000)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if ("Content Security Policy" in m.text or m.type == "error") else None)

            page.goto(url + "/#pair=desk-secret", wait_until="domcontentloaded")
            page.locator("#orgs .sb-feed").wait_for(state="visible")

            groups = page.evaluate("""() => [...document.querySelectorAll('#orgs .sb-feed-group')].map(g => ({
                key: g.dataset.feedGroup,
                title: g.querySelector('.sb-feed-group-title')?.textContent?.trim(),
                rows: g.querySelectorAll('.sb-feed-row').length,
            }))""")
            assert [g["key"] for g in groups] == ["priority", "today", "yesterday", "day-3", "earlier"], groups
            assert groups[3]["title"] in {"周日", "周一", "周二", "周三", "周四", "周五", "周六"}, groups[3]
            assert page.locator("#sbPinned .sb-sec-toggle").count() == 0
            assert page.locator("#sbThreads .sb-nav").count() == 0

            # Single-line Codex compactness & flush-left title alignment
            feed_geo = page.evaluate("""() => {
              const rows = [...document.querySelectorAll('#orgs .sb-feed-row')];
              const heights = rows.map(r => Math.round(r.getBoundingClientRect().height));
              const newChatBtn = document.querySelector('.sb-newchat');
              const newChatIco = document.querySelector('.sb-newchat-ico');
              const prioHeadTitle = document.querySelector('#orgs .sb-feed-group[data-feed-group="priority"] .sb-feed-group-title');
              const prioTitle = document.querySelector('#orgs .sb-feed-group[data-feed-group="priority"] .sb-feed-title');
              const normTitle = document.querySelector('#orgs .sb-feed-group[data-feed-group="today"] .sb-feed-title');
              const runItem = document.querySelector('#orgs .sb-feed-item[data-key="task:t_prio_3"]');
              const runTitle = runItem?.querySelector('.sb-feed-title');
              const runTrail = runItem?.querySelector('.sb-feed-trail .sb-st-spin');
              const runDots = runTrail ? [...runTrail.querySelectorAll('i')] : [];
              const rTitle = runTitle?.getBoundingClientRect();
              const rTrail = runTrail?.getBoundingClientRect();
              return {
                heights,
                snippetCount: document.querySelectorAll('#orgs .sb-feed-snippet').length,
                projCount: document.querySelectorAll('#orgs .sb-feed-proj').length,
                newChatIcoX: newChatIco ? newChatIco.getBoundingClientRect().left : -1,
                prioHeadX: prioHeadTitle ? prioHeadTitle.getBoundingClientRect().left : -1,
                prioTitleX: prioTitle ? prioTitle.getBoundingClientRect().left : -1,
                normTitleX: normTitle ? normTitle.getBoundingClientRect().left : -1,
                newChatWeight: newChatBtn ? parseFloat(getComputedStyle(newChatBtn).fontWeight || '0') : 0,
                prioHeadWeight: prioHeadTitle ? parseFloat(getComputedStyle(prioHeadTitle).fontWeight || '0') : 0,
                feedTitleWeight: prioTitle ? parseFloat(getComputedStyle(prioTitle).fontWeight || '0') : 0,
                trailDisplay: runTrail ? getComputedStyle(runTrail).display : '',
                trailRadius: runTrail ? getComputedStyle(runTrail).borderRadius : '',
                trailW: runTrail ? runTrail.getBoundingClientRect().width : 0,
                trailBorderW: runTrail ? parseFloat(getComputedStyle(runTrail).borderTopWidth || '0') : 0,
                trailDotCount: runDots.length,
                trailDotAnim: runDots[0] ? getComputedStyle(runDots[0]).animationName : '',
                trailOnRight: Boolean(rTitle && rTrail && rTrail.left > rTitle.left),
              };
            }""")
            assert all(28 <= h <= 34 for h in feed_geo["heights"]), feed_geo
            assert feed_geo["newChatWeight"] <= 400 and feed_geo["prioHeadWeight"] <= 400 and feed_geo["feedTitleWeight"] <= 400, feed_geo
            assert feed_geo["snippetCount"] == 0 and feed_geo["projCount"] == 0, feed_geo
            assert abs(feed_geo["newChatIcoX"] - feed_geo["prioTitleX"]) <= 1.5, feed_geo
            assert abs(feed_geo["prioHeadX"] - feed_geo["prioTitleX"]) <= 1.5, feed_geo
            assert abs(feed_geo["prioTitleX"] - feed_geo["normTitleX"]) <= 1.0, feed_geo
            assert feed_geo["trailDisplay"] == "grid" and feed_geo["trailRadius"] == "0px" and feed_geo["trailOnRight"], feed_geo
            assert feed_geo["trailW"] >= 11.5 and feed_geo["trailBorderW"] == 0 and feed_geo["trailDotCount"] == 4 and "sb-dot-matrix" in feed_geo["trailDotAnim"], feed_geo

            thread_card = page.locator('#orgs .sb-feed-row', has_text="查找 Admin 后台代码位置")
            thread_card.hover()
            page.locator("#apPreviewCard.is-card.is-open").wait_for(state="visible")
            card_txt = page.locator("#apPreviewCard").inner_text()
            assert "acme-core" in card_txt, card_txt
            assert "57048bc" in card_txt and "**" not in card_txt and "`" not in card_txt, card_txt

            # Verify clicking sidebar sessions updates active highlight IN PLACE (same DOM node, zero flash)
            page.evaluate("window.__sbRowNode = document.querySelector('#orgs .sb-feed-item[data-key=\"task:t_today_1\"]');")
            page.locator('#orgs .sb-feed-item[data-key="task:t_today_1"]').click()
            page.locator(".session-workspace").wait_for(state="visible")
            assert page.evaluate("document.querySelector('#orgs .sb-feed-item[data-key=\"task:t_today_1\"]') === window.__sbRowNode"), "Clicking session must NOT rebuild sidebar DOM"
            assert page.locator('#orgs .sb-feed-item[data-key="task:t_today_1"].active').count() == 1
            page.evaluate("window.__sbThreadNode = document.querySelector('#orgs .sb-feed-item[data-cmd=\"thread\"]');")
            page.locator('#orgs .sb-feed-item[data-cmd="thread"]').first.click()
            page.locator(".chat-stream").wait_for(state="visible")
            assert page.evaluate("document.querySelector('#orgs .sb-feed-item[data-cmd=\"thread\"]') === window.__sbThreadNode"), "Clicking thread must NOT rebuild sidebar DOM"
            assert page.locator('#orgs .sb-feed-item[data-cmd="thread"].active').count() == 1

            page.locator('#orgs .sb-feed-item', has_text="排查 tongbu01 解锁隔离恢复失败").click()
            page.locator(".session-workspace").wait_for(state="visible")
            page.evaluate("applyTheme('dark'); render(); document.activeElement?.blur?.();")
            page.mouse.move(760, 420)
            page.wait_for_timeout(180)
            active_weights = page.evaluate("""() => {
              const item = document.querySelector('#orgs .sb-feed-item.active');
              const title = item?.querySelector('.sb-feed-title');
              return {
                itemWeight: item ? parseFloat(getComputedStyle(item).fontWeight || '0') : 0,
                titleWeight: title ? parseFloat(getComputedStyle(title).fontWeight || '0') : 0,
              };
            }""")
            assert 0 < active_weights["itemWeight"] <= 400 and 0 < active_weights["titleWeight"] <= 400, active_weights
            page.screenshot(path=str(OUT_DIR / "01-codex-sidebar-dark.png"))

            card2 = page.locator('#orgs .sb-feed-row', has_text="核查用户取消订阅反馈")
            before_h = card2.bounding_box()["height"]
            rest_color = card2.locator(".sb-feed-item").evaluate("el => getComputedStyle(el).color")
            card2.hover()
            page.locator("#apPreviewCard.is-card.is-open").wait_for(state="visible")
            page.wait_for_timeout(140)
            after_h = card2.bounding_box()["height"]
            hover_color = card2.locator(".sb-feed-item").evaluate("el => getComputedStyle(el).color")
            trail_display = card2.locator(".sb-feed-trail").evaluate("el => getComputedStyle(el).display")
            assert abs(before_h - after_h) <= 1.5, f"Hover height jumped: {before_h} -> {after_h}"
            assert hover_color != rest_color, f"Hover text color should brighten: rest={rest_color} hover={hover_color}"
            assert trail_display == "none", f"Hover should hide trail icon, got {trail_display}"
            page.screenshot(path=str(OUT_DIR / "02-codex-sidebar-hover-dark.png"))

            # Regression: .is-menu-open keeps action clearance & hides trail even after mouse leaves row
            card2.locator('[data-cmd="itemmenu"]').click()
            page.locator("#apItemMenu").wait_for(state="visible")
            page.mouse.move(760, 420)
            page.wait_for_timeout(120)
            menu_pad_right = card2.locator(".sb-feed-item").evaluate("el => parseFloat(getComputedStyle(el).paddingRight || '0')")
            menu_trail_display = card2.locator(".sb-feed-trail").evaluate("el => getComputedStyle(el).display")
            assert menu_pad_right >= 80, f"Open menu row lost padding-right clearance: {menu_pad_right}"
            assert menu_trail_display == "none", f"Open menu row should hide trail icon, got {menu_trail_display}"
            page.keyboard.press("Escape")
            page.locator("#apItemMenu").wait_for(state="detached")

            assert page.locator('#orgs [data-cmd="orgviewmenu"]').count() == 0
            page.evaluate("applyTheme('light'); render(); document.activeElement?.blur?.();")
            page.mouse.move(760, 420)
            page.wait_for_timeout(180)
            page.screenshot(path=str(OUT_DIR / "05-codex-sidebar-light.png"))

            # Verify toggle button stays in exact same X & Y pixel slot (zero jitter) and does NOT tear down #root
            page.evaluate("window.__rootSentinel = document.querySelector('#root').firstElementChild;")
            toggle_flat_box = page.locator('#orgs [data-cmd="sbviewtoggleview"]').bounding_box()
            assert page.locator('#orgs [data-cmd="sbviewtoggleview"].is-active').count() == 1
            assert page.locator('#orgs .sb-sec-acts .sb-sec-btn').count() == 2
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            page.locator('#orgs .sb-org-group').first.wait_for()
            assert page.evaluate("document.querySelector('#root').firstElementChild === window.__rootSentinel"), "#root must not re-render on sidebar view toggle"
            toggle_proj_box = page.locator('#orgs [data-cmd="sbviewtoggleview"]').bounding_box()
            assert page.locator('#orgs [data-cmd="sbviewtoggleview"].is-active').count() == 0
            assert page.locator('#orgs .sb-sec-acts .sb-sec-btn').count() == 2
            assert abs(toggle_flat_box["x"] - toggle_proj_box["x"]) <= 0.5, (toggle_flat_box, toggle_proj_box)
            page.screenshot(path=str(OUT_DIR / "06-project-tree-toggled-light.png"))

            # Verify mutual-exclusion highlight between project header (.sb-org-head) and child session (.sb-tree-item)
            page.locator('#orgs [data-cmd="org"][data-key="apliot_proj"]').click()
            page.locator('#orgs .sb-org-group:has([data-cmd="org"][data-key="apliot_proj"]) .sb-tree-item[data-key="task:t_prio_3"]').click()
            page.locator(".session-workspace").wait_for(state="visible")
            assert page.evaluate("line") == "apliot_proj"
            assert page.locator('#orgs .sb-org-head.is-active').count() == 0, "Expanded project header must NOT highlight when child session is active"
            assert page.locator('#orgs .sb-org-group:has([data-cmd="org"][data-key="apliot_proj"]) .sb-tree-item[data-key="task:t_prio_3"].active').count() == 1
            page.screenshot(path=str(OUT_DIR / "06b-project-tree-child-only-light.png"))

            page.evaluate("applyTheme('dark'); render();")
            page.wait_for_timeout(150)
            assert page.locator('#orgs .sb-org-head.is-active').count() == 0
            assert page.locator('#orgs .sb-org-group:has([data-cmd="org"][data-key="apliot_proj"]) .sb-tree-item[data-key="task:t_prio_3"].active').count() == 1
            page.screenshot(path=str(OUT_DIR / "06c-project-tree-child-only-dark.png"))

            # Collapsing active project hides child -> project header highlights instead
            page.locator('#orgs [data-cmd="toggleorg"][data-key="apliot_proj"]').click()
            assert page.locator('#orgs .sb-org-head.is-active').count() == 1
            assert page.locator('#orgs .sb-org-head:has([data-cmd="org"][data-key="apliot_proj"]).is-active').count() == 1
            page.screenshot(path=str(OUT_DIR / "06d-project-tree-collapsed-active-dark.png"))

            # Expanding restores child highlight and clears project header highlight
            page.locator('#orgs [data-cmd="toggleorg"][data-key="apliot_proj"]').click()
            assert page.locator('#orgs .sb-org-head.is-active').count() == 0
            assert page.locator('#orgs .sb-org-group:has([data-cmd="org"][data-key="apliot_proj"]) .sb-tree-item[data-key="task:t_prio_3"].active').count() == 1

            # Blank draft new session in project -> no active child row, so project header highlights
            apliot_head = page.locator('#orgs .sb-org-head:has([data-cmd="org"][data-key="apliot_proj"])')
            apliot_head.hover()
            apliot_head.locator('[data-cmd="orgnewthread"]').click()
            page.locator("#agentInput").wait_for(state="visible")
            assert page.locator('#orgs .sb-org-items .sb-tree-item.active').count() == 0
            assert page.locator('#orgs .sb-org-head.is-active').count() == 1
            assert page.locator('#orgs .sb-org-head:has([data-cmd="org"][data-key="apliot_proj"]).is-active').count() == 1
            page.screenshot(path=str(OUT_DIR / "06e-project-tree-draft-org-active-dark.png"))

            # Cross-project thread click updates line & highlights only the target thread row
            page.locator('#orgs .sb-org-group:has([data-cmd="org"][data-key="acme_core"]) .sb-tree-item[data-cmd="thread"]').first.click()
            page.locator(".msg-bubble-user", has_text="旧版 Admin 后台代码").wait_for(state="visible")
            assert page.evaluate("line") == "acme_core"
            assert page.locator('#orgs .sb-org-head.is-active').count() == 0
            assert page.locator('#orgs .sb-org-group:has([data-cmd="org"][data-key="acme_core"]) .sb-tree-item[data-cmd="thread"].active').count() == 1

            # Restore t_prio_3 session and light theme for subsequent toggle geometry checks
            page.evaluate("applyTheme('light');")
            page.locator('#orgs .sb-tree-item[data-key="task:t_prio_3"]').click()
            page.locator(".session-workspace").wait_for(state="visible")
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            page.locator('#orgs .sb-feed').wait_for()
            toggle_flat_box2 = page.locator('#orgs [data-cmd="sbviewtoggleview"]').bounding_box()
            assert abs(toggle_flat_box["x"] - toggle_flat_box2["x"]) <= 0.5 and abs(toggle_flat_box["y"] - toggle_flat_box2["y"]) <= 0.5, (toggle_flat_box, toggle_flat_box2)
            assert page.locator('#orgs [data-cmd="sbviewtoggleview"].is-active').count() == 1
            # Also verify zero Y jitter when no pinned items exist
            page.evaluate("() => { for (const t of data.tasks) t.pinned_at = 0; shell({skipTitlebar: true}); }")
            b_flat = page.locator('#orgs [data-cmd="sbviewtoggleview"]').bounding_box()
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            page.locator('#orgs .sb-org-group').first.wait_for()
            b_proj = page.locator('#orgs [data-cmd="sbviewtoggleview"]').bounding_box()
            assert abs(b_flat["x"] - b_proj["x"]) <= 0.5 and abs(b_flat["y"] - b_proj["y"]) <= 0.5, (b_flat, b_proj)
            page.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            page.locator('#orgs .sb-feed').wait_for()

            bare_selects = page.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length")
            assert bare_selects == 0, f"Bare selects found: {bare_selects}"
            assert not errors, f"Console/page errors: {errors}"

            mctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
            mpage = mctx.new_page()
            merrors = []
            mpage.on("pageerror", lambda e: merrors.append(f"pageerror: {e}"))
            mpage.goto(url + "/#pair=mob-secret", wait_until="domcontentloaded")
            mpage.wait_for_timeout(400)
            assert mpage.evaluate("document.documentElement.scrollWidth <= innerWidth")
            mpage.screenshot(path=str(OUT_DIR / "07-mobile-390.png"))
            assert not merrors, f"Mobile errors: {merrors}"
        finally:
            browser.close()
            httpd.shutdown()
            httpd.server_close()

    print(f"Codex recent sidebar UI verification passed! Shots saved in {OUT_DIR}")


if __name__ == "__main__":
    run()
