"""Isolated Playwright E2E + visual screenshot self-review for Wave 1-3 capabilities."""
import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import usage
from workbench.server import handler
from workbench.store import Store, claim, confirm, create_candidate, digest, finish, now

OUT_DIR = Path(
    os.environ.get(
        "APLIOT_UI_SCREENSHOTS",
        "/tmp/veeco-waves-review",
    )
)


def _assert_no_bare_selects(page):
    bad = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
        if (s.closest('.select-pill.is-custom-picker')) return false;
        const r = s.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    }).length""")
    assert bad == 0, f"Found {bad} bare <select> element(s)"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "DEEPSEEK_API_KEY": "sk-waves-dummy",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as p:
        s = Store(folder)
        with s.tx() as db:
            db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", ("onboarding:state", json.dumps({"completed": True, "step": 2})))
            # Seed 2 usage records: 1 cache-reported (66.7% hit) + 1 non-reporting
            usage.record_usage(
                db,
                task_id="seed-1",
                line_id="personal",
                stage=0,
                engine="model:anthropic",
                model="claude-sonnet-4",
                usage_data={
                    "input_tokens": 500,
                    "output_tokens": 120,
                    "cache_read_tokens": 1500,
                    "cache_write_tokens": 250,
                    "cache_reported": True,
                },
            )
            usage.record_usage(
                db,
                task_id="seed-2",
                line_id="personal",
                stage=0,
                engine="codex",
                model="gpt-5",
                usage_data={"input_tokens": 4000, "output_tokens": 600, "cache_reported": False},
            )
            usage.record_usage(
                db,
                task_id="seed-3",
                line_id="personal",
                stage=0,
                engine="model:conn_ollama",
                model="qwen3:4b-instruct-2507-q4_K_M",
                usage_data={"input_tokens": 12000, "output_tokens": 3000, "cache_reported": False},
            )
            db.execute("UPDATE usage_records SET created = created - 86400 WHERE task = 'seed-3'")
            # Create running task for queue & context meter check
            run_tid = create_candidate(db, {
                "line": "personal",
                "title": "Wave 1 运行中排队与交接验证",
                "body": "第一阶段用 codex 调研架构\n\n---\n延续参考对话：前序知识库配置\n前序上下文：- **名称**：内部字段不应展示",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "claude",
                "criteria": "完整回应",
            })
            confirm(db, [{"id": run_tid, "version": 1}])
            job_run = claim(db, {"codex"})
            finish(db, job_run, {"output": "Codex 阶段 0 已完成：已梳理模块边界。"})
            # Claim stage 1 with claude -> switches engine & stays running
            job_run2 = claim(db, {"claude"})
            assert job_run2 is not None

            # Create another task that hits [VEECO_QUESTION]
            qa_tid = create_candidate(db, {
                "line": "personal",
                "title": "子代理交互问答卡片验证",
                "body": "导出数据格式待定",
                "flow": "brief",
                "agent": "codex",
                "reviewer": "codex",
                "criteria": "导出成功",
            })
            confirm(db, [{"id": qa_tid, "version": 1}])
            job_qa = claim(db, {"codex"})
            finish(db, job_qa, {
                "output": '请拍板导出格式：\n[VEECO_QUESTION]{"question":"请选择本轮报表导出格式？","options":[{"label":"CSV 表格","recommended":true},{"label":"Markdown 摘要"}]}[/VEECO_QUESTION]'
            })

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(s, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"
        browser = p.chromium.launch(channel="chrome", headless=True)
        errors = []

        def open_paired_page(width, height, code):
            with s.tx() as db:
                db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest(code), now() + 900))
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=2)
            page = ctx.new_page()
            page.set_default_timeout(7000)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("console", lambda m: errors.append(m.text) if ("Content Security Policy" in m.text or m.type == "error") else None)
            page.goto(url + "/#pair=" + code)
            page.locator(".mc-home-page" if width <= 760 else "#nav").wait_for()
            return page

        try:
            b = open_paired_page(1440, 900, "waves-desktop")

            # Ensure Dark theme first
            if b.evaluate("document.documentElement.getAttribute('data-theme')") != "dark":
                b.locator("#themeToggle").click()
                b.wait_for_timeout(150)

            # 1. Usage Section inside Settings (Dark + Light) + Simplified Knowledge Page
            assert b.locator('#nav [data-key="usage"]').count() == 0, "Usage icon must be folded into Settings"
            b.locator('#settingsNav [data-cmd="page"][data-key="settings"]').click()
            b.locator('#settingsModalRoot [data-cmd="settingsjump"][data-key="set-sec-usage"]').click()
            b.locator("#settingsModalRoot #set-sec-usage #usagePage").wait_for()
            usage_txt = b.locator("#settingsModalRoot #usagePage").inner_text()
            assert "66.7%" in usage_txt, f"Expected 66.7% cache hit rate in: {usage_txt}"
            assert "$" in usage_txt
            assert b.locator("#settingsModalRoot #usagePage .usage-chart-svg").count() == 1
            assert b.locator("#settingsModalRoot #usagePage .usage-recent-row").count() >= 1
            _assert_no_bare_selects(b)
            assert b.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            b.screenshot(path=str(OUT_DIR / "01-usage-dark.png"))

            # Test range toggle + Custom Pricing Modal
            b.locator('#settingsModalRoot #usagePage [data-cmd="usagedays"][data-key="7"]').click()
            b.wait_for_timeout(180)
            b.locator('#settingsModalRoot .set-pane-head-acts [data-cmd="usagepricing"]').click()
            b.locator("#modal #usagepricingform").wait_for()
            b.locator('#modal #usagepricingform button[type="submit"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")

            # Switch to Light theme and capture
            b.evaluate("applyTheme('light'); render();")
            b.wait_for_timeout(180)
            b.screenshot(path=str(OUT_DIR / "02-usage-light.png"))
            b.locator('#settingsModalRoot .set-modal-close').click()
            # Also check simplified Knowledge page + Unified Agentic Dock (KB integration + cross-domain task + traceability)
            b.locator('#nav [data-key="knowledge"]').click()
            b.locator("#knowledgePage").wait_for()
            assert b.locator("#kbUsageBand").count() == 0
            b.locator("#ctxAgentInput_knowledge").wait_for()
            b.screenshot(path=str(OUT_DIR / "02b-knowledge-light.png"))
            b.locator("#themeToggle").click()
            b.wait_for_timeout(150)
            b.screenshot(path=str(OUT_DIR / "02c-knowledge-dark.png"))

            # Conversational Feishu KB integration -> @-reference default proposal card -> confirm
            b.locator("#ctxAgentInput_knowledge").fill("我想接入飞书 https://demo.feishu.cn/wiki/abc999 的《产品规范库》，只读")
            b.locator("#ctxAgentInput_knowledge").press("Enter")
            b.locator('#knowledgePage .proposal-card.is-kb').wait_for()
            assert "飞书文档" in b.locator('#knowledgePage .proposal-card.is-kb').inner_text()
            assert "@ 引用" in b.locator('#knowledgePage .proposal-card.is-kb').inner_text()
            b.screenshot(path=str(OUT_DIR / "02d-knowledge-agentic-proposal-dark.png"))
            b.locator('#knowledgePage .proposal-card.is-kb [data-cmd="proposalconfirm"]').click()
            b.locator('#knowledgePage .kb-source-row', has_text="产品规范库").wait_for()
            assert "飞书文档" in b.locator('#knowledgePage .kb-source-row').first.inner_text()
            assert "@ 引用" in b.locator('#knowledgePage .kb-source-row').first.inner_text()
            b.screenshot(path=str(OUT_DIR / "02d2-knowledge-row-dark.png"))

            # Cross-domain: create a normal task right from Knowledge page dock + verify traceability
            b.locator("#ctxAgentInput_knowledge").fill("帮我创建一个调研任务：梳理刚接入的产品规范库核心要点")
            b.locator("#ctxAgentInput_knowledge").press("Enter")
            b.locator('#knowledgePage .inline-card-wrap[data-inline-candidate]').wait_for()
            b.screenshot(path=str(OUT_DIR / "02e-knowledge-cross-domain-dark.png"))
            b.locator('#knowledgePage [data-cmd="ctxagentopen"][data-key="knowledge"]').click()
            b.locator("#agentInput").wait_for()
            assert "产品规范库" in b.locator(".chat-stream").inner_text()

            # Test @ knowledge autocomplete popover + sticky session/project sharing chip
            b.locator("#agentInput").click()
            b.locator("#agentInput").type("帮我查一下 @产品")
            b.locator("#apAtPopover .ap-at-item").first.wait_for()
            at_align = b.evaluate("""() => {
              const p = document.getElementById('apAtPopover')?.getBoundingClientRect();
              const f = document.getElementById('agentForm')?.getBoundingClientRect();
              return { pLeft: p?.left ?? -1, fLeft: f?.left ?? -1, pBottom: p?.bottom ?? -1, fTop: f?.top ?? -1 };
            }""")
            assert abs(at_align["pLeft"] - at_align["fLeft"]) <= 4 and at_align["pBottom"] <= at_align["fTop"], at_align
            b.screenshot(path=str(OUT_DIR / "02e2-at-mention-popover-dark.png"))
            b.locator("#agentInput").press("Enter")
            assert "@产品规范库 " in b.locator("#agentInput").input_value()
            b.locator("#agentInput").type("里的验收规范")
            # Verify Option B inline composer highlight mirror matches exact typography & highlights @产品规范库
            hl_info = b.evaluate("""() => {
              const ta = document.getElementById('agentInput');
              const bd = document.querySelector('#agentForm .kb-mention-backdrop');
              const hl = bd ? bd.querySelector('.kb-mention-hl') : null;
              if (!ta || !bd || !hl) return null;
              const csTa = getComputedStyle(ta);
              const csBd = getComputedStyle(bd);
              const rTa = ta.getBoundingClientRect();
              const rBd = bd.getBoundingClientRect();
              return {
                text: hl.textContent,
                fontMatch: csTa.fontSize === csBd.fontSize && csTa.lineHeight === csBd.lineHeight && csTa.paddingLeft === csBd.paddingLeft && csTa.paddingTop === csBd.paddingTop,
                rectDrift: Math.abs(rTa.left - rBd.left) + Math.abs(rTa.top - rBd.top) + Math.abs(rTa.width - rBd.width),
                hlBg: getComputedStyle(hl).backgroundColor,
              };
            }""")
            assert hl_info and hl_info["text"] == "@产品规范库" and hl_info["fontMatch"] and hl_info["rectDrift"] <= 1.0, hl_info
            b.screenshot(path=str(OUT_DIR / "02e2b-at-mention-inline-dark.png"))
            # Also verify light mode inline highlight
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)
            b.screenshot(path=str(OUT_DIR / "02e2c-at-mention-inline-light.png"))
            b.locator("#themeToggle").click()
            b.wait_for_timeout(120)
            b.locator("#agentSend").click()
            b.locator(".kb-ref-chip", has_text="@产品规范库").wait_for()
            b.locator(".msg-bubble-user .kb-mention-pill", has_text="@产品规范库").wait_for()
            b.screenshot(path=str(OUT_DIR / "02e3-kb-shared-chip-dark.png"))
            b.locator('.kb-ref-chip [data-cmd="kbunbind"]').first.click()
            b.wait_for_function("() => document.querySelectorAll('.kb-ref-chip').length === 0")

            # Verify cleaned execution engine cascade popover (no redundant headers/subtitles/footer/默认 prefix)
            b.locator('.sb-newchat[data-cmd="newthread"]').click()
            b.locator('[data-picker-trigger="agentExecAgent"]').wait_for()
            trig_txt = b.locator('[data-picker-trigger="agentExecAgent"]').inner_text()
            assert not trig_txt.strip().startswith("默认 ·"), trig_txt
            b.locator('[data-picker-trigger="agentExecAgent"]').click()
            b.locator("#apPopover.is-exec-cascade .ap-cascade-panel.is-level-1").wait_for()
            b.wait_for_timeout(180)
            pop_txt = b.locator("#apPopover.is-exec-cascade .ap-cascade-panel.is-level-1").inner_text()
            for banned in ("调度模式与执行引擎", "自定义调度模式", "添加自定义调度策略", "直连三方", "直连模型", "恢复默认自动调度", "管理自定义调度策略"):
                assert banned not in pop_txt, f"Unexpected '{banned}' in popover: {pop_txt}"
            assert "agent" in pop_txt.lower() and "model" in pop_txt.lower(), pop_txt
            b.screenshot(path=str(OUT_DIR / "02e4-clean-engine-picker-dark.png"))
            b.keyboard.press("Escape")

            # Check Skills section inside Settings with tall overflowing list: scrolls cleanly inside .set-pane-scroll
            assert b.locator('#nav [data-key="skills"]').count() == 0, "Skills icon should be folded into Settings"
            b.evaluate("command('opensettings', 'set-sec-skills')")
            b.locator("#settingsModalRoot #set-sec-skills #skillsSearchInput").wait_for()
            b.wait_for_timeout(350)
            b.evaluate("""() => {
              const items = Array.from({length: 36}, (_, i) => ({
                id: 'demo-' + i, name: 'demo-skill-' + i, slug: 'demo-skill-' + i,
                description: 'Long list overflow check inside Settings Skills #' + i,
                scope: 'global', enabled: true, present_agents: ['codex', 'claude'],
                agents: { codex: { present: true, is_symlink: true, same_target: true }, claude: { present: true, is_symlink: true, same_target: true } }
              }));
              skillsState.loaded = true;
              skillsState.items = items;
              skillsState.summary = { total: items.length, global_count: items.length, agent_counts: { codex: items.length, claude: items.length, antigravity: 0, agents: 0 } };
              render();
            }""")
            b.wait_for_timeout(150)
            sk_pin = b.evaluate("""() => {
              const sc = document.querySelector('#settingsModalRoot .set-pane-scroll');
              return {
                scrollH: sc ? sc.scrollHeight : 0,
                clientH: sc ? sc.clientHeight : 0,
                rows: document.querySelectorAll('#settingsModalRoot #set-sec-skills .sk-row').length,
              };
            }""")
            assert sk_pin["rows"] >= 36 and sk_pin["scrollH"] > sk_pin["clientH"] + 200, sk_pin
            b.screenshot(path=str(OUT_DIR / "02f-skills-in-settings-dark.png"))
            b.evaluate("command('closesettings', '')")

            # 2. Running Task Queue Bar + Context Meter Pill (below answer, borderless compact model picker)
            b.evaluate(f"openSession('task', '{run_tid}')")
            b.locator("#officeComposerForm").wait_for()
            user_bubble_txt = b.locator(".cf-user-pill").first.inner_text()
            assert "第一阶段用 codex 调研架构" in user_bubble_txt and "延续参考对话" not in user_bubble_txt and "前序上下文" not in user_bubble_txt, user_bubble_txt
            b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx").wait_for()
            assert b.locator("#officeComposerForm .ap-ctx-pill").count() == 0
            assert b.locator(".session-answer-footer .ap-ctx-pill").count() == 0
            ctx_el = b.locator(".session-composer .ap-chat-footbar .ap-footbar-ctx")
            ctx_txt = ctx_el.inner_text()
            ctx_title = ctx_el.get_attribute("title") or ""
            assert "tokens" not in ctx_txt and "/" in ctx_txt and "%" in ctx_title, (ctx_txt, ctx_title)
            picker_box = b.evaluate("""() => {
              const btn = document.querySelector('[data-picker-trigger="sessionActiveAgent"]');
              if (!btn) return null;
              const cs = getComputedStyle(btn);
              const r = btn.getBoundingClientRect();
              return { borderTop: cs.borderTopWidth, height: r.height };
            }""")
            assert picker_box and picker_box["borderTop"] == "0px" and picker_box["height"] <= 28, picker_box
            assert b.locator('[data-cmd="queuecompose"]').count() == 0
            b.locator("#officeComposerInput").fill("/queue 排队测试指令一")
            b.locator("#officeComposerInput").press("Enter")
            b.locator(".ap-queue-bar .ap-queue-item").wait_for()
            assert "排队测试指令一" in b.locator(".ap-queue-bar").inner_text()
            # Edit queued message
            b.locator('.ap-queue-bar [data-cmd="queueedit"]').click()
            b.locator("#modal #queueeditform textarea").fill("排队测试指令一（已编辑）")
            b.locator('#modal #queueeditform button[type="submit"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            b.locator(".ap-queue-bar", has_text="排队测试指令一（已编辑）").wait_for()
            # Check composer vs stream horizontal alignment <= 1.5px
            align = b.evaluate("""() => {
              const st = document.querySelector('.session-workspace .session-stream')?.getBoundingClientRect();
              const comp = document.querySelector('#officeComposerForm')?.getBoundingClientRect();
              const qbar = document.querySelector('.ap-queue-bar')?.getBoundingClientRect();
              return {
                l: st && comp ? Math.abs(st.left - comp.left) : 999,
                r: st && comp ? Math.abs(st.right - comp.right) : 999,
                ql: qbar && comp ? Math.abs(qbar.left - comp.left) : 999
              };
            }""")
            assert align["l"] <= 1.5 and align["r"] <= 1.5 and align["ql"] <= 1.5, align
            b.screenshot(path=str(OUT_DIR / "03-session-queue-ctx-dark.png"))
            # Delete queued message
            b.locator('.ap-queue-bar [data-cmd="queuedel"]').click()
            b.wait_for_function("() => !document.querySelector('.ap-queue-bar')")
            # Send a mid-run supplement while task is running -> must appear BELOW active running work stream (never jump above)
            b.locator("#officeComposerInput").fill("运行中补充一条消息")
            b.locator("#officeComposerInput").press("Enter")
            b.locator('[data-cf-supplement="1"]', has_text="运行中补充一条消息").wait_for()
            sup_order = b.evaluate("""() => {
              const work = document.querySelector('.session-stream .cf-work-stream')?.getBoundingClientRect();
              const sup = document.querySelector('.session-stream [data-cf-supplement="1"]')?.getBoundingClientRect();
              return { workBottom: work ? work.bottom : -1, supTop: sup ? sup.top : -1 };
            }""")
            assert sup_order["workBottom"] > 0 and sup_order["supTop"] >= sup_order["workBottom"] - 2, sup_order
            b.screenshot(path=str(OUT_DIR / "03b-session-midrun-supplement-dark.png"))

            # 3. Interactive Subagent Q&A Card
            b.evaluate(f"openSession('task', '{qa_tid}')")
            b.locator(".ap-qa-card").wait_for()
            assert "请选择本轮报表导出格式" in b.locator(".ap-qa-card").inner_text()
            b.screenshot(path=str(OUT_DIR / "04-session-qa-card-dark.png"))
            b.locator('.ap-qa-card [data-qa-opt="1"]').click()
            b.locator('.ap-qa-card button[type="submit"]').click()
            b.wait_for_function("() => !document.querySelector('.ap-qa-card')")

            # 4. Settings: Devices (merged Tab Bridge + Remote Screen + SSH Nodes + Relay/Push)
            b.locator('#settingsNav [data-cmd="page"][data-key="settings"]').click()
            b.locator("#settingsModalRoot #set-sec-ai").wait_for()
            assert b.locator('#settingsModalRoot [data-cmd="settingsjump"][data-key="set-sec-computer"]').count() == 0
            b.locator('#settingsModalRoot [data-cmd="settingsjump"][data-key="set-sec-devices"]').click()
            b.locator('#settingsModalRoot [data-cmd="tabgrant"]').first.click()
            b.locator("#modal #tabgrantform").wait_for()
            _assert_no_bare_selects(b)
            b.locator('#modal #tabgrantform button[type="submit"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            b.locator('#settingsModalRoot [data-cmd="rscreenstart"]').click()
            b.locator('#settingsModalRoot [data-cmd="rscreenstop"]').wait_for()
            _assert_no_bare_selects(b)
            b.screenshot(path=str(OUT_DIR / "05-settings-computer-dark.png"))
            b.locator('#settingsModalRoot [data-cmd="rscreenstop"]').click()
            b.locator('#settingsModalRoot [data-cmd="tabrevoke"]').click()

            # 5. Settings: Devices + SSH Nodes + Relay/Push
            b.locator('#settingsModalRoot [data-cmd="sshnew"]').first.click()
            b.locator("#modal #sshnodeform").wait_for()
            _assert_no_bare_selects(b)
            b.locator('#modal #sshnodeform button[type="submit"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            b.locator('#settingsModalRoot [data-cmd="relaycfg"]').click()
            b.locator("#modal #relaycfgform").wait_for()
            _assert_no_bare_selects(b)
            b.locator('#modal #relaycfgform [name="push_webhook_url"]').fill("https://push.example.com/hook")
            b.locator('#modal #relaycfgform button[type="submit"]').click()
            b.wait_for_function("() => !document.getElementById('modal').open")
            b.screenshot(path=str(OUT_DIR / "06-settings-devices-dark.png"))
            b.locator('#settingsModalRoot [data-cmd="sshdel"]').click()
            b.locator('#settingsModalRoot button[data-cmd="closesettings"]').click()

            # 6. Mobile 390x844 Check
            a = open_paired_page(390, 844, "waves-mobile")
            a.evaluate("command('opensettings', 'set-sec-usage')")
            a.locator("#set-sec-usage #usagePage").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            a.screenshot(path=str(OUT_DIR / "07-mobile-usage-390.png"))

            # Re-open running task on mobile
            a.evaluate(f"openSession('task', '{run_tid}')")
            a.locator("#officeComposerForm").wait_for()
            assert a.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
            a.screenshot(path=str(OUT_DIR / "08-mobile-session-390.png"))

            browser.close()
        finally:
            server.shutdown()

    assert not errors, f"Console/CSP/Page errors: {errors}"
    print("WAVES_UI_E2E_OK", len(list(OUT_DIR.glob("*.png"))), "screenshots saved")


if __name__ == "__main__":
    main()
