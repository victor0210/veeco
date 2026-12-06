"""Playwright E2E & visual verification for returning to the last active Chat/Session across menu switches."""
from __future__ import annotations

from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now, uid


def main() -> None:
    out_dir = Path(os.environ.get("VEECO_CHAT_RETURN_SHOTS", "/tmp/veeco-chat-return-shots"))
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
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "agy", "antigravity", "claude") else None,
    ), sync_playwright() as p:
        st = Store(tmp)
        ts = now()
        with st.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("desk-code"), ts + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("mob-code"), ts + 900))
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("apliot", "apliot"))
            db.execute("INSERT OR IGNORE INTO lines(id,name) VALUES(?,?)", ("personal", "个人工作"))
            providers.save_cli_settings(db, st.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, st.root, {"agent": "antigravity", "enabled": True})

            # Seed an older unassociated agent thread (exact repro of the bug!)
            db.execute(
                "INSERT INTO agent_threads(id,line,title,model,created,updated) VALUES(?,?,?,?,?,?)",
                ("th-old-unlinked", "", "我希望接入这个下面的所有文档 https://pixripple.feishu.cn/wiki/demo", "deepseek-chat", ts - 86400 * 3, ts - 86400 * 3),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), "th-old-unlinked", "user", "我希望接入这个下面的所有文档 https://pixripple.feishu.cn/wiki/demo", "user", "", "[]", "[]", ts - 86400 * 3),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), "th-old-unlinked", "assistant", "已生成知识库接入提案（不关联项目）", "deepseek", "deepseek-chat", "[]", "[]", ts - 86400 * 3 + 10),
            )

            # Seed a project-specific agent thread
            db.execute(
                "INSERT INTO agent_threads(id,line,title,model,created,updated) VALUES(?,?,?,?,?,?)",
                ("th-apliot-1", "apliot", "apliot 架构讨论线程", "deepseek-chat", ts - 3600, ts - 3600),
            )
            db.execute(
                "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                (uid(), "th-apliot-1", "user", "梳理一下前端路由状态恢复方案", "user", "", "[]", "[]", ts - 3600),
            )

            # Seed an active/done task under apliot (the exact page the user was viewing!)
            task_id = create_candidate(
                db,
                {
                    "line": "apliot",
                    "title": "汇总：我这里new chat明明切 + 我明明上次都手动切换到了ge",
                    "body": "请汇总草稿保存与模型记忆问题",
                    "flow": "quick",
                    "agent": "antigravity",
                },
            )
            confirm(db, [{"id": task_id, "version": 1}])
            job = claim(db, {"antigravity"})
            finish(db, job, {"output": "## 四、待验证与待决事项\n\n1. 已完成草稿保存与模型记忆核对。"})

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(st, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"

        errors: list[str] = []
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page.on("pageerror", lambda err: errors.append(f"pageerror: {err}"))
            page.on(
                "console",
                lambda msg: errors.append(f"console.{msg.type}: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )

            page.goto(base_url + "/#pair=desk-code", wait_until="domcontentloaded")
            page.locator("#orgs").wait_for(state="visible", timeout=10000)
            page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")

            # Open the apliot task session directly
            page.evaluate("(tid) => openSession('task', tid)", task_id)
            page.locator(".session-workspace").wait_for(state="visible", timeout=6000)
            assert page.evaluate("(tid) => page === 'session' && sessionTarget?.id === tid", task_id)
            crumb_before = page.locator("#appTitlebar .tb-crumb").inner_text()
            assert "apliot" in crumb_before and "汇总" in crumb_before, crumb_before

            # 1. Click Chat rail icon while ALREADY on the task session -> must stay on the task session!
            page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
            page.wait_for_timeout(180)
            assert page.evaluate("(tid) => page === 'session' && sessionTarget?.id === tid", task_id), (
                page.evaluate("() => ({ page, sessionTarget, activeThreadId: activeThread?.id })")
            )

            # 2. Switch to multiple other rail menus (workflow, schedules, knowledge, office, today) and return to Chat
            for target_nav in ("workflow", "schedules", "knowledge", "today"):
                page.locator(f'#nav [data-cmd="page"][data-key="{target_nav}"]').click()
                page.wait_for_timeout(160)
                assert page.evaluate("() => page") == target_nav
                page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
                page.locator(".session-workspace").wait_for(state="visible", timeout=6000)
                assert page.evaluate("(tid) => page === 'session' && sessionTarget?.id === tid", task_id), (
                    f"returning from {target_nav} lost task session"
                )
                assert "我希望接入" not in page.locator("#appTitlebar .tb-crumb").inner_text()

            # Office rail icon is in #officeNav
            page.locator('#officeNav [data-cmd="page"][data-key="office"]').click()
            page.wait_for_timeout(200)
            assert page.evaluate("() => page") == "office"
            page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
            page.locator(".session-workspace").wait_for(state="visible", timeout=6000)
            assert page.evaluate("(tid) => page === 'session' && sessionTarget?.id === tid", task_id)
            page.screenshot(path=str(out_dir / "01_task_preserved_dark.png"))

            # 3. Switch to workflow, FULL RELOAD page while on workflow, then click Chat -> STILL returns to task_id!
            page.locator('#nav [data-cmd="page"][data-key="workflow"]').click()
            page.wait_for_timeout(180)
            assert page.evaluate("() => page") == "workflow"
            page.reload(wait_until="domcontentloaded")
            page.locator("#nav").wait_for(state="visible", timeout=10000)
            assert page.evaluate("() => page") == "workflow"
            page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
            page.locator(".session-workspace").wait_for(state="visible", timeout=6000)
            assert page.evaluate("(tid) => page === 'session' && sessionTarget?.id === tid", task_id), (
                page.evaluate("() => ({ page, sessionTarget, lastChatView, activeThreadId: activeThread?.id })")
            )

            # Light theme visual verification of restored task session
            page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('light'); }")
            page.wait_for_timeout(120)
            page.screenshot(path=str(out_dir / "02_task_preserved_light.png"))
            page.evaluate("() => { if (typeof applyTheme === 'function') applyTheme('dark'); }")

            # 4. New Chat draft with typed text + model -> switch to schedules -> click Chat -> returns to draft!
            page.locator('.sb-newchat[data-cmd="newthread"]').click()
            page.locator("#agentInput").wait_for(state="visible", timeout=6000)
            page.fill("#agentInput", "切走菜单再切回不丢草稿")
            page.wait_for_timeout(120)
            page.locator('#nav [data-cmd="page"][data-key="schedules"]').click()
            page.wait_for_timeout(150)
            page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
            page.locator("#agentInput").wait_for(state="visible", timeout=6000)
            assert page.evaluate("() => page === 'agent' && activeThread?.isDraft === true")
            assert page.locator("#agentInput").input_value() == "切走菜单再切回不丢草稿"

            # 5. Specific agent thread -> switch to knowledge -> click Chat -> returns to that exact thread!
            page.evaluate("() => command('thread', 'th-apliot-1')")
            page.wait_for_timeout(200)
            assert page.evaluate("() => page === 'agent' && activeThread?.id === 'th-apliot-1'")
            page.locator('#nav [data-cmd="page"][data-key="knowledge"]').click()
            page.wait_for_timeout(150)
            page.locator('#nav [data-cmd="page"][data-key="agent"]').click()
            page.wait_for_timeout(200)
            assert page.evaluate("() => page === 'agent' && activeThread?.id === 'th-apliot-1'")

            # 6. Unassociated thread (line='') must NOT display 'apliot /' in titlebar breadcrumb
            page.evaluate("() => command('thread', 'th-old-unlinked')")
            page.wait_for_timeout(200)
            assert page.evaluate("() => page === 'agent' && activeThread?.id === 'th-old-unlinked'")
            assert page.locator("#appTitlebar .tb-crumb-root").count() == 0, (
                page.locator("#appTitlebar .tb-crumb").inner_text()
            )
            page.screenshot(path=str(out_dir / "03_unlinked_thread_crumb_dark.png"))

            # 7. Mobile viewport (390x844): tapping '对话' tab opens agent chat cleanly without horizontal overflow
            mob = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mob.on("pageerror", lambda err: errors.append(f"mob pageerror: {err}"))
            mob.on(
                "console",
                lambda msg: errors.append(f"mob console.{msg.type}: {msg.text}")
                if msg.type == "error" or "Content Security Policy" in msg.text
                else None,
            )
            mob.goto(base_url + "/#pair=mob-code", wait_until="domcontentloaded")
            mob.locator("#mobileTabbarHost").wait_for(state="visible", timeout=10000)
            mob.locator('#mobileTabbarHost [data-cmd="page"][data-key="agent"]').click()
            mob.locator("#agentInput").wait_for(state="visible", timeout=6000)
            assert mob.evaluate("document.documentElement.scrollWidth <= innerWidth")
            mob.screenshot(path=str(out_dir / "04_mobile_chat_tab.png"))

            assert not errors, errors
            print("ALL CHAT NAV RETURN CHECKS PASSED!")
        finally:
            browser.close()
            server.shutdown()


if __name__ == "__main__":
    main()
