"""Playwright E2E & multi-theme visual verification for Bot Habits and Global Rules in Settings."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from workbench import bot_group, line_routing, secretary_store as ss
from workbench.server import handler
from workbench.store import Store, now


def run(out_dir_str: str = "") -> None:
    out_dir = Path(out_dir_str or os.environ.get("APLIOT_UI_SCREENSHOTS") or "/tmp/veeco-bot-habits-ui")
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        store = Store(Path(td))
        with store.tx() as db:
            from workbench.store import digest
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-habits-ui"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES('onboarding_completed','1')")
            db.execute(
                "INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,?,?)",
                ("veeco", "Veeco", 0, 1),
            )
            db.execute(
                "INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,?,?)",
                ("vmeg", "VMEG", 0, 1),
            )
            sub_bot = bot_group.create_member(
                db, {"name": "数据盯盘", "role": "核心指标巡检", "line": "vmeg", "color": "mint", "shape": "closeup-cat"}
            )
            sub_id = sub_bot["id"]

            # Seed general + exclusive Bot habits
            ss.create_habit(db, {
                "kind": "tone",
                "bot_id": "master",
                "title": "对内部汇报：先给结论再附风险项",
                "instruction_text": "对内部汇报：先给结论再附风险项",
                "origin": "user_explicit",
            }, record_revision=True)
            ss.create_habit(db, {
                "kind": "tone",
                "bot_id": "",
                "title": "全组通用：去掉寒暄套话，直接进正题",
                "instruction_text": "全组通用：去掉寒暄套话，直接进正题",
                "origin": "user_explicit",
            })
            ss.create_habit(db, {
                "kind": "tone",
                "bot_id": sub_id,
                "title": "指标汇报必附 SQL 统计时间窗与环比",
                "instruction_text": "指标汇报必附 SQL 统计时间窗与环比",
                "origin": "user_explicit",
            })
            ss.create_habit(db, {
                "kind": "filter",
                "bot_id": "",
                "title": "含「每日巡检日报」→ 折叠摘要",
                "instruction_text": "含「每日巡检日报」→ 折叠摘要",
                "match": {"keywords": ["每日巡检日报"], "action": "digest"},
                "origin": "auto_learned",
            })
            for index in range(7):
                line_routing.record_routing_correction(
                    db, f"release{index} 字幕时间轴精修配音导出", "veeco", "vmeg", item_id=f"t_route_{index}",
                )
            for index in range(7):
                db.execute(
                    "INSERT INTO tips(id,line,flow,origin,advice,state,created) VALUES(?,?,?,?,?,?,?)",
                    (f"tip_ui_{index}", "vmeg" if index > 4 else "veeco", "build", None,
                     f"检查项 {index}：操作入口可用，筛选项目后核对完整内容", "active" if index < 3 else "trial", now()),
                )

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        console_errors: list[str] = []
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                page.goto(base)
                resp = page.request.post(f"{base}/api/pair", data={"code": "bot-habits-ui", "device": "verify-habits"})
                assert resp.ok, resp.status
                page.on("pageerror", lambda err: console_errors.append(f"pageerror: {err}"))
                page.on(
                    "console",
                    lambda msg: console_errors.append(f"console.{msg.type}: {msg.text}")
                    if msg.type == "error" and "favicon" not in msg.text.lower()
                    else None,
                )
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector(".bot-v4-shell", timeout=10000)
                # Neither desktop nor compact titlebars should offer a permanent habits button.
                expect(page.locator("#appTitlebar [data-cmd='botopenrules'], .bot-v4-topbar [data-cmd='botopenrules']")).to_have_count(0)
                expect(page.locator("#appTitlebar [data-cmd='botgrouptogglerightpanel']")).to_be_visible()
                expect(page.locator("#botTaskPanel [data-cmd='botopenrules'], #botTaskPanel .bot-v4-rail-foot")).to_have_count(0)
                page.screenshot(path=str(out_dir / "01-bot-topbar-light.png"))

                profile = page.locator("#modal.dialog-bot-profile")
                settings = page.locator("#appTitlebar [data-cmd='botgrouprename']")
                settings.click()
                expect(profile.get_by_text("Bot 设置", exact=True)).to_be_visible()
                expect(profile.get_by_text("Bot 名称", exact=True)).to_have_count(0)
                expect(profile.get_by_role("textbox", name="Bot 名称", exact=True)).to_be_focused()
                profile.locator("#botProfileName").fill("Vixi")
                expect(profile.locator(".bot-profile-count")).to_have_text("4/32")
                profile.get_by_role("button", name="保存名称", exact=True).click()
                expect(page.locator("#modal")).to_be_hidden()
                expect(settings).to_contain_text("Vixi")
                settings.click()
                avatar = profile.get_by_role("button", name="编辑样式", exact=True)
                page.keyboard.press("Shift+Tab")
                expect(avatar).to_be_focused()
                avatar.press("Enter")
                editor = page.get_by_role("dialog", name="编辑 Bot")
                expect(editor).to_be_visible()
                editor.get_by_role("button", name="取消").click()
                settings.click()
                expect(profile.locator("#botModalContextHost, #botPrivateCtxInput, #botSharedCtxInput")).to_have_count(0)
                expect(profile).not_to_contain_text("优先级顺序")
                entry = profile.locator(".bot-profile-habits")
                expect(entry).to_have_attribute("data-bot", "master")
                assert entry.evaluate("el => el.getBoundingClientRect().top > el.previousElementSibling.getBoundingClientRect().bottom")
                assert avatar.bounding_box()["x"] + avatar.bounding_box()["width"] < entry.bounding_box()["x"]
                assert entry.evaluate("el => el.offsetWidth === el.parentElement.clientWidth")
                profile.screenshot(path=str(out_dir / "08-bot-settings-light.png"))
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                profile.screenshot(path=str(out_dir / "09-bot-settings-dark.png"))
                entry.press("Enter")
                expect(page.locator("#modal")).to_be_hidden()
                expect(page.locator('.bot-rules-tab[data-key="bot"]')).to_have_attribute("aria-selected", "true")
                page.locator('.bot-back-chat-btn:visible').first.click()
                expect(settings).to_be_visible()
                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")

                expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)
                page.set_viewport_size({"width": 765, "height": 844})
                expect(page.locator(".is-bot-chat-topbar")).to_have_count(1)
                expect(page.locator(".bot-v4-topbar [data-cmd='botopenrules']")).to_have_count(0)
                page.set_viewport_size({"width": 1440, "height": 900})

                # Full Settings must also reach global policies from outside the Bot workspace.
                page.evaluate("() => command('page', 'team')")
                gear = page.locator("#settingsTriggerBtn")
                menu = page.locator("#apSettingsQuickMenu")
                gear.click()
                menu.get_by_text("全部设置…", exact=True).click()
                full = page.locator("#settingsModalRoot")
                full.get_by_role("tab", name="Bot 习惯").click()
                expect(full.get_by_role("button", name="管理习惯")).to_be_visible()
                page.screenshot(path=str(out_dir / "11-habits-settings-light.png"))
                full.get_by_role("button", name="管理规则").click()
                expect(full).to_be_hidden()
                expect(page.locator('.bot-rules-tab[data-key="global"]')).to_have_attribute("aria-selected", "true")
                page.locator('.bot-verify-policy-row .ap-picker-btn').last.click()
                page.locator("#apPopover").get_by_text("4 小时后自动沉入已完成", exact=True).click()
                page.wait_for_function("() => botState.workspace.config.verify_policy.auto_archive_hours === 4")
                page.locator('.bot-back-chat-btn:visible').first.click()
                expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)

                # Quick Settings opens the current Bot's habits directly.
                gear.click()
                open_habits = menu.locator('[data-cmd="botopenrules"]')
                expect(open_habits).to_contain_text("Bot 习惯")
                page.screenshot(path=str(out_dir / "12-habits-menu-light.png"))
                open_habits.click()
                expect(menu).to_have_count(0)
                page.wait_for_selector(".bot-rules-tabs-bar", timeout=8000)
                expect(page.locator('.bot-rules-tab[data-key="bot"]')).to_have_class(
                    "bot-rules-tab is-active"
                )
                rules = page.locator(".bot-rules-inner")
                expect(rules).to_contain_text("对内部汇报：先给结论再附风险项")
                expect(rules).to_contain_text("全组通用：去掉寒暄套话")
                expect(rules).not_to_contain_text("指标汇报必附 SQL")
                expect(rules).not_to_contain_text("每日巡检日报")
                expect(page.locator('[data-cmd="botmemfold"]')).to_have_attribute("aria-expanded", "false")
                expect(page.locator(".bot-v4-main .bot-v4-composer-dock")).to_have_count(0)

                quick = page.locator("#botRulesQuickInput")
                quick.fill("汇报先给结论")
                quick.press("Enter")
                preview = page.locator(".bot-quick-confirm-bar")
                expect(preview).to_contain_text("汇报先给结论")
                expect(preview).to_contain_text("专属")
                expect(page.locator(".bot-habit-title", has_text="汇报先给结论")).to_have_count(0)
                page.screenshot(path=str(out_dir / "02-bot-habits-quick-preview-light.png"))
                preview.get_by_role("button", name="确认保存").click()
                expect(page.locator(".bot-habit-title", has_text="汇报先给结论")).to_be_visible()
                expect(quick).to_have_value("")
                expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)

                page.evaluate("(id) => { const s = document.getElementById('botRulesTargetBotPicker'); s.value = id; s.dispatchEvent(new Event('change')); }", sub_id)
                expect(rules).to_contain_text("指标汇报必附 SQL")
                expect(rules).to_contain_text("全组通用：去掉寒暄套话")
                expect(rules).not_to_contain_text("汇报先给结论")
                expect(rules).not_to_contain_text("对内部汇报：先给结论再附风险项")

                page.locator('[data-cmd="botrulestab"][data-key="global"]').click()
                expect(page.locator(".bot-verify-policy-row")).to_contain_text("交付与归档")
                expect(rules.locator("#botVerifyWindowPicker")).to_have_value("4")
                expect(rules).to_contain_text("项目自动归属")
                expect(rules).to_contain_text("项目返工检查项")
                expect(rules).to_contain_text("信息箱降噪")
                expect(rules).to_contain_text("每日巡检日报")
                expect(page.locator("#appTitlebar #botCooldownPicker")).to_have_count(0)
                expect(rules.locator("#botCooldownPicker")).to_have_count(1)
                expect(rules.locator("#botStartPolicyPicker")).to_have_value("turbo")
                expect(rules).to_contain_text("对话与意图识别")
                expect(rules.locator("#botTextPolicyPicker")).to_have_value("light")
                for picker, value in (("botStartPolicyPicker","review"), ("botStartPolicyPicker","sandbox"),
                                      ("botStartPolicyPicker","turbo"),
                                      ("botTextPolicyPicker","same"),
                                      ("botTextPolicyPicker","light")):
                    with page.expect_response(lambda r: r.url.endswith("/api/bot/config") and r.request.method == "POST") as saved:
                        page.evaluate("""([id,value]) => {
                          const s=document.getElementById(id);
                          s.value=value; s.dispatchEvent(new Event('change'));
                        }""", [picker,value])
                    assert saved.value.ok
                    cfg = saved.value.json()["config"]
                    assert (cfg["auto_start_feedback"], cfg["auto_start_low_risk"]) == ((False, False) if value == "review" else (True, True))
                    if picker == "botStartPolicyPicker":
                        assert cfg["approval_mode"] == value
                    assert cfg["fast_text"] == (value != "same")
                    expect(rules.locator("#"+picker)).to_have_value(value)
                    expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)
                expect(page.locator(".bot-routing-row")).to_have_count(7)
                expect(page.locator(".bot-rules-tip")).to_have_count(5)
                expect(rules.get_by_role("heading", name="修正与经验").locator("..").locator(".bot-sec-cnt")).to_have_text("0")

                layout = rules.evaluate("""root => {
                  const quick = root.querySelector('.bot-rules-quick').getBoundingClientRect();
                  const card = root.querySelector('.bot-rules-sec').getBoundingClientRect();
                  const rows = [...root.querySelectorAll('.bot-routing-row, .bot-rules-tip .bot-lesson-row')];
                  return {
                    delta: Math.max(Math.abs(quick.left - card.left), Math.abs(quick.right - card.right)),
                    heights: rows.map(row => row.getBoundingClientRect().height),
                    bare: [...root.querySelectorAll('select')].filter(el => !el.closest('.is-custom-picker')).length
                  };
                }""")
                assert layout["delta"] <= 1.5, layout
                assert layout["heights"] == [36] * 12, layout
                assert layout["bare"] == 0, layout
                page.screenshot(path=str(out_dir / "03-global-rules-light.png"))

                route = page.locator(".bot-routing-row", has_text="release6")
                route.hover()
                route.get_by_role("button", name="编辑项目纠偏").click()
                terms = page.locator(".bot-routing-editor [data-route-term]")
                term = terms.first.input_value()
                terms.first.uncheck()
                page.locator(".bot-routing-target .ap-picker-btn").click()
                page.locator("#apPopover").get_by_text("Veeco", exact=True).click()
                page.screenshot(path=str(out_dir / "04-global-rules-edit-light.png"))
                page.locator('[data-cmd="botroutecorrsave"]').click()
                expect(page.locator(".bot-routing-editor")).to_have_count(0)
                moved = page.locator(".bot-routing-row", has_text="Veeco")
                expect(moved).to_have_count(1)
                expect(moved).not_to_contain_text(term)

                tips = rules.get_by_role("heading", name="项目返工检查项").locator("xpath=../..")
                tips.get_by_role("button", name="查看全部 7 条").click()
                expect(tips.locator(".bot-rules-tip")).to_have_count(7)
                tips.locator(".bot-rules-picker .ap-picker-btn").click()
                page.locator("#apPopover").get_by_text("VMEG", exact=True).click()
                expect(tips.locator(".bot-rules-tip")).to_have_count(2)
                tips.locator(".bot-rules-tip-text").first.click()
                expect(tips.locator(".bot-rules-tip-detail")).to_contain_text("核对完整内容")
                expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)

                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
                page.screenshot(path=str(out_dir / "05-global-rules-dark.png"))
                gear.click()
                expect(open_habits).to_be_visible()
                page.screenshot(path=str(out_dir / "14-habits-menu-dark.png"))
                open_habits.click()
                expect(page.locator('.bot-rules-tab[data-key="bot"]')).to_have_attribute("aria-selected", "true")
                page.locator('[data-cmd="botrulestab"][data-key="global"]').click()

                page.set_viewport_size({"width": 390, "height": 844})
                page.wait_for_timeout(220)
                overflow = page.locator('[data-scroll-scope="rules"]').evaluate("el => el.scrollWidth > el.clientWidth + 1")
                assert not overflow, "Horizontal overflow detected on 390×844 global rules"
                expect(page.locator(".bot-routing-row").first.get_by_role("button", name="编辑项目纠偏")).to_be_visible()
                page.screenshot(path=str(out_dir / "06-global-rules-mobile.png"))
                quick.fill("以后把演示周报静默")
                page.locator('[data-cmd="botquickparse"]').click()
                expect(preview).to_contain_text("全部 Bot 通用")
                preview.get_by_role("button", name="确认保存").click()
                expect(page.locator(".bot-habit-title", has_text="演示周报")).to_be_visible()
                expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)
                page.locator('[data-cmd="botrulestab"][data-key="bot"]').click()
                expect(quick).to_be_visible()
                assert not page.locator('[data-scroll-scope="rules"]').evaluate("el => el.scrollWidth > el.clientWidth + 1")
                page.screenshot(path=str(out_dir / "07-bot-habits-mobile.png"))

                page.locator('.bot-back-chat-btn:visible').first.click()
                page.locator('[data-cmd="botmobmore"]').click()
                page.locator('.bot-mob-sheet [data-cmd="botgrouprename"]').click()
                expect(profile.locator("#botProfileName")).to_have_value("数据盯盘")
                expect(profile.locator("#botProfileName")).not_to_be_focused()
                expect(page.locator(".bot-mob-sheet")).to_have_count(0)
                expect(entry).to_have_attribute("data-bot", sub_id)
                assert profile.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                assert avatar.bounding_box()["y"] + avatar.bounding_box()["height"] < entry.bounding_box()["y"]
                profile.get_by_role("textbox", name="Bot 名称").fill("数据巡检 Bot")
                expect(profile.locator(".bot-profile-count")).to_have_text("8/32")
                profile.get_by_role("button", name="保存名称").click()
                expect(page.locator("#modal")).to_be_hidden()
                page.locator('[data-cmd="botmobmore"]').click()
                page.locator('.bot-mob-sheet [data-cmd="botgrouprename"]').click()
                expect(profile.locator("#botProfileName")).to_have_value("数据巡检 Bot")
                profile.screenshot(path=str(out_dir / "10-bot-settings-mobile.png"))
                entry.click()
                expect(page.locator("#modal")).to_be_hidden()
                expect(page.locator('.bot-rules-tab[data-key="bot"]')).to_contain_text("数据巡检 Bot")

                expect(page.locator("#toast:popover-open")).to_have_count(0, timeout=6000)
                page.evaluate("() => command('page', 'settings')")
                page.locator(".settings-page").get_by_role("tab", name="Bot 习惯").click()
                expect(page.locator(".settings-page").get_by_role("tab", name="Bot 习惯")).to_be_in_viewport()
                mobile_settings = page.locator("#set-sec-habits")
                expect(mobile_settings.get_by_role("button", name="管理规则")).to_be_visible()
                assert mobile_settings.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
                page.screenshot(path=str(out_dir / "13-habits-settings-mobile.png"))
                mobile_settings.get_by_role("button", name="管理习惯").click()
                expect(page.locator('.bot-rules-tab[data-key="bot"]')).to_contain_text("数据巡检 Bot")

                # A pending proposal stays discoverable without a permanent titlebar badge.
                with store.tx() as db:
                    ss.create_proposal(db, {"title": "会议提醒自动回复", "status": "pending"})
                page.set_viewport_size({"width": 1440, "height": 900})
                page.evaluate("() => loadBotWorkspace(true)")
                gear.click()
                expect(open_habits).to_contain_text("1 项待审批")
                open_habits.click()
                page.locator(".bot-rules-prop-banner button").click()
                proposal = page.locator(".bot-rule-row.is-proposal", has_text="会议提醒自动回复")
                expect(proposal.get_by_role("button", name="批准")).to_be_visible()
                expect(proposal.get_by_role("button", name="忽略")).to_be_visible()

                ctx.close()
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

        assert not console_errors, f"Unexpected console/page errors: {console_errors}"
    print(f"PASS: verify_bot_habits_topbar_ui -> {out_dir}")


if __name__ == "__main__":
    run()
