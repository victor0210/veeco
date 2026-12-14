"""Desktop and phone Agent-Native regression against an isolated real service."""
import base64
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from tests.test_feishu_weekly import CHAT, item
from workbench import artifacts, collab
from workbench.agents import work_once
from workbench.application.im import weekly
from workbench.release import release_once
from workbench.server import handler
from workbench.store import Store, claim, confirm, continue_task, create_candidate, digest, finish, now


def check_ime_enter(composer):
    result = composer.evaluate("""el => {
      const form = el.form;
      const originalNow = performance.now;
      let time = Math.floor(originalNow.call(performance)) - 2;
      let submits = 0;
      performance.now = () => time;
      form.requestSubmit = () => { submits++; };
      const compose = type => el.dispatchEvent(new CompositionEvent(type, { bubbles: true }));
      const enter = (options = {}) => el.dispatchEvent(new KeyboardEvent('keydown', {
        key: 'Enter', bubbles: true, cancelable: true, ...options,
      }));
      try {
        compose('compositionstart');
        enter();
        const duringComposition = submits;
        compose('compositionend');
        time += 0.5;
        const canceledWithinWindow = !enter();
        const withinWindow = submits;
        time += 0.5;
        enter({ isComposing: true });
        enter({ keyCode: 229 });
        const withImeFlags = submits;
        enter();
        const atWindowEnd = submits;
        enter({ shiftKey: true });
        return { duringComposition, canceledWithinWindow, withinWindow, withImeFlags, atWindowEnd, submits };
      } finally {
        performance.now = originalNow;
        delete form.requestSubmit;
      }
    }""")
    assert result == {
        "duringComposition": 0,
        "canceledWithinWindow": True,
        "withinWindow": 0,
        "withImeFlags": 0,
        "atWindowEnd": 1,
        "submits": 1,
    }, result


def main():
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-smoke-dummy",
            "APLIOT_GROKBOT_ADAPTER": "",
            "APLIOT_CUA_DRIVER": "",
            "APLIOT_GROK_ROUTINES": "",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        skills_home = Path(folder) / "skills-home"
        (skills_home / ".agents" / "skills" / "demo-audit").mkdir(parents=True, exist_ok=True)
        (skills_home / ".agents" / "skills" / "demo-audit" / "SKILL.md").write_text(
            "---\nname: Demo Audit\ndescription: Review diffs and verify edge cases before delivery\n---\n\n# Demo Audit\n",
            encoding="utf-8",
        )
        (skills_home / ".claude" / "skills").mkdir(parents=True, exist_ok=True)
        os.symlink(str(skills_home / ".agents" / "skills" / "demo-audit"), str(skills_home / ".claude" / "skills" / "demo-audit"))
        (skills_home / ".codex" / "skills" / "codex-helper").mkdir(parents=True, exist_ok=True)
        (skills_home / ".codex" / "skills" / "codex-helper" / "SKILL.md").write_text(
            "---\nname: Codex Helper\ndescription: Fast codebase exploration checklist\n---\n\n# Codex Helper\n",
            encoding="utf-8",
        )
        (skills_home / ".codex" / "skills" / ".system").mkdir(parents=True, exist_ok=True)
        (skills_home / ".codex" / "skills" / ".system" / "SKILL.md").write_text("---\nname: sys\ndescription: hidden\n---\n", encoding="utf-8")
        s = Store(folder)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []
        screenshots = os.environ.get("APLIOT_UI_SCREENSHOTS")

        def capture(page, name):
            if screenshots:
                path = Path(screenshots)
                path.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(path / (name + ".png")))

        def click_office_world(page, wx, wy):
            pt = page.evaluate(
                "([x, y]) => window.officeWorldToClient ? window.officeWorldToClient(x, y) : null",
                [wx, wy],
            )
            if pt:
                page.mouse.click(pt["x"], pt["y"])
                return
            box = page.locator("#officeCanvas").bounding_box()
            page.mouse.click(box["x"] + box["width"] * (wx / 960), box["y"] + box["height"] * (wy / 520))

        try:
            def device(width, code):
                with s.tx() as db:
                    db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
                page = browser.new_page(viewport={"width": width, "height": 900})
                page.set_default_timeout(7000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if "Content Security Policy" in m.text else None)
                page.goto(url + "/#pair=" + code)
                if width <= 760:
                    page.locator(".mc-home-page").wait_for()
                else:
                    page.locator('#officeNav [data-cmd="page"][data-key="office"]').click()
                    page.locator("#officeCanvas").wait_for()
                return page

            a, b = device(390, "phone-secret"), device(1440, "desktop-secret")

            def click(page, name):
                scope = page.locator("dialog[open]") if name == "确认并派工 →" and page.locator("dialog[open]").count() else page
                scope.get_by_role("button", name=name, exact=True).click()

            def mobile_go(p, nav_key):
                if not p.locator(".mc-drawer-panel").is_visible():
                    p.locator('[data-cmd="mopendrawer"]:visible').first.click()
                    p.locator(".mc-drawer-panel").wait_for()
                if nav_key == "mhome":
                    p.locator('.mc-drawer-nav-item[data-cmd="mhome"]').click()
                else:
                    p.locator(f'.mc-drawer-nav-item[data-cmd="page"][data-key="{nav_key}"]').click()
                p.locator(".mc-drawer-panel").wait_for(state="detached")

            def pick_option(page, select_id, value):
                page.locator(f'[data-picker-trigger="{select_id}"]').click()
                pop = page.locator("#apPopover")
                pop.wait_for(state="visible")
                pop.locator(f'.ap-popover-opt[data-value="{value}"]').click()
                pop.wait_for(state="detached")

            # 0. Verify Office Dispatch after navigation and the default Codex Mobile Home.
            b.locator(".mode-switch .mode-tab.active", has_text="办公室调度").wait_for()
            assert b.locator(".office-blackboard").count() == 0
            assert b.locator("#officeRecentRail").count() == 0
            if b.locator("#orgs .sb-feed").count():
                b.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            b.locator("#orgs .sb-org-head", has_text="个人工作").wait_for()
            b.wait_for_timeout(180)
            capture(b, "29-desktop-codex-office-home")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            mobile_go(a, "office")
            a.locator("#officeCanvas").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "34-mobile-codex-office")

            # Switch both devices to Agent Chat via Codex mobile drawer / topbar mode switcher
            mobile_go(a, "agent")
            a.locator("#agentInput").wait_for()
            b.locator('.mode-switch [data-key="session"]').click()
            b.locator("#agentInput").wait_for()
            check_ime_enter(a.locator("#agentInput"))
            check_ime_enter(b.locator("#agentInput"))

            # 1. Conversational task drafting in Agent Home (never auto-confirms)
            pick_option(a, "agentExecAgent", "chat")
            a.locator("#agentInput").fill("请帮我把这条客服反馈建成归档候选：导出超时，需核对日志。")
            a.locator("#agentSend").click()
            a.locator(".inline-card-wrap .decision-title").wait_for()
            with s.tx() as db:
                assert db.execute("SELECT count(*) FROM candidates WHERE status='pending'").fetchone()[0] == 1
                assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0

            # 2. Natural-language confirmation attempt MUST be refused; button confirmation only
            a.locator("#agentInput").fill("同意，帮我直接确认派工")
            a.locator("#agentSend").click()
            a.get_by_text("本人点击下方决策卡的确认按钮", exact=False).wait_for()
            with s.tx() as db:
                assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 0
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")

            click(b, "刷新")
            b.locator('#orgs .sb-tree-item[data-cmd="thread"], #sbThreads .sb-tree-item[data-cmd="thread"]').first.click()
            b.locator(".inline-card-wrap .decision-title").wait_for()
            capture(b, "01-agent-home")
            capture(a, "07-mobile-agent-confirm")

            # 3. Traditional two-step assign modal shortcut from Agent composer + menu
            b.locator('[data-cmd="agentplus"]').click()
            b.locator('#apAgentPlusMenu [data-cmd="new"]').click()
            b.get_by_label("交办内容或原文").fill("根据本周客户反馈生成调研报告")
            capture(b, "02-assign-modal")
            click(b, "关闭")

            # 4. Inspect full material and verify concurrent double-device idempotent confirm
            click(a, "查看全部材料")
            a.get_by_role("heading", name="交办材料").wait_for()
            click(a, "确认并派工 →")
            click(b, "确认并派工 →")
            with s.tx() as db:
                assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
            b.get_by_role("button", name="暂停后续动作").wait_for()
            capture(b, "04-running-monitor")
            click(b, "暂停后续动作")
            b.get_by_role("button", name="恢复执行").wait_for()
            click(b, "恢复执行")
            for _ in range(2):
                assert work_once(s, {"local"})

            # 5. Deliverable reader, session-linked scheduled task, and feedback loop
            a.get_by_role("button", name="‹ 返回").click()
            a.locator("#agentInput").wait_for()
            a.locator('[data-cmd="agentplus"]').click()
            a.locator('#apAgentPlusMenu [data-key="done"]').click()
            click(a, "阅读报告")
            a.get_by_role("heading", name="交付阅读", exact=True).wait_for()
            assert "导出超时" in a.locator(".reading").inner_text()
            click(b, "刷新")
            b.locator("#appTitlebar .tb-crumb-cur", has_text="交付阅读").wait_for()
            assert not b.locator("header.topbar").is_visible()
            assert b.locator("#appTitlebar .tb-crumb-back").is_visible()
            capture(b, "03-deliverable-reader")
            capture(a, "08-mobile-deliverable")
            click(a, "创建定时任务")
            a.locator("#schedform [name=instructions]").fill("每周五复查导出超时修复情况")
            click(a, "创建")
            a.locator("dialog#modal[open]").wait_for(state="detached")
            a.locator(".sched-detail h2").wait_for()
            assert "导出超时" in a.locator(".sched-inst-body").inner_text()
            a.locator('.sched-detail [data-cmd="scheddelete"]').click()
            click(a, "确认删除")
            a.locator(".sched-preset-grid").wait_for()
            mobile_go(a, "today")
            click(a, "最近交付")
            click(a, "阅读报告")
            click(a, "记录使用反馈")
            a.get_by_label("下次同类任务应注意什么").fill("保留数据来源")
            click(a, "保存反馈")
            click(a, "‹ 返回")

            # 6. Knowledge sources, Codex + DeepSeek settings panel, and quick jump
            mobile_go(a, "knowledge")
            click(a, "添加知识源")
            a.get_by_label("知识源名称").fill("团队手册")
            a.get_by_label("文件名、文档 ID 或链接").fill("手册.md")
            click(a, "保存知识源")
            a.get_by_role("heading", name="团队手册").wait_for()
            click(a, "开启回写")
            click(a, "确认")
            a.get_by_role("button", name="关闭回写").wait_for()
            click(b, "知识库")
            click(b, "刷新")
            b.locator("#knowledgePage .kb-lite-bar").wait_for()
            assert b.locator(".conn-dot.is-ok").count() == 1
            capture(b, "05-knowledge")
            click(a, "移除")
            click(a, "确认")
            a.get_by_role("heading", name="团队手册").wait_for(state="detached")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            click(b, "接入与设置")
            b.locator("#settingsModalRoot .settings-dialog").wait_for()
            sm_box = b.locator("#settingsModalRoot .settings-dialog").bounding_box()
            assert sm_box and 720 <= sm_box["width"] <= 920 and 480 <= sm_box["height"] <= 640, sm_box
            assert b.locator("#settingsModalRoot .settings-nav-list .set-nav-item").count() == 8
            nav_clip = b.evaluate("""() => [...document.querySelectorAll('#settingsModalRoot .set-nav-label')].filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.textContent.trim())""")
            assert nav_clip == [], f"Truncated settings nav labels: {nav_clip}"
            assert b.locator("#settingsModalRoot .set-diag-fold").count() == 1
            assert not b.locator("#settingsModalRoot .set-diag-fold").evaluate("el => el.open")
            assert b.locator("#settingsModalRoot .lw-provider-grid").count() == 0
            assert b.locator('#settingsModalRoot [data-cmd="togglecliworker"]').count() == 0
            assert b.locator('#settingsModalRoot [data-cmd="togglecliagent"][data-key$=":1"]').count() >= 2
            assert b.locator('#settingsModalRoot [data-cmd="togglecliagent"][data-key$=":0"]').count() == 0
            assert "待处理" in b.locator("#settingsModalRoot .set-nav-status-btn").inner_text()
            assert b.locator("#settingsModalRoot .set-warn-strip").count() == 1
            b.wait_for_function("() => { const imgs = [...document.querySelectorAll('#settingsModalRoot .vendor-ico-img')]; return imgs.length >= 2 && imgs.every(i => i.complete && i.naturalWidth > 0); }", timeout=5000)
            rescan_geom = b.evaluate("""() => {
              const btn = document.querySelector('#settingsModalRoot [data-cmd="rescanproviders"]');
              const svg = btn?.querySelector('svg');
              const span = btn?.querySelector('span');
              if (!btn || !svg || !span) return null;
              const sr = svg.getBoundingClientRect();
              const tr = span.getBoundingClientRect();
              return { display: getComputedStyle(btn).display, gapPx: tr.left - sr.right };
            }""")
            assert rescan_geom and rescan_geom["display"] in ("inline-flex", "flex") and rescan_geom["gapPx"] >= 4, rescan_geom
            capture(b, "06-settings")
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(80)
            capture(b, "06b-settings-dark")
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            # Computer & Browser tab was merged away; Notch Pet lives in Appearance, legacy deep-link routes to Devices
            assert b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-computer"]').count() == 0
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
            b.locator("#settingsModalRoot #set-sec-appearance").wait_for()
            assert b.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchpet"]').count() == 1
            assert b.locator('#notchPetToggle[data-cmd="togglenotchpet"]').count() == 1
            with b.expect_response(lambda res: res.url.endswith("/api/notch/config") and res.status == 200):
                b.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchpet"]').click()
            assert b.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchpet"]').get_attribute("aria-checked") == "false"
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator("#settingsModalRoot").wait_for(state="hidden")
            with b.expect_response(lambda res: res.url.endswith("/api/notch/config") and res.status == 200):
                b.locator('#notchPetToggle').click()
            click(b, "接入与设置")
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
            assert b.locator('#settingsModalRoot #set-sec-appearance [data-cmd="togglenotchpet"]').get_attribute("aria-checked") == "true"
            b.evaluate("() => command('opensettings', 'set-sec-computer')")
            b.locator("#settingsModalRoot #set-sec-devices").wait_for()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-ai"]').click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            # Manually enable codex + antigravity from candidates before entering Pixel Office.
            b.locator('#settingsModalRoot [data-cmd="togglecliagent"][data-key="codex:1"]').click()
            b.locator('#settingsModalRoot [data-cmd="togglecliagent"][data-key="codex:0"]').wait_for()
            b.locator('#settingsModalRoot [data-cmd="togglecliagent"][data-key="antigravity:1"]').click()
            b.locator('#settingsModalRoot [data-cmd="togglecliagent"][data-key="antigravity:0"]').wait_for()
            b.keyboard.press("Escape")
            b.locator("#settingsModalRoot").wait_for(state="hidden")
            mobile_go(a, "settings")
            a.get_by_role("heading", name="本机 Agent", exact=True).wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "12-mobile-settings")
            b.keyboard.press("Control+k")
            b.locator("dialog#modal.dialog-jump").wait_for()
            y_jump_before = b.locator("#modal").bounding_box()["y"]
            b.get_by_label("搜索页面、流程或任务").fill("目标")
            b.wait_for_timeout(80)
            y_jump_after = b.locator("#modal").bounding_box()["y"]
            assert y_jump_before <= 130 and abs(y_jump_after - y_jump_before) < 1.5, (y_jump_before, y_jump_after)
            capture(b, "94-desktop-jump-top-anchored")
            b.get_by_role("dialog", name="快速跳转").get_by_role("button", name="目标", exact=True).click()
            b.locator("#appTitlebar .tb-crumb-cur", has_text="目标").wait_for()
            assert not b.locator("header.topbar").is_visible()
            with s.tx() as db:
                assert db.execute("SELECT count(*) FROM tasks").fetchone()[0] == 1
                assert db.execute("SELECT count(*) FROM feedback").fetchone()[0] == 1

            # 7. Mixed Feishu weekly packet surfaces inline on Agent Home with evidence & diff guard
            mobile_go(a, "agent")
            a.locator("#agentInput").wait_for()
            with s.tx() as db:
                weekly.bind(db, dict(line="personal", group=CHAT))
            messages = [
                item("n1", "0055555555555"),
                item("n2", "![Image](img_v3_example) @测试 目前不支持的平台"),
                item("n3", "【渠道用量日报】导出错误数量为零"),
                item("m1", "晨帆：导出超时，等待日志。"),
                item("m2", "石榴：字幕错位，等待样例。"),
            ]

            def sync():
                with s.tx() as db:
                    db.execute("UPDATE weekly_bindings SET due=0")
                with patch.object(weekly, "call", return_value={"messages": messages, "has_more": False}):
                    assert weekly.sync_once(s)

            sync()
            a.reload()
            a.locator(".mc-home-page").wait_for()
            mobile_go(a, "agent")
            a.locator("#agentInput").wait_for()
            clues = a.locator(".weekly-clues")
            clues.wait_for()
            assert "导出超时" in clues.inner_text() and "字幕错位" in clues.inner_text()
            assert all(x not in clues.inner_text() for x in ("005555", "img_v3", "渠道用量日报"))
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            clues.locator("li").first.get_by_role("button").click()
            assert "群消息 #4" in a.get_by_role("dialog").inner_text()
            a.get_by_role("dialog").get_by_role("button", name="查看本周全部群消息").click()
            a.get_by_role("heading", name="本周群消息").wait_for()
            sheet = a.locator("dialog[open]")
            assert "字幕错位" in sheet.inner_text()
            # Signal messages lead; IDs / image placeholders / usage digests sit in a collapsed group.
            first_group = sheet.locator(".msg-group").first
            assert "和问题线索相关" in first_group.inner_text() and "导出超时" in first_group.inner_text()
            assert sheet.locator(".msg-group").last.get_attribute("open") is None
            messages.append(item("m3", "晨帆：已补充导出日志。"))
            sync()
            latest = a.get_by_role("button", name="核对最新材料")
            latest.wait_for(timeout=15000)
            assert a.get_by_role("dialog").get_by_role("button", name="确认生成周报").is_disabled()
            latest.click()
            assert "新增或变更 1 条" in a.locator("dialog .diff").inner_text()
            assert a.locator("dialog .msg-item.is-new").count() == 1
            assert a.locator("dialog .msg-item.is-new").is_visible(), "新增消息不能藏在折叠分组里"
            capture(a, "09-mobile-diff")
            click(a, "关闭")

            b.locator('#nav [data-key="agent"]').click()
            b.locator("#agentInput").wait_for()
            click(b, "刷新")
            b.locator(".weekly-clues").wait_for()
            capture(b, "10-desktop-weekly-agent")
            capture(b, "33-desktop-codex-agent-chat")
            b.locator(".weekly-review [data-cmd=materials]").first.click()
            b.locator("dialog[open] .msg-group").first.wait_for()
            capture(b, "13-desktop-material")
            click(b, "关闭")

            # 8. One-step form assign & confirm still works via /api/candidate/run
            b.locator('[data-cmd="agentplus"]').click()
            b.locator('#apAgentPlusMenu [data-cmd="new"]').click()
            b.get_by_label("交办内容或原文").fill("自动拟题的交办")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200):
                click(b, "确认并立即派工")
            b.locator("dialog[open]").wait_for(state="detached")
            with s.tx() as db:
                task = db.execute("SELECT t.id FROM tasks t JOIN candidates c ON t.id=c.id WHERE c.title='自动拟题的交办'").fetchone()
                assert task is not None
                assert db.execute("SELECT count(*) FROM events WHERE task=? AND kind='confirmed'", (task[0],)).fetchone()[0] == 1

            # 9. Blocked external release verifies without resending
            with s.tx() as db:
                db.execute("INSERT INTO targets VALUES('demo','personal','测试交付目录',?,'folder')", (folder,))
                blocked = create_candidate(db, dict(line="personal", title="发布回执待核实", flow="archive", target="demo"))
                confirm(db, [dict(id=blocked, version=1)])
            for _ in range(2):
                assert work_once(s, {"local"})
            with patch("workbench.release.send", side_effect=TimeoutError) as send:
                for _ in range(3):
                    with s.tx() as db:
                        db.execute("UPDATE releases SET expires=0 WHERE task=?", (blocked,))
                    assert release_once(s)
                b.locator('#nav [data-key="today"]').click()
                b.locator('.todo-filter-bar [data-cmd="tab"][data-key="blocked"]').click()
                b.get_by_role("button", name="重新核对回执").wait_for()
                capture(b, "11-desktop-exception")
                with b.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                    click(b, "重新核对回执")
                with s.tx() as db:
                    db.execute("UPDATE releases SET expires=0 WHERE task=?", (blocked,))
                assert release_once(s)
                assert send.call_count == 1, "核对动作不能再次发布"

            # 10. Real Pixel Office: shared station pool, multi-instance concurrent employees, DeepSeek + Codex, DIY stations/profiles & ATC skin
            with s.tx() as db:
                for ttl, eng, flw in [
                    ("接口重构排查", "codex", "build"),
                    ("订单导出性能分析", "codex", "research"),
                    ("客户周报复盘草案", "antigravity", "brief"),
                ]:
                    mid = create_candidate(db, dict(line="personal", title=ttl, flow=flw, agent=eng, reviewer=eng, body=ttl + "详细上下文"))
                    confirm(db, [dict(id=mid, version=1)])

            b.locator('#nav [data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            b.get_by_role("button", name="刷新").click()
            b.wait_for_timeout(400)
            assert b.locator(".office-blackboard").count() == 0
            assert b.get_by_role("button", name="展开黑板").count() == 0
            assert b.get_by_role("button", name="收起黑板").count() == 0

            # Click wall Goal Corkboard (x=718, y=40 in 960x520) -> Goals page, then return to Office
            click_office_world(b, 718, 40)
            b.locator("#appTitlebar .tb-crumb-cur", has_text="目标").wait_for()
            assert not b.locator("header.topbar").is_visible()
            b.locator('#nav [data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()

            # Default interaction-triggered slide-over drawer mode: canvas starts full-bleed & unobstructed
            b.locator(".office-main.is-wide").wait_for()
            assert b.locator(".office-float-drawer").count() == 0
            wide_default_w = b.locator("#officeCanvas").bounding_box()["width"]
            assert wide_default_w >= 1000, wide_default_w
            capture(b, "27-desktop-office-wide-clean")

            # Click the vacant 6th shared station (ws-6 at gx=18, gy=8 -> center 800, 380 in 960x520) -> quick dispatch drawer slides out!
            click_office_world(b, 800, 380)
            b.locator(".office-float-drawer .office-drawer").wait_for()
            assert abs(b.locator("#officeCanvas").bounding_box()["width"] - wide_default_w) < 2
            drawer = b.locator(".office-drawer")
            assert "工位 B3" in drawer.inner_text() and "快速派工" in drawer.inner_text()
            assert "DeepSeek" not in drawer.inner_text()
            assert "Grok Bot" in drawer.inner_text() and "未配置" in drawer.inner_text()
            drawer.get_by_role("button", name="前往接入与设置").wait_for()
            b.wait_for_timeout(200)
            capture(b, "14-desktop-office-pixel")

            # Enter DIY mode: theme + pet + decor + add 7th shared station + save, verify per-line persistence
            b.locator('.topbar [data-cmd="diyopen"]').click()
            b.locator('[data-diy="theme:midnight-lab"]').click()
            b.locator("#diyPetName").fill("米糕")
            b.locator('[data-diy="tab:decor"]').click()
            b.locator('[data-diy="tool:arcade"]').click()
            click_office_world(b, 420, 260)
            assert "复古街机" in b.locator(".diy-decor-list").inner_text()
            capture(b, "15-desktop-office-diy")

            b.locator('[data-diy="tab:stations"]').click()
            b.locator('[data-diy="addstation"]').click()
            assert "公共工位池 (7/9)" in b.locator(".diy-panel").inner_text()

            with b.expect_response(lambda res: res.url.endswith("/api/office/layout") and res.status == 200):
                b.locator('.diy-panel [data-diy="save"]').click()
            b.reload()
            b.locator("#officeCanvas").wait_for()
            assert b.locator(".topbar.is-office-bar").is_visible()
            assert not b.locator(".topbar.is-office-bar .topbar-title").is_visible()
            assert "暖木工作室" in b.locator(".topbar-meta").inner_text()
            b.locator('#orgs [data-cmd="org"][data-key="personal"]').click()
            assert "深夜极客屋" in b.locator(".topbar-meta").inner_text()

            b.locator('.topbar [data-cmd="diyopen"]').click()
            assert b.locator("#diyPetName").input_value() == "米糕"
            b.locator("#diyPetPreview").wait_for()
            b.locator('[data-diy="tab:stations"]').click()
            assert "公共工位池 (7/9)" in b.locator(".diy-panel").inner_text()
            b.locator('[data-diy="tab:profiles"]').click()
            b.locator("#diyAvatarPreview").wait_for()
            b.locator('[data-diy="editprofile:deepseek"]').click()
            b.locator('[data-diy="styleidx:1"]').click()
            b.locator('[data-diy="shirt:#E11D48"]').click()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            pick_option(b, "diyAccessory", "crown")
            capture(b, "18-desktop-office-avatar-diy")
            b.get_by_role("button", name="取消").click()

            with b.expect_response(lambda res: res.url.endswith("/api/office/layout") and res.status == 200):
                b.get_by_role("button", name="切换调度塔台").click()
            b.locator(".office-page.theme-atc").wait_for()
            capture(b, "16-desktop-office-atc")

            # A2 Full-Width Session Flow: click task in Codex Left Sidebar -> Session Window -> supplement & resume -> back to Office
            with b.expect_response(lambda res: res.url.endswith("/api/office/layout") and res.status == 200):
                b.get_by_role("button", name="切回像素风").click()
            b.locator('#orgs .sb-tree-item', has_text="客户周报复盘草案").click()
            b.locator(".session-workspace").wait_for()
            assert not b.locator(".session-topbar").is_visible()
            assert not b.locator(".mc-ses-pill").is_visible()
            assert b.locator(".skin-dots").count() == 0
            assert "个人工作" in b.locator("#appTitlebar .tb-crumb").inner_text()
            assert "客户周报复盘草案" in b.locator("#appTitlebar .tb-crumb").inner_text()
            b.locator(".session-workspace .session-stream").wait_for()
            assert b.locator(".session-stages-bar").count() == 0
            assert b.locator(".session-subbar").count() == 0
            assert b.locator(".session-tabs").count() == 0
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            b.locator(".session-workspace .cf-work-summary", has_text="正在派给").wait_for(timeout=5000)

            with s.tx() as db:
                wt = db.execute("SELECT id FROM candidates WHERE title='客户周报复盘草案'").fetchone()[0]
                db.execute("INSERT OR REPLACE INTO steps VALUES(?,0,?,'antigravity',?)", (wt, "### 阶段草稿\n\n- 需补充 **查询城市** 与数据口径。", 1795704100))
                db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,'start','交付草稿 · antigravity',?)", (wt, 1795704090))
                db.execute("INSERT INTO events(task,kind,body,created) VALUES(?,'rejected','### 验收未通过\n\n1. **缺少参数** — 请补充目标城市。\n2. 建议直接下方补充后恢复执行。',?)", (wt, 1795704110))
                db.execute("UPDATE tasks SET status='blocked',stage=0,reason='### 验收未通过\n\n1. **缺少参数** — 请补充目标城市。',updated=? WHERE id=?", (1795704115, wt))

            b.get_by_role("button", name="刷新").click()
            b.locator(".session-workspace .cf-work-summary", has_text="需要你处理").wait_for(timeout=5000)
            assert b.locator(".session-subbar").count() == 0
            assert "阶段草稿" in b.locator(".session-stream").inner_text() and "缺少参数" in b.locator(".session-stream").inner_text()
            capture(b, "31-desktop-codex-session-active")

            b.locator("#officeComposerInput").fill("请按上海本周一线客服反馈整理重点。")
            with b.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                b.locator('#officeComposerForm button[type="submit"]').click()
            b.locator(".session-workspace .cf-work-summary", has_text="正在派给").wait_for(timeout=5000)
            b.locator('#appTitlebar .tb-crumb-root[data-cmd="mode"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()

            # Click North CEO Wing center executive desk (x=458, y=-116) -> CEO Command Desk & inline collect/dispatch
            click_office_world(b, 458, -116)
            b.locator("#ceoDispatchForm").wait_for()
            assert "办公室 · 北翼中枢" in b.locator(".office-drawer-head").inner_text()

            # Seed a rich Markdown delivered task (with highlight, Python syntax card, diff patch & local image)
            png_1px = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
            from workbench import uploads as _up
            with s.tx() as db:
                saved_chart = _up.save_upload_bytes(db, s.root, "personal", png_1px, "weather-chart.png")
                md_id = create_candidate(db, dict(line="personal", title="成都今日天气与出行建议", flow="brief", agent="codex", reviewer="codex", body="看看今天成都天气如何"))
                confirm(db, [dict(id=md_id, version=1)])
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (md_id,))
                j0 = claim(db, {"codex"})
                assert j0 and j0["id"] == md_id
                rich_md = (
                    "# 今日天气（成都）\n\n"
                    "**核心结论**：今天成都阴天为主，偶有小雨，气温约 9–14°C，晚间偏凉需备外套。\n\n"
                    "- 温度区间：9°C ~ 14°C\n"
                    "- 降水概率：夜间小雨\n"
                    "- 气象端点：`api.open-meteo.com/v1/forecast`\n"
                    "- 出行建议：==随身携带折叠伞==\n\n"
                    "```python\n"
                    "# 天气提醒判定\n"
                    "def advise(temp_c, rain):\n"
                    "    return \"带伞\" if rain else f\"{temp_c}C\"\n"
                    "```\n\n"
                    "```diff\n"
                    "--- a/config.py\n"
                    "+++ b/config.py\n"
                    "@@ -1,2 +1,2 @@\n"
                    "-UMBRELLA_ALERT = False\n"
                    "+UMBRELLA_ALERT = True\n"
                    "```\n\n"
                    f"![降雨时段示意图]({saved_chart['url']})\n\n"
                    "### 依据与待验证事项\n"
                    "- 数据来源：Open-Meteo 与 wttr.in 交叉核对"
                )
                finish(db, j0, {"output": rich_md})
                j1 = claim(db, {"codex"})
                assert j1 and j1["id"] == md_id
                finish(db, j1, {"pass": True, "output": "已核对城市坐标与实测气象来源，满足验收条件。"})

            b.get_by_role("button", name="刷新").click()
            b.wait_for_timeout(400)
            # Re-open North CEO Wing center desk and verify KPI strip, dispatch form & recent result snippet headline
            click_office_world(b, 458, -116)
            first_ceo_card = b.locator(".ceo-result-card").first
            b.locator(".ceo-result-card", has_text="成都今日天气与出行建议").wait_for()
            assert "9–14°C" in b.locator(".ceo-result-card", has_text="成都今日天气与出行建议").inner_text()
            first_ceo_card.hover()
            b.wait_for_timeout(160)
            light_hover = first_ceo_card.evaluate("el => ({ bg: getComputedStyle(el).backgroundColor, border: getComputedStyle(el).borderTopColor })")
            assert light_hover["border"] != "rgb(16, 185, 129)", light_hover
            capture(b, "22-desktop-ceo-office")

            b.locator("#themeToggle").click()
            b.wait_for_timeout(180)
            dark_def_bg = first_ceo_card.evaluate("el => getComputedStyle(el).backgroundColor")
            assert "16, 185, 129" not in dark_def_bg, dark_def_bg
            first_ceo_card.hover()
            b.wait_for_timeout(160)
            dark_hover = first_ceo_card.evaluate("el => ({ bg: getComputedStyle(el).backgroundColor, border: getComputedStyle(el).borderTopColor })")
            assert dark_hover["border"] != "rgb(16, 185, 129)", dark_hover
            assert dark_hover["bg"] != dark_def_bg and "16, 185, 129" not in dark_hover["bg"], (dark_def_bg, dark_hover)
            capture(b, "22b-desktop-ceo-office-dark-hover")
            b.locator("#themeToggle").click()
            b.wait_for_timeout(140)

            # Submit a collected draft directly from #ceoDispatchForm
            b.locator("#ceoDispatchInput").fill("整理 Q4 客户续费提醒重点\n覆盖大客户续约节点")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate") and res.status == 200):
                b.locator('#ceoDispatchForm button[value="draft"]').click()
            b.locator(".office-float-drawer .office-drawer-head", has_text="整理 Q4 客户续费提醒重点").wait_for(timeout=5000)
            b.keyboard.press("Escape")
            b.locator(".office-float-drawer").wait_for(state="detached")

            # Click North CEO Room top-wall Radar Channel Monitor (📡 情报扫描通道 x=230, y=-250) -> Channels + Per-User Feishu Auth + Agentic Parser
            click_office_world(b, 230, -250)
            b.locator("#ceoAgenticChannelForm").wait_for()
            b.locator(".ceo-auth-card", has_text="待本人认证").wait_for(timeout=5000)
            b.locator("#ceoAgenticChannelInput").fill(
                "把研发群 oc_smoke88 飞书消息接进来，追踪腾讯文档 https://docs.qq.com/doc/Dsmoke88 ，团队共享汇报写入 team-sync.md ，新建目标：Q4 自动化覆盖率达到 85%"
            )
            with b.expect_response(lambda res: res.url.endswith("/api/ceo/channel-plan") and res.status == 200):
                b.locator('#ceoAgenticChannelForm button[type="submit"]').click()
            b.locator("#ceoChannelPlanForm").wait_for()
            assert "待确认通道方案" in b.locator("#ceoChannelPlanForm").inner_text()
            assert "涉及飞书通道" in b.locator("#ceoChannelPlanForm .ceo-plan-warn").inner_text()
            capture(b, "85-desktop-north-ceo-channels")

            with b.expect_response(lambda res: res.url.endswith("/api/ceo/channel-apply") and res.status == 200):
                b.locator('[data-cmd="ceoplanapply"]').click()
            b.locator("#ceoChannelPlanForm").wait_for(state="detached")
            assert "docs.qq.com" in b.locator(".ceo-ch-list").inner_text()
            b.keyboard.press("Escape")
            b.locator(".office-float-drawer").wait_for(state="detached")

            # Click North CEO Room top-wall OKR/SYNC board (🎯 目标墙 & 共享汇报 x=726, y=-250) -> Verify Goals + Writable Team Share
            click_office_world(b, 726, -250)
            b.locator("#ceoGoalForm").wait_for()
            assert "Q4 自动化覆盖率达到 85%" in b.locator(".ceo-goal-list").inner_text()
            assert "team-sync.md" in b.locator(".ceo-share-list").inner_text()
            capture(b, "86-desktop-north-ceo-goals-share")
            b.keyboard.press("Escape")
            b.locator(".office-float-drawer").wait_for(state="detached")

            # Click occupied workstation ws-1 (gx=6, gy=2 -> center 320, 140) -> In-Office Briefing Bubble -> Full-Width Session Window
            click_office_world(b, 320, 140)
            b.locator("#officeBriefingBubble #briefingAvatarCanvas").wait_for()
            b.locator("#officeBriefingBubble .briefing-live-card.cf-work-stream").wait_for()
            assert b.locator("#officeBriefingBubble .cf-work-summary").is_visible()
            assert b.locator("#officeBriefingBubble .cf-work-live-line").is_visible()
            b.wait_for_timeout(220)
            bubble_geom = b.evaluate("""() => {
              const vp = document.querySelector('.office-stage-viewport')?.getBoundingClientRect();
              const bub = document.getElementById('officeBriefingBubble')?.getBoundingClientRect();
              const st = document.querySelector('#officeBriefingBubble .cf-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#officeBriefingBubble .briefing-composer-card')?.getBoundingClientRect();
              const card = document.querySelector('#officeBriefingBubble .briefing-live-card.cf-work-stream');
              const det = card?.querySelector('details.cf-work-details');
              const cs = card ? getComputedStyle(card) : null;
              return {
                widthRatio: vp && bub ? (bub.width / vp.width) : 0,
                centerDiff: vp && bub ? Math.abs((bub.left - vp.left) - (vp.right - bub.right)) : 999,
                leftDiff: st && comp ? Math.abs(st.left - comp.left) : 999,
                rightDiff: st && comp ? Math.abs(st.right - comp.right) : 999,
                open: Boolean(det?.open),
                bg: cs?.backgroundColor || '',
                bw: cs?.borderTopWidth || '',
                rawSelects: document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length,
              };
            }""")
            assert bubble_geom["widthRatio"] >= 0.88, bubble_geom
            assert bubble_geom["centerDiff"] <= 2.5, bubble_geom
            assert bubble_geom["leftDiff"] <= 1.5 and bubble_geom["rightDiff"] <= 1.5, bubble_geom
            assert not bubble_geom["open"] and bubble_geom["bw"] == "0px" and bubble_geom["bg"] == "rgba(0, 0, 0, 0)", bubble_geom
            assert bubble_geom["rawSelects"] == 0, bubble_geom
            capture(b, "45-desktop-briefing-live-progress")
            # Expanding hides the redundant preview line; clicking summary collapses & restores it
            b.locator("#officeBriefingBubble .cf-work-live-line").click()
            assert b.locator("#officeBriefingBubble .office-stages .pipe-box").count() >= 2
            assert not b.locator("#officeBriefingBubble .cf-work-live-line").is_visible()
            b.locator("#officeBriefingBubble .cf-work-summary").click()
            assert not b.evaluate("Boolean(document.querySelector('#officeBriefingBubble details.cf-work-details')?.open)")
            assert b.locator("#officeBriefingBubble .cf-work-live-line").is_visible()
            assert b.locator('[data-picker-trigger="briefingPrioritySelect"]').count() == 0
            assert b.locator("dialog[open]").count() == 0
            # Polling timer isolation regression: toast() must NEVER cancel pollTimer
            poll_ok = b.evaluate("""() => {
              const pBefore = pollTimer;
              toast('测试通知');
              return Boolean(pollTimer) && pollTimer === pBefore && toastTimer !== pollTimer;
            }""")
            assert poll_ok
            # Zero-teardown regression: background polling update preserves briefing & canvas DOM nodes and never replays entrance animation
            no_flicker = b.evaluate("""async () => {
              const bRef = document.getElementById('officeBriefingBubble');
              const cRef = document.getElementById('officeCanvas');
              if (!bRef || !cRef) return { ok: false, reason: 'missing refs' };
              const tid = officeState.briefingTaskId;
              const live = data.tasks.find(x => x.id === tid);
              if (live) live.updated = (live.updated || 0) + 1;
              if (officeState.taskDetail) officeState.taskDetail.updated = live?.updated || 0;
              const patched = patchOfficeInPlace();
              await refresh(true);
              const bAfter = document.getElementById('officeBriefingBubble');
              const cAfter = document.getElementById('officeCanvas');
              return {
                patched,
                sameBubble: bAfter === bRef,
                sameCanvas: cAfter === cRef,
                entering: bAfter ? bAfter.classList.contains('is-entering') : true,
              };
            }""")
            assert no_flicker["patched"] and no_flicker["sameBubble"] and no_flicker["sameCanvas"] and not no_flicker["entering"], no_flicker
            b.locator('#officeBriefingBubble [data-cmd="session"]').click()
            b.locator(".session-workspace .session-stream").wait_for()
            assert b.locator(".session-stages-bar").count() == 0
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator('#apSessionMenu [data-cmd="mode"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()

            # Verify mid-row sticky seat lock across completion + pending-review guidance -> release ONLY that desk
            seat_before = b.evaluate("assignStations(activeOfficeLayout(), engineAvailability()).slots.map(s => ({st: s.station.id, id: s.assigned?.task?.id || '', title: s.assigned?.task?.title || '', lbl: s.assigned?.instanceLabel || ''}))")
            mid_slot = next(x for x in seat_before if x["title"] == "订单导出性能分析")
            assert mid_slot["st"] != "ws-1" and mid_slot["id"]

            # Complete the mid-row task 订单导出性能分析 while keeping it un-acked: must keep its exact desk & #N label
            with s.tx() as db:
                mid_id = mid_slot["id"]
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (mid_id,))
                j0 = claim(db, {"codex"})
                assert j0 and j0["id"] == mid_id
                finish(db, j0, {"output": "### 阶段调研\n- 定位慢查询与分页聚合瓶颈。"})
                j1 = claim(db, {"codex"})
                assert j1 and j1["id"] == mid_id
                finish(db, j1, {"output": "**核心结论**：订单导出已完成性能定位，P95 耗时降至 1.2s。"})
                j2 = claim(db, {"codex"})
                assert j2 and j2["id"] == mid_id
                finish(db, j2, {"pass": True, "output": "索引与流式分页核对无误，满足验收标准。"})
                assert db.execute("SELECT status FROM tasks WHERE id=?", (mid_id,)).fetchone()[0] == "done"
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (mid_id,))

            b.get_by_role("button", name="刷新").click()
            b.locator('[data-office-next-review="1"]', has_text="✓ 待验收 (2)").wait_for(timeout=5000)
            if b.locator('#orgs .sb-more-btn[data-more-state="collapsed"]').count():
                b.locator('#orgs .sb-more-btn[data-more-state="collapsed"]').first.click()
            assert b.locator('#orgs .sb-tree-badge-ok').count() == 0
            row_export = b.locator('#orgs .sb-tree-row', has_text="订单导出性能分析")
            row_weather = b.locator('#orgs .sb-tree-row', has_text="成都今日天气与出行建议")
            row_export.locator('.sb-st.sb-st-review').wait_for()
            row_weather.locator('.sb-st.sb-st-review').wait_for()
            assert row_export.locator('.sb-tree-item[data-tip-status="待验收"][data-tip-tone="review"]').count() == 1
            assert row_weather.locator('.sb-tree-item[data-tip-status="待验收"][data-tip-tone="review"]').count() == 1
            assert (row_export.locator('.sb-tree-age').count() and row_export.locator('.sb-tree-age').inner_text().strip() != "") or (row_export.locator('.sb-tree-item').get_attribute("data-tip-meta") or "").strip() != ""
            assert (row_weather.locator('.sb-tree-age').count() and row_weather.locator('.sb-tree-age').inner_text().strip() != "") or (row_weather.locator('.sb-tree-item').get_attribute("data-tip-meta") or "").strip() != ""

            seat_pending = b.evaluate("assignStations(activeOfficeLayout(), engineAvailability()).slots.map(s => ({st: s.station.id, id: s.assigned?.task?.id || '', status: s.assigned?.task?.status || '', lbl: s.assigned?.instanceLabel || ''}))")
            for a_row, b_row in zip(seat_before, seat_pending):
                if a_row["id"]:
                    assert b_row["st"] == a_row["st"] and b_row["id"] == a_row["id"] and b_row["lbl"] == a_row["lbl"], (a_row, b_row)
            b.wait_for_timeout(200)
            capture(b, "37-desktop-office-pending-review")

            # Click mid_slot workstation directly on canvas -> In-Office Briefing Bubble -> ack inside bubble frees ONLY mid_slot
            mid_pt = b.evaluate(
                "(stId) => { const st = activeOfficeLayout().stations.find(x => x.id === stId); return { x: st.gx * 40 + 80, y: st.gy * 40 + 60 }; }",
                mid_slot["st"],
            )
            click_office_world(b, mid_pt["x"], mid_pt["y"])
            b.locator('#officeBriefingBubble [data-cmd="acktask"]').wait_for()
            assert "订单导出性能分析" in b.locator("#officeBriefingBubble").inner_text()
            with b.expect_response(lambda res: res.url.endswith("/api/task/ack") and res.status == 200):
                b.locator('#officeBriefingBubble [data-cmd="acktask"]').click()
            b.locator("#officeBriefingBubble.is-closing.is-accepted").wait_for()
            assert b.evaluate("Array.isArray(officeState.returningAgents) && officeState.returningAgents.length >= 1")
            b.locator("#officeBriefingBubble").wait_for(state="detached")

            b.locator('[data-office-next-review="1"]', has_text="✓ 待验收 (1)").wait_for()
            row_export_acked = b.locator('#orgs .sb-tree-row', has_text="订单导出性能分析")
            assert row_export_acked.locator('.sb-st').count() == 0
            assert row_export_acked.locator('.sb-tree-item[data-tip-status="已交付"][data-tip-tone="ok"]').count() == 1
            assert b.locator('#orgs .sb-tree-badge-ok').count() == 0
            seat_after_ack = b.evaluate("assignStations(activeOfficeLayout(), engineAvailability()).slots.map(s => ({st: s.station.id, id: s.assigned?.task?.id || '', lbl: s.assigned?.instanceLabel || ''}))")
            freed_row = next(x for x in seat_after_ack if x["st"] == mid_slot["st"])
            assert freed_row["id"] == "", freed_row
            for before_r, after_r in zip(seat_before, seat_after_ack):
                if before_r["id"] and before_r["id"] != mid_slot["id"]:
                    assert after_r["st"] == before_r["st"] and after_r["id"] == before_r["id"] and after_r["lbl"] == before_r["lbl"], (before_r, after_r)

            # Click remaining pending-review guide button -> Dimmed Office + Bottom-Right Employee + Centered Briefing Bubble + Codex Rich Output
            b.locator('[data-office-next-review="1"]').click()
            b.locator("#officeBriefingBubble .briefing-meta").wait_for()
            assert b.locator("#officeBriefingBubble").inner_text().count("随身携带折叠伞") == 1
            assert b.locator("#officeBriefingBubble .briefing-meta").get_attribute("open") is None
            assert "Open-Meteo" in b.locator("#officeBriefingBubble .briefing-meta").text_content()
            assert b.locator("#officeBriefingBubble mark.md-mark", has_text="随身携带折叠伞").count() == 1
            assert b.locator("#officeBriefingBubble .md-code-card .tok-kw").count() >= 1
            assert b.locator("#officeBriefingBubble .md-diff-card").count() == 0
            assert b.locator("#officeBriefingBubble .md-figure img.md-img").count() == 1
            assert b.evaluate("document.querySelector('#officeBriefingBubble .md-figure img.md-img').naturalWidth === 1")
            code_link = b.locator("#officeBriefingBubble a.md-code-link", has_text="api.open-meteo.com/v1/forecast")
            assert code_link.count() == 1
            assert code_link.get_attribute("href") == "https://api.open-meteo.com/v1/forecast"
            assert code_link.get_attribute("target") == "_blank"
            b.wait_for_timeout(450)
            geom = b.evaluate("""() => {
              const cv = document.getElementById('officeCanvas').getBoundingClientRect();
              const bbEl = document.getElementById('officeBriefingBubble');
              const bb = bbEl.getBoundingClientRect();
              const ta = officeState.taskAgents[officeState.briefingTaskId];
              const pt = window.officeWorldToClient ? window.officeWorldToClient(ta.x - 21, ta.y) : null;
              const centerPt = window.officeWorldToClient ? window.officeWorldToClient(ta.x, ta.y) : null;
              const speakPt = window.officeWorldToClient ? window.officeWorldToClient(ta.x, ta.y - 20) : null;
              const spotlightBottomPt = window.officeWorldToClient ? window.officeWorldToClient(ta.x, ta.y + 13) : null;
              const bbStyle = getComputedStyle(bbEl);
              const tailStyle = getComputedStyle(bbEl, '::before');
              const tailBottom = parseFloat(tailStyle.bottom) || 0;
              const tailHalfH = parseFloat(tailStyle.borderTopWidth) || 0;
              const bbBorderB = parseFloat(bbStyle.borderBottomWidth) || 0;
              const arrowTipY = bb.bottom - bbBorderB - tailBottom - tailHalfH;
              const spriteLeftViewport = pt ? pt.x : (cv.left + cv.width * ((ta.x - 21) / 960));
              const spriteCenterX = centerPt ? centerPt.x : (cv.left + cv.width * (ta.x / 960));
              const replyH = document.getElementById('officeBriefingReplyInput').getBoundingClientRect().height;
              return {
                cw: cv.width, ch: cv.height, bw: bb.width, bh: bb.height,
                bbRight: bb.right, cvRight: cv.right, cvBottom: cv.bottom,
                spriteLeftViewport, spriteCenterX, tax: ta.x, tay: ta.y,
                arrowTipY,
                speakY: speakPt ? speakPt.y : null,
                tailDeltaY: speakPt ? Math.abs(arrowTipY - speakPt.y) : 999,
                spotlightBottomY: spotlightBottomPt ? spotlightBottomPt.y : null,
                dim: officeState.briefingDimAlpha, replyH,
              };
            }""")
            assert geom["bw"] >= 0.65 * geom["cw"], geom
            assert geom["bh"] >= 0.90 * geom["ch"], geom
            assert geom["bbRight"] < geom["spriteLeftViewport"], geom
            assert (geom["cvRight"] - geom["spriteCenterX"]) >= 38, geom
            assert (geom["spriteLeftViewport"] - geom["bbRight"]) <= 90, geom
            assert geom["tailDeltaY"] <= 2.0, geom
            assert geom["spotlightBottomY"] is not None and geom["spotlightBottomY"] <= geom["cvBottom"] - 4, geom
            assert geom["tax"] > 800 and geom["tay"] > 400, geom
            assert geom["dim"] >= 0.55, geom
            assert geom["replyH"] >= 44, geom
            assert b.locator("#officeBriefingBubble .skin-dots").count() == 0
            assert b.locator("#officeBriefingBubble .briefing-head-acts > button").count() == 3
            capture(b, "38-desktop-office-briefing-bubble")
            b.locator('#officeBriefingBubble [data-cmd="briefingmenu"]').click()
            b.locator('#apBriefingMenu').wait_for()
            bmenu_txt = b.locator('#apBriefingMenu').inner_text()
            assert "复制正文" in bmenu_txt and "删除任务" in bmenu_txt, bmenu_txt
            capture(b, "124-desktop-briefing-menu")
            b.keyboard.press("Escape")
            b.locator('#apBriefingMenu').wait_for(state="detached")

            # Expand to Full-Width Delivered Session Window -> Decluttered header/subbar + pure conclusion card (auto-acked) + Codex rich blocks + collapsed audit box
            b.locator('#officeBriefingBubble [data-cmd="session"]').click()
            b.locator(".session-workspace .theater-conclusion").wait_for()
            assert not b.locator(".session-topbar").is_visible()
            assert not b.locator(".mc-ses-pill").is_visible()
            assert b.locator(".skin-dots").count() == 0
            assert "个人工作" in b.locator("#appTitlebar .tb-crumb").inner_text()
            assert b.locator('.session-stream [data-cf-latest="1"] .cf-user-pill').inner_text() == "看看今天成都天气如何"
            assert b.locator(".session-prompt-more").count() == 0
            assert "核心结论" in b.locator(".theater-conclusion").inner_text()
            assert b.locator(".session-subbar").count() == 0
            assert b.locator(".session-tabs").count() == 0
            assert b.locator(".session-composer-utils").count() == 0
            session_order = b.evaluate("""() => {
              const msg = document.querySelector('.session-workspace .theater-msg.is-delivery')?.getBoundingClientRect();
              const conc = document.querySelector('.session-workspace .theater-conclusion')?.getBoundingClientRect();
              const acts = document.querySelector('.session-workspace .cf-agent .session-msg-actions')?.getBoundingClientRect();
              const btns = [...document.querySelectorAll('.session-workspace .cf-agent .session-msg-actions .icon-btn')];
              const btn = btns[0]?.getBoundingClientRect();
              const btn2 = btns[1]?.getBoundingClientRect();
              const ico = btns[0]?.querySelector('.icon')?.getBoundingClientRect();
              return msg && conc && acts && btn && ico ? {
                msgTop: msg.top,
                concTop: conc.top,
                concBottom: conc.bottom,
                actsTop: acts.top,
                gap: acts.top - conc.bottom,
                btnW: btn.width,
                btnH: btn.height,
                btnGap: btn2 ? (btn2.left - btn.right) : 0,
                icoW: ico.width,
                icoH: ico.height,
              } : null;
            }""")
            assert session_order and session_order["msgTop"] < session_order["concTop"], session_order
            assert 2 <= session_order["gap"] <= 14, session_order
            assert 20 <= session_order["btnW"] <= 26 and 20 <= session_order["btnH"] <= 26, session_order
            assert session_order["btnGap"] <= 2, session_order
            assert 12 <= session_order["icoW"] <= 14.5 and 12 <= session_order["icoH"] <= 14.5, session_order
            assert b.locator("#sessionFollowupForm .ap-ctx-pill").count() == 0
            assert b.locator(".session-answer-footer .ap-ctx-pill").count() == 0
            assert b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").count() == 1
            fu_picker = b.evaluate("""() => {
              const btn = document.querySelector('[data-picker-trigger="sessionFollowupAgent"]');
              if (!btn) return null;
              const cs = getComputedStyle(btn);
              const r = btn.getBoundingClientRect();
              return { borderTop: cs.borderTopWidth, height: r.height };
            }""")
            assert fu_picker and fu_picker["borderTop"] == "0px" and fu_picker["height"] <= 28, fu_picker
            crumb_align = b.evaluate("""() => {
              const cr = document.querySelector('#appTitlebar .tb-crumb')?.getBoundingClientRect();
              const rt = document.getElementById('root')?.getBoundingClientRect();
              const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
              return cr && rt && st && comp ? {
                crumbDiff: Math.abs(cr.left - rt.left),
                compDiffL: Math.abs(st.left - comp.left),
                compDiffR: Math.abs(st.right - comp.right)
              } : { crumbDiff: 999, compDiffL: 999, compDiffR: 999 };
            }""")
            assert crumb_align["crumbDiff"] <= 10, crumb_align
            assert crumb_align["compDiffL"] <= 1.5 and crumb_align["compDiffR"] <= 1.5, crumb_align
            assert b.locator(".session-stream").inner_text().count("随身携带折叠伞") == 1
            assert b.locator(".session-stream .md-code-card .tok-kw").count() >= 1
            assert b.locator(".session-stream .md-diff-card").count() == 0
            assert b.locator(".session-stream a.md-code-link", has_text="api.open-meteo.com/v1/forecast").count() >= 1
            assert b.locator(".session-stream .session-trace-row").count() == 0
            assert b.locator(".session-stream .theater-audit-box").count() == 0
            assert b.locator(".session-stream #sessionProcessDetails").count() == 0
            capture(b, "30-desktop-codex-session-done")
            # Open process & audit modal via #appTitlebar session menu
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator('#apSessionMenu [data-cmd="sessiontrace"]').click()
            b.locator("#modal.session-trace-dialog .session-trace-modal").wait_for()
            assert "Open-Meteo" in b.locator("#modal .session-trace-modal").text_content()
            assert b.locator("#modal #sessionProcessDetails .theater-trace-row").count() >= 1
            b.locator("#modal #close").click()
            b.wait_for_function("() => !document.getElementById('modal').open")

            # Switch reading skin via #appTitlebar session menu -> Settings Appearance modal (#set-sec-appearance) -> return via navback
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator('#apSessionMenu [data-cmd="opensettings"]').click()
            b.locator("#settingsModalRoot #set-sec-appearance").wait_for()
            b.locator('#settingsModalRoot #set-sec-appearance [data-cmd="bubbleskin"][data-key="codex"]').click()
            b.wait_for_timeout(120)
            capture(b, "43-desktop-settings-appearance")
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator(".session-shell.skin-codex").wait_for()
            top_bg = b.evaluate("getComputedStyle(document.querySelector('.session-workspace')).backgroundColor")
            sel_fg = b.evaluate("getComputedStyle(document.getElementById('sessionFollowupAgent')).color")
            assert top_bg == "rgb(17, 18, 21)", top_bg
            assert sel_fg != "rgb(15, 23, 42)", sel_fg
            b.wait_for_timeout(120)
            capture(b, "42-desktop-session-codex-skin")
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator('#apSessionMenu [data-cmd="opensettings"]').click()
            b.locator('#settingsModalRoot #set-sec-appearance [data-cmd="bubbleskin"][data-key="auto"]').click()
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator(".session-shell.skin-auto").wait_for()

            # Global Dark Theme toggle check (with sidebar toggle icon), then restore light theme cleanly
            b.locator("#themeToggle").click()
            assert b.evaluate("document.documentElement.dataset.theme") == "dark"
            b.locator('#appTitlebar .tb-crumb-root[data-cmd="mode"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            b.wait_for_timeout(200)
            capture(b, "41-desktop-dark-theme-office")
            # Audit "交办新事项" modal in dark theme: 0 raw native selects & working #apPopover inside <dialog>
            b.locator('.topbar-cta[data-cmd="new"]').click()
            b.locator("#assignform").wait_for()
            b.get_by_text("调整组织线、目标与执行范围", exact=True).click()
            assert b.evaluate("document.querySelectorAll('#assignform select:not(.select-pill.is-custom-picker > select)').length") == 0
            b.locator('[data-picker-trigger="apSel_goal"]').click()
            b.locator("dialog #apPopover.is-dark").wait_for(state="visible")
            b.wait_for_timeout(160)
            capture(b, "50-desktop-assign-modal-dark")
            b.keyboard.press("Escape")
            b.locator("#apPopover").wait_for(state="detached")
            b.locator("#close").click()
            b.locator("dialog#modal").wait_for(state="hidden")
            b.locator("#themeToggle").click()
            assert b.evaluate("document.documentElement.dataset.theme") == "light"
            b.locator('.mode-switch [data-key="session"]').click()
            b.locator(".session-workspace .theater-conclusion").wait_for()

            # Opening delivered task in Session view auto-acks it silently without redundant buttons
            assert b.locator(".session-workspace .session-review-actions").count() == 0
            b.wait_for_function("() => { const t = data?.tasks?.find(x => x.title === '成都今日天气与出行建议'); return Boolean(t && t.acked_at > 0); }")

            # Submit a follow-up from #sessionFollowupForm in review mode -> manual confirm Candidate Session (never auto-confirms)
            pick_option(b, "sessionFollowupMode", "review")
            check_ime_enter(b.locator("#sessionFollowupInput"))
            b.locator("#sessionFollowupInput").fill("据此补充明天成都早晚温差提醒")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate") and res.status == 200):
                b.locator("#sessionFollowupSend").click()
            b.locator(".session-workspace .decision-card").wait_for(timeout=5000)
            assert "据此补充明天成都早晚温差提醒" in b.locator(".session-workspace").inner_text()
            capture(b, "32-desktop-codex-session-candidate")

            # Re-open weather task -> submit IN-TASK multi-turn follow-up (turbo) -> verify SAME task ID & context preserved
            tasks_before_fu = b.evaluate("data.tasks.length")
            weather_tid = b.evaluate("data.tasks.find(x => x.title === '成都今日天气与出行建议').id")
            b.locator('#orgs .sb-tree-row', has_text="成都今日天气与出行建议").click()
            b.locator("#sessionFollowupForm").wait_for()
            assert b.evaluate("(el => el.dataset.originTask)(document.getElementById('sessionFollowupForm'))") == weather_tid
            pick_option(b, "sessionFollowupMode", "turbo")
            b.locator("#sessionFollowupInput").fill("明天早上穿风衣还是羽绒服更合适？")
            with b.expect_response(lambda res: res.url.endswith("/api/task/followup") and res.status == 200) as fu_resp:
                b.locator("#sessionFollowupSend").click()
            fu_json = fu_resp.value.json()
            assert fu_json["id"] == weather_tid and fu_json["round"] == 2, fu_json
            b.locator(".session-workspace .turn-history-thread .turn-pair").wait_for(timeout=5000)
            assert b.evaluate("data.tasks.length") == tasks_before_fu
            assert b.locator(".session-subbar").count() == 0
            assert b.locator(".session-workspace .turn-history-thread .turn-pair").count() >= 1
            assert b.locator(".session-workspace .theater-conclusion").count() == 0
            b.locator(".session-workspace .briefing-live-card.cf-work-stream").wait_for()
            assert b.locator(".session-workspace .cf-work-summary").is_visible()
            assert b.locator(".session-workspace .cf-work-live-line").is_visible()
            assert b.locator('[data-picker-trigger="sessionPrioritySelect"]').count() == 0
            assert b.locator(".session-stages-bar").count() == 0
            sess_align = b.evaluate("""() => {
              const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
              return st && comp ? { l: Math.abs(st.left - comp.left), r: Math.abs(st.right - comp.right) } : { l: 999, r: 999 };
            }""")
            assert sess_align["l"] <= 1.5 and sess_align["r"] <= 1.5, sess_align
            check_ime_enter(b.locator("#officeComposerInput"))
            b.locator("#officeComposerInput").fill("补充：明早 7 点半骑车出门")
            with b.expect_response(lambda res: res.url.endswith("/api/task/action") and res.status == 200):
                b.locator('#officeComposerForm button[type="submit"]').click()
            b.locator(".session-stream .cf-user-pill", has_text="补充：明早 7 点半骑车出门").wait_for(timeout=5000)
            b.wait_for_timeout(120)
            capture(b, "44-desktop-multiturn-followup")

            # Verify unified #appTitlebar header, alignment, and bottom CEO composer dock on "我的待办" (light + dark + mobile)
            b.locator('#nav [data-key="today"]').click()
            b.locator(".todo-workspace").wait_for()
            b.locator(".todo-filter-bar").wait_for()
            assert not b.locator("header.topbar").is_visible()
            assert "我的待办" in b.locator("#appTitlebar .tb-crumb").inner_text()
            assert "新建交办" in b.locator("#appTitlebar .tb-page-actions").inner_text()
            assert b.locator(".today-rail").count() == 0
            root_todo_text = b.locator("#root").inner_text()
            assert "执行引擎就绪度" not in root_todo_text and "常用固定流程" not in root_todo_text
            naked_selects_todo = b.evaluate("""() => Array.from(document.querySelectorAll('#root select')).filter(s => {
              if (s.closest('.select-pill.is-custom-picker')) return false;
              const cs = getComputedStyle(s);
              const r = s.getBoundingClientRect();
              return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
            }).length""")
            assert naked_selects_todo == 0, f"Unexpected naked select on todo page: {naked_selects_todo}"
            today_align = b.evaluate("""() => {
              const cr = document.querySelector('#appTitlebar .tb-crumb')?.getBoundingClientRect();
              const rt = document.getElementById('root')?.getBoundingClientRect();
              const pa = document.querySelector('#appTitlebar .tb-page-actions')?.getBoundingClientRect();
              const cmp = document.getElementById('todoDispatchForm')?.getBoundingClientRect();
              const feed = document.querySelector('.todo-feed')?.getBoundingClientRect();
              const ta = document.getElementById('todoDispatchInput');
              const taBorder = ta ? parseFloat(getComputedStyle(ta).borderTopWidth || '0') : 99;
              const cards = Array.from(document.querySelectorAll('.todo-card'));
              const cardBorderLeft = cards.reduce((mx, el) => Math.max(mx, parseFloat(getComputedStyle(el).borderLeftWidth || '0')), 0);
              const cardMaxH = cards.reduce((mx, el) => Math.max(mx, el.getBoundingClientRect().height), 0);
              const titleMinW = cards.reduce((mn, el) => {
                const t = el.querySelector('.todo-card-title');
                return t ? Math.min(mn, t.getBoundingClientRect().width) : mn;
              }, 9999);
              return cr && rt && pa && cmp && feed ? {
                crumbDiff: Math.abs(cr.left - rt.left),
                crumbW: cr.width,
                actionsRight: pa.right,
                winW: window.innerWidth,
                feedLeftDiff: Math.abs(cmp.left - feed.left),
                feedRightDiff: Math.abs(cmp.right - feed.right),
                cmpTop: cmp.top,
                feedTop: feed.top,
                rootBottomGap: Math.abs(rt.bottom - cmp.bottom),
                taBorder,
                cardBorderLeft,
                cardMaxH,
                titleMinW
              } : { crumbDiff: 999, crumbW: 0, actionsRight: 9999, winW: 1280, feedLeftDiff: 999, feedRightDiff: 999, cmpTop: 0, feedTop: 999, rootBottomGap: 999, taBorder: 99, cardBorderLeft: 99, cardMaxH: 999, titleMinW: 0 };
            }""")
            assert today_align["crumbDiff"] <= 10 and today_align["crumbW"] >= 60 and today_align["actionsRight"] < today_align["winW"], today_align
            assert today_align["feedLeftDiff"] <= 1.5 and today_align["feedRightDiff"] <= 1.5, today_align
            assert today_align["cmpTop"] > today_align["feedTop"] and today_align["rootBottomGap"] <= 30, today_align
            assert today_align["taBorder"] == 0, today_align
            assert today_align["cardBorderLeft"] == 0 and today_align["cardMaxH"] <= 88 and today_align["titleMinW"] >= 120, today_align
            # Test quick draft capture & ignore from #todoDispatchForm
            b.locator("#todoDispatchInput").fill("核对本周客户紧急反馈")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate") and res.status == 200):
                b.locator('#todoDispatchForm button[value="draft"]').click()
            draft_card = b.locator('.todo-card.is-candidate', has_text="核对本周客户紧急反馈")
            draft_card.wait_for(timeout=5000)
            # Test unacked delivered item -> ack removes it from 待办
            with s.tx() as db:
                ack_test_cid = create_candidate(db, dict(line="personal", title="待验收临时示例", flow="brief", agent="codex", reviewer="codex", body="临时验收验证"))
                confirm(db, [dict(id=ack_test_cid, version=1)])
                db.execute("UPDATE tasks SET priority=10 WHERE id=?", (ack_test_cid,))
                j_ack0 = claim(db, {"codex"})
                assert j_ack0 and j_ack0["id"] == ack_test_cid
                finish(db, j_ack0, {"output": "**核心结论**：临时待验收结论已整理完毕，可直接签收。"})
                j_ack1 = claim(db, {"codex"})
                assert j_ack1 and j_ack1["id"] == ack_test_cid
                finish(db, j_ack1, {"pass": True, "output": "验收通过"})
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (ack_test_cid,))
            click(b, "刷新")
            review_card = b.locator('.todo-card.is-review', has_text="待验收临时示例")
            review_card.wait_for(timeout=5000)
            capture(b, "51-desktop-today-unified-header-light")
            b.locator("#themeToggle").click()
            assert b.evaluate("document.documentElement.dataset.theme") == "dark"
            b.wait_for_timeout(120)
            capture(b, "52-desktop-today-unified-header-dark")
            b.locator("#themeToggle").click()
            assert b.evaluate("document.documentElement.dataset.theme") == "light"
            # Mobile view of 我的待办
            mobile_go(a, "today")
            a.locator(".todo-workspace").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
            capture(a, "53-mobile-today-todo")
            # Ack temporary review item & ignore temporary draft item cleanly
            with b.expect_response(lambda res: res.url.endswith("/api/task/ack") and res.status == 200):
                review_card.get_by_role("button", name="✓ 验收通过").click()
            review_card.wait_for(state="detached", timeout=5000)
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/ignore") and res.status == 200):
                draft_card.get_by_role("button", name="忽略").click()
            draft_card.wait_for(state="detached", timeout=5000)
            b.locator('#orgs .sb-tree-row', has_text="成都今日天气与出行建议").click()
            b.locator(".session-workspace").wait_for()
            with s.tx() as db:
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (weather_tid,))
                j_fu0 = claim(db, {"codex", "antigravity", "deepseek", "local"})
                assert j_fu0 and j_fu0["id"] == weather_tid
                assert len(j_fu0["conversation"]) >= 2
                finish(db, j_fu0, {"output": "**核心结论**：明早低温接近 9°C，建议==内搭保暖打底+防风中长风衣==。"})
                j_fu1 = claim(db, {"codex", "antigravity", "deepseek", "local"})
                assert j_fu1 and j_fu1["id"] == weather_tid
                finish(db, j_fu1, {"pass": True, "output": "结合上轮天气延续建议合理，通过。"})
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (weather_tid,))

            # Return cleanly to Pixel Office via Esc (full-window session shortcut)
            b.keyboard.press("Escape")
            b.locator("#officeCanvas").wait_for()
            b.get_by_role("button", name="刷新").click()
            b.wait_for_timeout(200)

            # Mode picker uses 3 unified modes (Cua + dedicated browser are folded into agent authorization)
            # Check idle Omni-Dock layout invariant (wider, top-right collapse button, zero clipping) & immediate idle-click response!
            b.locator("#officeOmniDock").wait_for()
            b.wait_for_timeout(160)
            shell_box = b.locator("#officeOmniDock .omni-shell").bounding_box()
            input_box = b.locator("#officeOmniInput").bounding_box()
            idle_send_box = b.locator("#officeOmniForm .omni-right > button:visible").first.bounding_box()
            idle_min_box = b.locator("#officeOmniDock .omni-min-btn").bounding_box()
            assert idle_send_box["x"] + idle_send_box["width"] <= shell_box["x"] + shell_box["width"] - 2, (idle_send_box, shell_box)
            assert idle_min_box["y"] + idle_min_box["height"] <= input_box["y"] + 4, (idle_min_box, input_box)
            assert idle_min_box["x"] > shell_box["x"] + shell_box["width"] * 0.80, (idle_min_box, shell_box)
            assert idle_min_box["x"] + idle_min_box["width"] <= shell_box["x"] + shell_box["width"] - 2, (idle_min_box, shell_box)
            min_icon_d = b.locator("#officeOmniDock .omni-min-btn svg path").first.get_attribute("d")
            assert min_icon_d == "M7 7l5 5 5-5M7 13l5 5 5-5", min_icon_d

            # Clicking a dropdown trigger while idle opens the popover on the very first click WITHOUT scaling dock width
            idle_w_before = b.locator("#officeOmniDock").bounding_box()["width"]
            assert idle_w_before >= 700, idle_w_before
            b.locator('[data-picker-trigger="officeOmniMode"]').click()
            pop_light = b.locator("#apPopover.is-light.is-detailed.open-up")
            pop_light.wait_for(state="visible")
            assert b.locator("#apPopover .ap-popover-opt").count() == 4
            assert b.locator('#apPopover .ap-popover-opt[data-value="plan"]').count() == 1
            assert b.locator('#apPopover .ap-popover-opt[data-value="computer_use"]').count() == 0
            assert b.locator("#officeOmniDock.has-open-picker").count() == 1
            b.wait_for_timeout(200)
            assert abs(b.locator("#officeOmniDock").bounding_box()["width"] - idle_w_before) <= 1.5
            pop_light_box = pop_light.bounding_box()
            trig_light_box = b.locator('[data-picker-trigger="officeOmniMode"]').bounding_box()
            assert pop_light_box["y"] + pop_light_box["height"] <= trig_light_box["y"] + 2, (pop_light_box, trig_light_box)
            assert pop_light_box["x"] >= 8 and pop_light_box["x"] + pop_light_box["width"] <= 1440 - 8, pop_light_box
            assert pop_light.locator(".ap-popover-opt .ap-opt-desc").count() == 4
            capture(b, "48-desktop-picker-mode-light")
            b.keyboard.press("Escape")
            b.locator("#apPopover").wait_for(state="detached")
            b.wait_for_timeout(280)

            # Clicking minimize (-) while idle MUST collapse the dock on the very first click!
            b.locator('#officeOmniDock [data-omni-toggle="1"]').first.click()
            b.locator("#officeOmniDock.is-collapsed").wait_for()
            b.locator('#officeOmniDock [data-omni-toggle="1"]').first.click()
            b.locator("#officeOmniInput").wait_for()
            b.keyboard.press("Escape")
            b.wait_for_timeout(200)

            # Open Per-Agent Browser Pool inline in right pane with auto-start (mocked Chrome routes to avoid host side effects)
            bp_actions = []
            bp_state = {
                "available": True,
                "slots": [
                    {"slot": "antigravity", "label": "Antigravity 专属浏览器", "port": 9301, "cdp_url": "http://127.0.0.1:9301", "running": False, "mode": "stopped", "tabs": [], "active_tab_id": "", "viewport_w": 520, "viewport_h": 760},
                    {"slot": "codex", "label": "Codex 专属浏览器", "port": 9302, "cdp_url": "http://127.0.0.1:9302", "running": False, "mode": "stopped", "tabs": [], "active_tab_id": "", "viewport_w": 520, "viewport_h": 760},
                    {"slot": "deepseek", "label": "DeepSeek 专属浏览器", "port": 9303, "cdp_url": "http://127.0.0.1:9303", "running": False, "mode": "stopped", "tabs": [], "active_tab_id": "", "viewport_w": 520, "viewport_h": 760},
                    {"slot": "shared", "label": "通用托管浏览器", "port": 9304, "cdp_url": "http://127.0.0.1:9304", "running": False, "mode": "stopped", "tabs": [], "active_tab_id": "", "viewport_w": 520, "viewport_h": 760},
                ],
            }
            fake_frame_png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")

            def _bp_slots_route(route):
                route.fulfill(status=200, content_type="application/json", body=json.dumps(bp_state))

            def _bp_action_route(route):
                payload = json.loads(route.request.post_data or "{}")
                bp_actions.append(payload)
                slot_id = payload.get("slot") or "antigravity"
                act = payload.get("action") or "start"
                target = next((x for x in bp_state["slots"] if x["slot"] == slot_id), bp_state["slots"][0])
                if act in ("start", "navigate", "resize", "visible", "headless"):
                    target["running"] = True
                    target["mode"] = "visible" if act == "visible" else "headless"
                    if payload.get("width"):
                        target["viewport_w"] = int(payload["width"])
                    if payload.get("height"):
                        target["viewport_h"] = int(payload["height"])
                    url_val = payload.get("url") or (target["tabs"][0]["url"] if target["tabs"] else "about:blank")
                    if url_val and "://" not in url_val and not url_val.startswith("about:"):
                        url_val = "https://" + url_val
                    target["tabs"] = [{"id": "tab-1", "title": "Google" if "google" in url_val else ("Example" if "example" in url_val else "新标签页"), "url": url_val}]
                    target["active_tab_id"] = "tab-1"
                elif act == "stop":
                    target["running"] = False
                    target["mode"] = "stopped"
                    target["tabs"] = []
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"slot": target, "slots": bp_state["slots"]}))

            def _bp_stream_route(route):
                route.fulfill(status=200, content_type="image/png", body=fake_frame_png)

            b.route("**/api/browser/slots", _bp_slots_route)
            b.route("**/api/browser/action", _bp_action_route)
            b.route("**/api/browser/stream/**", _bp_stream_route)
            b.locator('.topbar [data-cmd="browserpool"]').click()
            b.locator("#ctxPaneBrowser #apLiveStreamImg").wait_for()
            assert b.locator("#apBrowserOverlay").count() == 0
            assert b.locator("#ctxSideHead").count() == 0, "Context panel header should be promoted into #appTitlebar"
            assert not b.locator("#tbCtxSlot").is_visible(), "Browser mode should hide #tbCtxSlot"
            assert b.locator("#ctxPaneBrowser .ap-live-tabs").count() == 0, "Inline browser tabs should move to #tbBrowserSlot"
            assert b.locator("#tbBrowserSlot").is_visible()
            assert b.locator("#appTitlebar [data-cmd='tbrightpanel']").count() == 1
            assert b.locator("#tbBrowserSlot .ap-live-tabs-acts [data-ctx-tab='home']").is_visible()
            assert b.locator("#tbBrowserSlot .ap-live-tabs-acts [data-live-cmd='popout']").is_visible()
            assert b.locator("#tbBrowserSlot .ap-live-tabs-acts [data-cmd='tbrightpanel']").is_visible()
            tb_slot_box = b.locator("#tbBrowserSlot").bounding_box()
            ctx_panel_box = b.locator("#contextSidePanel").bounding_box()
            assert tb_slot_box and ctx_panel_box
            assert abs(tb_slot_box["x"] - ctx_panel_box["x"]) <= 2.5, (tb_slot_box, ctx_panel_box)
            assert tb_slot_box["y"] + tb_slot_box["height"] <= ctx_panel_box["y"] + 1, (tb_slot_box, ctx_panel_box)
            assert any(a.get("action") == "start" and int(a.get("width") or 0) >= 360 for a in bp_actions), bp_actions
            assert b.evaluate("document.querySelectorAll('#contextSidePanel select').length") == 0
            assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert b.locator('#ctxPaneBrowser [data-live-menu="slots"]').count() == 0
            b.locator('#ctxPaneBrowser [data-live-menu="more"]').click()
            b.locator("#apLiveMenu .ap-org-menu-item").first.wait_for()
            b.keyboard.press("Escape")
            b.locator("#apLiveMenu").wait_for(state="detached")
            b.wait_for_timeout(140)
            capture(b, "49-desktop-browser-inline-light")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "49b-desktop-browser-inline-dark")
            ctx_h_box = b.locator('#ctxResizeHandle').bounding_box()
            assert ctx_h_box and ctx_h_box["width"] >= 14 and ctx_h_box["x"] <= ctx_panel_box["x"] - 6, (ctx_h_box, ctx_panel_box)
            b.locator('#ctxResizeHandle').hover()
            b.wait_for_function("() => Number(getComputedStyle(document.getElementById('ctxResizeHandle'), '::after').opacity) >= 0.98")
            assert not b.locator('#apTooltip').evaluate("el => el.classList.contains('is-open')")
            capture(b, "49c-desktop-browser-resize-hover-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)
            b.locator('#tbBrowserSlot .ap-live-tabs-acts [data-ctx-tab="home"]').click()
            b.locator('#ctxPaneBrowser').wait_for(state="hidden")
            assert not b.locator('#tbBrowserSlot').is_visible()
            assert b.locator('#tbCtxSlot').is_visible()
            assert b.locator("#appTitlebar [data-cmd='tbrightpanel']").count() == 1
            b.locator('#tbCtxSlot [data-ctx-close-tab="browser"]').click()
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator('#contextSidePanel').wait_for(state="hidden")
            b.unroute("**/api/browser/slots", _bp_slots_route)
            b.unroute("**/api/browser/action", _bp_action_route)
            b.unroute("**/api/browser/stream/**", _bp_stream_route)

            # Optional pin toggle + Immersive Fullscreen & floating inspector drawer
            b.locator('[data-office-wide="1"]').click()
            b.locator(".office-main.is-wide").wait_for(state="detached")
            pinned_w = b.locator("#officeCanvas").bounding_box()["width"]
            assert pinned_w < wide_default_w - 200, (wide_default_w, pinned_w)
            b.locator(".office-drawer").wait_for()
            b.locator('[data-office-wide="1"]').click()
            b.locator(".office-main.is-wide").wait_for()
            assert abs(b.locator("#officeCanvas").bounding_box()["width"] - wide_default_w) < 2

            b.locator('[data-office-fullscreen="toggle"]').click()
            b.locator(".office-page.is-fullscreen").wait_for()
            fs_w = b.locator("#officeCanvas").bounding_box()["width"]
            assert fs_w >= 1320, fs_w
            capture(b, "25-desktop-office-fullscreen")

            b.locator('[data-office-fs-ceo="1"]').click()
            b.locator(".office-float-drawer #ceoDispatchForm").wait_for()
            assert abs(b.locator("#officeCanvas").bounding_box()["width"] - fs_w) < 2
            b.wait_for_timeout(200)
            capture(b, "26-desktop-office-fullscreen-drawer")

            b.keyboard.press("Escape")
            b.locator(".office-float-drawer").wait_for(state="detached")
            b.locator(".office-page.is-fullscreen").wait_for()
            b.keyboard.press("Escape")
            b.locator(".office-page.is-fullscreen").wait_for()  # Esc never exits fullscreen
            b.locator('.office-page.is-fullscreen [data-office-fullscreen="exit"]').first.click()
            b.locator(".office-page.is-fullscreen").wait_for(state="detached")

            # Floating Agent Omni-Input Console: image upload, CSP thumbnail check, review & sandbox modes
            png_1px = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
            )
            dock = b.locator("#officeOmniDock")
            dock.wait_for()
            with b.expect_response(lambda res: res.url.endswith("/api/office/upload") and res.status == 200):
                b.locator("#officeOmniFile").set_input_files([{
                    "name": "bug-shot.png",
                    "mimeType": "image/png",
                    "buffer": png_1px,
                }])
            b.locator(".omni-att-item img").wait_for()
            b.wait_for_function("() => { const img = document.querySelector('.omni-att-item img'); return Boolean(img && img.complete && img.naturalWidth === 1); }", timeout=5000)
            assert "Antigravity" in dock.inner_text()

            pick_option(b, "officeOmniMode", "review")
            b.locator("#officeOmniInput").fill("排查截图里的按钮错位问题")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate") and res.status == 200):
                b.locator("#officeOmniSend").click()
            if b.locator('#orgs .sb-more-btn[data-more-state="collapsed"]').count():
                b.locator('#orgs .sb-more-btn[data-more-state="collapsed"]').first.click()
            b.locator('#orgs .sb-tree-item', has_text="排查截图里的按钮错位问题").wait_for(timeout=5000)
            b.locator('#orgs .sb-tree-item', has_text="排查截图里的按钮错位问题").click()
            b.locator(".session-workspace .office-att-thumb").wait_for()
            b.wait_for_function("() => { const img = document.querySelector('.session-workspace .office-att-thumb'); return Boolean(img && img.complete && img.naturalWidth === 1); }", timeout=5000)
            # Click inline image attachment -> must open in-app modal Lightbox without navigating away
            b.locator(".session-workspace [data-cmd=\"imgpreview\"]").first.click()
            b.locator("dialog#modal.img-lightbox-modal .img-lb-img").wait_for()
            b.wait_for_function("() => { const img = document.querySelector('#modal .img-lb-img'); return Boolean(img && img.complete && img.naturalWidth === 1); }", timeout=5000)
            b.locator("#modal .img-lb-zoom-bar").wait_for(state="visible")
            assert b.evaluate("location.pathname") == "/"
            capture(b, "93-desktop-image-lightbox")
            # Interactive zoom: toolbar +, Ctrl+wheel (trackpad pinch), WebKit gesturechange, reset
            b.locator('#modal [data-lb-zoom="in"]').click()
            zoom_btn_pct = b.evaluate("parseInt(document.querySelector('#modal .img-lb-pct')?.textContent || '0', 10)")
            assert zoom_btn_pct > 100, zoom_btn_pct
            b.evaluate("""() => {
              const st = document.querySelector('#modal [data-lb-stage="1"]');
              st.dispatchEvent(new WheelEvent('wheel', { ctrlKey: true, deltaY: -40, bubbles: true, cancelable: true }));
            }""")
            zoom_wheel_pct = b.evaluate("parseInt(document.querySelector('#modal .img-lb-pct')?.textContent || '0', 10)")
            assert zoom_wheel_pct > zoom_btn_pct, (zoom_wheel_pct, zoom_btn_pct)
            capture(b, "93b-desktop-image-lightbox-zoomed")
            b.evaluate("""() => {
              const st = document.querySelector('#modal [data-lb-stage="1"]');
              const gStart = new Event('gesturestart', { bubbles: true, cancelable: true });
              gStart.scale = 1;
              st.dispatchEvent(gStart);
              const gChange = new Event('gesturechange', { bubbles: true, cancelable: true });
              gChange.scale = 1.5;
              st.dispatchEvent(gChange);
              st.dispatchEvent(new Event('gestureend', { bubbles: true, cancelable: true }));
            }""")
            zoom_gest_pct = b.evaluate("parseInt(document.querySelector('#modal .img-lb-pct')?.textContent || '0', 10)")
            assert zoom_gest_pct > zoom_wheel_pct, (zoom_gest_pct, zoom_wheel_pct)
            b.locator('#modal [data-lb-zoom="fit"]').click()
            zoom_reset_pct = b.evaluate("parseInt(document.querySelector('#modal .img-lb-pct')?.textContent || '0', 10)")
            assert zoom_reset_pct == 100, zoom_reset_pct
            b.locator('#modal [data-close-modal="1"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            assert b.locator(".session-workspace").is_visible()
            b.locator('#appTitlebar .tb-crumb-root[data-cmd="mode"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()

            pick_option(b, "officeOmniMode", "sandbox")
            pick_option(b, "officeOmniAgent", "codex")
            b.locator("#officeOmniInput").fill("在只读模式下检查日志")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200):
                b.locator("#officeOmniSend").click()
            b.locator('#orgs .sb-tree-item', has_text="在只读模式下检查日志").wait_for(timeout=5000)

            # Fullscreen Omni-Input non-scaling stability bounds: zero width/height/position jump, zero text/button jitter, clear of CEO Office
            b.locator('[data-office-fullscreen="toggle"]').click()
            b.locator(".office-page.is-fullscreen #officeOmniDock").wait_for()
            b.wait_for_timeout(200)
            idle_box = b.locator("#officeOmniDock").bounding_box()
            idle_font = b.evaluate("parseFloat(getComputedStyle(document.getElementById('officeOmniInput')).fontSize)")
            idle_send_h = b.locator("#officeOmniForm .omni-right > button:visible").first.bounding_box()["height"]
            b.locator("#officeOmniInput").click()
            b.wait_for_timeout(200)
            focused_box = b.locator("#officeOmniDock").bounding_box()
            focused_font = b.evaluate("parseFloat(getComputedStyle(document.getElementById('officeOmniInput')).fontSize)")
            focused_send_h = b.locator("#officeOmniForm .omni-right > button:visible").first.bounding_box()["height"]
            cbox = b.locator("#officeCanvas").bounding_box()
            assert idle_box["width"] >= 760, idle_box
            assert abs(focused_box["width"] - idle_box["width"]) <= 1.5, (idle_box, focused_box)
            assert abs(focused_box["height"] - idle_box["height"]) <= 1.5, (idle_box, focused_box)
            assert abs(focused_box["x"] - idle_box["x"]) <= 1.5, (idle_box, focused_box)
            assert abs(focused_box["y"] - idle_box["y"]) <= 1.5, (idle_box, focused_box)
            assert abs(focused_font - idle_font) < 0.2, (idle_font, focused_font)
            assert abs(focused_send_h - idle_send_h) < 0.5, (idle_send_h, focused_send_h)
            assert focused_box["x"] > cbox["x"] + cbox["width"] * 0.18, (cbox, focused_box)
            assert focused_box["x"] + focused_box["width"] < cbox["x"] + cbox["width"] * 0.96, (cbox, focused_box)

            with b.expect_response(lambda res: res.url.endswith("/api/office/upload") and res.status == 200):
                b.locator("#officeOmniFile").set_input_files([{
                    "name": "ui-check.png",
                    "mimeType": "image/png",
                    "buffer": png_1px,
                }])
            pick_option(b, "officeOmniMode", "turbo")
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            b.locator("#apPopover").wait_for(state="visible")
            b.locator('#apPopover [data-cascade-pick-route="auto"]').click()
            b.locator("#apPopover").wait_for(state="detached")
            b.locator("#officeOmniInput").fill("帮我看下这张截图的布局细节")
            b.wait_for_timeout(220)
            dbox = b.locator("#officeOmniDock").bounding_box()
            assert dbox["x"] > cbox["x"] + cbox["width"] * 0.20, (cbox, dbox)
            assert dbox["x"] + dbox["width"] < cbox["x"] + cbox["width"] * 0.96, (cbox, dbox)
            capture(b, "28-desktop-office-omni-fullscreen")

            # Fullscreen Dark Popover Picker checks (Engine + Detailed Mode, Esc closes ONLY popover)
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            pop_eng = b.locator("#apPopover.is-exec-cascade.is-dark .ap-cascade-panel.is-level-1.open-up")
            pop_eng.wait_for(state="visible")
            pop_eng_box = pop_eng.bounding_box()
            assert pop_eng_box["y"] >= 8 and pop_eng_box["y"] + pop_eng_box["height"] <= 900 - 8, pop_eng_box
            b.wait_for_timeout(160)
            capture(b, "46-desktop-picker-engine-dark")
            b.keyboard.press("Escape")
            b.locator("#apPopover").wait_for(state="detached")
            b.locator(".office-page.is-fullscreen").wait_for()

            b.locator('[data-picker-trigger="officeOmniMode"]').click()
            pop_mode = b.locator("#apPopover.is-dark.is-detailed.open-up")
            pop_mode.wait_for(state="visible")
            pop_mode_box = pop_mode.bounding_box()
            assert pop_mode.locator(".ap-popover-opt .ap-opt-desc").count() == 4
            assert pop_mode_box["x"] >= 8 and pop_mode_box["x"] + pop_mode_box["width"] <= 1440 - 8, pop_mode_box
            b.wait_for_timeout(160)
            capture(b, "47-desktop-picker-mode-dark")
            b.keyboard.press("Escape")
            b.locator("#apPopover").wait_for(state="detached")
            b.locator(".office-page.is-fullscreen").wait_for()

            b.keyboard.press("Escape")  # blurs #officeOmniDock without exiting fullscreen
            b.locator(".office-page.is-fullscreen").wait_for()
            b.keyboard.press("Escape")
            b.locator(".office-page.is-fullscreen").wait_for()
            b.locator('.office-page.is-fullscreen [data-office-fullscreen="exit"]').first.click()
            b.locator(".office-page.is-fullscreen").wait_for(state="detached")

            # Omni-Input non-scaling geometry stability across idle -> focused -> blurred & single-row bar invariant
            dock_idle_box = b.locator("#officeOmniDock").bounding_box()
            bar_idle_box = b.locator("#officeOmniDock .omni-bar").bounding_box()
            assert bar_idle_box["height"] <= 42, bar_idle_box
            b.locator("#officeOmniInput").click()
            b.wait_for_timeout(200)
            dock_focus_box = b.locator("#officeOmniDock").bounding_box()
            bar_focus_box = b.locator("#officeOmniDock .omni-bar").bounding_box()
            assert bar_focus_box["height"] <= 42, bar_focus_box
            for k in ("x", "y", "width", "height"):
                assert abs(dock_focus_box[k] - dock_idle_box[k]) <= 1.5, (k, dock_idle_box, dock_focus_box)
            b.keyboard.press("Escape")
            b.wait_for_timeout(160)
            dock_blur_box = b.locator("#officeOmniDock").bounding_box()
            for k in ("x", "y", "width", "height"):
                assert abs(dock_blur_box[k] - dock_idle_box[k]) <= 1.5, (k, dock_idle_box, dock_blur_box)

            # Left Sidebar Archive & Hide / Restore flow (outer archive button + rename in ... menu, no phantom thread respawn)
            assert b.locator('.sb-tree-row [data-cmd="deleteitem"]').count() == 0
            if b.locator('#orgs .sb-more-btn[data-more-state="collapsed"]').count():
                b.locator('#orgs .sb-more-btn[data-more-state="collapsed"]').first.click()
            task_row = b.locator('#orgs .sb-tree-row', has_text="成都今日天气与出行建议")
            task_row.hover()
            task_row.locator('[data-cmd="itemmenu"]').click()
            b.locator('#apItemMenu [data-cmd="renameitem"]').wait_for()
            assert b.locator('#apItemMenu [data-cmd="archive"]').count() == 0
            b.locator('#apItemMenu [data-cmd="renameitem"]').click()
            b.locator('#renameform input[name="title"]').wait_for()
            b.locator('#renameform input[name="title"]').fill("成都今日天气与出行建议-重命名")
            b.locator('#renameform button[type="submit"]').click()
            b.locator('#orgs .sb-tree-item', has_text="成都今日天气与出行建议-重命名").wait_for()
            task_row_ren = b.locator('#orgs .sb-tree-row', has_text="成都今日天气与出行建议-重命名")
            task_row_ren.hover()
            task_row_ren.locator('[data-cmd="itemmenu"]').click()
            b.locator('#apItemMenu [data-cmd="renameitem"]').click()
            b.locator('#renameform input[name="title"]').fill("成都今日天气与出行建议")
            b.locator('#renameform button[type="submit"]').click()
            b.locator('#orgs .sb-tree-item', has_text="成都今日天气与出行建议").wait_for()

            # Switch to project-tree mode via 1-click sidebar toggle for project-folder rename/archive checks
            if b.locator('#orgs .sb-feed').count():
                b.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
                b.locator('#orgs .sb-org-head', has_text="个人工作").wait_for()

            # Rename project via org ... menu and restore name cleanly
            proj_head = b.locator('#orgs .sb-org-head', has_text="个人工作")
            proj_head.hover()
            proj_head.locator('[data-cmd="orgmenu"]').click()
            b.locator('#apOrgMenu [data-cmd="renameorg"]').click()
            b.locator('#renameform input[name="title"]').fill("个人工作-重命名")
            b.locator('#renameform button[type="submit"]').click()
            b.locator('#orgs .sb-org-head', has_text="个人工作-重命名").wait_for()
            proj_head2 = b.locator('#orgs .sb-org-head', has_text="个人工作-重命名")
            proj_head2.hover()
            proj_head2.locator('[data-cmd="orgmenu"]').click()
            b.locator('#apOrgMenu [data-cmd="renameorg"]').click()
            b.locator('#renameform input[name="title"]').fill("个人工作")
            b.locator('#renameform button[type="submit"]').click()
            b.locator('#orgs .sb-org-head', has_text="个人工作").wait_for()

            task_row = b.locator('#orgs .sb-tree-row', has_text="成都今日天气与出行建议")
            task_row.hover()
            task_row.locator('[data-cmd="archive"]').click()
            b.locator('#orgs .sb-tree-item', has_text="成都今日天气与出行建议").wait_for(state="detached")
            b.locator('#sbThreads .sb-nav .sb-tree-item', has_text="成都今日天气与出行建议").wait_for(state="detached")

            if b.locator('#sbThreads .sb-more-btn[data-more-state="collapsed"]').count():
                b.locator('#sbThreads .sb-more-btn[data-more-state="collapsed"]').click()
            thread_row = b.locator('#sbThreads .sb-nav .sb-tree-row:has([data-cmd="thread"])').first
            thread_title = thread_row.locator('.sb-tree-title').inner_text()
            thread_row.hover()
            thread_row.locator('[data-cmd="archive"]').click()

            b.locator('#sbArchived .sb-org-count', has_text="2").wait_for()
            assert b.locator('#sbThreads .sb-nav .sb-tree-row:has([data-cmd="thread"])').count() == 0
            assert b.locator('#sbArchived').is_visible()

            # Trigger refresh on Office page: must NOT auto-spawn a phantom 今日工作台 thread
            threads_before = b.evaluate("data.agent_threads.length")
            b.get_by_role("button", name="刷新").click()
            b.wait_for_timeout(300)
            assert b.evaluate("data.agent_threads.length") == threads_before
            assert b.locator('#sbArchived .sb-org-count').inner_text().strip() == "2"
            assert b.locator('#sbThreads .sb-nav .sb-tree-row:has([data-cmd="thread"])').count() == 0

            b.locator('#sbArchived [data-cmd="togglearchived"]').click()
            b.locator('#sbArchived .sb-arch-list .sb-tree-row').first.wait_for()
            assert b.locator('#sbArchived .sb-arch-list [data-cmd="itemmenu"]').count() == 2
            capture(b, "36-desktop-sidebar-archived")

            for remaining in ("1", None):
                b.locator('#sbArchived .sb-arch-list [data-cmd="itemmenu"]').first.click()
                b.locator('#apItemMenu [data-cmd="unarchive"]').click()
                if remaining:
                    b.locator('#sbArchived .sb-org-count', has_text=remaining).wait_for()
                else:
                    b.locator('#sbArchived').wait_for(state="detached")
            b.locator('#orgs .sb-tree-item', has_text="成都今日天气与出行建议").wait_for()
            b.locator('#sbThreads .sb-section-label').wait_for()
            b.locator('#sbThreads .sb-nav .sb-tree-item', has_text=thread_title).wait_for()

            # Desktop App Top Titlebar, Sidebar Toggle & Back/Forward History
            b.locator("#appTitlebar").wait_for()
            assert b.locator("#appTitlebar").is_visible()
            b.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
            b.locator("#workspace.sidebar-collapsed").wait_for()
            assert (b.locator("#sidebar").bounding_box()["width"] or 0) <= 1
            b.wait_for_timeout(120)
            assert b.evaluate("document.getElementById('root').scrollHeight <= document.getElementById('root').clientHeight + 2")
            root_box = b.locator("#root").bounding_box()
            assert b.locator(".office-legend").count() == 0, "bottom legend bar must be removed"
            hud_box = b.locator("#officeZoomHud").bounding_box()
            assert hud_box and hud_box["y"] + hud_box["height"] <= root_box["y"] + root_box["height"] + 1, (hud_box, root_box)
            cbox_wide = b.locator("#officeCanvas").bounding_box()
            dock_wide = b.locator("#officeOmniDock").bounding_box()
            assert abs((dock_wide["x"] + dock_wide["width"] / 2) - (cbox_wide["x"] + cbox_wide["width"] / 2)) <= 2, (dock_wide, cbox_wide)
            capture(b, "43-desktop-office-sidebar-collapsed")
            b.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
            b.locator("#workspace:not(.sidebar-collapsed)").wait_for()
            b.locator('#nav [data-cmd="page"][data-key="schedules"]').click()
            b.locator("#appTitlebar .tb-crumb-cur", has_text="定时任务").wait_for()
            b.locator('#appTitlebar [data-cmd="navback"]').click()
            b.locator("#officeCanvas").wait_for()
            b.locator('#appTitlebar [data-cmd="navforward"]').click()
            b.locator("#appTitlebar .tb-crumb-cur", has_text="定时任务").wait_for()
            b.locator('#appTitlebar [data-cmd="navback"]').click()
            b.locator("#officeCanvas").wait_for()

            # Persistent Artifact Workspace + CSV Preview + Library + Smart Collab Routing & Canvas Arcs E2E
            with s.tx() as db:
                # Ack finished 成都今日天气 & trim older synthetic tasks so both collab peers sit together on Page 1
                old_open = db.execute(
                    "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id "
                    "WHERE t.line='personal' AND c.title IN ('在只读模式下检查日志','客户周报复盘草案','接口重构排查')"
                ).fetchall()
                for r in old_open:
                    db.execute("UPDATE tasks SET status='done',stage=9 WHERE id=?", (r[0],))
                    db.execute("INSERT OR IGNORE INTO meta VALUES(?,?)", ("ack:task:" + r[0], str(now())))
                cand_a = create_candidate(
                    db,
                    {
                        "line": "personal",
                        "title": "调研 transcription 前 5 页 Google 推荐词",
                        "body": "抓取 google.com transcription 前 5 页推荐并导出 transcription_google_top5.csv",
                        "flow": "brief",
                        "agent": "antigravity",
                        "reviewer": "antigravity",
                    },
                )
                confirm(db, [{"id": cand_a, "version": 1}])
                db.execute("UPDATE tasks SET status='running',lease='L-SMOKE',expires=? WHERE id=?", (now() + 300, cand_a))
                artifacts.save_user_artifact(
                    db,
                    s.root,
                    cand_a,
                    "transcription_google_top5.csv",
                    "排行,域名\n1,rev.com\n2,genome.gov\n3,transcribe.com\n".encode("utf-8"),
                )
                collab.upsert_context_card(db, cand_a, live_summary="已整理前 5 页 45 条排名并写入 transcription_google_top5.csv")

            b.get_by_role("button", name="刷新").click()
            b.locator('#orgs .sb-tree-item', has_text="调研 transcription 前 5 页 Google 推荐词").wait_for()

            # Typing related follow-up in #officeOmniInput does NOT pop a foreground collab banner;
            # submitting directly lets the backend silently link same-line peer context.
            b.locator("#officeOmniInput").click()
            b.locator("#officeOmniInput").fill("基于刚才的 transcription_google_top5.csv 补充竞品 rev.com 定价对比并写 pricing_compare.md")
            b.wait_for_timeout(420)
            assert b.locator("#officeOmniDock .omni-collab-bar").count() == 0
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200):
                b.locator("#officeOmniSend").click()
            b.locator('#orgs .sb-tree-item', has_text="基于刚才的 transcription").wait_for()
            b.wait_for_timeout(260)
            assert b.evaluate("Array.isArray(data.collab_links) && data.collab_links.length >= 1")
            capture(b, "52-desktop-office-collab-links")

            # Open Task A briefing bubble -> verify .cf-artifact-strip aligned & zero foreground .cf-collab-strip
            task_a_pt = b.evaluate("""(title) => {
              const info = assignStations(activeOfficeLayout(), engineAvailability());
              const slot = info.slots.find(s => s.assigned?.task?.title === title);
              return slot ? { x: slot.station.gx * 40 + 80, y: slot.station.gy * 40 + 60 } : null;
            }""", "调研 transcription 前 5 页 Google 推荐词")
            assert task_a_pt is not None
            click_office_world(b, task_a_pt["x"], task_a_pt["y"])
            b.locator("#officeBriefingBubble .cf-artifact-strip").wait_for()
            assert b.locator("#officeBriefingBubble .cf-collab-strip").count() == 0
            assert b.locator('#officeBriefingBubble [data-cmd="synthesizetasks"]').count() == 0
            art_geom = b.evaluate("""() => {
              const st = document.querySelector('#officeBriefingBubble .cf-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#officeBriefingBubble .briefing-composer-card')?.getBoundingClientRect();
              const strip = document.querySelector('#officeBriefingBubble .cf-artifact-strip')?.getBoundingClientRect();
              return {
                leftDiff: st && comp ? Math.abs(st.left - comp.left) : 999,
                rightDiff: st && comp ? Math.abs(st.right - comp.right) : 999,
                stripLeftDiff: st && strip ? Math.abs(st.left - strip.left) : 999,
              };
            }""")
            assert art_geom["leftDiff"] <= 1.5 and art_geom["rightDiff"] <= 1.5 and art_geom["stripLeftDiff"] <= 1.5, art_geom
            b.wait_for_timeout(200)
            capture(b, "53-desktop-briefing-artifacts-collab")

            # Click CSV chip -> inline CSV table preview in right context panel (+ expand to modal)
            b.locator('#officeBriefingBubble .cf-art-chip', has_text="transcription_google_top5.csv").click()
            b.locator("#contextSidePanel #ctxPaneFile .art-csv-table").wait_for()
            assert not b.locator("dialog#modal").is_visible()
            assert "rev.com" in b.locator("#contextSidePanel #ctxPaneFile .art-csv-table").inner_text()
            assert "genome.gov" in b.locator("#contextSidePanel #ctxPaneFile .art-csv-table").inner_text()
            capture(b, "54-desktop-artifact-csv-preview")
            b.locator('#contextSidePanel #ctxPaneFile [data-cmd="previewartifact"]').click()
            b.locator("dialog#modal.art-modal .art-csv-table").wait_for()
            b.locator("#close").click()
            b.locator("dialog#modal").wait_for(state="hidden")
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator("#contextSidePanel").wait_for(state="hidden")

            # Close briefing bubble -> open Antigravity-style Overview & Artifacts popover from #appTitlebar
            b.locator('#officeBriefingBubble [data-office-briefing="close"]').click()
            b.locator("#officeBriefingBubble").wait_for(state="detached")
            assert b.locator('#appTitlebar [data-cmd="connectmobile"]').count() == 0
            assert b.locator('#appTitlebar [data-cmd="toggletheme"]').count() == 0
            b.locator('#appTitlebar [data-cmd="artifacts"]').click()
            b.locator("#apOverviewPopover .ov-art-list").wait_for()
            assert not b.locator("dialog#modal").is_visible()
            assert b.evaluate("document.querySelectorAll('#apOverviewPopover select').length") == 0
            b.locator('#apOverviewPopover .art-ov-main', has_text="transcription_google_top5.csv").wait_for()
            b.wait_for_timeout(120)
            capture(b, "55-desktop-artifacts-library")
            b.locator('#apOverviewPopover .art-ov-main', has_text="transcription_google_top5.csv").click()
            b.locator("#contextSidePanel #ctxPaneFile .art-csv-table").wait_for()
            assert not b.locator("#apOverviewPopover").count()
            assert not b.locator("dialog#modal").is_visible()
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator("#contextSidePanel").wait_for(state="hidden")
            # Reopen Overview popover in dark theme and verify Esc dismisses it
            b.locator('#themeToggle').click()
            b.locator('#appTitlebar [data-cmd="artifacts"]').click()
            b.locator("#apOverviewPopover .ov-art-list").wait_for()
            b.wait_for_timeout(120)
            capture(b, "55b-desktop-overview-popover-dark")
            b.keyboard.press("Escape")
            b.locator("#apOverviewPopover").wait_for(state="detached")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(100)

            # 1) IME Enter bounds on the Office composer.
            b.locator("#officeOmniInput").click()
            check_ime_enter(b.locator("#officeOmniInput"))
            b.keyboard.press("Escape")
            b.wait_for_timeout(200)

            # 2) Compact monochrome "新增组织线" modal QA
            b.locator('#orgs [data-cmd="line"]').click()
            b.locator("dialog#modal.dialog-compact #lineform").wait_for()
            line_primary_bg = b.evaluate("getComputedStyle(document.querySelector('dialog#modal .primary')).backgroundColor")
            assert line_primary_bg == "rgb(24, 24, 27)", line_primary_bg
            b.wait_for_timeout(120)
            capture(b, "64-desktop-new-line-modal")
            b.keyboard.press("Escape")
            b.locator("dialog#modal").wait_for(state="hidden")

            # 3) 1-Click Mobile QR modal (#sbMobileConnect in sidebar footer)
            b.locator('#sbMobileConnect').click()
            b.locator("dialog#modal.dialog-qr #mobilePairCodeVal").wait_for()
            pair_code_text = b.locator("#mobilePairCodeVal").inner_text().strip()
            assert len(pair_code_text) >= 6, pair_code_text
            if b.locator("#mobilePairQrCanvas").count():
                qr_px = b.evaluate("""() => {
                  const cv = document.getElementById('mobilePairQrCanvas');
                  const d = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
                  let dark = 0, light = 0;
                  for (let i = 0; i < d.length; i += 4) { if (d[i] < 40) dark++; else light++; }
                  return { dark, light, w: cv.width, h: cv.height };
                }""")
                assert qr_px["dark"] > 200 and qr_px["light"] > 200, qr_px
            b.wait_for_timeout(120)
            capture(b, "65-desktop-mobile-qr-modal")
            b.keyboard.press("Escape")
            b.locator("dialog#modal").wait_for(state="hidden")

            # 4) Full-bleed 2x overscan Pixel Office across 1440x900, 1920x800 ultrawide, and 1100x900 narrow desktop
            for vp_w, vp_h, shot_name, check_axis in (
                (1440, 900, "66-desktop-office-fullbleed-1440", "base"),
                (1920, 800, "67-desktop-office-fullbleed-ultrawide", "wide"),
                (1100, 900, "68-desktop-office-fullbleed-narrow", "tall"),
            ):
                b.set_viewport_size({"width": vp_w, "height": vp_h})
                b.wait_for_timeout(200)
                fb = b.evaluate("""() => {
                  const vp = document.querySelector('.office-stage-viewport').getBoundingClientRect();
                  const cv = document.getElementById('officeCanvas').getBoundingClientRect();
                  const p0 = window.officeWorldToClient(0, 0);
                  const p1 = window.officeWorldToClient(960, 520);
                  return {
                    wDiff: Math.abs(cv.width - vp.width),
                    hDiff: Math.abs(cv.height - vp.height),
                    minX: officeState.camera.minX,
                    maxX: officeState.camera.maxX,
                    maxY: officeState.camera.maxY,
                    p0x: p0.x, p0y: p0.y, p1x: p1.x, p1y: p1.y,
                    cvLeft: cv.left, cvRight: cv.right, cvTop: cv.top, cvBottom: cv.bottom,
                  };
                }""")
                assert fb["wDiff"] <= 2 and fb["hDiff"] <= 2, fb
                assert fb["p0x"] >= fb["cvLeft"] - 2 and fb["p1x"] <= fb["cvRight"] + 2, fb
                assert fb["p0y"] >= fb["cvTop"] - 2 and fb["p1y"] <= fb["cvBottom"] + 2, fb
                if check_axis == "wide":
                    assert fb["minX"] < -40 and fb["maxX"] > 1000, fb
                elif check_axis == "tall":
                    assert fb["maxY"] > 545, fb
                capture(b, shot_name)
            b.set_viewport_size({"width": 1440, "height": 900})
            b.wait_for_timeout(160)

            # 5) Infinite-Canvas Pan & Zoom
            zoom_hud = b.locator("#officeZoomHud")
            zoom_pct = b.locator("#officeZoomPct")
            assert zoom_hud.is_visible(), "officeZoomHud should be visible on desktop"
            assert (zoom_pct.inner_text() or "").strip() == "100%", f"expected initial 100%, got {zoom_pct.inner_text()!r}"
            hud_box = zoom_hud.bounding_box()
            dock_box = b.locator("#officeOmniDock").bounding_box()
            assert hud_box and dock_box, "both officeZoomHud and officeOmniDock should have layout boxes"
            h_overlap = not (
                hud_box["x"] >= dock_box["x"] + dock_box["width"]
                or dock_box["x"] >= hud_box["x"] + hud_box["width"]
                or hud_box["y"] >= dock_box["y"] + dock_box["height"]
                or dock_box["y"] >= hud_box["y"] + hud_box["height"]
            )
            assert not h_overlap, f"officeZoomHud {hud_box} overlaps officeOmniDock {dock_box}"

            b.locator('#officeZoomHud [data-office-zoom="in"]').click()
            b.wait_for_timeout(280)
            vp_after_in = b.evaluate("window.officeViewportApi && window.officeViewportApi.getState()")
            assert vp_after_in and vp_after_in["zoom"] > 1.1, f"expected zoom > 1.1 after click, got {vp_after_in}"
            assert (zoom_pct.inner_text() or "").strip() != "100%", "zoom pct text should update from 100%"

            canvas_box = b.locator("#officeCanvas").bounding_box()
            assert canvas_box, "officeCanvas bounding box missing"
            sx = canvas_box["x"] + canvas_box["width"] * 0.55
            sy = canvas_box["y"] + canvas_box["height"] * 0.36
            b.mouse.move(sx, sy)
            b.mouse.down()
            b.mouse.move(sx + 140, sy + 65, steps=10)
            b.mouse.up()
            b.wait_for_timeout(220)
            vp_after_pan = b.evaluate("window.officeViewportApi.getState()")
            assert vp_after_pan["panX"] > 40 and vp_after_pan["panY"] > 20, f"expected pan delta, got {vp_after_pan}"
            assert not b.locator("#officeBriefingBubble").is_visible(), "drag pan must not open briefing bubble"
            assert not b.locator(".office-float-drawer.is-open").count(), "drag pan must not open drawer"

            occ_world = b.evaluate("""() => {
                const info = assignStations(activeOfficeLayout(), engineAvailability());
                const slot = (info && Array.isArray(info.slots)) ? info.slots.find(s => s.assigned?.task) : null;
                return slot ? { wx: slot.station.gx * 40 + 80, wy: slot.station.gy * 40 + 60 } : null;
            }""")
            assert occ_world is not None, "expected at least one occupied workstation for panned/zoomed click test"
            click_office_world(b, occ_world["wx"], occ_world["wy"])
            b.locator("#officeBriefingBubble").wait_for()
            b.wait_for_timeout(420)
            assert b.locator("#officeBriefingBubble").is_visible(), "clicking occupied desk while panned/zoomed should open briefing bubble"
            vp_reset = b.evaluate("window.officeViewportApi.getState()")
            assert abs(vp_reset["zoom"] - 1.0) < 0.08 and abs(vp_reset["panX"]) < 24 and abs(vp_reset["panY"]) < 24, (
                f"opening briefing bubble should smoothly reset viewport, got {vp_reset}"
            )
            b.locator('#officeBriefingBubble [data-office-briefing="close"]').click()
            b.wait_for_timeout(260)

            b.evaluate("window.officeViewportApi.resetView(true)")
            b.wait_for_timeout(80)
            b.evaluate("window.officeViewportApi.zoomBy(0.45, true)")
            b.wait_for_timeout(160)
            assert (zoom_pct.inner_text() or "").strip() == "68%", f"expected tight min zoom clamp 68%, got {zoom_pct.inner_text()!r}"
            cam_out = b.evaluate("officeState.camera")
            assert cam_out and cam_out["minX"] <= -180 and -600 <= cam_out["minY"] <= -220 and cam_out["maxY"] >= 820, f"expected compact framed canvas bounds covering North CEO room and generous bottom grass buffer, got {cam_out}"
            idle_chk = b.evaluate("""() => {
                const lay = activeOfficeLayout();
                const info = assignStations(lay, engineAvailability());
                const busy = info.slots.filter(s => Boolean(s.assigned?.task)).length;
                return { total: lay.stations.length, busy, idle: (officeState.idleRoster || []).length };
            }""")
            assert idle_chk["idle"] == max(0, idle_chk["total"] - idle_chk["busy"]), f"idle staff must match empty station count, got {idle_chk}"
            path_chk = b.evaluate("""() => {
                const api = window.officeCampusPathApi;
                const lay = activeOfficeLayout();
                const spots = api.collectCampusHangoutSpots(lay);
                const pondHits = spots.filter(s => s.x >= 74 && s.x <= 202 && s.y >= 580 && s.y <= 652);
                const gymSpot = spots.find(s => s.zoneId === 'east' && s.activeMood === 'treadmill');
                const idlePlainSpots = spots.filter(s => !s.activeMood || s.activeMood === 'idle');
                const petSpots = api.collectPetCampusSpots(lay);
                const desks = (lay.stations || []).map(s => ({
                    x0: s.gx * 40 + 4, y0: s.gy * 40 + 6, x1: s.gx * 40 + 156, y1: s.gy * 40 + 96
                }));
                const petBadSpots = petSpots.filter(s =>
                    (s.x >= 74 && s.x <= 202 && s.y >= 580 && s.y <= 652) ||
                    desks.some(d => s.x > d.x0 && s.x < d.x1 && s.y > d.y0 && s.y < d.y1)
                );
                const routes = [
                    { name: 'west->south', from: [-220, 198], to: [138, 682] },
                    { name: 'south->east', from: [138, 682], to: [1037, 204] },
                    { name: 'east->west', from: [1037, 204], to: [-220, 396] },
                    { name: 'main->south', from: [560, 124], to: [770, 672] },
                    { name: 'south->main', from: [770, 672], to: [560, 124] },
                    { name: 'pet:bed->south', from: [260, 458], to: [742, 682] },
                    { name: 'pet:south->east', from: [742, 682], to: [1126, 427] },
                    { name: 'pet:east->west', from: [1126, 427], to: [-166, 312] },
                    { name: 'pet:main->top-desk', from: [260, 458], to: [560, 124] },
                    { name: 'main->north', from: [440, 124], to: [458, -60] },
                    { name: 'north->main', from: [458, -60], to: [440, 124] },
                    { name: 'pet:main->ceo-rug', from: [260, 458], to: [204, -62] },
                ];
                const sim = routes.map(rt => {
                    const a = { x: rt.from[0], y: rt.from[1], facing: 1 };
                    const wps = api.buildCampusPath(a.x, a.y, rt.to[0], rt.to[1], lay);
                    let steps = 0;
                    while (steps < 2200) {
                        const moving = api.stepCampusActor(a, rt.to[0], rt.to[1], 1.15, lay);
                        steps += 1;
                        if (!moving) break;
                    }
                    const checkDesks = rt.name.startsWith('pet:') || (!rt.name.endsWith('->main') && !rt.name.startsWith('main->'));
                    const deskClip = checkDesks
                        ? wps.slice(0, -1).filter(p => desks.some(d => p.x > d.x0 && p.x < d.x1 && p.y > d.y0 && p.y < d.y1))
                        : [];
                    return {
                        name: rt.name,
                        steps,
                        dist: Math.hypot(a.x - rt.to[0], a.y - rt.to[1]),
                        westY: wps.find(p => p.x === -34 || p.x === 24)?.y ?? null,
                        deskClipLen: deskClip.length,
                    };
                });
                const now = performance.now();
                const st = api.getState().roster || [];
                const movers = st.filter(r => r.moving).length;
                const dwellLeft = st.filter(r => !r.moving).map(r => (r.nextSwitchAt || 0) - now);
                const maxDwell = dwellLeft.length ? Math.max(...dwellLeft) : 30000;
                return {
                    pondHitsLen: pondHits.length,
                    gymSpot,
                    idlePlainLen: idlePlainSpots.length,
                    petSpotIds: petSpots.map(s => s.id),
                    petBadLen: petBadSpots.length,
                    sim,
                    movers,
                    maxDwell,
                };
            }""")
            assert path_chk["pondHitsLen"] == 0, f"hangout spot overlaps south pond: {path_chk}"
            assert path_chk["idlePlainLen"] == 0, f"all hangout spots must use explicit animated moods: {path_chk}"
            assert path_chk["gymSpot"] and path_chk["gymSpot"]["x"] == 1037 and path_chk["gymSpot"]["activeMood"] == "treadmill", f"expected centered treadmill spot, got {path_chk['gymSpot']}"
            assert "pet-bed" in path_chk["petSpotIds"] and len(path_chk["petSpotIds"]) >= 6, f"expected open-world pet spots, got {path_chk['petSpotIds']}"
            assert path_chk["petBadLen"] == 0, f"pet spots overlap pond or desks: {path_chk}"
            for sim_row in path_chk["sim"]:
                assert sim_row["steps"] < 2200 and sim_row["dist"] < 1.0, f"path failed to converge: {sim_row}"
                assert sim_row["deskClipLen"] == 0, f"route clipped workstation desk: {sim_row}"
                if sim_row["westY"] is not None:
                    assert sim_row["westY"] == 210, f"west doorway waypoint must align corridor y=210 (clear of CEO >=242), got {sim_row}"
            assert path_chk["movers"] <= 2, f"too many simultaneous walkers: {path_chk}"
            assert path_chk["maxDwell"] >= 18000, f"idle agents switching too frequently: {path_chk}"
            capture(b, "69-desktop-office-infinite-zoomout")

            # Interactive petting check while campus is fully zoomed out & clear of bottom Omni dock
            omni_was_open = b.locator("#officeOmniDock").is_visible() and not b.evaluate("document.getElementById('officeOmniDock')?.classList.contains('is-collapsed')")
            if omni_was_open:
                b.locator('[data-cmd="tbofficeomni"]').click()
                b.locator("#officeOmniDock.is-collapsed").wait_for()
            pet_pos = b.evaluate("window.officeCampusPathApi.getState().pet")
            click_office_world(b, pet_pos["x"], pet_pos["y"])
            b.wait_for_timeout(160)
            assert b.evaluate("() => window.officeCampusPathApi.getState().pet.happyUntil > performance.now()"), "clicking pet must trigger happyUntil"
            if omni_was_open:
                b.locator('[data-cmd="tbofficeomni"]').click()
                b.wait_for_function("() => !document.getElementById('officeOmniDock')?.classList.contains('is-collapsed')")

            # Profile Namecard Hover check (idle campus employee)
            hover_pt = b.evaluate("""() => {
                const a = (window.officeCampusPathApi.getState().roster || [])[0];
                return a ? window.officeWorldToClient(a.x, a.y - 16) : null;
            }""")
            assert hover_pt is not None
            b.mouse.move(hover_pt["x"], hover_pt["y"])
            b.wait_for_timeout(440)
            hover_kind = b.evaluate("officeState.hoverRegion?.card?.kind || ''")
            assert hover_kind == "agent", f"expected refined agent profile namecard on hover, got {hover_kind!r}"
            capture(b, "83-desktop-hover-namecard")

            # Live Desk Browser Screen Projection + Monitor Hover Card
            import struct, zlib
            def _bp_png_chunk(tag, payload):
                return struct.pack("!I", len(payload)) + tag + payload + struct.pack("!I", zlib.crc32(tag + payload) & 0xFFFFFFFF)
            bp_rows = []
            for py in range(40):
                row = bytearray([0])
                for px in range(64):
                    if py < 7:
                        row.extend((37, 99, 235, 255))
                    elif 10 <= py < 24 and 6 <= px < 38:
                        row.extend((16, 185, 129, 255))
                    elif 27 <= py < 35 and 6 <= px < 54:
                        row.extend((59, 130, 246, 255))
                    else:
                        row.extend((248, 250, 252, 255))
                bp_rows.append(bytes(row))
            live_browser_png = (
                b"\x89PNG\r\n\x1a\n"
                + _bp_png_chunk(b"IHDR", struct.pack("!IIBBBBB", 64, 40, 8, 6, 0, 0, 0))
                + _bp_png_chunk(b"IDAT", zlib.compress(b"".join(bp_rows)))
                + _bp_png_chunk(b"IEND", b"")
            )
            b.route("**/api/browser/frame/antigravity*", lambda route: route.fulfill(status=200, content_type="image/png", body=live_browser_png))
            b.evaluate("""() => {
                window.__origBp = data.browser_pool;
                data.browser_pool = {
                    available: true,
                    running_count: 1,
                    slots: [{ slot: 'antigravity', label: 'Antigravity', port: 9381, running: true, mode: 'headless', builtin: true }],
                };
                render();
            }""")
            b.wait_for_function("() => Boolean(window.officeCampusPathApi.getBrowserThumbs().antigravity?.ready)", timeout=4000)
            b.wait_for_timeout(120)
            mon_pt = b.evaluate("""() => {
                const h = (officeState.hitRegions || []).find(r => r.action === 'openBrowserSlot');
                return h ? window.officeWorldToClient(h.x + h.w / 2, h.y + h.h / 2) : null;
            }""")
            assert mon_pt is not None, "expected clickable station-browser monitor hitRegion"
            b.mouse.move(mon_pt["x"], mon_pt["y"])
            b.wait_for_timeout(150)
            assert b.evaluate("officeState.hoverRegion?.card?.kind") == "browser"
            capture(b, "82-desktop-desk-browser-thumb")
            b.evaluate("""() => {
                if (window.__origBp) data.browser_pool = window.__origBp;
                render();
            }""")
            b.unroute("**/api/browser/frame/antigravity*")

            # Blocked reCAPTCHA / browser task surfaces direct one-click takeover quick bar & handback modal bar
            with s.tx() as db:
                blk_cand = create_candidate(db, {
                    "line": "personal",
                    "title": "看看今天google的videotranslation排名呢",
                    "body": "检索排名",
                    "flow": "brief",
                    "agent": "codex",
                    "reviewer": "codex",
                })
                confirm(db, [{"id": blk_cand, "version": 1}])
                blk_id = blk_cand
                db.execute(
                    "INSERT INTO steps(task,stage,output,agent,created) VALUES(?,?,?,?,?)",
                    (
                        blk_id,
                        0,
                        "当前无法获取今日 Google videotranslation 实时排名——专属浏览器槽位 antigravity (127.0.0.1:9301) 访问被 Google reCAPTCHA 人机验证（/sorry/index）拦截。",
                        "antigravity",
                        now(),
                    ),
                )
                db.execute(
                    "UPDATE tasks SET status='blocked', stage=1, reason=? WHERE id=?",
                    (
                        "**验收结论：未通过（需人工完成人机验证后继续）**\n\n因 Google reCAPTCHA 拦截，尚未获得今日实际搜索排名，请在专属槽位 antigravity (9301) 完成人机验证后交回。\n\n### 独立核验依据\n- 本机 date 实测：2026-11-28\n- Chrome PID 27442, headless 模式停留在 google.com/sorry/index",
                        blk_id,
                    ),
                )
            b.evaluate(f"async () => {{ data = await api('/api/state'); openOfficeBriefing({blk_id!r}); }}")
            b.locator("#officeBriefingBubble .cf-takeover-bar").wait_for()
            takeover_txt = b.locator("#officeBriefingBubble .cf-takeover-bar").inner_text()
            assert "Antigravity (9301)" in takeover_txt, takeover_txt
            assert "立即实时接管" in takeover_txt and "弹出桌面窗口" in takeover_txt and "我已完成，继续执行" in takeover_txt, takeover_txt
            b.wait_for_timeout(160)
            capture(b, "84-desktop-takeover-quickbar")

            # Close normal briefing briefly to enter fullscreen via HUD button, then reopen briefing in fullscreen
            b.locator('#officeBriefingBubble [data-office-briefing="close"]').click()
            b.locator("#officeBriefingBubble").wait_for(state="detached")
            b.locator('[data-office-fullscreen="toggle"]').click()
            b.locator(".office-page.is-fullscreen").wait_for()
            b.evaluate(f"() => openOfficeBriefing({blk_id!r})")
            b.locator(".office-page.is-fullscreen #officeBriefingBubble").wait_for()
            b.wait_for_timeout(350)
            fs_bub_geom = b.evaluate("""() => {
              const vp = document.querySelector('.office-stage-viewport')?.getBoundingClientRect();
              const cv = document.getElementById('officeCanvas')?.getBoundingClientRect();
              const bbEl = document.getElementById('officeBriefingBubble');
              const bub = bbEl?.getBoundingClientRect();
              const ta = officeState.taskAgents[officeState.briefingTaskId];
              const speakPt = ta && window.officeWorldToClient ? window.officeWorldToClient(ta.x, ta.y - 20) : null;
              const spotlightBottomPt = ta && window.officeWorldToClient ? window.officeWorldToClient(ta.x, ta.y + 13) : null;
              const bbStyle = bbEl ? getComputedStyle(bbEl) : null;
              const tailStyle = bbEl ? getComputedStyle(bbEl, '::before') : null;
              const tailBottom = tailStyle ? (parseFloat(tailStyle.bottom) || 0) : 0;
              const tailHalfH = tailStyle ? (parseFloat(tailStyle.borderTopWidth) || 0) : 0;
              const bbBorderB = bbStyle ? (parseFloat(bbStyle.borderBottomWidth) || 0) : 0;
              const arrowTipY = bub ? (bub.bottom - bbBorderB - tailBottom - tailHalfH) : null;
              return {
                centerSkew: vp && bub ? Math.abs((bub.left - vp.left) - (vp.right - bub.right)) : 999,
                tailDeltaY: (arrowTipY !== null && speakPt) ? Math.abs(arrowTipY - speakPt.y) : 999,
                spotlightBottomY: spotlightBottomPt ? spotlightBottomPt.y : null,
                cvBottom: cv ? cv.bottom : null,
              };
            }""")
            assert fs_bub_geom["centerSkew"] <= 2.5, f"fullscreen briefing bubble not horizontally centered: {fs_bub_geom}"
            assert fs_bub_geom["tailDeltaY"] <= 2.0, f"fullscreen briefing bubble tail misaligned: {fs_bub_geom}"
            assert fs_bub_geom["spotlightBottomY"] is not None and fs_bub_geom["spotlightBottomY"] <= fs_bub_geom["cvBottom"] - 4, fs_bub_geom
            capture(b, "88-desktop-fullscreen-briefing-centered")
            fs_bp_state = {
                "available": True,
                "slots": [
                    {"slot": "antigravity", "label": "Antigravity 专属浏览器", "port": 9301, "cdp_url": "http://127.0.0.1:9301", "running": True, "mode": "headless", "tabs": [{"id": "t-fs", "title": "验证页面", "url": "https://www.google.com/sorry/index"}], "active_tab_id": "t-fs", "viewport_w": 900, "viewport_h": 640},
                    {"slot": "codex", "label": "Codex 专属浏览器", "port": 9302, "cdp_url": "http://127.0.0.1:9302", "running": False, "mode": "stopped", "tabs": [], "active_tab_id": "", "viewport_w": 900, "viewport_h": 640},
                ],
            }
            fs_png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
            b.route("**/api/browser/slots", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(fs_bp_state)))
            b.route("**/api/browser/action", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps({"slot": fs_bp_state["slots"][0], "slots": fs_bp_state["slots"]})))
            b.route("**/api/browser/stream/**", lambda r: r.fulfill(status=200, content_type="image/png", body=fs_png))
            b.locator('#officeBriefingBubble [data-cmd="takeoverlive"]').click()
            b.locator("#apBrowserOverlay .ap-live-taskbar").wait_for()
            assert "我已完成，交回继续执行" in b.locator("#apBrowserOverlay .ap-live-taskbar").inner_text()
            b.locator('#apBrowserOverlay [data-live-cmd="close"]').click()
            b.locator("#apBrowserOverlay").wait_for(state="detached")
            b.unroute("**/api/browser/slots")
            b.unroute("**/api/browser/action")
            b.unroute("**/api/browser/stream/**")
            b.locator('#officeBriefingBubble [data-office-briefing="close"]').click()
            b.locator("#officeBriefingBubble").wait_for(state="detached")

            # Click fullscreen topbar "需处理" chip -> open widened action-first drawer with concise summary + collapsed details
            b.locator('.office-page.is-fullscreen .office-fs-chip[data-ceo-jump="blocked"]').click()
            b.locator(".drawer-triage-card.is-warn").wait_for()
            triage_txt = b.locator(".drawer-triage-card.is-warn").inner_text()
            assert "需要你处理" in triage_txt and "立即实时接管" in triage_txt and "弹出桌面窗口" in triage_txt and "我已完成，继续执行" in triage_txt, triage_txt
            assert "独立核验依据" not in triage_txt, f"raw boilerplate leaked into hero summary: {triage_txt}"
            assert b.evaluate("[...document.querySelectorAll('.drawer-fold')].every(d => !d.open)")
            b.wait_for_timeout(160)
            capture(b, "87-desktop-blocked-drawer-triage")
            b.keyboard.press("Escape")
            b.locator(".office-float-drawer").wait_for(state="detached")
            b.locator('.office-page.is-fullscreen [data-office-fullscreen="exit"]').first.click()
            b.locator(".office-page:not(.is-fullscreen)").wait_for()
            with s.tx() as db:
                db.execute("DELETE FROM events WHERE task=?", (blk_id,))
                db.execute("DELETE FROM steps WHERE task=?", (blk_id,))
                db.execute("DELETE FROM forecasts WHERE task=?", (blk_id,))
                db.execute("DELETE FROM tasks WHERE id=?", (blk_id,))
                db.execute("DELETE FROM candidates WHERE id=?", (blk_cand,))
            b.evaluate("async () => { data = await api('/api/state'); render(); }")

            # Lightweight coordinate persistence across reload (no path arrays stored)
            b.evaluate("""() => {
                const scope = officeScope();
                officeState.pet.x = 364;
                officeState.pet.y = 496;
                officeState.pet.spotId = 'pet-hall-west';
                officeState.pet.tx = 360;
                officeState.pet.ty = 496;
                officeState.pet.state = 'sit';
                officeState.pet.moving = false;
                if (officeState.idleRoster?.length) {
                    officeState.idleRoster[0].x = 768;
                    officeState.idleRoster[0].y = 670;
                    officeState.idleRoster[0].spotId = 'south-3';
                }
                window.officeCampusPathApi.saveCampusActors(scope, true);
            }""")
            raw_actors = b.evaluate("() => JSON.parse(localStorage.getItem('apliot.office.actors.v1') || '{}')")
            cur_scope = b.evaluate("officeScope()")
            assert cur_scope in raw_actors and raw_actors[cur_scope]["pet"]["x"] == 364, raw_actors
            assert "_path" not in json.dumps(raw_actors), raw_actors
            b.reload()
            b.locator("#officeCanvas").wait_for()
            if cur_scope != "all":
                b.locator(f'#orgs [data-cmd="org"][data-key="{cur_scope}"]').click()
            b.wait_for_timeout(200)
            reloaded_actors = b.evaluate("window.officeCampusPathApi.getState()")
            assert abs(reloaded_actors["pet"]["x"] - 364) <= 4 and abs(reloaded_actors["pet"]["y"] - 496) <= 4, reloaded_actors
            if reloaded_actors["roster"]:
                assert abs(reloaded_actors["roster"][0]["x"] - 768) <= 4 and abs(reloaded_actors["roster"][0]["y"] - 670) <= 4, reloaded_actors

            zoom_pct = b.locator("#officeZoomPct")
            assert (zoom_pct.inner_text() or "").strip() == "100%", f"expected 100% after reload, got {zoom_pct.inner_text()!r}"

            # 6) Pixel Office Fullscreen DIY Side-by-Side Split, Drag/Undo, 16x16 Element Painter & Community Skin Market
            b.locator('[data-office-fullscreen="toggle"]').click()
            b.locator('.office-page.is-fullscreen').wait_for()
            b.locator('.office-fs-bar [data-cmd="diyopen"]').click()
            b.locator('.diy-panel').wait_for()
            b.wait_for_timeout(180)
            assert b.locator('.office-float-drawer').count() == 0, "fullscreen DIY must dock side-by-side instead of floating overlay"
            fs_canvas_box = b.locator('#officeCanvas').bounding_box()
            fs_diy_box = b.locator('.diy-panel').bounding_box()
            assert fs_canvas_box and fs_diy_box, (fs_canvas_box, fs_diy_box)
            assert fs_canvas_box["x"] + fs_canvas_box["width"] <= fs_diy_box["x"] + 2, (
                f"fullscreen DIY panel {fs_diy_box} must not cover canvas {fs_canvas_box}"
            )

            # Auto-focus newly added station strictly inside visible canvas area
            b.locator('[data-diy="tab:stations"]').click()
            b.wait_for_timeout(100)
            b.locator('[data-diy="addstation"]').click()
            b.wait_for_timeout(380)
            new_st_pt = b.evaluate("""() => {
                const st = (officeState.diyDraft?.stations || []).find(s => s.id === officeState.diyEditStation);
                return st ? { st, pt: window.officeWorldToClient(st.gx * 40 + 80, st.gy * 40 + 60) } : null;
            }""")
            assert new_st_pt and fs_canvas_box["x"] + 20 < new_st_pt["pt"]["x"] < fs_canvas_box["x"] + fs_canvas_box["width"] - 20, (
                f"newly added station {new_st_pt} should auto-center inside visible canvas {fs_canvas_box}"
            )
            capture(b, "70-desktop-fullscreen-diy-split")

            # Tab guard: clicking empty floor while on 'stations' tab must NOT drop a decor item
            before_decor_len = b.evaluate("officeState.diyDraft.decor.length")
            click_office_world(b, 500, 260)
            b.wait_for_timeout(120)
            assert b.evaluate("officeState.diyDraft.decor.length") == before_decor_len, "stations tab click must not add decor"

            # Direct canvas drag-and-drop for an unoccupied/valid station + Undo revert
            drag_target = b.evaluate("""() => {
                const sts = officeState.diyDraft?.stations || [];
                const st = sts[sts.length - 1];
                if (!st) return null;
                // Find an unoccupied valid cell (gx 5..19, gy 2..9) near st
                for (let gy = 2; gy <= 9; gy++) {
                    for (let gx = 5; gx <= 19; gx++) {
                        if (gx === st.gx && gy === st.gy) continue;
                        if (!sts.some(o => o.id !== st.id && Math.abs(o.gx - gx) < 4 && Math.abs(o.gy - gy) < 3)) {
                            return {
                                id: st.id,
                                orig: [st.gx, st.gy],
                                dest: [gx, gy],
                                fromPt: window.officeWorldToClient(st.gx * 40 + 80, st.gy * 40 + 60),
                                toPt: window.officeWorldToClient(gx * 40 + 80, gy * 40 + 60),
                            };
                        }
                    }
                }
                return null;
            }""")
            assert drag_target is not None
            b.mouse.move(drag_target["fromPt"]["x"], drag_target["fromPt"]["y"])
            b.mouse.down()
            b.mouse.move(drag_target["toPt"]["x"], drag_target["toPt"]["y"], steps=8)
            b.mouse.up()
            b.wait_for_timeout(200)
            moved_pos = b.evaluate("(id) => { const s = officeState.diyDraft.stations.find(x => x.id === id); return s ? [s.gx, s.gy] : null; }", drag_target["id"])
            assert moved_pos == drag_target["dest"], f"expected station drag to {drag_target['dest']}, got {moved_pos}"
            b.locator('.diy-panel [data-diy="undo"]').click()
            b.wait_for_timeout(160)
            reverted_pos = b.evaluate("(id) => { const s = officeState.diyDraft.stations.find(x => x.id === id); return s ? [s.gx, s.gy] : null; }", drag_target["id"])
            assert reverted_pos == drag_target["orig"], f"expected undo revert to {drag_target['orig']}, got {reverted_pos}"

            # Campus zones DIY: verify 3 preset zones (cafe/gym/garden), switch east wing gym->lab & toggle cleanly
            assert b.evaluate("(officeState.diyDraft.zones || []).length") == 3, "expected 3 preset campus zones"
            pick_option(b, "diyZoneKind-east", "lab")
            b.locator('[data-diy="togglezone:west"]').click()
            b.wait_for_timeout(140)
            b.locator('[data-diy="togglezone:west"]').click()
            b.wait_for_timeout(240)
            b.evaluate("window.officeViewportApi.zoomBy(0.72, true)")
            b.wait_for_timeout(180)
            capture(b, "77-desktop-office-expanded-zone")
            pick_option(b, "diyZoneKind-east", "gym")
            b.wait_for_timeout(120)
            b.evaluate("window.officeViewportApi.resetView(true)")

            # DIY Profiles: customize preferred idle action via richPicker (dumbbell live animation in #diyAvatarPreview)
            b.locator('[data-diy="tab:profiles"]').click()
            b.locator('[data-picker-trigger="diyProfileAction"]').wait_for()
            pick_option(b, "diyProfileAction", "dumbbell")
            b.wait_for_timeout(200)
            assert b.evaluate("diyProfileTarget(officeState.diyDraft, officeState.diyEditProfile).action") == "dumbbell"
            capture(b, "81-desktop-diy-action-dumbbell")
            pick_option(b, "diyProfileAction", "auto")
            b.wait_for_timeout(100)

            # Verify browserLivePoint letterbox containment math in real DOM runtime
            bp_math = b.evaluate("""() => {
                const fakeImg = {
                    naturalWidth: 1280,
                    naturalHeight: 733,
                    getBoundingClientRect: () => ({ left: 100, top: 200, width: 1000, height: 641 }),
                };
                const barPt = window.browserLivePoint({ clientX: 600, clientY: 210 }, fakeImg);
                const midPt = window.browserLivePoint({ clientX: 600, clientY: 200 + 641 / 2 }, fakeImg);
                return { barPt, midPt };
            }""")
            assert bp_math["barPt"]["outside"] is True, bp_math
            assert bp_math["midPt"]["outside"] is False and bp_math["midPt"]["x"] == 640 and abs(bp_math["midPt"]["y"] - 367) <= 1, bp_math

            # Visual Skin Palette + PNG-to-16x16 Pixelizer + Element Painter + Place Custom Element + Publish to Market
            b.locator('[data-diy="tab:style"]').click()
            assert b.locator('.diy-palette-grid .diy-color-chip').count() == 5
            b.locator('#diyNeonText').fill('DIY · V1')

            b.locator('[data-diy="tab:elements"]').click()
            b.locator('#diyPixelEditor').wait_for()

            # Synthetic 24x24 white-border sprite PNG -> auto-crop background & quantize to <= 12 colors
            import struct, zlib
            def _png_chunk(tag, payload):
                crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
                return struct.pack("!I", len(payload)) + tag + payload + struct.pack("!I", crc)
            raw_rows = []
            for py in range(24):
                row_bytes = bytearray([0])
                for px in range(24):
                    if 4 <= px < 20 and 4 <= py < 20:
                        if 8 <= px < 16 and 8 <= py < 16:
                            row_bytes.extend((245, 158, 11, 255))
                        else:
                            row_bytes.extend((37, 99, 235, 255))
                    else:
                        row_bytes.extend((255, 255, 255, 255))
                raw_rows.append(bytes(row_bytes))
            ihdr = struct.pack("!IIBBBBB", 24, 24, 8, 6, 0, 0, 0)
            idat = zlib.compress(b"".join(raw_rows))
            sample_png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", idat) + _png_chunk(b"IEND", b"")
            b.locator('#epImageUpload').set_input_files({"name": "coffee-robot.png", "mimeType": "image/png", "buffer": sample_png})
            b.wait_for_timeout(280)
            assert b.locator('#epLabelInput').input_value() == "coffee-robot", "uploaded image should auto-fill label"
            assert b.locator('.pixel-swatches .ep-swatch-btn').count() == 12
            px_check = b.evaluate("""() => {
                const body = officeSkinsApi ? document.getElementById('diyPixelLivePreview') : null;
                const d = body ? body.getContext('2d').getImageData(0, 0, body.width, body.height).data : [];
                let opaque = 0;
                for (let i = 3; i < d.length; i += 4) if (d[i] > 0) opaque++;
                return { opaque, cornerAlpha: d[3] || 0 };
            }""")
            assert px_check["opaque"] > 40, f"expected painted preview from uploaded PNG, got {px_check}"
            capture(b, "78-desktop-diy-image-pixelize")

            b.locator('[data-ep-tpl="cup"]').click()
            assert b.locator('.pixel-swatches .ep-swatch-btn').count() == 12, "element painter palette must stay clean 12-swatch 6x2 grid"
            ed_box = b.locator('#diyPixelEditor').bounding_box()
            assert ed_box, "diyPixelEditor missing bounding box"
            b.mouse.click(ed_box["x"] + ed_box["width"] * 0.5, ed_box["y"] + ed_box["height"] * 0.5)
            b.locator('#epLabelInput').fill("测试像素杯")
            capture(b, "71-desktop-diy-element-painter")
            b.locator('[data-ep-act="save"]').click()
            b.locator('[data-diy="tab:decor"].active').wait_for()
            assert b.locator('[data-diy^="tool:custom:"] .diy-tool-thumb').count() >= 1
            free_cell = b.evaluate("""() => {
                const sts = officeState.diyDraft.stations || [];
                const dec = officeState.diyDraft.decor || [];
                for (let gy = 3; gy <= 10; gy++) {
                    for (let gx = 5; gx <= 22; gx++) {
                        if (!sts.some(s => gx >= s.gx && gx < s.gx + 4 && gy >= s.gy && gy < s.gy + 3) && !dec.some(d => d.gx === gx && d.gy === gy)) {
                            return { wx: gx * 40 + 20, wy: gy * 40 + 20 };
                        }
                    }
                }
                return null;
            }""")
            assert free_cell is not None
            click_office_world(b, free_cell["wx"], free_cell["wy"])
            b.wait_for_timeout(120)
            assert "测试像素杯" in b.locator(".diy-decor-list").inner_text()

            b.locator('[data-diy="tab:blueprint"]').click()
            b.locator('#skinPubName').fill("极光测试皮肤")
            b.locator('#skinPubAuthor').fill("Tester")
            with b.expect_response(lambda res: res.url.endswith("/api/office/skins/publish") and res.status == 200):
                b.locator('#skinPublishForm button[type="submit"]').click()
            b.wait_for_timeout(160)
            b.locator('.diy-panel').get_by_role("button", name="取消").click()
            b.locator('.office-page.is-fullscreen [data-office-fullscreen="exit"]').first.click()
            b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').wait_for()
            assert b.locator('#nav [data-cmd="page"][data-key="skins"]').count() == 0, "redundant left-rail skin market button must be removed"
            assert b.locator('#root .topbar [data-cmd="page"][data-key="skins"] svg circle').count() == 4
            assert b.locator('#root .topbar [data-cmd="page"][data-key="skins"] svg rect').count() == 0
            assert b.locator('#root .topbar [data-cmd="diyopen"] svg rect').count() == 2
            assert b.locator('#root .topbar [data-cmd="diyopen"] svg path').count() == 1

            # Persistent office topbar must stay pixel-locked (<= 1px shift) & toggle in-place across DIY & Skin Market
            def _box_diff(b1, b2):
                return max(abs(b1[k] - b2[k]) for k in ("x", "y", "width", "height"))

            off_bar_box = b.locator('#root .topbar.is-office-bar').bounding_box()
            off_skin_box = b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').bounding_box()
            off_diy_box = b.locator('#root .topbar [data-cmd="diyopen"]').bounding_box()
            assert off_bar_box and off_skin_box and off_diy_box

            b.locator('#root .topbar [data-cmd="diyopen"]').click()
            b.locator('.diy-panel').wait_for()
            b.locator('#root .topbar [data-cmd="diyopen"].is-active').wait_for()
            diy_bar_box = b.locator('#root .topbar.is-office-bar').bounding_box()
            diy_skin_box = b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').bounding_box()
            diy_diy_box = b.locator('#root .topbar [data-cmd="diyopen"]').bounding_box()
            assert _box_diff(off_bar_box, diy_bar_box) <= 1.0, (off_bar_box, diy_bar_box)
            assert _box_diff(off_skin_box, diy_skin_box) <= 1.0, (off_skin_box, diy_skin_box)
            assert _box_diff(off_diy_box, diy_diy_box) <= 1.0, (off_diy_box, diy_diy_box)
            b.locator('#root .topbar [data-cmd="diyopen"]').click()
            assert b.locator('.diy-panel').count() == 0, "clicking active DIY button must toggle off in-place"

            # Community Skin Market (light + dark + canvas thumbs + zero raw <select> + zero overflow)
            b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').click()
            b.locator('#nav [data-cmd="page"][data-key="office"].active').wait_for()
            b.locator('#root .topbar [data-cmd="page"][data-key="skins"].is-active').wait_for()
            b.locator('.skin-market-grid .skin-card').first.wait_for()
            sk_bar_box = b.locator('#root .topbar.is-office-bar').bounding_box()
            sk_skin_box = b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').bounding_box()
            sk_diy_box = b.locator('#root .topbar [data-cmd="diyopen"]').bounding_box()
            assert _box_diff(off_bar_box, sk_bar_box) <= 1.0, (off_bar_box, sk_bar_box)
            assert _box_diff(off_skin_box, sk_skin_box) <= 1.0, (off_skin_box, sk_skin_box)
            assert _box_diff(off_diy_box, sk_diy_box) <= 1.0, (off_diy_box, sk_diy_box)
            b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').click()
            b.locator('#officeCanvas').wait_for()
            b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').click()
            b.locator('.skin-market-grid .skin-card').first.wait_for()
            assert b.locator('.skin-market-grid .skin-card').count() >= 31
            assert b.evaluate("""() => {
                const builtins = (data?.office_skins || []).filter(s => s && s.builtin);
                const hasGrid = builtins.some(s => s.palette?.floorPattern === 'tech-grid' || s.preset_layout?.floor === 'tech-grid');
                const orb = builtins.find(s => s.id === 'builtin-orbital-station');
                const trd = builtins.find(s => s.id === 'builtin-trading-floor');
                return builtins.length === 30 && !hasGrid
                    && orb?.palette?.floorPattern === 'checker'
                    && trd?.palette?.floorPattern === 'checker';
            }"""), "all 30 built-in skins must use zero tech-grid and dark built-ins must use checker tiles"
            assert "极光测试皮肤" in b.locator('.skin-market-grid').inner_text()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
            has_thumb_pixels = b.evaluate("""() => {
                const cv = document.querySelector('.skin-card-canvas');
                if (!cv || !cv.width || !cv.height) return false;
                const data = cv.getContext('2d').getImageData(0, 0, Math.min(40, cv.width), Math.min(40, cv.height)).data;
                return data.some((v, idx) => idx % 4 === 3 && v > 0);
            }""")
            assert has_thumb_pixels, "skin card preview canvas should have painted pixels"
            capture(b, "72-desktop-skin-market-light")

            b.locator('#themeToggle').click()
            b.wait_for_timeout(180)
            assert b.evaluate("document.documentElement.dataset.theme === 'dark'")
            capture(b, "73-desktop-skin-market-dark")
            b.locator('.skin-card[data-skin-id="builtin-cyber-shinjuku"]').scroll_into_view_if_needed()
            b.wait_for_timeout(140)
            capture(b, "73b-desktop-skin-market-new-dark")
            b.evaluate("window.scrollTo(0, 0); document.querySelector('.skin-market-page')?.scrollTo(0, 0)")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)

            # Live Preview Kyoto Matcha + Visual Apply preserving stations
            pre_station_cnt = b.evaluate("savedOfficeLayout().stations.length")
            b.locator('[data-skin-act="preview:builtin-kyoto-matcha"]').click()
            b.locator('#officeSkinPreviewBar').wait_for()
            b.wait_for_timeout(200)
            pv_box = b.locator('#officeSkinPreviewBar').bounding_box()
            pv_hud_box = b.locator('#officeZoomHud').bounding_box()
            assert pv_box and pv_hud_box and pv_box["y"] > 300 and pv_box["x"] + pv_box["width"] < pv_hud_box["x"], (
                f"skin preview bar {pv_box} must stay unobstructed in bottom corridor clear of zoom hud {pv_hud_box}"
            )
            capture(b, "74-desktop-skin-live-preview-matcha")

            with b.expect_response(lambda res: res.url.endswith("/api/office/skins/apply") and res.status == 200):
                b.locator('#officeSkinPreviewBar [data-skin-act^="apply-visual:"]').click()
            b.wait_for_timeout(200)
            assert b.evaluate("savedOfficeLayout().stations.length") == pre_station_cnt, "visual skin apply must preserve user stations"
            assert b.evaluate("savedOfficeLayout().skin_id") == "builtin-kyoto-matcha"

            # Preview Retro Arcade -> delete test custom skin -> restore builtin-warm-oak for crisp baseline
            b.locator('#root .topbar [data-cmd="page"][data-key="skins"]').click()
            b.locator('[data-skin-act="preview:builtin-retro-arcade"]').click()
            b.locator('#officeSkinPreviewBar').wait_for()
            b.wait_for_timeout(200)
            capture(b, "75-desktop-skin-retro-arcade")
            b.locator('#officeSkinPreviewBar [data-skin-act="back-market"]').click()
            b.locator('.skin-market-grid').wait_for()
            b.locator('[data-skin-act="preview:builtin-roastery-cafe"]').click()
            b.locator('#officeSkinPreviewBar').wait_for()
            b.wait_for_timeout(180)
            capture(b, "79-desktop-skin-preview-cafe")
            b.locator('#officeSkinPreviewBar [data-skin-act="back-market"]').click()
            b.locator('.skin-market-grid').wait_for()
            b.locator('[data-skin-act="preview:builtin-orbital-station"]').click()
            b.locator('#officeSkinPreviewBar').wait_for()
            b.wait_for_timeout(180)
            capture(b, "80-desktop-skin-preview-orbital")
            b.locator('#officeSkinPreviewBar [data-skin-act="back-market"]').click()
            b.locator('.skin-market-grid').wait_for()
            b.locator('[data-skin-act="preview:builtin-cyber-shinjuku"]').click()
            b.locator('#officeSkinPreviewBar').wait_for()
            b.wait_for_timeout(180)
            capture(b, "80b-desktop-skin-preview-cyber-shinjuku")
            b.locator('#officeSkinPreviewBar [data-skin-act="back-market"]').click()
            b.locator('.skin-market-grid').wait_for()
            b.locator('.skin-card', has_text="极光测试皮肤").locator('[data-skin-act^="delete:"]').click()
            b.wait_for_timeout(160)
            with b.expect_response(lambda res: res.url.endswith("/api/office/skins/apply") and res.status == 200):
                b.locator('[data-skin-act="apply-visual:builtin-warm-oak"]').click()
            b.locator('#officeCanvas').wait_for()

            # CEO Pipeline Strip & Empty Workstation Quick Dispatch Form
            click_office_world(b, 458, -116)
            b.locator('.ceo-pipeline-strip').wait_for()
            b.locator('.office-drawer-head [data-office-clear="1"]').click()
            empty_st_pt = b.evaluate("""() => {
                const info = assignStations(activeOfficeLayout(), engineAvailability());
                const slot = (info?.slots || []).find(s => !s.assigned);
                return slot ? { wx: slot.station.gx * 40 + 80, wy: slot.station.gy * 40 + 60 } : null;
            }""")
            if empty_st_pt:
                click_office_world(b, empty_st_pt["wx"], empty_st_pt["wy"])
                b.locator('#stationQuickForm').wait_for()
                assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
                b.locator('.office-drawer-head [data-office-clear="1"]').click()

            # Mobile Codex Remote Companion E2E & PWA Verification
            a.reload()
            a.locator(".mc-home-page").wait_for()
            assert not a.locator("#appTitlebar").is_visible()
            assert not a.locator("#mobileNav").is_visible()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert a.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            a.wait_for_timeout(160)
            capture(a, "56-mobile-codex-home-light")

            # Home top menu popover (Sort & Management)
            a.locator('.mc-home-page [data-cmd="mhomemenu"]').click()
            a.locator('.mc-pop-menu').wait_for()
            assert "按时间倒序排列" in a.locator('.mc-pop-menu').inner_text()
            assert "已归档任务" in a.locator('.mc-pop-menu').inner_text()
            capture(a, "58-mobile-codex-home-menu")
            a.locator('[data-cmd="mclosepop"]').click()
            a.locator('.mc-pop-menu').wait_for(state="detached")

            # Slide-out Codex drawer
            a.locator('.mc-home-page [data-cmd="mopendrawer"]').click()
            a.locator('.mc-drawer-panel').wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "57-mobile-codex-drawer")

            # Focused Compose page + 3 context controls (terminal/project/unified agent+model-params cascade, no flow picker) + Approval Bottom Sheet
            a.locator('.mc-drawer-cta').click()
            a.locator('.mc-compose-page').wait_for()
            mc_ctx_cnt = a.locator('.mc-ctx-row').count()
            assert mc_ctx_cnt == 3, (mc_ctx_cnt, a.evaluate("page"), a.locator('#root').inner_html()[:300])
            assert a.locator('#mcCtxFlow').count() == 0
            assert a.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            a.locator('[data-picker-trigger="mcCtxLine"]').click()
            pop_box = a.locator("#apPopover").bounding_box()
            assert pop_box is not None and pop_box["x"] >= 0 and (pop_box["x"] + pop_box["width"]) <= 390, pop_box
            a.locator('#apPopover .ap-popover-opt[data-value="personal"]').click()
            a.locator("#apPopover").wait_for(state="detached")
            capture(a, "59-mobile-codex-compose")

            # Approval mode Bottom Sheet
            a.locator('.mc-compose-page [data-cmd="mapprovalsheet"]').click()
            a.locator('dialog#modal.mc-bottom-sheet').wait_for()
            assert "应如何批准 Veeco 操作？" in a.locator('dialog#modal').inner_text()
            capture(a, "60-mobile-codex-approval-sheet")
            a.locator('dialog#modal [data-cmd="msetapproval"][data-key="sandbox"]').click()
            a.locator('dialog#modal').wait_for(state="hidden")
            a.locator('.mc-compose-page .mc-tool-btn.is-sandbox').wait_for()
            a.locator('.mc-compose-page [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()

            # Open Task A with CSV artifact in mobile session view -> Codex header + artifact summary rows + CSV modal
            assert a.locator('.mc-feed-row .mc-row-dot').count() == 0
            a.locator('.mc-feed-row', has_text="调研 transcription 前 5 页 Google 推荐词").click()
            a.locator('.session-shell .mc-ses-titlebox').wait_for()
            a.locator('.session-workspace .cf-artifact-strip .mc-art-row', has_text="transcription_google_top5.csv").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert a.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            a.wait_for_timeout(160)
            capture(a, "61-mobile-codex-session-artifacts")
            a.locator('.session-workspace .cf-art-chip', has_text="transcription_google_top5.csv").click()
            a.locator("dialog#modal.art-modal .art-csv-table").wait_for()
            assert "rev.com" in a.locator("dialog#modal .art-csv-table").inner_text()
            a.locator("#close").click()
            a.locator("dialog#modal").wait_for(state="hidden")
            a.locator('.session-topbar [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()

            # Terminal Connection & Manual Pairing Sheet
            a.locator('.mc-home-page [data-cmd="mhomefilter"][data-key="terminal"]').click()
            a.locator('.mc-term-card [data-cmd="mpairsheet"]').click()
            a.locator('dialog#modal.mc-bottom-sheet .mc-pair-sheet').wait_for()
            a.locator('[data-cmd="mpairgen"]').click()
            a.locator('.mc-pair-code-box strong').wait_for()
            capture(a, "62-mobile-codex-pair-sheet")
            a.locator('.mc-pair-sheet [data-cmd="closemodal"]').click()
            a.locator('dialog#modal').wait_for(state="hidden")
            a.locator('.mc-home-page [data-cmd="mhomefilter"][data-key="all"]').click()

            # Mobile Dark Theme check on Codex Home
            a.locator('.mc-home-page [data-cmd="mopendrawer"]').click()
            a.locator('.mc-drawer-panel').wait_for()
            a.locator('.mc-drawer-foot [data-cmd="toggletheme"]').click()
            a.locator('.mc-drawer-backdrop[data-cmd="mclosedrawer"]').click(position={"x": 350, "y": 420})
            a.locator('.mc-drawer-panel').wait_for(state="detached")
            assert a.evaluate("document.documentElement.dataset.theme === 'dark'")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            a.wait_for_timeout(140)
            capture(a, "63-mobile-codex-home-dark")
            a.locator('.mc-home-page [data-cmd="mopendrawer"]').click()
            a.locator('.mc-drawer-panel').wait_for()
            a.locator('.mc-drawer-foot [data-cmd="toggletheme"]').click()
            a.locator('.mc-drawer-nav-item[data-cmd="page"][data-key="office"]').click()
            a.locator('.mc-drawer-panel').wait_for(state="detached")
            a.locator("#officeCanvas").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "17-mobile-office")
            # Test mobile in-office Briefing Bubble + full-width Session Window by tapping occupied workstation ws-1 (gx=6, gy=2 -> 320, 140)
            click_office_world(a, 320, 140)
            a.locator("#officeBriefingBubble").wait_for()
            a.wait_for_timeout(320)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "39-mobile-briefing-bubble")
            a.locator('#officeBriefingBubble [data-cmd="session"]').click()
            a.locator(".session-workspace").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "35-mobile-codex-session")

            # Mobile Community Skin Market responsive check
            a.locator('.session-topbar [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()
            a.locator('.mc-home-page [data-cmd="mopendrawer"]').click()
            a.locator('.mc-drawer-nav-item[data-cmd="page"][data-key="skins"]').click()
            a.locator('.skin-market-grid .skin-card').first.wait_for()
            a.wait_for_timeout(200)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "76-mobile-skin-market")

            # Launch Wizard (2-step scan + switches) & JIT Mandatory Agent Gate E2E
            click(b, "接入与设置")
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            b.locator('#settingsModalRoot [data-cmd="launchwizard"]').click()
            b.locator("dialog#modal.launch-wizard-modal").wait_for()
            b.locator("#modal .lw-agent-card").first.wait_for(timeout=3000)
            assert b.locator("#modal .lw-stepper-v2 .lw-step-node").count() == 2
            assert b.locator("#modal .lw-provider-grid").count() == 0
            if b.locator('#modal [data-cmd="togglecliagent"][data-key="claude:1"]').count():
                b.locator('#modal [data-cmd="togglecliagent"][data-key="claude:1"]').click()
                b.locator('#modal [data-cmd="togglecliagent"][data-key="claude:0"]').wait_for()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(b, "89-desktop-launch-wizard-step1")

            b.locator('#modal .lw-step-node[data-cmd="wizardstep"][data-key="2"]').click()
            b.locator("#modal .lw-channel-grid").wait_for()
            assert b.locator('#modal [data-cmd="wizardsample"]').count() == 0
            capture(b, "90-desktop-launch-wizard-step2")
            b.locator('#modal [data-cmd="wizardfinish"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            with s.tx() as db:
                row = db.execute("SELECT value FROM meta WHERE key='onboarding:state'").fetchone()
                assert row and json.loads(row["value"]).get("completed") is True

            # Verify JIT mandatory agent gate when all agents are disabled
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-ai"]').click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            for aid in ("codex", "claude", "antigravity"):
                sw = b.locator(f'#settingsModalRoot [data-cmd="togglecliagent"][data-key="{aid}:0"]')
                if sw.count():
                    sw.click()
                    b.locator(f'#settingsModalRoot [data-cmd="togglecliagent"][data-key="{aid}:1"]').wait_for()
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator('#nav [data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            if b.locator('#officeOmniDock').count() == 0:
                b.locator('[data-cmd="tbofficeomni"]').click()
                b.locator('#officeOmniDock').wait_for()
            b.locator('#officeOmniInput').click()
            b.locator('#officeOmniInput').fill("验证无 Agent 强制门控弹窗")
            b.locator('#officeOmniSend').click()
            b.locator("dialog#modal.launch-wizard-modal .lw-gate-banner").wait_for()
            b.locator("#modal .lw-agent-card").first.wait_for(timeout=3000)
            assert b.locator('#modal [data-cmd="wizardgatecontinue"]').is_disabled()
            capture(b, "95-desktop-agent-required-gate")
            b.locator('#modal [data-cmd="togglecliagent"][data-key="codex:1"]').click()
            b.locator('#modal [data-cmd="togglecliagent"][data-key="codex:0"]').wait_for()
            assert not b.locator('#modal [data-cmd="wizardgatecontinue"]').is_disabled()
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200):
                b.locator('#modal [data-cmd="wizardgatecontinue"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            with s.tx() as db:
                row_gate = db.execute("SELECT t.id FROM tasks t JOIN candidates c ON t.id=c.id WHERE c.title='验证无 Agent 强制门控弹窗'").fetchone()
                assert row_gate is not None

            click(b, "接入与设置")
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            if b.locator('#settingsModalRoot #set-sec-ai [data-cmd="togglecliagent"][data-key="antigravity:1"]').count() > 0:
                b.locator('#settingsModalRoot #set-sec-ai [data-cmd="togglecliagent"][data-key="antigravity:1"]').click()
                b.locator('#settingsModalRoot #set-sec-ai [data-cmd="togglecliagent"][data-key="antigravity:0"]').wait_for()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            b.locator("#settingsModalRoot #set-sec-routing .lw-routing-box").wait_for()
            # Test Smart Mode (strategy preset + NL preference + live simulator inside Advanced fold)
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="setroutingstrategy"][data-key="fast"]').click()
            assert b.locator('#settingsModalRoot [data-cmd="setroutingstrategy"][data-key="fast"].is-active').count() == 1
            b.locator("#settingsModalRoot #routingNlPref").fill("改代码优先 Codex，方案分析用 Claude")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="saveroutingnl"]').click()
            assert b.locator("#settingsModalRoot .rc-parsed-chips .chip").count() >= 2
            assert not b.locator("#settingsModalRoot #routingAdvFold").evaluate("el => el.open")
            b.locator("#settingsModalRoot #routingAdvFold > summary").click()
            b.locator("#settingsModalRoot #routingSimInput").wait_for(state="visible")
            b.locator("#settingsModalRoot #routingSimInput").fill("帮我改下登录接口并跑单元测试")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing/simulate") and res.status == 200):
                b.locator('#settingsModalRoot .rc-sim-input-row [data-cmd="simulaterouting"]').click()
            b.locator("#settingsModalRoot .rc-sim-result").wait_for()
            assert "Codex" in b.locator("#settingsModalRoot .rc-sim-result").inner_text()
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(100)
            capture(b, "95c-desktop-routing-auto-sim-dark")
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="setroutingstrategy"][data-key="balanced"]').click()

            # Switch to Pipeline Canvas (role mode): verify 3 compact stage cards + richPicker (fallback & brief-plan inside Advanced fold)
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot .lw-mode-seg-btn[data-cmd="setroutingmode"][data-key="role"]').click()
            assert b.locator("#settingsModalRoot .lw-routing-grid .lw-routing-slot").count() == 3
            assert b.locator("#settingsModalRoot .rc-palette").count() == 0
            assert b.locator("#settingsModalRoot #routingBriefPlanSwitch").get_attribute("aria-checked") == "true"
            assert "Antigravity 思考 → Codex 执行" in b.locator("#settingsModalRoot .lw-routing-flow-pill strong").inner_text()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            # Verify richPicker updates executor slot live to Claude Code then back to Codex
            b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#apPopover [data-value="claude"]').click()
            assert "Claude Code" in b.locator("#settingsModalRoot .lw-routing-flow-pill strong").inner_text()
            b.locator('#settingsModalRoot [data-picker-trigger="routingExecutor"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#apPopover [data-value="codex"]').click()
            assert "Codex" in b.locator("#settingsModalRoot .lw-routing-flow-pill strong").inner_text()

            # Verify + 添加环节 works directly inside Settings modal!
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot .lw-routing-flow-pill [data-cmd="addroutingstage"]').click()
            assert b.locator("#settingsModalRoot .rc-stage-flow .lw-routing-slot").count() == 4
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="resetroutingstages"]').click()
            assert b.locator("#settingsModalRoot .lw-routing-grid .lw-routing-slot").count() == 3

            # Fullscreen Canvas Studio: add 4th stage, customize name/role/role_label/duty + save custom role, simulate, capture light & dark, Esc exits cleanly
            b.locator('#settingsModalRoot [data-cmd="openroutingfullscreen"]').click()
            b.locator("#routingCanvasFsRoot .rc-fs-dialog").wait_for()
            fs_box = b.locator("#routingCanvasFsRoot .rc-fs-dialog").bounding_box()
            assert fs_box and fs_box["width"] >= 1200 and fs_box["height"] >= 750, fs_box
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#routingCanvasFsRoot .rc-fs-head [data-cmd="addroutingstage"]').click()
            assert b.locator("#routingCanvasFsRoot .rc-stage-flow .lw-routing-slot").count() == 4
            b.locator("#routingCanvasFsRoot #rcFsStageNameInput").fill("安全审计")
            b.locator("#routingCanvasFsRoot #rcFsStageRoleLabelInput").fill("合规风控")
            b.locator("#routingCanvasFsRoot #rcFsStageDutyInput").fill("独立核查边界风险与权限合规")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#routingCanvasFsRoot [data-cmd="savestageinspector"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#routingCanvasFsRoot [data-cmd="savecustomrole"]').click()
            assert b.locator('#routingCanvasFsRoot [data-cmd="applycustomrole"]').count() >= 1
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#routingCanvasFsRoot [data-cmd="setroutingstagerole"][data-key$=":review"]').click()
            b.locator('#routingCanvasFsRoot [data-picker-trigger="routingFsInspectorAgent"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#apPopover [data-value="claude"]').click()
            assert "安全审计" in b.locator("#routingCanvasFsRoot .rc-fs-summary").inner_text()
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing/simulate") and res.status == 200):
                b.locator('#routingCanvasFsRoot .rc-sim-input-row [data-cmd="simulaterouting"]').click()
            b.locator("#routingCanvasFsRoot .rc-sim-result").wait_for()
            assert "安全审计" in b.locator("#routingCanvasFsRoot .rc-sim-result").inner_text()
            capture(b, "95e-desktop-routing-fullscreen-light")
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(100)
            capture(b, "95d-desktop-routing-fullscreen-dark")
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            # Escape exits fullscreen studio without closing Settings modal
            b.keyboard.press("Escape")
            b.locator("#routingCanvasFsRoot").wait_for(state="hidden")
            assert b.locator("#settingsModalRoot .settings-dialog").is_visible()
            # Reset custom stages back to standard 3 before capturing standard settings snapshots
            with b.expect_response(lambda res: res.url.endswith("/api/providers/routing") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="resetroutingstages"]').click()
            assert b.locator("#settingsModalRoot .lw-routing-grid .lw-routing-slot").count() == 3
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-missing-wrap").count() == 0
            assert b.locator("#settingsModalRoot #set-sec-ai .lw-agent-state").count() == 0
            agent_max_h = b.evaluate("""() => Array.from(document.querySelectorAll('#settingsModalRoot #set-sec-ai .lw-agent-card')).reduce((mx, el) => Math.max(mx, el.getBoundingClientRect().height), 0)""")
            assert agent_max_h <= 68, f"Expected compact single-row CLI agent card <=68px, got {agent_max_h}"
            capture(b, "95-desktop-routing-light")
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(100)
            capture(b, "95b-desktop-settings-agents-dark")

            # Verify Extensible Agent Onboarding modal (unified header CTA -> external token prompt)
            b.locator('#settingsModalRoot .set-pane-head-acts [data-cmd="openagentonboard"]').click()
            b.locator('#agentOnboardBody [data-cmd="agentonboardtab"][data-key="external"]').click()
            b.locator("#agentOnboardBody #onboardPromptBox").wait_for(state="visible")
            assert "Authorization: Bearer" in b.locator("#agentOnboardBody #onboardPromptBox").input_value()
            capture(b, "95f-desktop-agent-onboard-dark")
            b.keyboard.press("Escape")
            b.wait_for_function("() => !document.getElementById('modal').open")

            # Verify Multi-Connection & Multi-Model Hub in set-sec-models
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
            b.locator('#settingsModalRoot [data-cmd="startnewmodelconn"][data-key="openrouter"]').click()
            b.locator("#settingsModalRoot #standaloneConnLabel").wait_for(state="visible")
            b.locator("#settingsModalRoot #standaloneApiKey").fill("sk-or-smoke-test")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/save") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="saveprovider"]').click()
            b.locator("#settingsModalRoot .lw-model-active-list").wait_for(state="visible")
            assert "OpenRouter" in b.locator("#settingsModalRoot .lw-model-active-list").inner_text()
            capture(b, "95g-desktop-models-hub-dark")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/delete") and res.status == 200):
                b.locator('#settingsModalRoot [data-cmd="deleteprovider"]').click()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-ai"]').click()
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            b.evaluate("document.documentElement.dataset.theme = 'light'")

            # Clean sidebar (no redundant brand row / search btn / rail logo) & extensible i18n language switch
            assert b.locator(".sb-brand").count() == 0
            assert b.locator(".sb-search-btn").count() == 0
            assert b.locator(".sb-rail-logo").count() == 0
            if b.locator("#appTitlebar .tb-crumb-root").count() > 0:
                assert b.locator("#appTitlebar .tb-crumb-root").inner_text().strip() not in ("Apliot", "Veeco")
            assert b.locator(".sb-newchat").inner_text().strip() == "新会话"
            newchat_style = b.evaluate("""() => {
              const btn = document.querySelector('.sb-newchat');
              const ico = btn?.querySelector('.sb-newchat-ico svg');
              const orgIco = document.querySelector('.sb-org-toggle .icon');
              const cs = btn ? getComputedStyle(btn) : null;
              return {
                bg: cs ? cs.backgroundColor : '',
                borderTop: cs ? cs.borderTopWidth : '',
                icoW: ico ? ico.getBoundingClientRect().width : 0,
                leftDiff: (ico && orgIco) ? Math.abs(ico.getBoundingClientRect().left - orgIco.getBoundingClientRect().left) : 0,
              };
            }""")
            assert newchat_style["bg"] == "rgba(0, 0, 0, 0)" and newchat_style["borderTop"] == "0px", newchat_style
            assert newchat_style["icoW"] >= 15 and newchat_style["leftDiff"] <= 1.5, newchat_style
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
            b.locator("#settingsModalRoot #uiLocalePicker").wait_for()
            b.locator('#settingsModalRoot [data-picker-trigger="uiLocalePicker"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/ui/prefs") and res.status == 200):
                b.locator('#apPopover [data-value="en"]').click()
            assert b.locator(".sb-newchat").inner_text().strip() == "New Session"
            assert b.evaluate("document.documentElement.lang") == "en"
            b.locator('#settingsModalRoot [data-picker-trigger="uiLocalePicker"]').click()
            with b.expect_response(lambda res: res.url.endswith("/api/ui/prefs") and res.status == 200):
                b.locator('#apPopover [data-value="zh-CN"]').click()
            assert b.locator(".sb-newchat").inner_text().strip() == "新会话"
            assert b.evaluate("document.documentElement.lang") == "zh-CN"
            capture(b, "98-desktop-sidebar-clean")

            b.locator('#settingsModalRoot [data-cmd="settheme"][data-key="dark"]').click()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-ai"]').click()
            b.wait_for_timeout(200)
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(b, "91-desktop-settings-dark")
            capture(b, "96-desktop-routing-dark")
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
            b.locator('#settingsModalRoot [data-cmd="settheme"][data-key="light"]').click()
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.wait_for_timeout(120)

            # Check Office omni picker shows active role routing badge + no 'Apliot /' crumb on all lines + larger sidebar font + custom tooltips
            b.locator('#nav [data-key="office"]').click()
            b.locator('[data-picker-trigger="officeOmniAgent"]').wait_for()
            omni_lbl = b.locator('[data-picker-trigger="officeOmniAgent"] .ap-picker-label').inner_text()
            assert "自动调度" in omni_lbl, omni_lbl
            # Verify new Antigravity-style sidebar header icons & popover filter menu
            assert b.locator('#orgs .sb-sec-pill').count() == 0
            assert b.locator('#sbThreads .sb-sec-pill').count() == 0
            sec_icon_sizes = b.evaluate("""() => ({
                filterSvgW: document.querySelector('#orgs [data-cmd="orgviewmenu"] svg')?.getBoundingClientRect().width || 0,
                addSvgW: document.querySelector('#orgs [data-cmd="line"] svg')?.getBoundingClientRect().width || 0,
            })""")
            assert sec_icon_sizes["filterSvgW"] >= 14 and sec_icon_sizes["addSvgW"] >= 14, sec_icon_sizes

            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for()
            b.locator('#apOrgViewMenu [data-submenu="scope"]').hover()
            b.locator('#apOrgViewSubmenu').wait_for()
            b.locator('#apOrgViewSubmenu [data-cmd="org"][data-key=""]').click()
            b.wait_for_function("() => document.querySelectorAll('#appTitlebar .tb-crumb-root').length === 0")
            assert b.locator("#appTitlebar .tb-crumb-sep").count() == 0
            assert b.locator("#appTitlebar .tb-crumb-cur").inner_text().strip() == "办公室调度"

            assert b.locator('#sbAttention').count() == 0
            assert b.locator('.sb-att-pill').count() == 0
            sb_sizes = b.evaluate("""() => ({
                item: parseFloat(getComputedStyle(document.querySelector('.sb-tree-item')).fontSize),
                itemWeight: parseFloat(getComputedStyle(document.querySelector('.sb-tree-item')).fontWeight),
                activeItemWeight: document.querySelector('.sb-tree-item.active') ? parseFloat(getComputedStyle(document.querySelector('.sb-tree-item.active')).fontWeight) : 400,
                orgBtn: parseFloat(getComputedStyle(document.querySelector('.sb-org-btn')).fontSize),
                orgBtnWeight: parseFloat(getComputedStyle(document.querySelector('.sb-org-btn')).fontWeight),
                sectionLabel: parseFloat(getComputedStyle(document.querySelector('.sb-section-label')).fontSize),
                sectionLabelWeight: parseFloat(getComputedStyle(document.querySelector('.sb-section-label')).fontWeight),
                newchat: parseFloat(getComputedStyle(document.querySelector('.sb-newchat')).fontSize),
                newchatWeight: parseFloat(getComputedStyle(document.querySelector('.sb-newchat')).fontWeight),
                orgIconW: document.querySelector('.sb-org-toggle .icon').getBoundingClientRect().width,
                threadIconW: (document.querySelector('#sbThreads .sb-tree-item .icon') || document.querySelector('.sb-tree-item .icon') || document.querySelector('#sbThreads .sb-tree-lead'))?.getBoundingClientRect().width || 0,
                archToggle: document.querySelector('.sb-arch-toggle') ? parseFloat(getComputedStyle(document.querySelector('.sb-arch-toggle')).fontSize) : 15.5,
                archToggleWeight: document.querySelector('.sb-arch-toggle') ? parseFloat(getComputedStyle(document.querySelector('.sb-arch-toggle')).fontWeight) : 400,
            })""")
            assert sb_sizes["item"] >= 16 and sb_sizes["orgBtn"] >= 16.5 and sb_sizes["sectionLabel"] >= 14, sb_sizes
            assert sb_sizes["newchat"] >= 15.5 and sb_sizes["orgIconW"] >= 16 and sb_sizes["threadIconW"] >= 16, sb_sizes
            assert sb_sizes["archToggle"] >= 15.5, sb_sizes
            assert (
                sb_sizes["itemWeight"] <= 400
                and sb_sizes["activeItemWeight"] <= 400
                and sb_sizes["orgBtnWeight"] <= 400
                and sb_sizes["sectionLabelWeight"] <= 400
                and sb_sizes["newchatWeight"] <= 400
                and sb_sizes["archToggleWeight"] <= 400
            ), sb_sizes

            rail_btn = b.locator('#nav [data-key="agent"]')
            rail_btn.hover()
            b.wait_for_timeout(120)
            assert b.locator('#apTooltip.is-open').count() == 0, "action tooltip must honor show delay"
            b.locator('#apTooltip.is-open').wait_for(timeout=1500)
            assert not b.locator('#apTooltip').evaluate('el => el.classList.contains("is-card")')
            assert rail_btn.get_attribute("title") is None
            capture(b, "99-desktop-tooltip-rail")

            resize_handle = b.locator('.ap-resize-handle[data-resize-pane="sidebar"]')
            resize_handle.hover()
            b.wait_for_timeout(220)
            assert b.locator('#apTooltip.is-open').count() == 0, "resize handle tooltip must not flash immediately"
            b.mouse.move(10, 10)
            b.wait_for_timeout(50)

            tree_item = b.locator('.sb-tree-item').first
            tree_item.hover()
            b.locator('#apPreviewCard.is-card.is-open').wait_for(timeout=300)
            sb_box = b.locator('.sidebar').bounding_box()
            tip_box = b.locator('#apPreviewCard').bounding_box()
            assert tip_box["x"] >= sb_box["x"] + sb_box["width"] - 2, (sb_box, tip_box)
            card_layout = b.evaluate("""() => {
              const card = document.getElementById('apPreviewCard');
              if (!card) return null;
              const title = card.querySelector('.ap-tip-card-title');
              const rows = [...card.querySelectorAll('.ap-tip-card-row')];
              const badge = card.querySelector('.ap-tip-card-badge');
              const icoCenters = rows.map(r => {
                const b = r.querySelector('.ap-tip-card-ico')?.getBoundingClientRect();
                return b ? b.left + b.width / 2 : 0;
              });
              const valLefts = rows.map(r => {
                const b = r.querySelector('.ap-tip-card-val')?.getBoundingClientRect();
                return b ? b.left : 0;
              });
              const spread = arr => arr.length ? Math.max(...arr) - Math.min(...arr) : 999;
              return {
                hasTitle: Boolean(title && title.textContent.trim()),
                rowCount: rows.length,
                rowTexts: rows.map(r => r.textContent.trim()),
                hasBadge: Boolean(badge),
                icoCenterSpread: spread(icoCenters),
                valLeftSpread: spread(valLefts),
              };
            }""")
            assert card_layout and card_layout["hasTitle"] and card_layout["rowCount"] == 3, card_layout
            assert not card_layout["hasBadge"], card_layout
            assert any("更新于" in t or "Updated" in t for t in card_layout["rowTexts"]), card_layout
            assert card_layout["icoCenterSpread"] <= 1.0 and card_layout["valLeftSpread"] <= 1.0, card_layout
            capture(b, "100-desktop-tooltip-card")

            row_act_btn = b.locator('.sb-tree-row .sb-row-act').first
            row_act_btn.hover()
            b.wait_for_timeout(120)
            assert b.locator('#apPreviewCard.is-card.is-open').count() == 1, "row preview card should stay visible"
            assert b.locator('#apTooltip.is-open').count() == 0, "row action tooltip must respect show delay"
            b.locator('#apTooltip.is-open').wait_for(timeout=1500)
            assert b.locator('#apPreviewCard.is-card.is-open').count() == 1
            coexist = b.evaluate("""() => {
              const btn = document.querySelector('.sb-tree-row .sb-row-act')?.getBoundingClientRect();
              const tip = document.getElementById('apTooltip')?.getBoundingClientRect();
              const card = document.getElementById('apPreviewCard')?.getBoundingClientRect();
              return btn && tip && card ? {
                btnTop: btn.top, tipBottom: tip.bottom, tipRight: tip.right, cardLeft: card.left,
                tipTop: tip.top, tipLeft: tip.left, cardTop: card.top, cardBottom: card.bottom
              } : null;
            }""")
            assert coexist and coexist["tipBottom"] <= coexist["btnTop"] + 2, coexist
            assert coexist["tipRight"] <= coexist["cardLeft"] + 2 or coexist["tipBottom"] <= coexist["cardTop"] + 2 or coexist["tipTop"] >= coexist["cardBottom"] - 2, coexist
            capture(b, "126-desktop-tooltip-coexist")

            b.locator('#appTitlebar [data-cmd="jump"]').hover()
            b.locator('#apTooltip.is-open .ap-tip-kbd').wait_for(timeout=1500)
            b.locator('[data-office-fs-ceo="1"]').hover()
            b.locator('#apTooltip.is-open').wait_for(timeout=1500)
            ceo_tip = b.locator('#apTooltip').bounding_box()
            assert ceo_tip["x"] + ceo_tip["width"] <= 1440, ceo_tip
            capture(b, "101-desktop-tooltip-office")
            b.mouse.move(10, 10)

            mobile_go(a, "settings")
            a.get_by_role("heading", name="本机 Agent", exact=True).wait_for()
            a.locator('.settings-nav-list.is-mobile [data-cmd="settingsjump"][data-key="set-sec-routing"]').click()
            a.locator("#set-sec-routing .lw-routing-grid").wait_for()
            a.locator("#set-sec-routing .lw-routing-box").scroll_into_view_if_needed()
            a.wait_for_timeout(120)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "97-mobile-routing")
            a.locator('.topbar-right [data-cmd="launchwizard"]').click()
            a.locator("dialog#modal.launch-wizard-modal").wait_for()
            a.locator("#modal .lw-agent-card").first.wait_for(timeout=3000)
            a.wait_for_timeout(200)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert a.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(a, "92-mobile-launch-wizard")
            a.locator('#modal [data-cmd="wizarddismiss"]').click()
            a.wait_for_function("() => !document.getElementById('modal').open")

            # Project Context Container (Plan A): omni project picker, sidebar branch badge, linecfg modal, thread grouping
            sample_proj = Path(folder) / "sample-proj"
            sample_proj.mkdir()
            (sample_proj / ".git").mkdir()
            (sample_proj / ".git" / "HEAD").write_text("ref: refs/heads/feat-ctx\n", encoding="utf-8")
            (sample_proj / "AGENTS.md").write_text("# Sample Project Rules\nKeep tests green.\n", encoding="utf-8")

            b.locator('[data-picker-trigger="officeOmniLine"]').wait_for()
            assert b.locator("#officeOmniFlow").count() == 0
            assert b.locator("#ceoDispatchFlow").count() == 0
            assert b.locator("#stationQuickFlow").count() == 0
            omni_bar_box = b.locator("#officeOmniDock .omni-bar").bounding_box()
            assert omni_bar_box and omni_bar_box["height"] <= 42, omni_bar_box
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0

            b.locator('#orgs [data-cmd="line"]').click()
            b.locator("dialog#modal.dialog-compact #lineform").wait_for()
            b.locator('#lineform [name="name"]').fill("SampleProj")
            b.locator('#lineform [name="root_path"]').fill(str(sample_proj))
            b.locator('#lineform .line-ctx-adv > summary').click()
            b.locator('#lineform [name="instructions"]').fill("改代码前先跑测试")
            with b.expect_response(lambda res: res.url.endswith("/api/line") and res.status == 200):
                b.locator('#lineform button[type="submit"]').click()
            b.locator("dialog#modal").wait_for(state="hidden")

            proj_group = b.locator('#orgs .sb-org-group', has_text="SampleProj")
            proj_group.wait_for()
            assert proj_group.locator(".sb-org-branch").count() == 0

            # Verify sidebar section header and project row alignment (left & right edges)
            align_metrics = b.evaluate("""() => {
                const sec = document.querySelector('#orgs .sb-section-label').getBoundingClientRect();
                const head = document.querySelector('#orgs .sb-org-head').getBoundingClientRect();
                return {
                    leftDiff: Math.abs(sec.left - head.left),
                    rightDiff: Math.abs(sec.right - head.right),
                };
            }""")
            assert align_metrics["leftDiff"] <= 2.0 and align_metrics["rightDiff"] <= 2.0, align_metrics

            # Open per-project '...' menu and enter simplified project settings
            proj_head = proj_group.locator(".sb-org-head")
            proj_head.hover()
            proj_head.locator('[data-cmd="orgmenu"]').click()
            b.locator('#apOrgMenu').wait_for()
            capture(b, "110-desktop-org-more-menu")
            b.locator('#apOrgMenu [data-cmd="linecfg"]').click()
            b.locator("dialog#modal.dialog-compact #lineform").wait_for()
            b.locator("#modal .line-ctx-meta").wait_for()
            assert "feat-ctx" in b.locator("#modal .line-ctx-meta").inner_text()
            assert "AGENTS.md" in b.locator("#modal .line-ctx-docs").inner_text()
            b.locator('#lineform .line-ctx-adv > summary').click()
            pick_option(b, "apSel_git_mode", "readonly")
            b.locator('#lineform [name="instructions"]').fill("更新后的项目说明")
            b.wait_for_timeout(120)
            capture(b, "102-desktop-project-context-modal")
            with b.expect_response(lambda res: res.url.endswith("/api/line/context") and res.status == 200):
                b.locator('#lineform button[type="submit"]').click()
            b.locator("dialog#modal").wait_for(state="hidden")

            # Verify per-project '+' opens a draft session scoped to SampleProj without DB write
            threads_before_proj_plus = b.evaluate("data.agent_threads.length")
            proj_head.hover()
            proj_head.locator('[data-cmd="orgnewthread"]').click()
            b.locator("#agentInput").wait_for()
            assert b.evaluate("activeThread && activeThread.line === data.lines.find(l => l.name === 'SampleProj').id && activeThread.isDraft === true")
            assert b.evaluate("data.agent_threads.length") == threads_before_proj_plus

            # Verify New Project modal -> Import tab queries /api/line/discover cleanly
            b.locator('#orgs [data-cmd="line"]').click()
            b.locator('.line-modal-tabs [data-key="import"]').click()
            b.locator('#lineImportPanel .line-imp-foot, #lineImportPanel .line-imp-state').wait_for()
            b.wait_for_timeout(120)
            capture(b, "111-desktop-project-import-modal")
            b.locator('#modal #close').click()
            b.locator("dialog#modal").wait_for(state="hidden")

            # Verify deferred new-session creation + Antigravity-style hero/composer + dark-mode composer border + project-scoped thread grouping under #orgs
            threads_before_new = b.evaluate("data.agent_threads.length")
            org_items_before = proj_group.locator('.sb-org-items .sb-tree-item').count()
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            b.locator('#sbThreads [data-cmd="newthread"]').click()
            b.wait_for_timeout(150)
            assert b.evaluate("data.agent_threads.length") == threads_before_new
            assert proj_group.locator('.sb-org-items .sb-tree-item').count() == org_items_before
            assert b.locator('.composer-actions [data-cmd="newthread"]').count() == 0
            assert b.locator('.composer-runtime-chip').count() == 0
            assert b.locator('.attention-strip').count() == 0
            b.locator(".agent-hero .agent-hero-title").wait_for()
            assert 2 <= b.locator(".agent-starter-row").count() <= 3
            assert b.locator(".live-pinned").count() == 0
            assert b.locator(".msg-assistant").count() == 0
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            assert "本机电脑" in b.locator('[data-picker-trigger="agentEnv"] .ap-picker-label').inner_text()
            assert "SampleProj" in b.locator('[data-picker-trigger="agentLine"] .ap-picker-label').inner_text()
            assert "当前目录" in b.locator('[data-picker-trigger="agentGitMode"] .ap-picker-label').inner_text()
            assert "自动" in b.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text()
            assert "自动推进" in b.locator('[data-picker-trigger="agentExecMode"] .ap-picker-label').inner_text()

            # Test switching #agentLine while draft text is typed -> preserves draft text, then switch back
            b.locator("#agentInput").fill("草稿保留测试文本")
            pre_task_shell = b.evaluate("""() => {
                const r = document.querySelector('#agentForm.composer-box')?.getBoundingClientRect();
                const cs = r ? getComputedStyle(document.querySelector('#agentForm.composer-box')) : null;
                return r ? {
                    left: r.left, right: r.right, width: r.width, bottom: r.bottom, height: r.height,
                    borderRadius: cs.borderTopLeftRadius,
                } : null;
            }""")
            assert pre_task_shell and abs(pre_task_shell["width"] - 960) <= 1.5, pre_task_shell
            pick_option(b, "agentLine", "personal")
            assert b.locator("#agentInput").input_value() == "草稿保留测试文本"
            sample_proj_id = b.evaluate("data.lines.find(l => l.name === 'SampleProj').id")
            pick_option(b, "agentLine", sample_proj_id)
            assert b.locator("#agentInput").input_value() == "草稿保留测试文本"
            b.locator('[data-picker-trigger="agentLine"]').click()
            b.locator('#apPopover').wait_for()
            agent_line_pop_txt = b.locator('#apPopover').inner_text()
            assert "关联项目" in agent_line_pop_txt and "不关联项目" in agent_line_pop_txt, agent_line_pop_txt
            capture(b, "106c-desktop-agent-line-popover")
            b.locator('#apPopover .ap-popover-opt[data-value=""]').click()
            b.locator('#apPopover').wait_for(state="detached")
            assert "不关联项目" in b.locator('[data-picker-trigger="agentLine"] .ap-picker-label').inner_text()
            pick_option(b, "agentLine", sample_proj_id)
            b.locator("#agentInput").fill("")

            # Test '+' menu open & Escape close
            b.locator('[data-cmd="agentplus"]').click()
            b.locator('#apAgentPlusMenu').wait_for(state="visible")
            b.keyboard.press("Escape")
            b.locator('#apAgentPlusMenu').wait_for(state="detached")
            capture(b, "106b-desktop-agent-new-session-light")

            # Verify sidebar view filter menu + cascading submenu + flat/archived modes + reset (light)
            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for(state="visible")
            b.locator('#apOrgViewMenu [data-submenu="groupBy"]').hover()
            b.locator('#apOrgViewSubmenu').wait_for(state="visible")
            menu_geo = b.evaluate("""() => {
                const m = document.getElementById('apOrgViewMenu').getBoundingClientRect();
                const s = document.getElementById('apOrgViewSubmenu').getBoundingClientRect();
                return {
                    mLeft: m.left, mRight: m.right, mTop: m.top, mBottom: m.bottom,
                    sLeft: s.left, sRight: s.right, sTop: s.top, sBottom: s.bottom,
                    vw: window.innerWidth, vh: window.innerHeight,
                };
            }""")
            assert menu_geo["mLeft"] >= 0 and menu_geo["mRight"] <= menu_geo["vw"] and menu_geo["mBottom"] <= menu_geo["vh"], menu_geo
            assert menu_geo["sLeft"] >= menu_geo["mRight"] - 1 and menu_geo["sRight"] <= menu_geo["vw"] and menu_geo["sBottom"] <= menu_geo["vh"], menu_geo
            capture(b, "117-desktop-org-view-menu-light")
            b.locator('#apOrgViewSubmenu [data-cmd="sbviewset"][data-key="groupBy:flat"]').click()
            b.locator('#orgs .sb-feed').wait_for()
            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for(state="visible")
            b.locator('#apOrgViewMenu [data-submenu="scope"]').hover()
            b.locator('#apOrgViewSubmenu').wait_for(state="visible")
            b.locator(f'#apOrgViewSubmenu [data-cmd="sbviewset"][data-key="projectFilter:{sample_proj_id}"]').click()
            b.locator('#orgs .sb-empty-state .sb-empty-reset').wait_for()
            assert b.locator('#orgs [data-cmd="orgviewmenu"].is-filtered').count() == 1
            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for(state="visible")
            b.locator('#apOrgViewMenu [data-submenu="scope"]').hover()
            b.locator('#apOrgViewSubmenu').wait_for(state="visible")
            b.locator('#apOrgViewSubmenu [data-cmd="sbviewset"][data-key="projectFilter:"]').click()
            b.locator('#orgs .sb-flat-list').wait_for()
            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for(state="visible")
            b.locator('#apOrgViewMenu [data-cmd="sbviewtoggle"][data-key="archivedOnly"]').click()
            b.wait_for_function("() => document.querySelectorAll('#sbArchived').length === 0")
            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for(state="visible")
            b.locator('#apOrgViewMenu [data-cmd="sbviewreset"]').click()
            b.locator('#orgs .sb-feed').wait_for()
            assert b.locator('#orgs [data-cmd="orgviewmenu"].is-filtered').count() == 0
            # Toggle back to project-tree mode for subsequent project-folder assertions
            b.locator('#orgs [data-cmd="sbviewtoggleview"]').click()
            b.locator('#orgs .sb-org-group').first.wait_for()

            # Verify dark theme composer border & zero inner textarea focus ring
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.locator('#orgs [data-cmd="orgviewmenu"]').click()
            b.locator('#apOrgViewMenu').wait_for(state="visible")
            b.locator('#apOrgViewMenu [data-submenu="groupBy"]').hover()
            b.locator('#apOrgViewSubmenu').wait_for(state="visible")
            capture(b, "118-desktop-org-view-menu-dark")
            b.keyboard.press("Escape")
            b.locator('#apOrgViewMenu').wait_for(state="detached")
            proj_group.locator('[data-cmd="org"]').click()
            b.wait_for_function("() => activeThread && activeThread.line === data.lines.find(l => l.name === 'SampleProj').id")
            b.locator("#agentInput").click()
            b.wait_for_timeout(150)
            dark_box_styles = b.evaluate("""() => {
                const input = document.getElementById('agentInput');
                const box = document.querySelector('#agentForm.composer-box');
                const is = getComputedStyle(input);
                const bs = getComputedStyle(box);
                return {
                    inputShadow: is.boxShadow,
                    inputBorderTop: is.borderTopWidth,
                    boxBorderColor: bs.borderTopColor,
                };
            }""")
            assert dark_box_styles["inputShadow"] == "none", dark_box_styles
            assert dark_box_styles["inputBorderTop"] == "0px", dark_box_styles
            assert dark_box_styles["boxBorderColor"] != "rgb(59, 130, 246)", dark_box_styles
            capture(b, "106-desktop-agent-new-session-dark")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)

            # Mobile blank new session screenshot & overflow check
            mobile_go(a, "agent")
            a.evaluate("command('newthread', '')")
            a.locator(".agent-hero .agent-hero-title").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "106c-mobile-agent-new-session")

            # Switch to chat mode and submit real message on draft new session: thread is created only now, no synthetic briefing
            pick_option(b, "agentExecAgent", "chat")
            b.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
            b.locator("#agentInput").fill("核对 SampleProj 交付规范")
            with b.expect_response(lambda res: res.url.endswith("/api/agent/chat") and res.status == 200):
                b.locator("#agentSend").click()
            b.locator(".msg-bubble-user", has_text="核对 SampleProj 交付规范").wait_for()
            b.locator('[data-picker-trigger="agentExecAgent"]').wait_for(state="visible")
            assert b.locator(".agent-hero").count() == 0
            assert b.evaluate("document.querySelector('.chat-stream > .msg-row')?.classList.contains('msg-user') === true")
            agent_align = b.evaluate("""() => {
                const st = document.querySelector('.chat-stream')?.getBoundingClientRect();
                const comp = document.querySelector('#agentForm.composer-box')?.getBoundingClientRect();
                const cs = comp ? getComputedStyle(document.querySelector('#agentForm.composer-box')) : null;
                return st && comp ? {
                    leftDiff: Math.abs(st.left - comp.left),
                    rightDiff: Math.abs(st.right - comp.right),
                    left: comp.left, right: comp.right, width: comp.width, bottom: comp.bottom, height: comp.height,
                    borderRadius: cs.borderTopLeftRadius,
                } : { leftDiff: 999, rightDiff: 999 };
            }""")
            assert agent_align["leftDiff"] <= 1.5 and agent_align["rightDiff"] <= 1.5, agent_align
            assert abs(agent_align["width"] - pre_task_shell["width"]) <= 1.5, (pre_task_shell, agent_align)
            assert abs(agent_align["left"] - pre_task_shell["left"]) <= 1.5, (pre_task_shell, agent_align)
            assert abs(agent_align["right"] - pre_task_shell["right"]) <= 1.5, (pre_task_shell, agent_align)
            assert abs(agent_align["bottom"] - pre_task_shell["bottom"]) <= 1.5, (pre_task_shell, agent_align)
            assert abs(agent_align["height"] - pre_task_shell["height"]) <= 2.5, (pre_task_shell, agent_align)
            assert b.evaluate("data.agent_threads.length") == threads_before_new + 1
            assert proj_group.locator('.sb-org-items .sb-tree-item', has_text="核对 SampleProj 交付规范").count() >= 1

            # Verify pre- vs post-task-creation width, position, height & style parity (960px across agentView & sessionView)
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            b.locator("#agentInput").fill("核对前后任务宽度对齐")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200):
                b.locator("#agentSend").click()
            b.locator(".session-workspace #officeComposerForm").wait_for(timeout=5000)
            post_task_rects = b.evaluate("""() => {
                const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
                const form = document.querySelector('#officeComposerForm');
                const comp = form?.getBoundingClientRect();
                const cs = form ? getComputedStyle(form) : null;
                return st && comp ? {
                    streamW: st.width, streamLeft: st.left, streamRight: st.right,
                    compW: comp.width, compLeft: comp.left, compRight: comp.right,
                    compBottom: comp.bottom, compHeight: comp.height,
                    borderRadius: cs.borderTopLeftRadius,
                } : null;
            }""")
            assert post_task_rects, "missing session rects"
            assert abs(post_task_rects["compW"] - pre_task_shell["width"]) <= 1.5, (pre_task_shell, post_task_rects)
            assert abs(post_task_rects["compLeft"] - pre_task_shell["left"]) <= 1.5, (pre_task_shell, post_task_rects)
            assert abs(post_task_rects["compRight"] - pre_task_shell["right"]) <= 1.5, (pre_task_shell, post_task_rects)
            assert abs(post_task_rects["compBottom"] - pre_task_shell["bottom"]) <= 1.5, (pre_task_shell, post_task_rects)
            assert abs(post_task_rects["compHeight"] - pre_task_shell["height"]) <= 2.5, (pre_task_shell, post_task_rects)
            assert post_task_rects["borderRadius"] == pre_task_shell["borderRadius"] == "16px", (pre_task_shell, post_task_rects)
            assert abs(post_task_rects["streamW"] - post_task_rects["compW"]) <= 1.5, post_task_rects
            capture(b, "119-desktop-post-task-session-light")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)
            capture(b, "120-desktop-post-task-session-dark")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)
            # Switching to another nav menu and returning to Chat must stay on the active task session
            active_task_id = b.evaluate("sessionTarget?.id || ''")
            assert active_task_id, "expected active task session before leaving Chat"
            b.locator('#nav [data-key="schedules"]').click()
            b.wait_for_timeout(120)
            b.locator('#nav [data-key="agent"]').click()
            b.locator(".session-workspace #officeComposerForm").wait_for()
            assert b.evaluate("page === 'session' && sessionTarget?.id") == active_task_id
            # Explicitly clicking '新会话' opens the Agent chat stream
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator(".chat-stream").wait_for()

            # Verify project tree leading icon centers, block edges & upper/lower row title left edges align
            lead_align = b.evaluate("""() => {
                const groups = [...document.querySelectorAll('#orgs .sb-org-group')];
                let dotCount = 0;
                let iconCount = 0;
                const centers = [];
                const titleLefts = [];
                const blockLeftDiffs = [];
                const blockRightDiffs = [];
                const titleVsOrgDiffs = [];
                for (const grp of groups) {
                    const head = grp.querySelector('.sb-org-head');
                    const orgName = grp.querySelector('.sb-org-name');
                    const hr = head?.getBoundingClientRect();
                    const onr = orgName?.getBoundingClientRect();
                    const items = [...grp.querySelectorAll('.sb-org-items .sb-tree-item')];
                    for (const item of items) {
                        const glyph = item.querySelector('.sb-tree-lead > *');
                        const title = item.querySelector('.sb-tree-title');
                        if (!glyph || !title) continue;
                        const ir = item.getBoundingClientRect();
                        const gr = glyph.getBoundingClientRect();
                        const tr = title.getBoundingClientRect();
                        if (!gr.width || !tr.width) continue;
                        if (glyph.classList.contains('sb-st')) dotCount += 1;
                        if (glyph.classList.contains('icon')) iconCount += 1;
                        centers.push(gr.left + gr.width / 2);
                        titleLefts.push(tr.left);
                        if (hr && hr.width) {
                            blockLeftDiffs.push(Math.abs(hr.left - ir.left));
                            blockRightDiffs.push(Math.abs(hr.right - ir.right));
                        }
                        if (onr && onr.width) {
                            titleVsOrgDiffs.push(Math.abs(onr.left - tr.left));
                        }
                    }
                }
                const spread = arr => arr.length ? Math.max(...arr) - Math.min(...arr) : 999;
                const maxVal = arr => arr.length ? Math.max(...arr) : 999;
                return {
                    count: centers.length,
                    dotCount,
                    iconCount,
                    centerSpread: spread(centers),
                    titleLeftSpread: spread(titleLefts),
                    maxBlockLeftDiff: maxVal(blockLeftDiffs),
                    maxBlockRightDiff: maxVal(blockRightDiffs),
                    maxTitleVsOrgDiff: maxVal(titleVsOrgDiffs),
                };
            }""")
            assert lead_align["dotCount"] >= 1 and lead_align["iconCount"] >= 1, lead_align
            assert lead_align["centerSpread"] <= 1.0 and lead_align["titleLeftSpread"] <= 1.0, lead_align
            assert lead_align["maxBlockLeftDiff"] <= 1.0 and lead_align["maxBlockRightDiff"] <= 1.0, lead_align
            assert lead_align["maxTitleVsOrgDiff"] <= 1.0, lead_align
            capture(b, "115-desktop-sidebar-aligned-light")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)
            capture(b, "116-desktop-sidebar-aligned-dark")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)

            b.locator('#nav [data-key="office"]').click()
            b.locator('[data-picker-trigger="officeOmniLine"]').wait_for()
            assert "本机电脑" in b.locator('[data-picker-trigger="officeOmniEnv"] .ap-picker-label').inner_text()
            assert "SampleProj" in b.locator('[data-picker-trigger="officeOmniLine"] .ap-picker-label').inner_text()
            assert "当前目录" in b.locator('[data-picker-trigger="officeOmniGitMode"] .ap-picker-label').inner_text()
            b.locator('[data-picker-trigger="officeOmniLine"]').click()
            b.locator('#apPopover').wait_for()
            b.wait_for_timeout(280)
            omni_line_pop_box = b.locator('#apPopover').bounding_box()
            omni_line_trig_box = b.locator('[data-picker-trigger="officeOmniLine"]').bounding_box()
            assert omni_line_pop_box and omni_line_trig_box and omni_line_pop_box["y"] + omni_line_pop_box["height"] <= omni_line_trig_box["y"] + 2, (omni_line_pop_box, omni_line_trig_box)
            omni_line_pop_txt = b.locator('#apPopover').inner_text()
            assert "新建或导入项目" in omni_line_pop_txt and "不关联项目" in omni_line_pop_txt and "关联项目" in omni_line_pop_txt, omni_line_pop_txt
            capture(b, "123-desktop-office-omni-line-popover")
            b.locator('#apPopover .ap-popover-opt[data-value="__new_project__"]').click()
            b.locator('dialog#modal #lineform').wait_for()
            b.keyboard.press("Escape")
            b.wait_for_function("() => !document.getElementById('modal').open && !document.getElementById('workspace')?.inert")
            b.wait_for_timeout(80)
            b.locator("#officeOmniInput").fill("保留办公室草稿")
            pick_option(b, "officeOmniGitMode", "serial")
            assert b.locator("#officeOmniInput").input_value() == "保留办公室草稿"
            assert "串行" in b.locator('[data-picker-trigger="officeOmniGitMode"] .ap-picker-label').inner_text()
            capture(b, "121-desktop-office-omni-focused-light")
            pick_option(b, "officeOmniGitMode", "direct")
            b.locator("#officeOmniInput").fill("")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.locator("#officeOmniInput").click()
            b.wait_for_timeout(180)
            omni_dark_shadow = b.evaluate("getComputedStyle(document.getElementById('officeOmniInput')).boxShadow")
            assert omni_dark_shadow == "none", omni_dark_shadow
            capture(b, "122-desktop-office-omni-focused-dark")
            b.keyboard.press("Escape")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)
            omni_bar_proj_box = b.locator("#officeOmniDock .omni-bar").bounding_box()
            assert omni_bar_proj_box and omni_bar_proj_box["height"] <= 42, omni_bar_proj_box
            capture(b, "103-desktop-project-tree-light")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(150)
            capture(b, "104-desktop-project-tree-dark")
            b.locator('[data-cmd="toggletheme"]').first.click()
            b.wait_for_timeout(120)

            mobile_go(a, "office")
            a.locator("#officeOmniDock").wait_for()
            a.wait_for_timeout(150)
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "105-mobile-project-office")

            # Verify engine capability badge cleanup, per-CLI model picker, and standalone model section (#set-sec-models)
            b.locator('#nav [data-key="office"]').click()
            b.locator('[data-picker-trigger="officeOmniAgent"]').wait_for()
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            b.locator('#apPopover').wait_for()
            pop_txt = b.locator('#apPopover').inner_text()
            for old_badge in ("电脑+浏览器", "Cua+浏览器", "CLI+浏览器", "原文归档", "外接对话", "仅对话API"):
                assert old_badge not in pop_txt, f"Unexpected badge {old_badge} in {pop_txt}"
            capture(b, "107-desktop-office-agent-popover")
            b.keyboard.press("Escape")

            click(b, "接入与设置")
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            if b.locator('#settingsModalRoot [data-picker-trigger="cliModel_codex"]').count() > 0:
                ref_pos = b.evaluate("""() => {
                  const row = document.querySelector('#settingsModalRoot #set-sec-ai .lw-agent-card:has([data-cmd="refreshclimodels"])');
                  if (!row) return null;
                  const lead = row.querySelector('.lw-agent-lead');
                  const btn = row.querySelector('.lw-model-refresh-btn');
                  const picker = row.querySelector('[data-picker-trigger^="cliModel_"]');
                  if (!lead || !btn || !picker) return null;
                  return {
                    inLead: lead.contains(btn),
                    leftOfPicker: btn.getBoundingClientRect().right < picker.getBoundingClientRect().left
                  };
                }""")
                if ref_pos is not None:
                    assert ref_pos["inLead"] and ref_pos["leftOfPicker"], ref_pos
                b.evaluate("document.documentElement.dataset.theme = 'dark'")
                b.locator('#settingsModalRoot [data-picker-trigger="cliModel_codex"]').click()
                b.locator('#apPopover').wait_for(state="visible")
                pop_metrics = b.evaluate("""() => {
                  const opts = Array.from(document.querySelectorAll('#apPopover .ap-popover-opt'));
                  const minH = opts.reduce((mn, el) => Math.min(mn, el.getBoundingClientRect().height), 999);
                  const seps = document.querySelectorAll('#apPopover .ap-popover-sep').length;
                  return { count: opts.length, minH, seps };
                }""")
                assert pop_metrics["minH"] >= 30 and pop_metrics["seps"] >= 1, pop_metrics
                b.wait_for_timeout(180)
                capture(b, "107b-desktop-cli-model-popover-dark")
                b.evaluate("document.documentElement.dataset.theme = 'light'")
                disc_opts = b.locator('#apPopover .ap-popover-opt:not([data-value=""]):not([data-value="__custom__"])')
                if disc_opts.count() > 0:
                    assert b.locator('#apPopover [data-value="o3"]').count() == 0
                    chosen_label = disc_opts.first.inner_text().strip()
                    with b.expect_response(lambda res: res.url.endswith("/api/providers/cli") and res.status == 200):
                        disc_opts.first.click()
                    assert chosen_label in b.locator('#settingsModalRoot [data-picker-trigger="cliModel_codex"] .ap-picker-label').inner_text()
                else:
                    b.locator('#apPopover [data-value="__custom__"]').click()
                    b.locator('#cliModelCustomInput_codex').fill("codex-smoke-model")
                    with b.expect_response(lambda res: res.url.endswith("/api/providers/cli") and res.status == 200):
                        b.locator('#settingsModalRoot [data-cmd="saveclimodelcustom"][data-key="codex"]').click()
                    assert "codex-smoke-model" in b.locator('#settingsModalRoot [data-picker-trigger="cliModel_codex"] .ap-picker-label').inner_text()

            # Configure standalone custom (Ollama) provider without CLI dependency
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
            b.locator("#settingsModalRoot #set-sec-models").wait_for()
            if b.locator('#settingsModalRoot [data-picker-trigger="standaloneProviderPicker"]').count() == 0:
                b.locator('#settingsModalRoot [data-cmd="openmodelform"]').first.click()
            b.locator('#settingsModalRoot [data-picker-trigger="standaloneProviderPicker"]').click()
            b.locator('#apPopover [data-value="custom"]').click()
            b.locator('#settingsModalRoot #standaloneModelInput').fill("qwen2.5:14b")
            b.locator('#settingsModalRoot #standaloneBaseUrl').fill("http://127.0.0.1:11434/v1")
            with b.expect_response(lambda res: res.url.endswith("/api/providers/save") and res.status == 200):
                b.locator('#settingsModalRoot #set-sec-models [data-cmd="saveprovider"]').click()
            b.locator('#settingsModalRoot #set-sec-models .lw-model-active-list').wait_for()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(b, "108-desktop-settings-models-light")
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
            b.locator('#settingsModalRoot [data-cmd="settheme"][data-key="dark"]').click()
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
            b.wait_for_timeout(160)
            capture(b, "109-desktop-settings-models-dark")
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-appearance"]').click()
            b.locator('#settingsModalRoot [data-cmd="settheme"][data-key="light"]').click()
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.wait_for_timeout(120)

            b.locator('#nav [data-key="office"]').click()
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            b.locator('#apPopover [data-value="model:custom"]').wait_for()
            b.keyboard.press("Escape")

            # Verify split between Office command drawer (tbofficedrawer) and global Project Context Side Panel (tbrightpanel / Shift+Ctrl+B)
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').wait_for()
            drawer_svg = b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').inner_html()
            panel_svg = b.locator('#appTitlebar [data-cmd="tbrightpanel"]').inner_html()
            assert drawer_svg != panel_svg
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').click()
            b.locator('.office-drawer').wait_for()
            assert not b.locator('#contextSidePanel').is_visible()
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator('#contextSidePanel').wait_for()
            assert b.locator('.office-drawer').count() == 0
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').click()
            b.locator('.office-drawer').wait_for()
            assert not b.locator('#contextSidePanel').is_visible()
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').click()
            b.locator('.office-drawer').wait_for(state="detached")

            # Switch to Agent page: office-only titlebar buttons disappear; tbrightpanel stays on Agent and shows SampleProj context, then personal artifacts
            b.locator('#nav [data-key="agent"]').click()
            b.locator('#agentInput').wait_for()
            assert b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').count() == 0
            assert b.locator('#appTitlebar [data-cmd="tbofficeomni"]').count() == 0
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator('#contextSidePanel').wait_for()
            assert b.locator('#agentInput').is_visible()
            assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
            b.wait_for_function("() => document.getElementById('tbCtxSlot')?.innerText.includes('SampleProj') && document.getElementById('ctxSideDynamic')?.innerText.includes('AGENTS.md')")
            assert b.locator('#ctxSideHead').count() == 0
            assert b.locator('#tbCtxSlot').is_visible()
            assert b.locator("#appTitlebar [data-cmd='tbrightpanel']").count() == 1
            assert b.locator("#tbCtxSlot [data-cmd='tbctxmax']").count() == 0
            ctx_slot_box = b.locator('#tbCtxSlot').bounding_box()
            ctx_box = b.locator('#contextSidePanel').bounding_box()
            assert ctx_slot_box and ctx_box and abs(ctx_slot_box["x"] - ctx_box["x"]) <= 2.5, (ctx_slot_box, ctx_box)
            assert ctx_slot_box["y"] + ctx_slot_box["height"] <= ctx_box["y"] + 1, (ctx_slot_box, ctx_box)
            assert "feat-ctx" in b.locator('#tbCtxSlot').inner_text()
            assert b.locator('#tbCtxSlot .ctx-pane-tabs.is-single').count() == 1
            pill_box = b.locator('#tbCtxSlot .ctx-pill').bounding_box()
            assert pill_box and pill_box["height"] <= 24, pill_box
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)
            capture(b, "110a-desktop-ctx-branch-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(100)
            b.locator('#orgs .sb-org-group', has_text="个人工作").locator('.sb-org-btn').click()
            b.wait_for_function("() => document.getElementById('ctxSideDynamic')?.innerText.includes('transcription_google_top5.csv')")
            # Larger pill Omnibox + 2x2 quick tiles + Tasks above Files
            assert b.locator('#ctxPanelSearch').bounding_box()["height"] >= 40
            assert b.locator('#ctxSecQuick .ctx-quick-grid .ctx-quick-tile').count() >= 4
            tasks_y = b.locator('#ctxSecTasks').bounding_box()["y"]
            files_y = b.locator('#ctxSecFiles').bounding_box()["y"]
            assert tasks_y < files_y, (tasks_y, files_y)
            b.locator('#ctxPanelSearch').fill("transcription_google")
            assert "transcription_google_top5.csv" in b.locator('#ctxSideDynamic .ctx-art-list').inner_text()
            b.locator('#ctxPanelSearch').fill("")
            b.wait_for_timeout(120)
            capture(b, "110-desktop-ctx-side-panel-light")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "111-desktop-ctx-side-panel-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)
            # Clicking artifact opens inline preview inside #ctxPaneFile without blocking modal
            b.locator('#ctxSideDynamic .ctx-art-main', has_text="transcription_google_top5.csv").click()
            b.locator('#ctxPaneFile .art-csv-table').wait_for()
            assert not b.locator("dialog#modal").is_visible()
            assert b.locator('#tbCtxSlot [data-ctx-tab="file"]').is_visible()
            assert b.locator("#tbCtxSlot [data-cmd='tbctxmax']").count() == 0
            assert b.locator("#appTitlebar [data-cmd='tbrightpanel']").count() == 1
            file_slot_box = b.locator('#tbCtxSlot').bounding_box()
            file_panel_box = b.locator('#contextSidePanel').bounding_box()
            assert file_slot_box and file_panel_box and abs(file_slot_box["x"] - file_panel_box["x"]) <= 2.5, (file_slot_box, file_panel_box)
            tab_wrap_box = b.locator('#tbCtxSlot .ctx-pane-tab-wrap.is-active').bounding_box()
            tab_x_box = b.locator('#tbCtxSlot [data-ctx-close-tab="file"]').bounding_box()
            assert tab_wrap_box and tab_x_box and (tab_x_box["x"] + tab_x_box["width"]) <= (tab_wrap_box["x"] + tab_wrap_box["width"] - 2), (tab_wrap_box, tab_x_box)
            assert b.evaluate("(() => { const w = document.querySelector('#tbCtxSlot .ctx-pane-tab-wrap.is-active'); return Boolean(w && w.scrollWidth <= w.clientWidth + 1); })()")
            assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(b, "110b-desktop-ctx-file-inline")
            b.locator('#tbCtxSlot [data-ctx-close-tab="file"]').click()
            b.locator('#ctxPaneHome').wait_for()
            # Typing a URL in the Omnibox opens inline browser directly on Enter
            omni_actions = []
            omni_state = {
                "available": True,
                "slots": [
                    {"slot": "antigravity", "label": "Antigravity 专属浏览器", "port": 9301, "cdp_url": "http://127.0.0.1:9301", "running": False, "mode": "stopped", "tabs": [], "active_tab_id": "", "viewport_w": 520, "viewport_h": 760},
                ],
            }
            omni_png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
            b.route("**/api/browser/slots", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(omni_state)))
            def _omni_act(r):
                p = json.loads(r.request.post_data or "{}")
                omni_actions.append(p)
                s0 = omni_state["slots"][0]
                s0["running"] = True
                s0["mode"] = "headless"
                s0["tabs"] = [{"id": "tab-omni", "title": "Example", "url": p.get("url") or "https://example.com"}]
                s0["active_tab_id"] = "tab-omni"
                r.fulfill(status=200, content_type="application/json", body=json.dumps({"slot": s0, "slots": omni_state["slots"]}))
            b.route("**/api/browser/action", _omni_act)
            b.route("**/api/browser/stream/**", lambda r: r.fulfill(status=200, content_type="image/png", body=omni_png))
            b.locator('#ctxPanelSearch').fill("example.com")
            b.locator('#ctxOmniUrlHint').wait_for()
            b.locator('#ctxPanelSearch').press("Enter")
            b.locator('#ctxPaneBrowser #apLiveStreamImg').wait_for()
            assert any(a.get("action") == "navigate" and a.get("url") == "https://example.com" for a in omni_actions), omni_actions
            b.locator('#tbBrowserSlot .ap-live-tabs-acts [data-ctx-tab="home"]').click()
            b.locator('#ctxPaneHome').wait_for()
            b.locator('#tbCtxSlot [data-ctx-close-tab="browser"]').click()
            b.unroute("**/api/browser/slots")
            b.unroute("**/api/browser/action")
            b.unroute("**/api/browser/stream/**")
            b.evaluate("document.activeElement?.blur?.()")
            b.keyboard.press("Control+Shift+B")
            b.locator('#contextSidePanel').wait_for(state="hidden")

            # Verify horizontal drag-to-resize on left sidebar, right context panel, and Office drawer with widened minimums
            def drag_handle(selector, dx):
                box = b.locator(selector).bounding_box()
                assert box, selector
                sx = box["x"] + box["width"] / 2
                sy = box["y"] + box["height"] / 2
                b.mouse.move(sx, sy)
                b.mouse.down()
                b.mouse.move(sx + dx, sy, steps=8)
                b.mouse.up()
                b.wait_for_timeout(120)

            sb0 = b.locator("#sidebar").bounding_box()["width"]
            assert sb0 >= 280, sb0
            drag_handle('[data-resize-pane="sidebar"]', 90)
            sb_wide = b.locator("#sidebar").bounding_box()["width"]
            assert sb_wide >= 375, sb_wide
            # Dragging sidebar below 10% (<144px on 1440px viewport) auto-collapses it cleanly
            drag_handle('[data-resize-pane="sidebar"]', -290)
            assert b.evaluate("document.getElementById('workspace').classList.contains('sidebar-collapsed')")
            b.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
            b.wait_for_timeout(120)
            b.locator('[data-resize-pane="sidebar"]').dblclick()
            b.wait_for_timeout(120)
            sb_reset = b.locator("#sidebar").bounding_box()["width"]
            assert 295 <= sb_reset <= 305, sb_reset

            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator('#contextSidePanel').wait_for()
            drag_handle('[data-resize-pane="sidebar"]', 56)
            drag_handle('[data-resize-pane="ctx"]', -160)
            ctx_mid = b.locator("#contextSidePanel").bounding_box()["width"]
            assert ctx_mid >= 500, ctx_mid
            assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(b, "112-desktop-resize-panes-light")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "113-desktop-resize-panes-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)
            # Dragging right panel freely past old 840px cap auto-collapses sidebar, then maximizes ctx when center <10%
            drag_handle('[data-resize-pane="ctx"]', -520)
            assert b.evaluate("document.getElementById('workspace').classList.contains('sidebar-collapsed')")
            ctx_wide = b.locator("#contextSidePanel").bounding_box()["width"]
            assert ctx_wide >= 950, ctx_wide
            drag_handle('[data-resize-pane="ctx"]', -360)
            assert b.evaluate("document.getElementById('workspace').classList.contains('ctx-maximized')")
            drag_handle('[data-resize-pane="ctx"]', 360)
            assert not b.evaluate("document.getElementById('workspace').classList.contains('ctx-maximized')")
            # Drag right to shrink right panel below 10% -> auto-collapses right panel
            drag_handle('[data-resize-pane="ctx"]', 1100)
            b.locator('#contextSidePanel').wait_for(state="hidden")
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator('#contextSidePanel').wait_for()
            b.locator('[data-resize-pane="ctx"]').dblclick()
            b.wait_for_timeout(120)
            ctx_reset = b.locator("#contextSidePanel").bounding_box()["width"]
            ctx_reset_var = b.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--ap-ctx-w').trim()")
            assert ctx_reset_var == "360px" and 352 <= ctx_reset <= 362, (ctx_reset, ctx_reset_var)
            if b.evaluate("document.getElementById('workspace').classList.contains('sidebar-collapsed')"):
                b.locator('#appTitlebar [data-cmd="togglesidebar"]').click()
                b.wait_for_timeout(100)
            b.locator('[data-resize-pane="sidebar"]').dblclick()
            b.locator('#appTitlebar [data-cmd="tbrightpanel"]').click()
            b.locator('#contextSidePanel').wait_for(state="hidden")

            b.locator('#nav [data-key="office"]').click()
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').click()
            b.locator('.office-drawer').wait_for()
            b.wait_for_timeout(180)
            drag_handle('[data-resize-pane="office"]', -360)
            off_wide = b.locator('.office-drawer').bounding_box()["width"]
            assert off_wide >= 720, off_wide
            assert b.evaluate("document.documentElement.scrollWidth <= innerWidth")
            # Drag right below 10% -> auto-collapses office drawer
            drag_handle('[data-resize-pane="office"]', 800)
            b.locator('.office-drawer').wait_for(state="detached")
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').click()
            b.locator('.office-drawer').wait_for()
            b.locator('[data-resize-pane="office"]').dblclick()
            b.wait_for_timeout(120)
            b.locator('#appTitlebar [data-cmd="tbofficedrawer"]').click()
            b.locator('.office-drawer').wait_for(state="detached")

            # Verify native macOS full-screen top-left titlebar shift & blank-titlebar double-click windowZoom
            b.evaluate("document.documentElement.classList.add('is-native-app', 'is-native-macos')")
            b.wait_for_timeout(80)
            nav_norm = b.locator('#appTitlebar .tb-nav-group').bounding_box()
            assert nav_norm and nav_norm["x"] >= 76, nav_norm
            b.evaluate("window.__apliotSetNativeFullScreen(true)")
            b.wait_for_timeout(120)
            nav_fs = b.locator('#appTitlebar .tb-nav-group').bounding_box()
            assert nav_fs and nav_fs["x"] <= 16, nav_fs
            assert not b.locator('#appTitlebar .app-traffic-lights').is_visible()
            capture(b, "114-desktop-native-fullscreen-titlebar")
            b.evaluate("window.__apliotSetNativeFullScreen(false); document.documentElement.classList.remove('is-native-app', 'is-native-macos')")

            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("native-secret"), now() + 900))
            native_page = browser.new_page(viewport={"width": 1440, "height": 900})
            native_page.set_default_timeout(7000)
            native_page.on("pageerror", lambda e: errors.append(str(e)))
            native_page.add_init_script("""
                window.__natCalls = [];
                window.__APLIOT_NATIVE_HOST__ = {
                    platform: 'macos',
                    capabilities: { windowZoom: true },
                    invoke: (action, params) => {
                        window.__natCalls.push({ action, params });
                        return Promise.resolve({ ok: true });
                    }
                };
            """)
            native_page.goto(url + "/#pair=native-secret")
            native_page.locator('#appTitlebar').wait_for()
            tb_box = native_page.locator('#appTitlebar').bounding_box()
            crumb_box = native_page.locator('#appTitlebar .tb-crumb').bounding_box()
            right_box = native_page.locator('#appTitlebar .tb-right').bounding_box()
            blank_x = (crumb_box["x"] + crumb_box["width"] + right_box["x"]) / 2
            blank_y = tb_box["y"] + tb_box["height"] / 2
            native_page.mouse.dblclick(blank_x, blank_y)
            native_page.wait_for_timeout(100)
            nat_actions = native_page.evaluate("window.__natCalls.map(x => x.action)")
            assert "windowZoom" in nat_actions, nat_actions
            native_page.close()

            # Verify sidebar auto-collapse (>5 items cap, 查看全部, auto-collapsed empty project) + delete task/thread/project
            empty_proj_dir = Path(folder) / "empty-proj-auto-collapse"
            empty_proj_dir.mkdir()
            b.evaluate("""async (rp) => {
              await api('/api/line', { name: 'EmptyProjAuto', root_path: rp });
              await refresh();
            }""", str(empty_proj_dir))
            b.locator('#orgs .sb-org-group', has_text='EmptyProjAuto').wait_for()
            assert b.locator('#orgs .sb-org-group', has_text='EmptyProjAuto').locator('.sb-org-items').count() == 0
            pers_group = b.locator('#orgs .sb-org-group', has_text='个人工作')
            if pers_group.locator('.sb-more-btn[data-more-state="expanded"]').count():
                pers_group.locator('.sb-more-btn[data-more-state="expanded"]').click()
            assert pers_group.locator('.sb-org-items .sb-tree-row').count() <= 6
            if pers_group.locator('.sb-more-btn[data-more-state="collapsed"]').count():
                pers_group.locator('.sb-more-btn[data-more-state="collapsed"]').click()
                pers_group.locator('.sb-more-btn[data-more-state="expanded"]').wait_for()
                pers_group.locator('.sb-more-btn[data-more-state="expanded"]').click()
                pers_group.locator('.sb-more-btn[data-more-state="collapsed"]').wait_for()

            # Delete an active/queued task in SampleProj without waiting for completion, then force-delete SampleProj
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator('#agentInput').wait_for()
            sample_proj_id2 = b.evaluate("data.lines.find(l => l.name === 'SampleProj').id")
            pick_option(b, 'agentLine', sample_proj_id2)
            b.locator('#agentInput').fill('待立即删除的排队任务')
            with b.expect_response(lambda res: res.url.endswith('/api/candidate/run') and res.status == 200):
                b.locator('#agentSend').click()
            b.locator('.session-workspace #officeComposerForm').wait_for(timeout=5000)
            del_row = b.locator('#orgs .sb-tree-row', has_text='待立即删除的排队任务')
            del_row.wait_for()
            del_row.hover()
            del_row.locator('[data-cmd="itemmenu"]').click()
            b.locator('#apItemMenu [data-cmd="deleteitem"]').click()
            b.locator('dialog#modal [data-cmd="deleteitemconfirm"]').wait_for()
            capture(b, "125-desktop-delete-item-confirm")
            with b.expect_response(lambda res: res.url.endswith('/api/item/delete') and res.status == 200):
                b.locator('dialog#modal [data-cmd="deleteitemconfirm"]').click()
            b.locator('dialog#modal').wait_for(state='hidden')
            b.locator('#orgs .sb-tree-row', has_text='待立即删除的排队任务').wait_for(state='detached')

            # Delete a chat thread via #appTitlebar session menu
            b.locator('#orgs .sb-tree-row', has_text='核对 SampleProj 交付规范').click()
            b.locator('#agentInput').wait_for()
            b.locator('#appTitlebar [data-cmd="sessionmenu"]').click()
            b.locator('#apSessionMenu [data-cmd="deleteitem"]').click()
            b.locator('dialog#modal [data-cmd="deleteitemconfirm"]').wait_for()
            with b.expect_response(lambda res: res.url.endswith('/api/item/delete') and res.status == 200):
                b.locator('dialog#modal [data-cmd="deleteitemconfirm"]').click()
            b.locator('dialog#modal').wait_for(state='hidden')
            b.locator('#orgs .sb-tree-row', has_text='核对 SampleProj 交付规范').wait_for(state='detached')

            # Force-delete SampleProj even with existing tasks -> external folder stays intact on disk
            sp_group = b.locator('#orgs .sb-org-group', has_text='SampleProj')
            sp_group.locator('.sb-org-head').hover()
            sp_group.locator('[data-cmd="orgmenu"]').click()
            b.locator('#apOrgMenu [data-cmd="deleteorg"]').click()
            b.locator('dialog#modal [data-cmd="deleteorgconfirm"]').wait_for()
            with b.expect_response(lambda res: res.url.endswith('/api/line/delete') and res.status == 200):
                b.locator('dialog#modal [data-cmd="deleteorgconfirm"]').click()
            b.locator('dialog#modal').wait_for(state='hidden')
            b.locator('#orgs .sb-org-group', has_text='SampleProj').wait_for(state='detached')
            assert sample_proj.exists() and (sample_proj / 'AGENTS.md').exists()

            # Verify unassigned ("不关联项目") routes to personal even with ASCII project sorting first, 2x2 dot loader, Stop buttons & /api/line/stop
            aaa_proj_dir = Path(folder) / "000-proj"
            aaa_proj_dir.mkdir()
            b.evaluate("""async (rp) => {
              await api('/api/line', { name: '000-proj', root_path: rp });
              await refresh();
            }""", str(aaa_proj_dir))
            b.locator('#orgs .sb-org-group', has_text='000-proj').wait_for()
            first_line_name = b.evaluate("data.lines[0]?.name")
            assert first_line_name == '000-proj', first_line_name

            b.locator('#nav [data-key="office"]').click()
            b.locator('[data-picker-trigger="officeOmniLine"]').wait_for()
            pick_option(b, 'officeOmniLine', '')
            assert "不关联项目" in b.locator('[data-picker-trigger="officeOmniLine"] .ap-picker-label').inner_text()
            b.locator('#officeOmniInput').fill('不关联项目办公室测试任务')
            with b.expect_response(lambda res: res.url.endswith('/api/candidate/run') and res.status == 200) as resp_omni:
                b.locator('#officeOmniSend').click()
            omni_task_id = resp_omni.value.json()['id']
            b.wait_for_function("(tid) => Boolean(data.tasks.find(x => x.id === tid))", arg=omni_task_id)
            omni_task_line = b.evaluate("(tid) => data.tasks.find(t => t.id === tid)?.line", omni_task_id)
            assert omni_task_line == 'personal', omni_task_line

            # Also verify New Session ("不关联项目") routes to personal
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator('#agentInput').wait_for()
            pick_option(b, 'agentLine', '')
            b.locator('#agentInput').fill('不关联项目新会话测试任务')
            with b.expect_response(lambda res: res.url.endswith('/api/candidate/run') and res.status == 200) as resp_sess:
                b.locator('#agentSend').click()
            sess_task_id = resp_sess.value.json()['id']
            b.wait_for_function("(tid) => Boolean(data.tasks.find(x => x.id === tid))", arg=sess_task_id)
            sess_task_line = b.evaluate("(tid) => data.tasks.find(t => t.id === tid)?.line", sess_task_id)
            assert sess_task_line == 'personal', sess_task_line

            # Force both tasks + one task in 000-proj into running state to verify 2x2 dot loader and Stop UI
            aaa_proj_id = b.evaluate("data.lines.find(l => l.name === '000-proj').id")
            with s.tx() as db:
                aaa_cid = create_candidate(db, {"line": aaa_proj_id, "title": "aaa运行中任务", "body": "测试项目停止", "flow": "brief", "agent": "codex"})
                confirm(db, [{"id": aaa_cid, "version": 1}])
                db.execute("UPDATE tasks SET status='running' WHERE id IN (?, ?, ?)", (omni_task_id, sess_task_id, aaa_cid))
            b.evaluate("refresh(true)")
            b.wait_for_function("(tid) => Boolean(document.querySelector('#orgs .sb-tree-item[data-key=\"task:' + tid + '\"] .sb-st-spin i'))", arg=omni_task_id)

            # Verify 2x2 dot matrix loader structure & center alignment
            dot_check = b.evaluate("""(tid) => {
              const item = document.querySelector('#orgs .sb-tree-item[data-key="task:' + tid + '"]');
              const spin = item?.querySelector('.sb-st-spin');
              const dots = spin ? [...spin.querySelectorAll('i')] : [];
              const cs = spin ? getComputedStyle(spin) : null;
              return {
                dotCount: dots.length,
                borderRadius: cs?.borderRadius || '',
                borderTopWidth: cs?.borderTopWidth || '',
                display: cs?.display || '',
              };
            }""", omni_task_id)
            assert dot_check["dotCount"] == 4 and dot_check["display"] == "grid", dot_check
            assert dot_check["borderRadius"] == "0px" and dot_check["borderTopWidth"] == "0px", dot_check

            # Verify Stop button in Session (#officeComposerForm) light + dark + 390px mobile
            b.locator(f'#orgs .sb-tree-item[data-key="task:{omni_task_id}"]').click()
            b.locator('#officeComposerForm.is-running-task .composer-stop-btn').wait_for()
            assert not b.locator('#officeComposerForm .composer-send-btn').is_visible()
            capture(b, "129-desktop-session-stop-light")
            b.locator('#officeComposerInput').fill('补充材料切换发送按钮')
            assert b.locator('#officeComposerForm .composer-send-btn').is_visible()
            assert b.locator('#officeComposerForm .composer-stop-btn').is_visible()
            b.locator('#officeComposerInput').fill('')
            assert not b.locator('#officeComposerForm .composer-send-btn').is_visible()
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "130-desktop-session-stop-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)

            # Mobile 390px session stop check
            a.evaluate("refresh(true)")
            a.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && t.status === 'running')", arg=omni_task_id)
            a.evaluate("(tid) => openSession('task', tid)", omni_task_id)
            a.locator('#officeComposerForm.is-running-task .composer-stop-btn').wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "133-mobile-session-stop")
            a.evaluate("page = 'mhome'; render();")

            # Verify Stop button in Office OmniDock & Briefing Bubble, plus clicking Stop -> paused (no sidebar icon)
            b.locator('#nav [data-key="office"]').click()
            b.locator('#officeOmniForm.is-running-task #officeOmniStop').wait_for()
            assert not b.locator('#officeOmniSend').is_visible()
            capture(b, "131-desktop-office-stop-light")
            b.locator('#officeOmniInput').fill('输入新指令切回发送')
            assert b.locator('#officeOmniSend').is_visible()
            assert not b.locator('#officeOmniStop').is_visible()
            b.locator('#officeOmniInput').fill('')
            b.locator('#officeOmniStop').wait_for()

            # Open briefing bubble for omni_task_id and click Stop
            b.evaluate("(tid) => { officeState.briefingTaskId = tid; officeState.selected = { kind: 'task', id: tid }; render(); }", omni_task_id)
            b.locator('#officeBriefingReplyForm.is-running-task .composer-stop-btn').wait_for()
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "132-desktop-office-briefing-stop-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)
            with b.expect_response(lambda res: res.url.endswith('/api/task/action') and res.status == 200):
                b.locator('#officeBriefingReplyForm .composer-stop-btn').click()
            b.wait_for_function("(tid) => data.tasks.find(t => t.id === tid)?.status === 'paused'", arg=omni_task_id)
            assert b.locator(f'#orgs .sb-tree-item[data-key="task:{omni_task_id}"][data-tip-tone="paused"][data-tip-status="已停止"]').count() == 1
            assert b.locator(f'#orgs .sb-tree-item[data-key="task:{omni_task_id}"] .sb-st').count() == 0
            b.locator('#officeBriefingBubble .cf-work-stream.is-paused .cf-paused-msg').wait_for()
            assert "已手动取消执行" in b.locator('#officeBriefingBubble .cf-work-stream.is-paused .cf-paused-msg').inner_text()
            assert b.locator('#officeBriefingBubble .cf-work-stream.is-paused .cf-callout-err').count() == 0
            assert b.locator('#officeBriefingBubble .cf-work-stream.is-paused .cf-work-action-hint').count() == 0
            assert b.locator('#officeBriefingBubble .cf-work-stream.is-paused .cf-paused-resume').count() == 0
            b.locator('#officeBriefingBubble [data-office-briefing="close"]').click()

            # Verify sidebar row Stop button stops sess_task_id & matches Antigravity hover polish
            sess_row = b.locator(f'#orgs .sb-tree-row:has([data-key="task:{sess_task_id}"])')
            sess_row.hover()
            b.locator('#apPreviewCard.is-card.is-open').wait_for(timeout=500)
            sb_hover_check = b.evaluate("""(tid) => {
              const row = document.querySelector('#orgs .sb-tree-row:has([data-key="task:' + tid + '"])');
              const stopBtn = row?.querySelector('.sb-row-act.is-stop');
              const ageEl = row?.querySelector('.sb-tree-age');
              const card = document.getElementById('apPreviewCard');
              const stopCs = stopBtn ? getComputedStyle(stopBtn) : null;
              const ageCs = ageEl ? getComputedStyle(ageEl) : null;
              return {
                hasStopCircle: Boolean(stopBtn?.querySelector('svg circle') && stopBtn?.querySelector('svg rect')),
                stopColor: stopCs?.color || '',
                ageDisplay: ageCs?.display || '',
                cardDots: card ? card.querySelectorAll('.ap-tip-card-ico .sb-st-spin i').length : 0,
                cardText: card?.textContent || '',
              };
            }""", sess_task_id)
            assert sb_hover_check["hasStopCircle"], sb_hover_check
            assert sb_hover_check["stopColor"] == "rgb(142, 144, 153)", sb_hover_check
            assert sb_hover_check["ageDisplay"] == "none", sb_hover_check
            assert sb_hover_check["cardDots"] == 4 and "推进中" in sb_hover_check["cardText"], sb_hover_check
            b.wait_for_timeout(160)
            capture(b, "134-desktop-sb-running-hover-light")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            sess_row.hover()
            b.locator('#apPreviewCard.is-card.is-open').wait_for(timeout=500)
            b.wait_for_timeout(160)
            capture(b, "135-desktop-sb-running-hover-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)
            sess_row.hover()
            with b.expect_response(lambda res: res.url.endswith('/api/task/action') and res.status == 200):
                sess_row.locator('.sb-row-act.is-stop').click()
            b.wait_for_function("(tid) => data.tasks.find(t => t.id === tid)?.status === 'paused'", arg=sess_task_id)

            # Verify project menu "停止进行中任务" stops aaa_cid
            aaa_group = b.locator('#orgs .sb-org-group', has_text='000-proj')
            aaa_group.locator('.sb-org-head').hover()
            aaa_group.locator('[data-cmd="orgmenu"]').click()
            b.locator('#apOrgMenu [data-cmd="stopline"]').wait_for()
            with b.expect_response(lambda res: res.url.endswith('/api/line/stop') and res.status == 200):
                b.locator('#apOrgMenu [data-cmd="stopline"]').click()
            b.wait_for_function("(tid) => data.tasks.find(t => t.id === tid)?.status === 'paused'", arg=aaa_cid)
            assert b.locator(f'#orgs .sb-tree-item[data-key="task:{aaa_cid}"][data-tip-tone="paused"][data-tip-status="已停止"]').count() == 1
            assert b.locator(f'#orgs .sb-tree-item[data-key="task:{aaa_cid}"] .sb-st').count() == 0

            # Clean up test tasks and aaa-proj
            b.evaluate("""async ([t1, t2, lid]) => {
              await api('/api/item/delete', { kind: 'task', id: t1 });
              await api('/api/item/delete', { kind: 'task', id: t2 });
              await api('/api/line/delete', { line: lid, force: true });
              await refresh();
            }""", [omni_task_id, sess_task_id, aaa_proj_id])

            # Verify side Turn-Dots Navigator (.ap-turn-rail + #apTurnDotCard) across Session, Briefing Bubble, Agent Chat & Mobile
            long_para = "\n".join([f"- 核查明细条目 {k}：接口耗时、并发排队与边界回滚已确认。" for k in range(1, 14)])
            single_tid = None
            multi_tid = None
            with s.tx() as db:
                single_cid = create_candidate(db, {
                    "line": "personal",
                    "title": "单轮基线核对任务",
                    "body": "只做一轮核对，不应该显示侧边 dots",
                    "flow": "brief",
                    "agent": "deepseek",
                    "reviewer": "deepseek",
                })
                confirm(db, [{"id": single_cid, "version": 1}])
                single_tid = single_cid
                db.execute("UPDATE tasks SET priority=99 WHERE id=?", (single_tid,))
                j_s0 = claim(db, {"deepseek"})
                finish(db, j_s0, {"output": "**核心结论**：单轮完成，无须显示侧边圆点。"})
                j_s1 = claim(db, {"deepseek"})
                finish(db, j_s1, {"pass": True, "output": "单轮通过。"})
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (single_tid,))

            b.evaluate("refresh(true)")
            b.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && t.status === 'done')", arg=single_tid)
            b.evaluate("(tid) => openSession('task', tid)", single_tid)
            b.locator(".session-workspace .session-stream").wait_for()
            assert b.locator(".session-workspace .ap-turn-rail").count() == 0

            round_prompts = [
                "1. 先帮我排查首页输入框宽度不一致问题，并把核心结论卡片挪到下方确认下边距。",
                "2. 那些跟随消息的按钮怎么空那么多，顺便核对一下暗色模式与移动端是否对齐？",
                "3. 侧边工具栏 hover 提示会偶发闪动，把 show delay 和防抖阈值也一起调顺。",
                "4. 最后跑一遍语法、单测、E2E 与真图复核，把结果写进产品工程记录。",
            ]
            with s.tx() as db:
                multi_cid = create_candidate(db, {
                    "line": "personal",
                    "title": "多轮问题路由验收任务",
                    "body": round_prompts[0],
                    "flow": "brief",
                    "agent": "deepseek",
                    "reviewer": "deepseek",
                })
                confirm(db, [{"id": multi_cid, "version": 1}])
                multi_tid = multi_cid
            for r_i, r_prompt in enumerate(round_prompts):
                if r_i > 0:
                    with s.tx() as db:
                        continue_task(db, multi_tid, {"prompt": r_prompt, "agent": "deepseek", "exec_mode": "full"})
                with s.tx() as db:
                    db.execute("UPDATE tasks SET priority=99 WHERE id=?", (multi_tid,))
                    j0 = claim(db, {"deepseek"})
                    assert j0 and j0["id"] == multi_tid
                    finish(db, j0, {"output": f"**核心结论**：第 {r_i + 1} 轮已完成排查与修改。\n{long_para}"})
                    j1 = claim(db, {"deepseek"})
                    assert j1 and j1["id"] == multi_tid
                    finish(db, j1, {"pass": True, "output": f"第 {r_i + 1} 轮验收通过。"})
                    db.execute("UPDATE tasks SET priority=1 WHERE id=?", (multi_tid,))

            # 1) Task Session multi-turn rail (light + dark + click routing + scroll-spy + alignment)
            b.evaluate("refresh(true)")
            b.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && t.status === 'done' && Number(t.turns_count || 1) >= 4)", arg=multi_tid)
            b.evaluate("(tid) => openSession('task', tid)", multi_tid)
            b.locator(".session-workspace .ap-turn-rail").wait_for()
            b.wait_for_function("() => document.querySelectorAll('.session-workspace .ap-turn-rail .ap-turn-dot').length === 4")
            b.wait_for_function("() => { const sc = document.getElementById('sessionScroll'); return sc && sc.scrollHeight > sc.clientHeight + 80; }")
            ses_geo = b.evaluate("""() => {
              const rail = document.querySelector('.session-workspace .ap-turn-rail')?.getBoundingClientRect();
              const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#sessionFollowupForm.session-composer-box')?.getBoundingClientRect();
              const nativeVisible = [...document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)')].filter(s => s.offsetParent !== null).length;
              return rail && st && comp ? {
                railRight: rail.right, streamLeft: st.left,
                leftDiff: Math.abs(st.left - comp.left), rightDiff: Math.abs(st.right - comp.right),
                nativeVisible
              } : null;
            }""")
            assert ses_geo and ses_geo["nativeVisible"] == 0, ses_geo
            assert ses_geo["leftDiff"] <= 1.5 and ses_geo["rightDiff"] <= 1.5, ses_geo
            assert ses_geo["railRight"] <= ses_geo["streamLeft"], ses_geo

            dot0_idle = b.evaluate("""() => {
              const trk = document.querySelector('.session-workspace .ap-turn-rail-track');
              const cs = trk ? getComputedStyle(trk) : null;
              const pip = document.querySelectorAll('.session-workspace .ap-turn-dot .ap-turn-dot-pip')[0];
              return cs && pip ? {
                borderTop: cs.borderTopWidth,
                bg: cs.backgroundColor,
                shadow: cs.boxShadow,
                idleW: pip.getBoundingClientRect().width,
              } : null;
            }""")
            assert dot0_idle and dot0_idle["borderTop"] == "0px" and dot0_idle["bg"] == "rgba(0, 0, 0, 0)" and dot0_idle["shadow"] == "none", dot0_idle

            b.locator('.session-workspace .ap-turn-dot').nth(0).hover()
            b.locator('#apTurnDotCard.is-open').wait_for(state="visible")
            b.wait_for_timeout(190)
            dot0_hovered = b.evaluate("() => document.querySelectorAll('.session-workspace .ap-turn-dot .ap-turn-dot-pip')[0].getBoundingClientRect().width")
            assert dot0_hovered > dot0_idle["idleW"] * 1.45, (dot0_idle, dot0_hovered)
            card_text_1 = b.locator('#apTurnDotCard').inner_text()
            assert "输入框宽度不一致" in card_text_1 and "1 / 4" in card_text_1, card_text_1
            card_pos = b.evaluate("""() => {
              const rail = document.querySelector('.session-workspace .ap-turn-rail').getBoundingClientRect();
              const card = document.getElementById('apTurnDotCard').getBoundingClientRect();
              return { cardLeft: card.left, railRight: rail.right, cardRight: card.right, winW: window.innerWidth };
            }""")
            assert card_pos["cardLeft"] >= card_pos["railRight"] - 1 and card_pos["cardRight"] <= card_pos["winW"], card_pos
            b.wait_for_timeout(160)
            capture(b, "134-desktop-session-turn-dots-light")

            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)
            b.locator('.session-workspace .ap-turn-dot').nth(1).hover()
            b.locator('#apTurnDotCard.is-open').wait_for(state="visible")
            assert "2 / 4" in b.locator('#apTurnDotCard').inner_text()
            b.wait_for_timeout(160)
            capture(b, "135-desktop-session-turn-dots-dark")
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)

            b.evaluate("document.getElementById('sessionScroll').scrollTop = document.getElementById('sessionScroll').scrollHeight")
            b.wait_for_timeout(160)
            b.locator('.session-workspace .ap-turn-dot').nth(0).click()
            b.wait_for_function("""() => {
              const sc = document.getElementById('sessionScroll');
              const a1 = sc?.querySelector('[data-turn-anchor="ses-r-1"]');
              if (!sc || !a1) return false;
              const diff = Math.abs(a1.getBoundingClientRect().top - sc.getBoundingClientRect().top - 18);
              return diff <= 24 && document.querySelectorAll('.session-workspace .ap-turn-dot')[0]?.classList.contains('is-active');
            }""")
            b.locator('.session-workspace .ap-turn-dot').nth(3).click()
            b.wait_for_function("""() => {
              const sc = document.getElementById('sessionScroll');
              const a4 = sc?.querySelector('[data-turn-anchor="ses-r-4"]');
              if (!sc || !a4) return false;
              const sr = sc.getBoundingClientRect();
              const ar = a4.getBoundingClientRect();
              return ar.top >= sr.top - 10 && ar.top <= sr.bottom - 40 && document.querySelectorAll('.session-workspace .ap-turn-dot')[3]?.classList.contains('is-active');
            }""")

            # 2) Mobile 390px multi-turn session rail (zero horizontal overflow + tap to jump)
            a.evaluate("refresh(true)")
            a.wait_for_function("(tid) => data.tasks.some(t => t.id === tid && Number(t.turns_count || 1) >= 4)", arg=multi_tid)
            a.evaluate("(tid) => openSession('task', tid)", multi_tid)
            a.locator(".session-workspace .ap-turn-rail").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            a.evaluate("document.getElementById('sessionScroll').scrollTop = document.getElementById('sessionScroll').scrollHeight")
            a.wait_for_timeout(120)
            a.locator('.session-workspace .ap-turn-dot').nth(0).click()
            a.wait_for_function("""() => {
              const sc = document.getElementById('sessionScroll');
              const a1 = sc?.querySelector('[data-turn-anchor="ses-r-1"]');
              return sc && a1 && Math.abs(a1.getBoundingClientRect().top - sc.getBoundingClientRect().top - 18) <= 28;
            }""")
            capture(a, "136-mobile-session-turn-dots")
            a.evaluate("page = 'mhome'; render();")

            # 3) Office Briefing Bubble multi-turn rail (#officeBriefingBubble)
            b.locator('#nav [data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            b.evaluate("(tid) => { officeState.briefingTaskId = tid; officeState.selected = { kind: 'task', id: tid }; render(); }", multi_tid)
            b.locator("#officeBriefingBubble .ap-turn-rail").wait_for()
            b.wait_for_function("() => document.querySelectorAll('#officeBriefingBubble .ap-turn-rail .ap-turn-dot').length === 4")
            br_geo = b.evaluate("""() => {
              const rail = document.querySelector('#officeBriefingBubble .ap-turn-rail')?.getBoundingClientRect();
              const st = document.querySelector('#officeBriefingBubble .cf-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#officeBriefingBubble .briefing-composer-card')?.getBoundingClientRect();
              return rail && st && comp ? {
                railRight: rail.right, streamLeft: st.left,
                leftDiff: Math.abs(st.left - comp.left), rightDiff: Math.abs(st.right - comp.right)
              } : null;
            }""")
            assert br_geo and br_geo["leftDiff"] <= 1.5 and br_geo["rightDiff"] <= 1.5, br_geo
            assert br_geo["railRight"] <= br_geo["streamLeft"] + 1, br_geo
            b.locator('#officeBriefingBubble .ap-turn-dot').nth(1).hover()
            b.locator('#apTurnDotCard.is-open').wait_for(state="visible")
            br_card_txt = b.locator('#apTurnDotCard').inner_text()
            assert "跟随消息的按钮" in br_card_txt and "2 / 4" in br_card_txt, br_card_txt
            b.wait_for_timeout(160)
            capture(b, "137-desktop-briefing-turn-dots")
            b.locator('#officeBriefingBubble .ap-turn-dot').nth(0).click()
            b.wait_for_function("""() => {
              const bd = document.querySelector('#officeBriefingBubble .briefing-body');
              const a1 = bd?.querySelector('[data-turn-anchor="br-r-1"]');
              return bd && a1 && Math.abs(a1.getBoundingClientRect().top - bd.getBoundingClientRect().top - 18) <= 28 && document.querySelectorAll('#officeBriefingBubble .ap-turn-dot')[0]?.classList.contains('is-active');
            }""")
            b.locator('#officeBriefingBubble [data-office-briefing="close"]').click()
            b.locator('#officeBriefingBubble').wait_for(state="detached")

            # 4) Agent Chat multi-turn rail (3 user messages)
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            pick_option(b, "agentExecAgent", "chat")
            chat_questions = [
                "第一问：梳理工作台当前未交付任务的阻塞原因。",
                "第二问：对比最近两轮产物里的校验哈希差异。",
                "第三问：总结本周可一键归档的候选事项清单。",
            ]
            for q_text in chat_questions:
                b.locator("#agentInput").fill(q_text)
                with b.expect_response(lambda res: res.url.endswith("/api/agent/chat") and res.status == 200):
                    b.locator("#agentSend").click()
                b.locator(".msg-bubble-user", has_text=q_text).wait_for()
            b.locator(".agent-stage .ap-turn-rail").wait_for()
            b.wait_for_function("() => document.querySelectorAll('.agent-stage .ap-turn-rail .ap-turn-dot').length === 3")
            b.locator('.agent-stage .ap-turn-dot').nth(0).hover()
            b.locator('#apTurnDotCard.is-open').wait_for(state="visible")
            ag_card_txt = b.locator('#apTurnDotCard').inner_text()
            assert "第一问" in ag_card_txt and "1 / 3" in ag_card_txt, ag_card_txt
            b.wait_for_timeout(160)
            capture(b, "138-desktop-agent-turn-dots")
            b.locator('.agent-stage .ap-turn-dot').nth(0).click()
            b.wait_for_function("() => document.querySelectorAll('.agent-stage .ap-turn-dot')[0]?.classList.contains('is-active')")

            # Clean up turn-dots verification tasks and chat thread
            b.evaluate("""async ([t1, t2]) => {
              const tid = activeThread?.id || '';
              if (t1) await api('/api/item/delete', { kind: 'task', id: t1 });
              if (t2) await api('/api/item/delete', { kind: 'task', id: t2 });
              if (tid) await api('/api/item/delete', { kind: 'thread', id: tid });
              await refresh();
            }""", [single_tid, multi_tid])

            # Verify 3-module left sidebar: #sbPinned stays hidden when empty, appears when items/projects are pinned
            assert b.locator('#sbPinned .sb-sec-toggle').count() == 0 and not b.locator('#sbPinned').is_visible()
            b.locator('#orgs .sb-sec-toggle', has_text='项目').wait_for()
            b.locator('#sbThreads .sb-sec-toggle', has_text='最近').wait_for()
            sb_hdr_geo = b.evaluate("""() => {
              const newchat = document.querySelector('.sb-newchat');
              const orgs = document.querySelector('#orgs');
              const orgsLabel = orgs?.querySelector('.sb-section-label');
              const orgsToggle = orgs?.querySelector('.sb-sec-toggle');
              const recLabel = document.querySelector('#sbThreads .sb-section-label');
              const recToggle = document.querySelector('#sbThreads .sb-sec-toggle');
              return {
                orgsFont: orgsToggle ? parseFloat(getComputedStyle(orgsToggle).fontSize) : 0,
                recFont: recToggle ? parseFloat(getComputedStyle(recToggle).fontSize) : 0,
                topGap: orgsLabel && newchat ? orgsLabel.getBoundingClientRect().top - newchat.getBoundingClientRect().bottom : 0,
                secGap: recLabel && orgs ? recLabel.getBoundingClientRect().top - orgs.getBoundingClientRect().bottom : 0,
              };
            }""")
            assert sb_hdr_geo["orgsFont"] >= 15.5 and sb_hdr_geo["recFont"] >= 15.5, sb_hdr_geo
            assert sb_hdr_geo["topGap"] >= 18 and sb_hdr_geo["secGap"] >= 22, sb_hdr_geo
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "120-desktop-sidebar-headers-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)

            # Create a fresh chat thread so we have both a project, a task, and a thread to pin
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator('#agentInput').wait_for()
            pick_option(b, "agentExecAgent", "chat")
            b.locator('#agentInput').fill("置顶会话验证：梳理本周优先交付清单")
            with b.expect_response(lambda res: res.url.endswith('/api/agent/chat') and res.status == 200):
                b.locator('#agentSend').click()
            b.locator('.msg-bubble-user', has_text="置顶会话验证").wait_for()
            pin_thread_id = b.evaluate("activeThread.id")
            pin_thread_title = b.evaluate("activeThread.title")

            # 1) Pin a project ("个人工作") via orgmenu -> moves from #orgs to #sbPinned .sb-pin-projects without duplication
            pers_head = b.locator('#orgs .sb-org-head', has_text="个人工作")
            pers_head.hover()
            pers_head.locator('[data-cmd="orgmenu"]').click()
            b.locator('#apOrgMenu [data-cmd="togglepin"]').wait_for()
            with b.expect_response(lambda res: res.url.endswith('/api/pin') and res.status == 200):
                b.locator('#apOrgMenu [data-cmd="togglepin"]').click()
            b.locator('#sbPinned .sb-pin-projects .sb-org-group', has_text="个人工作").wait_for()
            assert b.locator('#orgs .sb-org-group', has_text="个人工作").count() == 0

            # 2) Pin a task inside pinned project via itemmenu -> appears in #sbPinned .sb-pin-items
            if b.locator('#sbPinned .sb-pin-projects .sb-more-btn[data-more-state="collapsed"]').count():
                b.locator('#sbPinned .sb-pin-projects .sb-more-btn[data-more-state="collapsed"]').first.click()
            pin_task_row = b.locator('#sbPinned .sb-pin-projects .sb-tree-row', has_text="成都今日天气与出行建议")
            pin_task_row.hover()
            pin_task_row.locator('[data-cmd="itemmenu"]').click()
            b.locator('#apItemMenu [data-cmd="togglepin"]').wait_for()
            with b.expect_response(lambda res: res.url.endswith('/api/pin') and res.status == 200):
                b.locator('#apItemMenu [data-cmd="togglepin"]').click()
            b.locator('#sbPinned .sb-pin-items .sb-tree-row', has_text="成都今日天气与出行建议").wait_for()

            # 3) Pin the standalone chat thread from #sbThreads (Recents) via itemmenu -> appears in #sbPinned .sb-pin-items
            rec_thread_row = b.locator(f'#sbThreads .sb-nav .sb-tree-row:has([data-key="{pin_thread_id}"])')
            rec_thread_row.wait_for()
            rec_thread_row.hover()
            rec_thread_row.locator('[data-cmd="itemmenu"]').click()
            with b.expect_response(lambda res: res.url.endswith('/api/pin') and res.status == 200):
                b.locator('#apItemMenu [data-cmd="togglepin"]').click()
            b.locator('#sbPinned .sb-pin-items .sb-tree-row', has_text=pin_thread_title).wait_for()

            # Verify pinned sessions render strictly above pinned projects (visual disambiguation)
            pin_geo = b.evaluate("""() => {
              const items = document.querySelector('#sbPinned .sb-pin-items')?.getBoundingClientRect();
              const projs = document.querySelector('#sbPinned .sb-pin-projects')?.getBoundingClientRect();
              return items && projs ? { itemsBottom: items.bottom, projsTop: projs.top } : null;
            }""")
            assert pin_geo and pin_geo["itemsBottom"] <= pin_geo["projsTop"] + 1, pin_geo

            # Reload page and verify all 3 pinned entries persist in #sbPinned
            b.reload()
            b.locator('#sbPinned .sb-pin-items .sb-tree-row', has_text=pin_thread_title).wait_for()
            b.locator('#sbPinned .sb-pin-items .sb-tree-row', has_text="成都今日天气与出行建议").wait_for()
            b.locator('#sbPinned .sb-pin-projects .sb-org-group', has_text="个人工作").wait_for()
            assert b.locator('#orgs .sb-org-group', has_text="个人工作").count() == 0

            # Verify alignment across all 3 sidebar modules
            three_mod_align = b.evaluate("""() => {
              const rows = [...document.querySelectorAll('#sbPinned .sb-tree-item, #orgs .sb-tree-item, #sbThreads .sb-nav .sb-tree-item')];
              const titleLefts = [];
              for (const r of rows) {
                const t = r.querySelector('.sb-tree-title')?.getBoundingClientRect();
                if (t && t.width) titleLefts.push(t.left);
              }
              const spread = titleLefts.length ? Math.max(...titleLefts) - Math.min(...titleLefts) : 999;
              return { count: titleLefts.length, spread };
            }""")
            assert three_mod_align["count"] >= 4 and three_mod_align["spread"] <= 1.0, three_mod_align
            pin_hdr_geo = b.evaluate("""() => {
              const pin = document.querySelector('#sbPinned');
              const pinToggle = pin?.querySelector('.sb-sec-toggle');
              const orgsLabel = document.querySelector('#orgs .sb-section-label');
              return {
                pinFont: pinToggle ? parseFloat(getComputedStyle(pinToggle).fontSize) : 0,
                pinToOrgsGap: orgsLabel && pin ? orgsLabel.getBoundingClientRect().top - pin.getBoundingClientRect().bottom : 0,
              };
            }""")
            assert pin_hdr_geo["pinFont"] >= 15.5 and pin_hdr_geo["pinToOrgsGap"] >= 22, pin_hdr_geo

            # Capture desktop light & dark 3-module screenshots
            capture(b, "121-desktop-sidebar-3mod-light")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(160)
            capture(b, "122-desktop-sidebar-3mod-dark")
            b.locator('#themeToggle').click()
            b.wait_for_timeout(120)

            # Mobile drawer: verify 置顶 & 最近 sections render cleanly
            a.evaluate("refresh(true)")
            a.wait_for_function("() => (data.lines || []).some(l => Number(l.pinned_at || 0) > 0)")
            a.locator('[data-cmd="mopendrawer"]:visible').first.click()
            a.locator('.mc-drawer-panel').wait_for(state="visible")
            a.locator('.mc-drawer-pinned .mc-drawer-pin-row', has_text="个人工作").wait_for()
            a.locator('.mc-drawer-recents .mc-drawer-recent-row').first.wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            mc_hdr_geo = a.evaluate("""() => {
              const lbl = document.querySelector('.mc-drawer-sec-label');
              const cs = lbl ? getComputedStyle(lbl) : null;
              return cs ? { font: parseFloat(cs.fontSize), padTop: parseFloat(cs.paddingTop) } : null;
            }""")
            assert mc_hdr_geo and mc_hdr_geo["font"] >= 13 and mc_hdr_geo["padTop"] >= 10, mc_hdr_geo
            capture(a, "123-mobile-drawer-pinned")
            a.locator('.mc-drawer-backdrop[data-cmd="mclosedrawer"]').click(position={"x": 350, "y": 420})

            # Test collapsible section toggle and unpin cleanup
            b.locator('#sbPinned [data-cmd="togglesbsec"]').click()
            assert b.locator('#sbPinned .sb-pin-body').count() == 0
            b.locator('#sbPinned [data-cmd="togglesbsec"]').click()
            b.locator('#sbPinned .sb-pin-body').wait_for()

            # Quick unpin on pinned thread + pinned task, and menu unpin on pinned project
            for r_txt in (pin_thread_title, "成都今日天气与出行建议"):
                row = b.locator('#sbPinned .sb-pin-items .sb-tree-row', has_text=r_txt)
                row.hover()
                with b.expect_response(lambda res: res.url.endswith('/api/pin') and res.status == 200):
                    row.locator('.sb-row-act.is-unpin').click()
            assert b.locator('#sbPinned .sb-pin-items').count() == 0

            pin_proj_head = b.locator('#sbPinned .sb-pin-projects .sb-org-head', has_text="个人工作")
            pin_proj_head.hover()
            pin_proj_head.locator('[data-cmd="orgmenu"]').click()
            with b.expect_response(lambda res: res.url.endswith('/api/pin') and res.status == 200):
                b.locator('#apOrgMenu [data-cmd="togglepin"]').click()
            b.locator('#orgs .sb-org-group', has_text="个人工作").wait_for()
            assert b.locator('#sbPinned .sb-sec-toggle').count() == 0 and not b.locator('#sbPinned').is_visible()

            b.evaluate("""async (tid) => {
              if (tid) await api('/api/item/delete', { kind: 'thread', id: tid });
              await refresh();
            }""", pin_thread_id)

            # Model regular params (Effort / Speed / Context / Model): Settings + Desktop Popover + Office Dock + Mobile 390px
            click(b, "接入与设置")
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            b.locator("#settingsModalRoot #set-sec-ai .lw-agent-params-row").first.wait_for()
            assert b.evaluate("document.querySelectorAll('select:not(.select-pill.is-custom-picker > select)').length") == 0
            capture(b, "124-desktop-settings-model-params")
            b.locator('#settingsModalRoot .set-nav-item[data-cmd="settingsjump"][data-key="set-sec-models"]').click()
            b.locator("#settingsModalRoot #set-sec-models [data-picker-trigger='standaloneEffort']").wait_for()
            b.locator("#settingsModalRoot #set-sec-models [data-picker-trigger='standaloneContext']").wait_for()
            b.locator('#settingsModalRoot .set-modal-close').click()
            b.locator('#settingsModalRoot').wait_for(state="hidden")

            # New Session unified 3-mode cascading popover (light & dark) + task model_params persistence
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator("#agentInput").wait_for()
            chosen_ag = b.evaluate("""() => {
              const sel = document.querySelector('#agentForm select[name="agent"]');
              const vals = [...(sel?.options || [])].map(o => o.value).filter(v => v && v !== 'chat');
              return vals.includes('codex') ? 'codex' : (vals.includes('claude') ? 'claude' : (vals[0] || 'auto'));
            }""")
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop_cas = b.locator("#apPopover.is-exec-cascade")
            pop_cas.wait_for(state="visible")
            pop_cas.locator(f'.ap-cascade-l1-opt[data-value="{chosen_ag}"]').hover()
            pop_cas.locator(".ap-cascade-panel.is-level-2.is-fused-panel").wait_for(state="visible")
            pop_cas.locator('.ap-effort-stop[data-cascade-l3-effort="high"]').click()
            b.keyboard.press("Escape")
            pop_cas.wait_for(state="detached")
            assert "高" in b.locator('[data-picker-trigger="agentExecAgent"] .ap-picker-label').inner_text()
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop_cas.wait_for(state="visible")
            pop_cas.locator(f'.ap-cascade-l1-opt[data-value="{chosen_ag}"]').hover()
            pop_cas.locator(".ap-cascade-panel.is-level-2.is-fused-panel").wait_for(state="visible")
            pop_cas.locator(".ap-effort-dock").wait_for(state="visible")
            capture(b, "125-desktop-agent-model-params-light")
            b.keyboard.press("Escape")
            pop_cas.wait_for(state="detached")

            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            pop_cas_dark = b.locator("#apPopover.is-exec-cascade.is-dark")
            pop_cas_dark.wait_for(state="visible")
            pop_cas_dark.locator(f'.ap-cascade-l1-opt[data-value="{chosen_ag}"]').hover()
            pop_cas_dark.locator(".ap-cascade-panel.is-level-2.is-fused-panel").wait_for(state="visible")
            pop_cas_dark.locator(".ap-effort-dock").wait_for(state="visible")
            capture(b, "126-desktop-agent-model-params-dark")
            b.keyboard.press("Escape")
            pop_cas_dark.wait_for(state="detached")
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)

            b.locator("#agentInput").fill("验证会话模型参数持久化")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200) as mp_run_res:
                b.locator("#agentSend").click()
            mp_tid = mp_run_res.value.json()["id"]
            b.wait_for_function("""(tid) => {
              const t = (data.tasks || []).find(x => x.id === tid);
              return Boolean(t && t.model_params && t.model_params.effort === 'high');
            }""", arg=mp_tid)
            b.evaluate("""async (tid) => {
              await api('/api/item/delete', { kind: 'task', id: tid });
              await refresh();
            }""", mp_tid)

            # Office Omni Dock height <= 42px + cascade popover opens cleanly
            b.locator('#nav [data-key="office"]').click()
            b.locator("#officeOmniDock .omni-bar").wait_for()
            omni_bar_mp_box = b.locator("#officeOmniDock .omni-bar").bounding_box()
            assert omni_bar_mp_box and omni_bar_mp_box["height"] <= 42.5, omni_bar_mp_box
            b.locator('[data-picker-trigger="officeOmniAgent"]').click()
            pop_cas.locator(".ap-cascade-panel.is-level-1").wait_for(state="visible")
            pop_mp_box = pop_cas.locator(".ap-cascade-panel.is-level-1").bounding_box()
            vp_w = b.evaluate("window.innerWidth")
            assert pop_mp_box and pop_mp_box["x"] >= 0 and (pop_mp_box["x"] + pop_mp_box["width"]) <= vp_w, pop_mp_box
            b.keyboard.press("Escape")
            pop_cas.wait_for(state="detached")

            # Mobile 390px compose modal cascade popover fit
            a.locator('[data-cmd="mopencompose"]:visible').first.click()
            a.locator('[data-picker-trigger="mcCtxAgent"]').wait_for(state="visible")
            a.locator('[data-picker-trigger="mcCtxAgent"]').click()
            mpop_cas = a.locator("#apPopover.is-exec-cascade.is-mobile-drill")
            mpop_cas.wait_for(state="visible")
            mob_mp_box = mpop_cas.bounding_box()
            assert mob_mp_box and mob_mp_box["x"] >= 0 and (mob_mp_box["x"] + mob_mp_box["width"]) <= 390.5, mob_mp_box
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "127-mobile-model-params")
            a.keyboard.press("Escape")
            mpop_cas.wait_for(state="detached")
            a.locator('.mc-compose-head [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()

            # Long core-conclusion (>180 chars) + 5-column table layout across Briefing, Desktop Session (dark & light), and Mobile
            tbl_tid = b.evaluate("""async () => {
              const res = await api('/api/candidate/run', {
                line: 'personal',
                title: 'Google video translator 前两页产品清单',
                body: '整理 video translator 前两页产品与链接',
                flow: 'brief',
                criteria: '结论完整且表格清晰',
                agent: 'codex',
                reviewer: 'codex',
                exec_mode: 'full',
                request_id: crypto.randomUUID(),
              });
              return res.id;
            }""")
            long_table_md = (
                "**核心结论**：2026-11-30 00:43–00:44 EST 实测 Google 搜索 video translator 前两页共返回 19 条自然结果（0 条 Sponsored 广告），其中第 1 页 9 条、第 2 页 10 条；去重后为 18 个唯一页面/域名（Vidnoz AI 跨页重复），按品类可分为 AI 视频配音/唇形同步（HeyGen、Elai、VMEG）与在线字幕/音轨翻译（HappyScribe、Clideo），完整表已存 `video_translator_google_top2.csv`（结束标记验证）。\n\n"
                "### 前两页产品全量清单\n\n"
                "| 页/位次 | 产品名称 | 展示域名与路径 (`<cite>`) | 类型 | 核心定位（据页面摘要/评分） |\n"
                "|---|---|---|---|---|\n"
                "| P1-#1 | HeyGen | `www.heygen.com` > translate | 自然结果 | 175+ 语言与方言 AI 视频翻译与配音，无需配音演员 |\n"
                "| P1-#2 | HappyScribe | `www.happyscribe.com` > Transcription | 自然结果 | 80+ 语言视频翻译与转写，支持 MP4/MOV/YouTube 链接（4.6/1,426 · Free） |\n"
                "| P1-#3 | AI Video Translator | `aivideotranslator.ai` | 自然结果 | 30+ 语言免费在线翻译，提供可编辑字幕与可选 AI 配音导出 |\n"
                "| P1-#4 | Clideo | `clideo.com` > video-translator | 自然结果 | 一站式在线视频字幕创建、编辑、翻译与 AI 配音 |\n"
            )
            with s.tx() as db:
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (tbl_tid,))
                jt0 = claim(db, {"codex", "antigravity", "deepseek", "local"})
                assert jt0 and jt0["id"] == tbl_tid
                finish(db, jt0, {"output": long_table_md})
                jt1 = claim(db, {"codex", "antigravity", "deepseek", "local"})
                assert jt1 and jt1["id"] == tbl_tid
                finish(db, jt1, {"pass": True, "output": "表格与长结论完整核验通过。"})
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (tbl_tid,))

            b.evaluate("async (tid) => { await refresh(); await openOfficeBriefing(tid); }", tbl_tid)
            b.locator("#officeBriefingBubble .cf-lead").wait_for()
            b.locator("#officeBriefingBubble .doc-table").wait_for()
            br_metrics = b.evaluate("""() => {
              const lineCount = el => {
                if (!el) return 0;
                const r = document.createRange();
                r.selectNodeContents(el);
                return r.getClientRects().length;
              };
              const lead = document.querySelector('#officeBriefingBubble .cf-lead')?.innerText || '';
              const th1El = document.querySelector('#officeBriefingBubble .doc-table thead th:nth-child(1)');
              const td1El = document.querySelector('#officeBriefingBubble .doc-table tbody tr:first-child td:nth-child(1)');
              const td4El = document.querySelector('#officeBriefingBubble .doc-table tbody tr:first-child td:nth-child(4)');
              const link = document.querySelector('#officeBriefingBubble .doc-table tbody tr:nth-child(2) .md-code-link')?.getBoundingClientRect();
              return {
                lead,
                th1: { ...th1El?.getBoundingClientRect().toJSON(), lines: lineCount(th1El) },
                td1: { ...td1El?.getBoundingClientRect().toJSON(), lines: lineCount(td1El) },
                td4: { ...td4El?.getBoundingClientRect().toJSON(), lines: lineCount(td4El) },
                link,
              };
            }""")
            assert "结束标记验证" in br_metrics["lead"] and "video_translator_google_top2.csv" in br_metrics["lead"], br_metrics
            assert not br_metrics["lead"].endswith("…"), br_metrics["lead"]
            assert br_metrics["th1"]["lines"] == 1 and br_metrics["th1"]["width"] >= 56, br_metrics
            assert br_metrics["td1"]["lines"] == 1 and br_metrics["td1"]["width"] >= 56, br_metrics
            assert br_metrics["td4"]["lines"] == 1 and br_metrics["td4"]["width"] >= 68, br_metrics
            assert br_metrics["link"]["height"] <= 34, br_metrics
            capture(b, "128-desktop-briefing-table-long-headline")

            # Expand to Full Session View -> check Dark & Light skin table layout + full conclusion + alignment
            b.locator('#officeBriefingBubble [data-cmd="session"]').click()
            b.locator(".session-workspace .theater-conclusion").wait_for()
            b.locator(".session-workspace .theater-msg.is-delivery .doc-table").wait_for()
            for skin_name, cap_name in [("dark", "129-desktop-session-table-dark"), ("light", "130-desktop-session-table-light")]:
                cur_dark = b.evaluate("document.documentElement.getAttribute('data-theme') === 'dark'")
                if (skin_name == "dark") != cur_dark:
                    b.locator("#themeToggle").click()
                    b.wait_for_timeout(120)
                ses_metrics = b.evaluate("""() => {
                  const lineCount = el => {
                    if (!el) return 0;
                    const r = document.createRange();
                    r.selectNodeContents(el);
                    return r.getClientRects().length;
                  };
                  const conc = document.querySelector('.session-workspace .theater-conclusion .conc-body')?.innerText || '';
                  const th1El = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table thead th:nth-child(1)');
                  const td1El = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table tbody tr:first-child td:nth-child(1)');
                  const td4El = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table tbody tr:first-child td:nth-child(4)');
                  const link = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table tbody tr:nth-child(2) .md-code-link')?.getBoundingClientRect();
                  const stream = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
                  const comp = document.querySelector('.session-workspace .session-composer-box')?.getBoundingClientRect();
                  return {
                    conc,
                    th1: { ...th1El?.getBoundingClientRect().toJSON(), lines: lineCount(th1El) },
                    td1: { ...td1El?.getBoundingClientRect().toJSON(), lines: lineCount(td1El) },
                    td4: { ...td4El?.getBoundingClientRect().toJSON(), lines: lineCount(td4El) },
                    link,
                    stream,
                    comp,
                  };
                }""")
                assert "结束标记验证" in ses_metrics["conc"] and "video_translator_google_top2.csv" in ses_metrics["conc"], ses_metrics
                assert not ses_metrics["conc"].endswith("…"), ses_metrics["conc"]
                assert ses_metrics["th1"]["lines"] == 1 and ses_metrics["th1"]["width"] >= 56, ses_metrics
                assert ses_metrics["td1"]["lines"] == 1 and ses_metrics["td1"]["width"] >= 56, ses_metrics
                assert ses_metrics["td4"]["lines"] == 1 and ses_metrics["td4"]["width"] >= 68, ses_metrics
                assert ses_metrics["link"]["height"] <= 34, ses_metrics
                assert abs(ses_metrics["stream"]["left"] - ses_metrics["comp"]["left"]) <= 1.5, ses_metrics
                assert abs(ses_metrics["stream"]["right"] - ses_metrics["comp"]["right"]) <= 1.5, ses_metrics
                capture(b, cap_name)

            # Mobile 390px Session View table check (zero vertical 1-char stacking + horizontal scroll container)
            a.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", tbl_tid)
            a.locator(".session-workspace .theater-msg.is-delivery .doc-table").wait_for()
            mob_tbl = a.evaluate("""() => {
              const lineCount = el => {
                if (!el) return 0;
                const r = document.createRange();
                r.selectNodeContents(el);
                return r.getClientRects().length;
              };
              const conc = document.querySelector('.session-workspace .theater-conclusion .conc-body')?.innerText || '';
              const th1El = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table thead th:nth-child(1)');
              const td1El = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table tbody tr:first-child td:nth-child(1)');
              const td4El = document.querySelector('.session-workspace .theater-msg.is-delivery .doc-table tbody tr:first-child td:nth-child(4)');
              const overflowOk = document.documentElement.scrollWidth <= innerWidth;
              return {
                conc,
                th1: { ...th1El?.getBoundingClientRect().toJSON(), lines: lineCount(th1El) },
                td1: { ...td1El?.getBoundingClientRect().toJSON(), lines: lineCount(td1El) },
                td4: { ...td4El?.getBoundingClientRect().toJSON(), lines: lineCount(td4El) },
                overflowOk,
              };
            }""")
            assert "结束标记验证" in mob_tbl["conc"], mob_tbl
            assert mob_tbl["th1"]["lines"] == 1 and mob_tbl["td1"]["lines"] == 1 and mob_tbl["td4"]["lines"] == 1, mob_tbl
            assert mob_tbl["overflowOk"], mob_tbl
            capture(a, "131-mobile-session-table")
            a.locator('.session-topbar [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()
            b.locator('#appTitlebar .tb-crumb-root[data-cmd="mode"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            b.evaluate("""async (tid) => {
              await api('/api/item/delete', { kind: 'task', id: tid });
              await refresh();
            }""", tbl_tid)

            # Quick-flow lightweight delivery + real engine attribution check (antigravity under agent='auto')
            quick_tid = b.evaluate("""async () => {
              const res = await api('/api/candidate/run', {
                line: 'personal',
                title: 'test1',
                body: 'test1',
                flow: 'auto',
                agent: 'auto',
                reviewer: 'auto',
                exec_mode: 'full',
                request_id: crypto.randomUUID(),
              });
              return res.id;
            }""")
            with s.tx() as db:
                q_cand = db.execute("SELECT flow, criteria FROM candidates WHERE id=?", (quick_tid,)).fetchone()
                assert q_cand and q_cand["flow"] == "quick" and q_cand["criteria"] == "", dict(q_cand or {})
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (quick_tid,))
                jq = claim(db, {"antigravity", "codex", "local"})
                assert jq and jq["id"] == quick_tid
                jq_forced = {**jq, "runner": "antigravity"}
                db.execute("UPDATE events SET body='直接回复 · antigravity' WHERE task=? AND kind='start'", (quick_tid,))
                finish(db, jq_forced, {"output": "收到，test1 已就绪。直接告诉我你要处理什么具体任务即可。"})
                db.execute("UPDATE tasks SET priority=1 WHERE id=?", (quick_tid,))

            b.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", quick_tid)
            b.locator(".session-workspace .theater-msg.is-delivery").wait_for()
            for q_skin, q_cap in [("dark", "132-desktop-quick-session-dark"), ("light", "133-desktop-quick-session-light")]:
                cur_dark = b.evaluate("document.documentElement.getAttribute('data-theme') === 'dark'")
                if (q_skin == "dark") != cur_dark:
                    b.locator("#themeToggle").click()
                    b.wait_for_timeout(120)
                q_metrics = b.evaluate("""() => {
                  const ws = document.querySelector('.session-workspace');
                  const stream = ws?.querySelector('.session-stream')?.getBoundingClientRect();
                  const comp = ws?.querySelector('.session-composer-box')?.getBoundingClientRect();
                  return {
                    auditCount: ws?.querySelectorAll('.theater-audit-box').length || 0,
                    procCount: ws?.querySelectorAll('#sessionProcessDetails').length || 0,
                    concCount: ws?.querySelectorAll('.theater-conclusion').length || 0,
                    traceText: ws?.querySelector('.cf-agent .cf-trace-line')?.innerText || '',
                    bodyText: ws?.querySelector('.theater-msg.is-delivery')?.innerText || '',
                    stream,
                    comp,
                  };
                }""")
                assert q_metrics["auditCount"] == 0, q_metrics
                assert q_metrics["procCount"] == 0, q_metrics
                assert q_metrics["concCount"] == 0, q_metrics
                assert "Antigravity" in q_metrics["traceText"], q_metrics
                assert "test1 已就绪" in q_metrics["bodyText"], q_metrics
                assert abs(q_metrics["stream"]["left"] - q_metrics["comp"]["left"]) <= 1.5, q_metrics
                assert abs(q_metrics["stream"]["right"] - q_metrics["comp"]["right"]) <= 1.5, q_metrics
                capture(b, q_cap)

            a.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", quick_tid)
            a.locator(".session-workspace .theater-msg.is-delivery").wait_for()
            mob_q = a.evaluate("""() => ({
              auditCount: document.querySelectorAll('.session-workspace .theater-audit-box').length,
              procCount: document.querySelectorAll('.session-workspace #sessionProcessDetails').length,
              concCount: document.querySelectorAll('.session-workspace .theater-conclusion').length,
              traceText: document.querySelector('.session-workspace .cf-agent .cf-trace-line')?.innerText || '',
              overflowOk: document.documentElement.scrollWidth <= innerWidth,
            })""")
            assert mob_q["auditCount"] == 0 and mob_q["procCount"] == 0 and mob_q["concCount"] == 0, mob_q
            assert "Antigravity" in mob_q["traceText"] and mob_q["overflowOk"], mob_q
            capture(a, "134-mobile-quick-session")
            a.locator('.session-topbar [data-cmd="mback"]').click()
            a.locator('.mc-home-page').wait_for()
            # Scheduled Tasks E2E (public entry + preset + create/edit/toggle/run_now + session-linked inline card)
            b.locator('#nav [data-cmd="page"][data-key="schedules"]').click()
            b.locator(".sched-preset-grid").wait_for()
            for sc_skin, sc_cap in [("dark", "135-desktop-schedules-landing-dark"), ("light", "136-desktop-schedules-landing-light")]:
                cur_dark = b.evaluate("document.documentElement.getAttribute('data-theme') === 'dark'")
                if (sc_skin == "dark") != cur_dark:
                    b.locator("#themeToggle").click()
                    b.wait_for_timeout(120)
                capture(b, sc_cap)
            # Switch back to dark for modal + detail captures
            if not b.evaluate("document.documentElement.getAttribute('data-theme') === 'dark'"):
                b.locator("#themeToggle").click()
                b.wait_for_timeout(120)
            b.locator('.sched-preset-card').first.click()
            b.locator("#schedform").wait_for()
            raw_sel_cnt = b.evaluate("""() => Array.from(document.querySelectorAll('#schedform select')).filter(el => {
              const st = getComputedStyle(el);
              return st.display !== 'none' && st.visibility !== 'hidden' && el.getBoundingClientRect().width > 2 && el.getBoundingClientRect().height > 2;
            }).length""")
            assert raw_sel_cnt == 0, f"Found visible raw <select> in #schedform: {raw_sel_cnt}"
            capture(b, "137-desktop-schedule-create-modal")
            click(b, "创建")
            b.locator("dialog#modal[open]").wait_for(state="detached")
            b.locator(".sched-detail").wait_for()
            capture(b, "138-desktop-schedule-detail")
            click(b, "立即运行")
            b.locator(".sched-run-row").first.wait_for()
            click(b, "暂停")
            b.locator(".sched-detail").get_by_role("button", name="恢复").wait_for()
            click(b, "恢复")
            b.locator(".sched-detail").get_by_role("button", name="暂停").wait_for()

            # Session-linked schedule inside quick task session
            b.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", quick_tid)
            b.locator('.session-answer-acts [data-cmd="schedfromsession"]').click()
            b.locator("#schedform .sched-linked-banner").wait_for()
            b.locator("#schedform [name=title]").fill("每小时巡检 test1")
            b.locator("#schedform [name=instructions]").fill("每小时自动检查一次 test1 状态")
            pick_option(b, "apSel_sched_repeat_kind", "hourly")
            b.locator('#schedform [data-sched-row="hourly_iv"]').wait_for(state="visible")
            click(b, "创建")
            b.locator("dialog#modal[open]").wait_for(state="detached")
            b.locator(".session-stream .sched-inline-card").wait_for()
            in_metrics = b.evaluate("""() => {
              const card = document.querySelector('.session-stream .sched-inline-card')?.getBoundingClientRect();
              const comp = document.querySelector('#sessionFollowupForm')?.getBoundingClientRect();
              return { card, comp };
            }""")
            assert in_metrics["card"] and in_metrics["comp"], in_metrics
            assert abs(in_metrics["card"]["left"] - in_metrics["comp"]["left"]) <= 1.5, in_metrics
            assert abs(in_metrics["card"]["right"] - in_metrics["comp"]["right"]) <= 1.5, in_metrics
            capture(b, "139-desktop-session-linked-schedule")
            b.locator(".session-stream .sched-inline-open").click()
            b.locator("#schedform").wait_for()
            capture(b, "140-desktop-schedule-edit-modal")
            b.locator('#close').click()
            b.locator("dialog#modal[open]").wait_for(state="detached")

            # Mobile narrow view check for Scheduled Tasks
            mobile_go(a, "schedules")
            a.locator(".sched-shell").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "141-mobile-schedules")
            mobile_go(a, "mhome")

            # Skills Hub E2E (isolated APLIOT_SKILLS_HOME: discovery, search, toggle persistence, create+symlink, detail edit, mobile)
            b.locator('#nav [data-cmd="page"][data-key="skills"]').click()
            b.locator('.sk-row[data-skill-id="global:demo-audit"]').wait_for()
            assert b.locator('.sk-row[data-skill-id="global:.system"]').count() == 0
            assert b.locator('.sk-row[data-skill-id="global:codex-helper"]').count() == 1
            raw_sk_sel = b.evaluate("""() => Array.from(document.querySelectorAll('.sk-page select')).filter(el => {
              const st = getComputedStyle(el);
              return st.display !== 'none' && st.visibility !== 'hidden' && el.getBoundingClientRect().width > 2 && el.getBoundingClientRect().height > 2;
            }).length""")
            assert raw_sk_sel == 0, f"Found visible raw <select> in .sk-page: {raw_sk_sel}"
            for sk_skin, sk_cap in [("dark", "142-desktop-skills-dark"), ("light", "143-desktop-skills-light")]:
                cur_dark = b.evaluate("document.documentElement.getAttribute('data-theme') === 'dark'")
                if (sk_skin == "dark") != cur_dark:
                    b.locator("#themeToggle").click()
                    b.wait_for_timeout(120)
                capture(b, sk_cap)
            if not b.evaluate("document.documentElement.getAttribute('data-theme') === 'dark'"):
                b.locator("#themeToggle").click()
                b.wait_for_timeout(120)

            b.locator("#skillsSearchInput").click()
            b.locator("#skillsSearchInput").fill("demo")
            assert b.evaluate("document.activeElement?.id === 'skillsSearchInput'")
            b.locator('.sk-row[data-skill-id="global:codex-helper"]').wait_for(state="detached")
            assert b.locator('.sk-row[data-skill-id="global:demo-audit"]').count() == 1
            b.locator("#skillsSearchInput").fill("")
            b.locator('.sk-row[data-skill-id="global:codex-helper"]').wait_for()

            b.locator('.sk-row[data-skill-id="global:demo-audit"] [data-cmd="skilltoggle"]').click()
            b.wait_for_function("() => document.querySelector('.sk-row[data-skill-id=\"global:demo-audit\"] [data-cmd=\"skilltoggle\"]')?.getAttribute('aria-checked') === 'false'")
            b.reload()
            b.locator('#nav [data-cmd="page"][data-key="skills"]').click()
            b.locator('.sk-row[data-skill-id="global:demo-audit"]').wait_for()
            assert b.locator('.sk-row[data-skill-id="global:demo-audit"] [data-cmd="skilltoggle"]').get_attribute("aria-checked") == "false"
            b.locator('.sk-row[data-skill-id="global:demo-audit"] [data-cmd="skilltoggle"]').click()
            b.wait_for_function("() => document.querySelector('.sk-row[data-skill-id=\"global:demo-audit\"] [data-cmd=\"skilltoggle\"]')?.getAttribute('aria-checked') === 'true'")

            b.locator('#appTitlebar [data-cmd="skillnew"]').click()
            b.locator("#skillcreateform").wait_for()
            raw_sk_modal_sel = b.evaluate("""() => Array.from(document.querySelectorAll('#skillcreateform select')).filter(el => {
              const st = getComputedStyle(el);
              return st.display !== 'none' && st.visibility !== 'hidden' && el.getBoundingClientRect().width > 2 && el.getBoundingClientRect().height > 2;
            }).length""")
            assert raw_sk_modal_sel == 0, f"Found visible raw <select> in #skillcreateform: {raw_sk_modal_sel}"
            b.locator('#skillcreateform [name="slug"]').fill("smoke-skill")
            b.locator('#skillcreateform [name="name"]').fill("Smoke Skill")
            b.locator('#skillcreateform [name="description"]').fill("Verify symlink creation across agents")
            capture(b, "144-desktop-skills-create-modal")
            click(b, "创建并同步")
            b.locator("dialog#modal[open]").wait_for(state="detached")
            b.locator('.sk-row[data-skill-id="global:smoke-skill"]').wait_for()
            assert (skills_home / ".codex" / "skills" / "smoke-skill").is_symlink()

            b.locator('.sk-row[data-skill-id="global:smoke-skill"] .sk-main').click()
            b.locator("#skilleditform").wait_for()
            b.locator('.sk-sync-tag.is-linked').first.wait_for()
            capture(b, "145-desktop-skills-detail-modal")
            b.locator('#close').click()
            b.locator("dialog#modal[open]").wait_for(state="detached")

            mobile_go(a, "skills")
            a.locator('.sk-row[data-skill-id="global:smoke-skill"]').wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "146-mobile-skills")
            mobile_go(a, "mhome")

            b.locator('#nav [data-cmd="page"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            b.evaluate("""async (tid) => {
              await api('/api/item/delete', { kind: 'task', id: tid });
              await refresh();
            }""", quick_tid)

            # 16. Unified Slash Command Popover + 3-Tier Skills Priority + Plan Confirmation Card + Goals 2.0 E2E
            # Seed a second global skill so "全部 Skill" keeps remaining entries after promoting one to "最近使用"
            b.evaluate("""async () => {
              await api('/api/skills/create', {
                scope: 'global',
                slug: 'smoke-extra',
                name: 'Smoke Extra',
                description: '用于验证 Skill 列表筛选与分组',
                body: '# Smoke Extra',
                targets: ['agents']
              });
              await loadSkills(true);
            }""")

            # Test in "我的待办" #todoDispatchInput (matches user's screenshot scenario)
            b.evaluate("document.documentElement.dataset.theme = 'light'")
            b.wait_for_timeout(60)
            b.locator('#nav [data-cmd="page"][data-key="today"]').click()
            b.locator("#todoDispatchInput").wait_for(state="visible")
            b.locator("#todoDispatchInput").click()
            b.locator("#todoDispatchInput").fill("/")
            b.locator("#apSlashPopover").wait_for(state="visible")
            todo_pop_check = b.evaluate("""() => {
              const groups = Array.from(document.querySelectorAll('#apSlashPopover .ap-slash-group')).map(g => g.dataset.slashGroup);
              const pop = document.querySelector('#apSlashPopover')?.getBoundingClientRect();
              const form = document.querySelector('#todoDispatchForm')?.getBoundingClientRect();
              const opts = document.querySelectorAll('#apSlashPopover .ap-slash-opt').length;
              return { groups, opts, dL: pop && form ? Math.abs(pop.left - form.left) : 99, wDiff: pop && form ? Math.abs(pop.width - form.width) : 99 };
            }""")
            assert todo_pop_check["groups"][:2] == ["modes", "skills"], todo_pop_check
            assert todo_pop_check["opts"] >= 9, todo_pop_check
            assert todo_pop_check["dL"] <= 1.5 and todo_pop_check["wDiff"] <= 1.5, todo_pop_check
            capture(b, "147a-desktop-todo-slash-all-light")

            # Live filter "/go" matches built-in /goal first
            b.locator("#todoDispatchInput").fill("/go")
            b.wait_for_function("() => document.querySelector('#apSlashPopover .ap-slash-opt')?.dataset.slashCmd === 'goal'")
            capture(b, "147b-desktop-todo-slash-filter-go")

            # Live filter "/smoke-s" finds smoke-skill; pressing Enter selects it and records to recent
            b.locator("#todoDispatchInput").fill("/smoke-s")
            b.wait_for_function("() => document.querySelector('#apSlashPopover .ap-slash-opt')?.dataset.slashCmd === 'smoke-skill'")
            with b.expect_response(lambda res: res.url.endswith("/api/skills/recent") and res.status == 200):
                b.keyboard.press("Enter")
            b.locator("#apSlashPopover").wait_for(state="detached")
            assert b.locator("#todoDispatchInput").input_value() == "/smoke-skill "

            # Re-open "/" -> verify strict 3-tier order: modes -> recent (smoke-skill) -> skills (smoke-extra, no duplicate smoke-skill)
            b.locator("#todoDispatchInput").fill("/")
            b.locator("#apSlashPopover").wait_for(state="visible")
            tier_check = b.evaluate("""() => {
              const groups = Array.from(document.querySelectorAll('#apSlashPopover .ap-slash-group')).map(g => ({
                key: g.dataset.slashGroup,
                cmds: Array.from(g.querySelectorAll('.ap-slash-opt')).map(o => o.dataset.slashCmd),
              }));
              return groups;
            }""")
            assert [g["key"] for g in tier_check] == ["modes", "recent", "skills"], tier_check
            assert tier_check[1]["cmds"][0] == "smoke-skill", tier_check
            assert "smoke-skill" not in tier_check[2]["cmds"] and "smoke-extra" in tier_check[2]["cmds"], tier_check
            capture(b, "147c-desktop-todo-slash-3tier-light")

            # Dark theme slash popover check
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(80)
            b.locator("#todoDispatchInput").fill("/")
            b.locator("#apSlashPopover.is-dark").wait_for(state="visible")
            capture(b, "147d-desktop-todo-slash-3tier-dark")
            b.keyboard.press("Escape")
            b.locator("#apSlashPopover").wait_for(state="detached")
            b.locator("#todoDispatchInput").fill("")
            b.evaluate("document.documentElement.dataset.theme = 'light'")

            # Mobile slash popover check (zero overflow, fits viewport)
            a.evaluate("async () => { await loadSkills(true); }")
            a.locator('[data-cmd="mopencompose"]:visible').first.click()
            a.locator("#mcComposeInput").wait_for(state="visible")
            a.locator("#mcComposeInput").click()
            a.locator("#mcComposeInput").fill("/")
            a.locator("#apSlashPopover").wait_for(state="visible")
            mob_slash = a.evaluate("""() => {
              const pop = document.querySelector('#apSlashPopover')?.getBoundingClientRect();
              return { ok: Boolean(pop && pop.left >= 0 && pop.right <= innerWidth + 1 && pop.top >= 0), noScroll: document.documentElement.scrollWidth <= innerWidth };
            }""")
            assert mob_slash["ok"] and mob_slash["noScroll"], mob_slash
            capture(a, "147e-mobile-slash-popover")
            a.keyboard.press("Escape")
            a.locator("#apSlashPopover").wait_for(state="detached")
            a.locator("#mcComposeInput").fill("")
            a.locator('[data-cmd="mback"]:visible').first.click()
            a.locator('[data-cmd="mopencompose"]:visible').first.wait_for(state="visible")

            # Office omni dock "/" + Enter still inserts "/plan "
            b.locator('#nav [data-cmd="page"][data-key="office"]').click()
            b.locator("#officeCanvas").wait_for()
            b.locator("#officeOmniInput").click()
            b.locator("#officeOmniInput").fill("/")
            b.locator("#apSlashPopover").wait_for(state="visible")
            assert b.locator("#apSlashPopover .ap-slash-opt").count() >= 8
            capture(b, "147-desktop-slash-popover-light")
            b.keyboard.press("Enter")
            b.locator("#apSlashPopover").wait_for(state="detached")
            assert b.locator("#officeOmniInput").input_value().startswith("/plan ")
            b.locator("#officeOmniInput").fill("/plan 梳理发布前检查清单与回归范围")
            with b.expect_response(lambda res: res.url.endswith("/api/candidate/run") and res.status == 200) as plan_run_resp:
                b.keyboard.press("Enter")
            plan_tid = plan_run_resp.value.json()["id"]

            # Simulate worker completing stage 0 ("制定方案") so inline Plan Confirmation Card renders
            from workbench.store import claim as store_claim, finish as store_finish
            with s.tx() as db:
                db.execute("UPDATE tasks SET priority=9 WHERE id=?", (plan_tid,))
                p_job = store_claim(db, {"codex", "antigravity", "deepseek"})
                assert p_job and p_job["id"] == plan_tid and p_job["plan_readonly"] is True, p_job
                store_finish(db, p_job, {
                    "output": json.dumps({
                        "summary": "先只读核对改动与测试面，再按批准步骤生成检查清单。",
                        "criteria": ["覆盖语法与单测核验项", "明确上线前人工核对清单"],
                        "questions": [{
                            "id": "q1",
                            "question": "检查清单的粒度偏好？",
                            "options": [
                                {"label": "精简一页式可勾选清单", "recommended": True},
                                {"label": "逐模块详细技术手册", "recommended": False},
                            ],
                        }],
                        "steps": [
                            {"id": "s1", "title": "盘点核心模块与关键接口", "detail": "只读扫描主要入口与回归范围", "risk": "low"},
                            {"id": "s2", "title": "输出可勾选上线检查清单", "detail": "整理为结构化交付文档", "risk": "write"},
                        ],
                    }, ensure_ascii=False)
                })

            b.evaluate("async () => { await refresh(); }")
            b.locator("#officeBriefingBubble .ap-plan-card").wait_for(state="visible")
            brief_align = b.evaluate("""() => {
              const card = document.querySelector('#officeBriefingBubble .ap-plan-card')?.getBoundingClientRect();
              const comp = document.querySelector('#officeBriefingReplyForm')?.getBoundingClientRect();
              if (!card || !comp) return null;
              return { dL: Math.abs(card.left - comp.left), dR: Math.abs(card.right - comp.right) };
            }""")
            assert brief_align and brief_align["dL"] <= 1.5 and brief_align["dR"] <= 1.5, brief_align
            capture(b, "148-desktop-briefing-plan-card-light")

            # Open full task session & verify alignment <= 1.5px in light and dark mode
            b.locator('#officeBriefingBubble [data-cmd="session"]').click()
            b.locator(".session-stream .ap-plan-card").wait_for(state="visible")
            ses_align = b.evaluate("""() => {
              const card = document.querySelector('.session-stream .ap-plan-card')?.getBoundingClientRect();
              const comp = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
              if (!card || !comp) return null;
              return { dL: Math.abs(card.left - comp.left), dR: Math.abs(card.right - comp.right) };
            }""")
            assert ses_align and ses_align["dL"] <= 1.5 and ses_align["dR"] <= 1.5, ses_align
            capture(b, "149-desktop-session-plan-card-light")
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(80)
            capture(b, "150-desktop-session-plan-card-dark")
            b.evaluate("document.documentElement.dataset.theme = 'light'")

            # Mobile session plan card check (zero horizontal overflow)
            a.evaluate("async (tid) => { await refresh(); await openSession('task', tid); }", plan_tid)
            a.locator(".session-stream .ap-plan-card").wait_for(state="visible")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "151-mobile-plan-card")

            # Approve plan -> wakes task to queued stage 1
            with b.expect_response(lambda res: res.url.endswith("/api/task/plan/confirm") and res.status == 200):
                b.locator('.ap-plan-card [data-plan-action="approve"]').click()
            b.locator(".ap-plan-approved-trace").wait_for(state="visible")

            # Goals 2.0 flow (hidden from primary nav, preserved route): single-sentence intent -> AI Proposal Confirmation Card -> Launch -> Light/Dark/Mobile
            assert b.locator('#nav [data-cmd="page"][data-key="projects"]').count() == 0
            b.evaluate("() => command('page', 'projects')")
            b.locator(".goals-page").wait_for(state="visible")
            b.locator('#appTitlebar [data-cmd="goal"]').click()
            b.locator("#goalProposeIntentForm").wait_for(state="visible")
            b.locator('#goalProposeIntentForm [name="intent"]').fill("上线移动端目标闭环并补齐回归测试")
            with b.expect_response(lambda res: res.url.endswith("/api/goal/propose") and res.status == 200):
                b.locator('#goalProposeIntentForm button[type="submit"]').click()
            b.locator("#goalLaunchForm").wait_for(state="visible")
            raw_goal_sel = b.evaluate("""() => Array.from(document.querySelectorAll('#goalLaunchForm select')).filter(el => {
              const st = getComputedStyle(el);
              return st.display !== 'none' && st.visibility !== 'hidden' && el.getBoundingClientRect().width > 2 && el.getBoundingClientRect().height > 2;
            }).length""")
            assert raw_goal_sel == 0, f"Found bare select in #goalLaunchForm: {raw_goal_sel}"
            capture(b, "152-desktop-goal-propose-modal")
            with b.expect_response(lambda res: res.url.endswith("/api/goal/launch") and res.status == 200):
                b.locator('#goalLaunchForm button[type="submit"]').click()
            b.locator("dialog#modal[open]").wait_for(state="detached")
            b.locator(".goal-card").first.wait_for(state="visible")
            capture(b, "153-desktop-goals-light")
            b.evaluate("document.documentElement.dataset.theme = 'dark'")
            b.wait_for_timeout(80)
            capture(b, "154-desktop-goals-dark")
            b.evaluate("document.documentElement.dataset.theme = 'light'")

            a.locator('[data-cmd="mback"]:visible').first.click()
            a.evaluate("() => command('page', 'projects')")
            a.locator(".goal-card").first.wait_for(state="visible")
            assert a.evaluate("document.documentElement.scrollWidth <= innerWidth")
            capture(a, "155-mobile-goals")
            mobile_go(a, "mhome")

            assert not errors, errors
            print("Agent-Native Style D + Pixel Office 双端回归通过。")
        finally:
            browser.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    main()
