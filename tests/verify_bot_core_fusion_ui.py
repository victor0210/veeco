"""End-to-end Playwright verification for Bot + Agent Core Fusion (Phase 1 + Phase 2)."""

import json
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

from workbench import bot_hub, providers, secretary_graph, secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, event, now, pack


def _setup_fixture(store: Store):
    with store.tx() as db:
        providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
        providers.update_onboarding_state(db, store.root, {"completed": True, "line": "veeco"}, local_desktop=True)
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
        db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('ops', 'ops-lab')")
        db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-fusion-verify"), now() + 1800))

        # 1. Single delivered multi-turn task with folded thinking/tool blocks
        single_id = create_candidate(
            db,
            {
                "line": "veeco",
                "title": "优化 Bot 与 Agent Core 融合详情流",
                "body": "请把 Agent Core 多轮上下文无缝整合到 Bot 任务详情里",
                "flow": "brief",
                "agent": "codex",
            },
        )
        confirm(db, [{"id": single_id, "version": 1}])
        t0 = now() - 180
        event(db, single_id, "turn_user", pack({"round": 1, "prompt": "第一轮：先梳理当前 Bot 与 Agent Core 的割裂点", "agent": "codex", "at": t0}))
        round1_blocks = [
            {"type": "tool_group", "tools": [{"name": "read_file", "kind": "read", "label": "阅读 static/bot.js", "status": "ok"}]},
            {"type": "text", "role": "final", "text": "第一轮结论：任务胶囊目前跳转至独立会话页，建议在 Bot 中央区原地内嵌。"},
        ]
        event(db, single_id, "turn_assistant", pack({"round": 1, "text": "第一轮结论：任务胶囊目前跳转至独立会话页，建议在 Bot 中央区原地内嵌。", "blocks": round1_blocks, "agent": "codex", "at": t0 + 40}))
        event(db, single_id, "turn_user", pack({"round": 2, "prompt": "第二轮：确认双右栏自动让位与思考过程默认折叠", "agent": "codex", "at": t0 + 60}))
        round2_blocks = [
            {"type": "tool_group", "tools": [{"name": "search", "kind": "search", "label": "巡检 static/views.js 右侧栏", "status": "ok"}]},
            {"type": "text", "role": "final", "text": "第二轮交付：已完成一体流融合与双右栏自动让位设计，思考与工具过程默认折叠可原地展开。"},
        ]
        event(db, single_id, "turn_assistant", pack({"round": 2, "text": "第二轮交付：已完成一体流融合与双右栏自动让位设计，思考与工具过程默认折叠可原地展开。", "blocks": round2_blocks, "agent": "codex", "at": t0 + 110}))
        db.execute("UPDATE tasks SET status='done', reason='', updated=? WHERE id=?", (t0 + 110, single_id))
        db.execute(
            "INSERT OR REPLACE INTO deliveries(task, body, created) VALUES(?,?,?)",
            (single_id, "第二轮交付：已完成一体流融合与双右栏自动让位设计，思考与工具过程默认折叠可原地展开。", t0 + 110),
        )

        bot_hub.record_task_in_bot_thread(
            db,
            user_text="请把 Bot 和 Agent Core 融合成一体流",
            target_line="veeco",
            candidate_id=single_id,
            task_id=single_id,
            confirmed=True,
            store_root=store.root,
        )

        # 2. Second project matter so all-lines view shows multiple project tags
        ops_id = create_candidate(
            db,
            {
                "line": "ops",
                "title": "巡检发布流水线缓存命中率",
                "body": "检查最近 24 小时 CI 缓存命中情况",
                "flow": "brief",
                "agent": "codex",
            },
        )
        confirm(db, [{"id": ops_id, "version": 1}])
        db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (now() - 20, ops_id))

        # 3. Multi-task DAG matter with a linked real task node
        dag_node_tid = create_candidate(
            db,
            {
                "line": "veeco",
                "title": "前端内嵌一体流组件实现",
                "body": "实现前端内嵌一体流与节点切换",
                "flow": "build",
                "agent": "codex",
            },
        )
        confirm(db, [{"id": dag_node_tid, "version": 1}])
        db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (now() - 10, dag_node_tid))

        secretary_prep.sync_matters_from_sources(db, store_root=store.root)
        single_mat = secretary_store.find_matter_by_fingerprint(db, "veeco", f"task:{single_id}")

        dag_mat = secretary_store.upsert_matter(
            db,
            source_fingerprint="dag:bot_core_fusion",
            line="veeco",
            title="Bot 与 Agent Core 深度融合专项",
            bucket="tracking",
            sub_bucket="running",
            digest_md="多节点并行推进融合改造。",
        )
        secretary_graph.upsert_matter_graph(
            db,
            dag_mat["id"],
            nodes=[
                {
                    "id": "nd_design",
                    "slug": "设计评审",
                    "title": "设计评审",
                    "stage_idx": 0,
                    "stage_label": "1 设计",
                    "status": "done",
                    "runner": "Codex",
                },
                {
                    "id": "nd_frontend",
                    "slug": "前端一体流",
                    "title": "前端一体流实现",
                    "stage_idx": 1,
                    "stage_label": "2 实现",
                    "status": "running",
                    "runner": "Codex",
                    "linked_task_id": dag_node_tid,
                },
            ],
            edges=[{"from_node": "nd_design", "to_node": "nd_frontend"}],
            replace=True,
        )

    return {
        "single_id": single_id,
        "single_matter_id": single_mat["id"],
        "ops_id": ops_id,
        "dag_matter_id": dag_mat["id"],
        "dag_node_id": "nd_frontend",
        "dag_node_tid": dag_node_tid,
    }


def verify(page, url: str, fx: dict, shots_dir: Path | None):
    if shots_dir:
        shots_dir.mkdir(parents=True, exist_ok=True)
    page.goto(url)
    r = page.request.post(f"{url}/api/pair", data={"code": "bot-fusion-verify", "device": "fusion-pw"})
    assert r.ok, r.status
    page.reload()
    page.wait_for_function("() => Boolean(data)")
    page.evaluate("() => command('page', 'bot')")
    page.wait_for_function("() => botState.threadLoaded && botState.loaded")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
    page.wait_for_timeout(240)

    # 1. Verify legacy Agent Session entry is still kept in left nav as fallback
    expect(page.locator('#nav [data-cmd="page"][data-key="agent"]')).to_be_visible()

    # 2. Verify fused task capsule (single entry, NO duplicate "查看事项" button, shows 2 轮 badge)
    bar = page.locator(f'[data-bot-key="followup:{fx["single_id"]}"]')
    expect(bar).to_be_visible()
    expect(bar.locator(".bot-task-followup-jump")).to_have_count(0)
    expect(bar.locator(".bot-task-followup-rounds")).to_contain_text("2 轮")
    expect(bar.locator(".bot-task-followup-line")).to_contain_text("veeco")

    # 3. Verify right task panel hides trailing project tags at rest in "全部工作线" view and reveals on hover
    if shots_dir:
        page.screenshot(path=shots_dir / "01-bot-chat-and-panel-dark.png")
    page.locator("#botTaskPanel .bot-v4-filter-btn").click()
    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"][data-filter-sub="all"]').click()
    page.wait_for_function("() => botState.tab === 'tracking' && !botState.loading")
    assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Switching to 仅进行中 filter must not hijack Bot chat"
    proj_tags_all = page.locator("#botTaskPanel .bot-row-top-line > .bot-row-proj")
    assert proj_tags_all.count() >= 1, "Expected hover-ready project tags in all-lines view"
    assert proj_tags_all.evaluate_all("els => els.every(el => getComputedStyle(el).display === 'none')"), "Project tags must stay hidden at rest"
    assert page.locator("#botTaskPanel .bot-matter-row .bot-matter-main").first.get_attribute("data-tip-meta")

    # 4. Verify filtering to single project ('veeco'):
    #    - trailing .bot-row-proj hides automatically
    #    - soft default project preference chip appears above Bot main chat composer
    #    - clicking × dismisses soft preference while keeping right panel filtered
    page.evaluate("""() => {
      const sel = document.getElementById('botV4LinePicker');
      sel.value = 'veeco';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    page.wait_for_function("() => botState.line === 'veeco' && !botState.loading")
    assert page.evaluate("() => botState.rightMode === 'chat'"), "Filtering work line from Bot chat must stay in chat"
    expect(page.locator("#botTaskPanel .bot-row-top-line > .bot-row-proj")).to_have_count(0)
    soft_chip = page.locator(".bot-soft-line-chip")
    expect(soft_chip).to_be_visible()
    expect(soft_chip).to_contain_text("默认项目：veeco")
    if shots_dir:
        page.screenshot(path=shots_dir / "01b-bot-soft-line-pref-dark.png")
    soft_chip.locator('[data-cmd="botdismisssoftline"]').click()
    expect(page.locator(".bot-soft-line-chip")).to_have_count(0)
    assert page.evaluate("() => botState.line === 'veeco' && botState.softLinePrefDismissed === true")
    # Re-selecting 'veeco' re-enables soft preference cleanly
    page.evaluate("""() => {
      const sel = document.getElementById('botV4LinePicker');
      sel.value = '';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    page.wait_for_function("() => botState.line === '' && !botState.loading")
    page.evaluate("""() => {
      const sel = document.getElementById('botV4LinePicker');
      sel.value = 'veeco';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    page.wait_for_function("() => botState.line === 'veeco' && !botState.loading && !botState.softLinePrefDismissed")
    expect(page.locator(".bot-soft-line-chip")).to_be_visible()

    # Reset back to all lines
    page.evaluate("""() => {
      const sel = document.getElementById('botV4LinePicker');
      sel.value = '';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    }""")
    page.wait_for_function("() => botState.line === '' && !botState.loading")

    # 5. Click fused task capsule -> opens embedded Agent Core detail IN-PLACE (no jump to page='session')
    bar.locator(".bot-task-followup-main").click()
    page.wait_for_function("() => Boolean(document.getElementById('sessionScroll')) && document.querySelectorAll('#sessionScroll .turn-pair').length >= 1")
    assert page.evaluate("() => page === 'bot'"), "Must stay inside Bot page!"

    # Verify topbar "← 返回 Bot 对话" button
    back_btn = page.locator('#appTitlebar [data-cmd="botbacktochat"]')
    expect(back_btn).to_be_visible()
    expect(back_btn).to_contain_text("返回 Bot 对话")

    # Verify unified stream has both Round 1 and Round 2, and thinking/tool fold is collapsed by default and expandable
    expect(page.locator("#sessionScroll")).to_contain_text("第一轮结论")
    expect(page.locator("#sessionScroll")).to_contain_text("第二轮交付")
    worked_folds = page.locator("#sessionScroll details.a2ui-worked-fold")
    assert worked_folds.count() >= 1, "Expected default-folded tool/thinking details"
    expect(worked_folds.first).not_to_have_attribute("open", "")
    worked_folds.first.locator("summary.a2ui-worked-sum").click()
    expect(worked_folds.first).to_have_attribute("open", "")

    # Verify direct Agent Core followup composer is mounted at bottom and zero duplicate reopen_verify buttons
    assert page.locator('[data-cmd="botmatteract"][data-action="reopen_verify"]').count() <= 1, "Duplicate reopen_verify buttons rendered!"
    expect(page.locator("#sessionFollowupForm")).to_be_visible()
    expect(page.locator("#sessionFollowupInput")).to_be_visible()

    # Check content & composer pixel alignment <= 1.5px
    align_diff = page.evaluate("""() => {
      const s = document.querySelector('#sessionScroll .session-stream').getBoundingClientRect();
      const c = document.getElementById('sessionFollowupForm').getBoundingClientRect();
      return Math.max(Math.abs(s.left - c.left), Math.abs(s.right - c.right));
    }""")
    assert align_diff <= 1.5, f"Embedded stream/composer misaligned by {align_diff}px"
    if shots_dir:
        page.screenshot(path=shots_dir / "02-embedded-core-dark.png")

    # 6. Verify dual right-panel auto-yield (open #contextSidePanel -> #botTaskPanel auto-collapses; close -> restores)
    assert page.evaluate("() => !document.getElementById('botTaskPanel').classList.contains('is-collapsed')")
    page.evaluate("() => setCtxPanelOpen(true)")
    assert page.evaluate("() => document.getElementById('botTaskPanel').classList.contains('is-collapsed') && botState._autoYieldedRightPanel === true")
    page.evaluate("() => setCtxPanelOpen(false)")
    assert page.evaluate("() => !document.getElementById('botTaskPanel').classList.contains('is-collapsed') && botState._autoYieldedRightPanel === false")

    # 7. Verify direct Agent Core followup inside Bot stays in-place and updates capsule status when returning!
    page.fill("#sessionFollowupInput", "第三轮：顺手检查移动端对齐")
    page.locator("#sessionFollowupSend").click()
    page.wait_for_function("() => Boolean(document.getElementById('officeComposerForm'))", timeout=5000)
    assert page.evaluate("() => page === 'bot'"), "Submitting embedded followup must stay in Bot!"

    # Return to Bot main chat -> verify capsule refreshed in-place to 3 轮
    back_btn.click()
    page.wait_for_function("() => botState.rightMode === 'chat'")
    expect(bar.locator(".bot-task-followup-rounds")).to_contain_text("3 轮")

    # 8. Phase 2 Multi-task DAG: open DAG matter -> default composer is direct node Agent Core, click × switches to global Bot scheduling
    page.evaluate("(mid) => handleBotCommand('botselectmatter', mid)", fx["dag_matter_id"])
    page.wait_for_function("() => Boolean(document.querySelector('[data-graph-host]')) && Boolean(document.getElementById('officeComposerForm'))", timeout=5000)
    expect(page.locator('.bot-dag-target-bar [data-cmd="botdagswitchglobal"]')).to_be_visible()
    if shots_dir:
        page.screenshot(path=shots_dir / "03-dag-node-direct-dark.png")

    # Click × on inline node pill -> switches to global Bot scheduling (#agentForm + 切回直连 button)
    page.locator('.bot-dag-target-bar [data-cmd="botdagswitchglobal"]').click()
    expect(page.locator("#agentForm")).to_be_visible()
    expect(page.locator('[data-cmd="botdagswitchnode"]')).to_be_visible()
    # Click back to node-direct -> restores #officeComposerForm
    page.locator('[data-cmd="botdagswitchnode"]').click()
    expect(page.locator("#officeComposerForm")).to_be_visible()

    # 9. Light theme + Mobile 390x844 visual verification & zero bare <select>
    page.evaluate("(tid) => handleBotCommand('botopentaskdetail', tid)", fx["single_id"])
    page.wait_for_function("() => Boolean(document.getElementById('sessionScroll'))")
    page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
    page.wait_for_timeout(240)
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => !s.closest('.select-pill.is-custom-picker') && s.offsetParent !== null).length""")
    assert bare_selects == 0, f"Found {bare_selects} bare visible <select> elements"
    if shots_dir:
        page.screenshot(path=shots_dir / "04-embedded-core-light.png")

    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); render(); }")
    page.wait_for_timeout(240)
    expect(page.locator('.bot-v4-topbar [data-cmd="botbacktochat"]')).to_be_visible()
    overflow_x = page.evaluate("() => document.documentElement.scrollWidth - window.innerWidth")
    assert overflow_x <= 2, f"Mobile horizontal overflow: {overflow_x}px"
    if shots_dir:
        page.screenshot(path=shots_dir / "05-embedded-core-mobile.png")


def main():
    shots_env = os.environ.get("VEECO_BOT_FUSION_SHOTS", "")
    shots_dir = Path(shots_env) if shots_env else None
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder)
        fx = _setup_fixture(store)
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                verify(page, url, fx, shots_dir)
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
    print("bot-core-fusion-ui: ok")


if __name__ == "__main__":
    main()
