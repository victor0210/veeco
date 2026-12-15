"""Playwright E2E & visual verification for Veeco Secretary (Veeco Bot v4).

Covers:
1. Matter conversation view (Desktop Light) — 52-alert collapse, L2 cooldown bar, collapsible evidence, Dots pill composer, <= 1.5px alignment
2. Matter conversation view (Desktop Dark) — high-contrast monochrome + signal red
3. Tracking 20-node DAG compact smart-fold view + direct frameless node live stream + inline node pill
4. Tracking 20-node DAG panoramic full-canvas view + BFS causal lineage highlight + minimap + bottom ticker
5. Collapsed 40px left-anchor strip + blocked node (`prod-whitelist`) + inline red unblock bar
6. Habits & Rules page — topbar cooldown / auto-pause + Track B proposal approve + Track A habits
7. Shared model selector alongside the pill composer
8. Mobile 390x844 viewport — zero horizontal overflow, collapsed 40px strip, full-width stream & pill composer
9. Work-line picker and IME composition survive background workspace updates
"""
from __future__ import annotations

import os
import re
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import (
    providers,
    secretary_autonomy as sa,
    secretary_graph as sg,
    secretary_store as ss,
    stream_bus,
    task_todolist,
)
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_BOT_UI_SHOTS", "/tmp/veeco-bot-v4-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _assert_v4_invariants(page, *, check_alignment: bool = False) -> None:
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
      const cs = getComputedStyle(s);
      const r = s.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
    }).length""")
    assert bare_selects == 0, f"Found visible bare <select>: {bare_selects}"

    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"Horizontal overflow detected: {overflow}px"

    if check_alignment:
        align = page.evaluate("""() => {
          const stream = document.querySelector('#sessionScroll .session-stream') || document.querySelector('.bot-v4-stream-inner');
          const comp = document.querySelector('#sessionFollowupForm, #officeComposerForm') || document.querySelector('.bot-v4-composer-dock .composer-inner');
          if (!stream || !comp) return null;
          const sr = stream.getBoundingClientRect();
          const fr = comp.getBoundingClientRect();
          return { left: Math.abs(sr.left - fr.left), right: Math.abs(sr.right - fr.right) };
        }""")
        assert align is not None, "Missing stream / composer container"
        assert align["left"] <= 1.5 and align["right"] <= 1.5, f"Stream/composer misalignment: {align}"


def _assert_spinner_animation_stability(page, matter_id: str, task_id: str) -> None:
    page.wait_for_function("() => _botGraphEs?.readyState === EventSource.OPEN && ((_botNodeEs?.readyState === EventSource.OPEN) || (typeof _taskStreamES !== 'undefined' && _taskStreamES?.readyState === EventSource.OPEN)) && !_botWsPromise")
    t0 = page.evaluate("""() => {
      const railSpin = document.querySelector('.bot-v4-rail .bg-st-ico.is-running, .bot-v4-rail .a2ui-live-glyph');
      const graphSpin = document.querySelector('[data-graph-host="compact"] .bg-st-ico.is-running');
      const titleSpin = document.querySelector('#appTitlebar .bg-st-ico.is-running');
      const statusSpin = document.querySelector('.bot-node-status-pill .bg-st-ico.is-running');
      window.__botSpinRefs = { railSpin, graphSpin, titleSpin, statusSpin };
      const getT = el => {
        if (!el) return -1;
        const direct = el.getAnimations?.()[0];
        if (direct) return Number(direct.currentTime || 0);
        const sub = el.getAnimations?.({ subtree: true })?.[0];
        return sub ? Number(sub.currentTime || 0) : -1;
      };
      return {
        hasAll: Boolean(railSpin && graphSpin && titleSpin && statusSpin),
        railTime: getT(railSpin),
        graphTime: getT(graphSpin),
        titleTime: getT(titleSpin),
        statusTime: getT(statusSpin),
      };
    }""")
    assert t0["hasAll"] and t0["railTime"] >= 0 and t0["graphTime"] >= 0 and t0["titleTime"] >= 0 and t0["statusTime"] >= 0, f"Missing running spinners: {t0}"

    page.wait_for_timeout(220)
    with page.expect_response(lambda res: "/api/bot/v4/workspace?" in res.url and res.ok):
        sg.publish_graph_event(matter_id, {"type": "node_update", "node_id": "n11"})
    page.wait_for_function("() => !_botWsPromise")
    page.evaluate("async () => { await refresh(true); await loadBotWorkspace(true); }")
    page.wait_for_timeout(120)

    t1 = page.evaluate("""() => {
      const railSpin = document.querySelector('.bot-v4-rail .bg-st-ico.is-running, .bot-v4-rail .a2ui-live-glyph');
      const graphSpin = document.querySelector('[data-graph-host="compact"] .bg-st-ico.is-running');
      const titleSpin = document.querySelector('#appTitlebar .bg-st-ico.is-running');
      const statusSpin = document.querySelector('.bot-node-status-pill .bg-st-ico.is-running');
      const r = window.__botSpinRefs || {};
      const getT = el => {
        if (!el) return -1;
        const direct = el.getAnimations?.()[0];
        if (direct) return Number(direct.currentTime || 0);
        const sub = el.getAnimations?.({ subtree: true })?.[0];
        return sub ? Number(sub.currentTime || 0) : -1;
      };
      return {
        sameRail: railSpin === r.railSpin,
        sameGraph: graphSpin === r.graphSpin,
        sameTitle: titleSpin === r.titleSpin,
        sameStatus: statusSpin === r.statusSpin,
        railTime: getT(railSpin),
        graphTime: getT(graphSpin),
        titleTime: getT(titleSpin),
        statusTime: getT(statusSpin),
      };
    }""")
    assert t1["sameRail"] and t1["sameGraph"] and t1["sameTitle"] and t1["sameStatus"], f"Running spinner DOM replaced on poll/graph update: {t1}"
    assert t1["railTime"] > t0["railTime"] and t1["graphTime"] > t0["graphTime"] and t1["titleTime"] > t0["titleTime"] and t1["statusTime"] > t0["statusTime"], f"Running spinner animation reset on poll/graph update: t0={t0} t1={t1}"

    page.wait_for_timeout(220)
    stream_bus.publish(task_id, "text_delta", {"delta": "\n[14:17:09] in-place stream probe ok\n"})
    page.wait_for_function(
        "() => ((document.querySelector('#sessionScroll')?.textContent || '') + (document.querySelector('.bot-node-term-box')?.textContent || '') + (document.querySelector('[data-bot-live-preview]')?.textContent || '')).includes('in-place stream probe ok')",
        timeout=5000,
    )
    page.wait_for_timeout(80)

    t2 = page.evaluate("""() => {
      const railSpin = document.querySelector('.bot-v4-rail .bg-st-ico.is-running, .bot-v4-rail .a2ui-live-glyph');
      const graphSpin = document.querySelector('[data-graph-host="compact"] .bg-st-ico.is-running');
      const titleSpin = document.querySelector('#appTitlebar .bg-st-ico.is-running');
      const statusSpin = document.querySelector('.bot-node-status-pill .bg-st-ico.is-running');
      const r = window.__botSpinRefs || {};
      const getT = el => {
        if (!el) return -1;
        const direct = el.getAnimations?.()[0];
        if (direct) return Number(direct.currentTime || 0);
        const sub = el.getAnimations?.({ subtree: true })?.[0];
        return sub ? Number(sub.currentTime || 0) : -1;
      };
      return {
        sameRail: railSpin === r.railSpin,
        sameGraph: graphSpin === r.graphSpin,
        sameTitle: titleSpin === r.titleSpin,
        sameStatus: statusSpin === r.statusSpin,
        railTime: getT(railSpin),
        graphTime: getT(graphSpin),
        titleTime: getT(titleSpin),
        statusTime: getT(statusSpin),
      };
    }""")
    assert t2["sameRail"] and t2["sameGraph"] and t2["sameTitle"] and t2["sameStatus"], f"Running spinner DOM replaced on SSE text_delta: {t2}"
    assert t2["railTime"] > t1["railTime"] and t2["graphTime"] > t1["graphTime"] and t2["titleTime"] > t1["titleTime"] and t2["statusTime"] > t1["statusTime"], f"Running spinner animation reset on SSE text_delta: t1={t1} t2={t2}"


def _assert_live_input_stability(page, matter_id: str, *, menu: bool = True, composer: bool = True) -> None:
    def update_graph():
        with page.expect_response(lambda res: "/api/bot/v4/workspace?" in res.url and (res.ok or res.status == 304)):
            sg.publish_graph_event(matter_id, {"type": "node_update", "node_id": "n11"})
        page.wait_for_function("() => !_botWsPromise")

    page.wait_for_function("() => _botGraphEs?.readyState === EventSource.OPEN && !_botWsPromise")
    if menu:
        trigger = page.locator('[data-picker-trigger="botV4LinePicker"]')
        trigger.click()
        popover = page.locator('#apPopover[data-for-select="botV4LinePicker"]')
        popover.wait_for(state="visible")
        open_menu = popover.element_handle()
        update_graph()
        assert open_menu.evaluate("menu => menu.isConnected"), "Graph updates closed the work-line menu"
        page.evaluate("() => loadBotOverview(true)")
        assert open_menu.evaluate("menu => menu.isConnected"), "Workspace refresh closed the work-line menu"
        assert trigger.get_attribute("aria-expanded") == "true"
        page.screenshot(path=str(OUT_DIR / "09-work-line-menu-during-live-update.png"))
        page.keyboard.press("Escape")
        popover.wait_for(state="detached")
        page.wait_for_function("() => !_deferredInteractionRender")
        trigger.click()
        trigger.click()
        popover.wait_for(state="detached")

        trigger.click()
        page.evaluate("() => loadBotOverview(true)")
        outside_button = page.locator('.bot-v4-rail [data-cmd="botv4togglesearch"]')
        box = outside_button.bounding_box()
        assert box is not None
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        popover.wait_for(state="detached")
        outside_button.focus()
        search_button = outside_button.element_handle()
        page.evaluate("() => loadBotOverview(true)")
        assert search_button.evaluate("el => el.isConnected"), "Render replaced the outside click target before pointerup"
        page.mouse.up()
        search = page.locator("#botV4SearchInput")
        search.wait_for()
        search.focus()
        term = page.evaluate("() => botState.activeDetail.matter.title.slice(0, 3)")
        cdp = page.context.new_cdp_session(page)
        try:
            cdp.send("Input.imeSetComposition", {"text": "shi", "selectionStart": 3, "selectionEnd": 3})
            page.evaluate("() => loadBotOverview(true)")
            assert search.input_value() == "shi" and page.evaluate("() => !botState.query")
            with page.expect_response(lambda res: "/api/bot/v4/workspace?" in res.url and "&q=" in res.url and res.ok):
                cdp.send("Input.insertText", {"text": term})
            page.wait_for_function("() => !_botWsPromise")
            assert search.input_value() == term
        finally:
            cdp.detach()
        outside_button.click()
        search.wait_for(state="detached")
        page.wait_for_function("() => !_botWsPromise")

    if composer:
        editor = page.locator("#officeComposerInput, #sessionFollowupInput, #agentInput").first
        editor.focus()
        original = editor.element_handle()
        cdp = page.context.new_cdp_session(page)
        try:
            cdp.send("Input.imeSetComposition", {"text": "ni", "selectionStart": 2, "selectionEnd": 2})
            update_graph()
            assert original.evaluate("el => document.activeElement === el"), "Graph updates replaced the composing editor"
            page.evaluate("() => loadBotOverview(true)")
            assert original.evaluate("el => document.activeElement === el"), "Workspace refresh replaced the composing editor"
            cdp.send("Input.imeSetComposition", {"text": "nihao", "selectionStart": 5, "selectionEnd": 5})
            assert editor.input_value() == "nihao", "The original composition ended early"
            assert page.evaluate("() => !isChatSending"), "Composition triggered a send"
            cdp.send("Input.insertText", {"text": "你好"})
            page.wait_for_function("() => !_deferredInteractionRender")
            assert editor.input_value() == "你好", "Deferred render dropped the committed draft"
            assert original.evaluate("el => el.isConnected && document.activeElement === el"), "Composer editor lost focus or was unnecessarily replaced"
            editor.fill("")
        finally:
            cdp.detach()


def _seed_20_nodes(db, matter_id: str, line: str = "vmeg", focus_task_id: str = "") -> None:
    nodes = [
        {"id": "n01", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "mx-funnel-audit", "status": "done", "runner": "Claude"},
        {"id": "n02", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "legal-copy-check", "status": "done", "runner": "Claude"},
        {"id": "n03", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "schema-v2-spec", "status": "done", "runner": "Claude", "progress_text": "上游契约"},
        {"id": "n04", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "pricing-offer-rules", "status": "done", "runner": "Claude"},
        {"id": "n05", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "i18n-es-mx-keys", "status": "done", "runner": "Codex"},
        {"id": "n06", "stage_idx": 0, "stage_label": "01 调研与契约", "slug": "event-taxonomy", "status": "done", "runner": "Claude"},
        {"id": "n07", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "checkout-track", "status": "done", "runner": "Claude"},
        {"id": "n08", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "refund-api", "status": "done", "runner": "Claude", "progress_text": "已交付"},
        {"id": "n09", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "offer-engine-rpc", "status": "done", "runner": "Codex"},
        {"id": "n10", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "es-mx-copy-bundle", "status": "done", "runner": "Claude"},
        {"id": "n11", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "cancel-modal-ui", "status": "running", "runner": "Codex", "progress_text": "85%"},
        {"id": "n12", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "retry-queue-worker", "status": "running", "runner": "Claude", "progress_text": "60%"},
        {"id": "n13", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "prod-whitelist", "status": "blocked", "runner": "SRE", "error_summary": "缺线上白名单权限"},
        {"id": "n14", "stage_idx": 1, "stage_label": "02 并行开发", "slug": "billing-webhook-guard", "status": "waiting", "runner": "Codex", "progress_text": "等待 retry-queue"},
        {"id": "n15", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "api-contract-test", "status": "done", "runner": "Codex"},
        {"id": "n16", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "cancel-modal-e2e", "status": "running", "runner": "Codex", "progress_text": "3/4 用例", "linked_task_id": focus_task_id},
        {"id": "n17", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "webhook-replay-e2e", "status": "running", "runner": "Claude", "progress_text": "1/3"},
        {"id": "n18", "stage_idx": 2, "stage_label": "03 联调与回归", "slug": "mx-sandbox-pay", "status": "blocked", "runner": "Codex", "error_summary": "沙箱商户证书过期"},
        {"id": "n19", "stage_idx": 3, "stage_label": "04 发布与验收", "slug": "canary-rollout-mx", "status": "waiting", "runner": "Release", "progress_text": "等待联调节点通过"},
        {"id": "n20", "stage_idx": 3, "stage_label": "04 发布与验收", "slug": "merge-acceptance", "status": "waiting", "runner": "Veeco", "progress_text": "汇总生成最终验收单"},
    ]
    edges = [
        {"src": "n01", "dst": "n07"}, {"src": "n03", "dst": "n08"}, {"src": "n03", "dst": "n09"},
        {"src": "n03", "dst": "n11"}, {"src": "n05", "dst": "n10"}, {"src": "n06", "dst": "n13"},
        {"src": "n06", "dst": "n14"}, {"src": "n08", "dst": "n16"}, {"src": "n11", "dst": "n16"},
        {"src": "n09", "dst": "n15"}, {"src": "n12", "dst": "n17"}, {"src": "n13", "dst": "n18"},
        {"src": "n16", "dst": "n19"}, {"src": "n17", "dst": "n20"}, {"src": "n18", "dst": "n20"},
        {"src": "n19", "dst": "n20"},
    ]
    sg.upsert_matter_graph(db, matter_id, line=line, nodes=nodes, edges=edges, replace=True)


def run() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco-bot-v4-ui-") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ):
        store = Store(Path(tmp))
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "vmeg"}, local_desktop=True)
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg', 'VMEG')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('growth', '增长实验')")
                stamp = now()

                # 1. Seed 52 Feishu 500 alerts -> collapsed to 1 urgent matter
                db.executemany(
                    """INSERT INTO feishu_proxy_items
                       (id, chat_id, chat_name, target_line_id, item_kind, status,
                        summary, draft_body, source_excerpt, self_review_json, source_msg_ids_json, created_at, updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    [
                        (
                            f"fp_500_{i}", "chat_pay_alert", "支付监控", "vmeg", "muted_digest", "pending",
                            "支付回调接口 500 报错 · 疑关联 PR #418", "",
                            "08:20 起 /v2/pay/callback 连续报 500，影响约 3.1% 订单，集中在墨西哥与美区 webhook 超时二次重试",
                            "{}", "[]", stamp - i, stamp - i,
                        )
                        for i in range(52)
                    ],
                )
                # 2. Seed decision & verify matters
                create_candidate(db, {"line": "vmeg", "title": "达人 lauv1427 归属转给马天雪", "body": "请确认调整达人归属关系", "priority": "normal"})
                t_done = create_candidate(db, {"line": "vmeg", "title": "支付接口单测补齐 · 24/24 通过", "body": "单测补齐"})
                confirm(db, [{"id": t_done, "version": 1}])
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp - 60, t_done))
                db.execute("INSERT INTO deliveries(task, body, hash, created) VALUES(?, ?, '', ?)", (t_done, "已补齐 24 条支付回调单测并全绿通过。", stamp - 60))

                # 3. Seed 20-node tracking matter (with real linked task + todolist + diff + live stream for n16)
                t_e2e = create_candidate(
                    db,
                    {
                        "line": "vmeg",
                        "title": "cancel-modal-e2e",
                        "body": "已基于上游 `refund_offer_accepted` 补齐墨西哥站取消弹窗埋点与 4 条回归用例，正在跑 Playwright 校验：",
                        "flow": "build",
                        "agent": "codex",
                    },
                )
                confirm(db, [{"id": t_e2e, "version": 1}])
                db.execute("UPDATE tasks SET status='running', stage=2, updated=? WHERE id=?", (stamp - 15, t_e2e))
                db.execute(
                    """INSERT INTO task_turn_changes(id, task, line, round, files_count, added, removed, summary_json, diff_json, created, updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                    ("tc_e2e_1", t_e2e, "vmeg", 1, 2, 110, 6, '{"headline":"cancel-modal-e2e"}', "[]", stamp - 30, stamp - 30),
                )
                task_todolist.save_todolist(
                    db,
                    t_e2e,
                    {
                        "items": [
                            {"id": "s1", "title": "曝光触发 `cancel_retention_viewed`", "status": "done", "stage": 2, "note": "1.4s"},
                            {"id": "s2", "title": "点击折扣挽留上报 `offer_clicked`", "status": "done", "stage": 2, "note": "1.9s"},
                            {"id": "s3", "title": "放弃挽留二次确认上报 `cancel_confirmed`", "status": "in_progress", "stage": 2, "note": "running"},
                            {"id": "s4", "title": "网络超时兜底队列重传 `retry_flushed`", "status": "pending", "stage": 2, "note": "queued"},
                        ]
                    },
                )
                stream_bus.start_stage(t_e2e, phase="联调与回归", runner="codex")
                stream_bus.publish(
                    t_e2e,
                    "text_delta",
                    {
                        "delta": "\n".join(
                            [
                                '[14:17:02] click button[data-testid="confirm-cancel-subscription"]',
                                "[14:17:03] intercept POST /v2/events/batch 200 OK (184ms)",
                                '[14:17:03] assert payload.event == "cancel_confirmed" && refund_offer_accepted == false ✓',
                                "[14:17:04] waiting for retention modal unmount & beacon flush...",
                            ]
                        )
                    },
                )
                m_track = ss.upsert_matter(
                    db,
                    line="vmeg",
                    bucket="tracking",
                    sub_bucket="blocked",
                    title="墨西哥站退款挽留全链路重构",
                    one_line_meta="11/20",
                    digest_md="20 节点并行推进中，当前 2 个节点受阻待放行。",
                    priority_score=92,
                )
                _seed_20_nodes(db, m_track["id"], line="vmeg", focus_task_id=t_e2e)
                ss.upsert_matter(db, line="growth", bucket="tracking", sub_bucket="running", title="Veeco 桌面冷启动耗时剖析", one_line_meta="单任务", priority_score=70)
                ss.upsert_matter(db, line="vmeg", bucket="tracking", sub_bucket="waiting_ext", title="等漆鑫回传 6 个页面口径修订版", one_line_meta="2h前催", priority_score=65)
                # 3b. Seed low-priority info items (tucked into Inbox, hidden from default unified 'all' view)
                ss.upsert_matter(
                    db,
                    line="vmeg",
                    bucket="info",
                    sub_bucket="digest",
                    title="周报汇总机器人：本周发布记录 6 条",
                    one_line_meta="6条",
                    digest_md="已自动归并 6 条低优先群播报，默认收进信息箱不打扰主事项流。",
                    priority_score=35,
                )
                ss.upsert_matter(
                    db,
                    line="vmeg",
                    bucket="info",
                    sub_bucket="muted",
                    title="Staging 定时压测常规完成播报",
                    one_line_meta="已静默",
                    digest_md="命中自动静默规则，已收进信息箱。",
                    priority_score=15,
                )

                # 4. Seed Track B pending proposals + Track A habits + active cooldown item (via one temp approved prop)
                ss.create_proposal(
                    db,
                    {
                        "line": "vmeg",
                        "action_kind": "feishu_reply",
                        "title": "常规排期与会议询问 → 按空闲时段自动回复",
                        "scope_desc": "飞书私聊 · 仅内部同事 · 过去 14 天 9/9 零改稿",
                        "status": "pending",
                    },
                )
                ss.create_proposal(
                    db,
                    {
                        "line": "vmeg",
                        "action_kind": "readonly_research",
                        "title": "低风险只读查询（达人归属 / 埋点核对）→ 自动派 Agent 预查",
                        "scope_desc": "站内只读 · 查完归入待验收 · 近 7 天 6/6 直接放行",
                        "status": "pending",
                    },
                )
                # Approved helper proposal to showcase live L2 cooldown bar in left rail
                cd_prop = ss.create_proposal(
                    db,
                    {
                        "line": "vmeg",
                        "action_kind": "feishu_reply",
                        "title": "内部排期快捷确认",
                        "scope_desc": "飞书私聊 · 已启用 2 分钟冷静期",
                        "status": "approved",
                    },
                )
                sa.enqueue_cooldown(
                    db,
                    matter_id="mat_cd_demo",
                    line="vmeg",
                    proposal_id=cd_prop["id"],
                    action_kind="feishu_reply",
                    target_ref="chat_demo",
                    title="回复张宁：下午 3 点可以过方案",
                    payload={"chat_id": "chat_demo", "reply_text": "下午 3 点可以过方案"},
                    cooldown_seconds=118,
                )
                sa.learn_filter_habit(db, line="vmeg", keywords=["Staging"], action="mute", title="Staging 定时压测告警 → 自动静默", origin="auto_learned")
                sa.learn_filter_habit(db, line="vmeg", keywords=["支付", "500"], action="urgent", title="含「支付 / 500 / 线上阻断」→ 强制置顶急件", origin="user_explicit")
                ss.create_habit(db, {"line": "vmeg", "kind": "tone", "title": "对内部同事：结论先行、去客套、少感叹号", "instruction_text": "对内部同事直接给结论", "origin": "auto_learned"})
                ss.create_habit(db, {"line": "vmeg", "kind": "tone", "title": "收到 PDF / Wiki：先提炼 3 条核心变动", "instruction_text": "先提炼 3 条核心变动", "origin": "user_explicit"})

                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("bot-v4-ui"), stamp + 1800))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            base = f"http://127.0.0.1:{port}"
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.goto(base + "/", wait_until="networkidle")
                    page.evaluate("""async () => {
                      await fetch('/api/pair', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ code: 'bot-v4-ui', device: 'bot-v4-pw' })
                      });
                    }""")
                    page.reload(wait_until="networkidle")
                    # Switch to normal Chat page so .sb-pane (#sbBotPin) is visible (matches user screenshot 1)
                    page.locator('.sb-rail-btn[data-cmd="page"][data-key="agent"], [data-cmd="page"][data-key="agent"]').first.click()
                    page.wait_for_selector('#sbBotPin .sb-bot-pin', state='visible', timeout=8000)
                    pin_metrics = page.evaluate("""() => {
                      const btn = document.querySelector('#sbBotPin .sb-bot-pin');
                      const name = btn?.querySelector('.sb-bot-name');
                      const prev = btn?.querySelector('.sb-bot-preview');
                      if (!btn || !name || !prev) return { ok: false };
                      const br = btn.getBoundingClientRect();
                      const nr = name.getBoundingClientRect();
                      const pr = prev.getBoundingClientRect();
                      return {
                        ok: true,
                        btnHeight: Math.round(br.height),
                        stacked: pr.top >= nr.bottom - 2,
                        previewText: prev.textContent.trim(),
                      };
                    }""")
                    assert pin_metrics.get("ok"), f"#sbBotPin missing .sb-bot-name/.sb-bot-preview: {pin_metrics}"
                    assert pin_metrics["stacked"], f"#sbBotPin title & preview must stack vertically: {pin_metrics}"
                    assert pin_metrics["btnHeight"] <= 64, f"#sbBotPin card height bloated: {pin_metrics}"
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "00a-sidebar-bot-pin-dark.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(150)

                    page.locator('.sb-bot-pin, [data-cmd="page"][data-key="bot"]').first.click()
                    page.wait_for_selector('.bot-v4-shell', timeout=8000)
                    page.wait_for_selector('.bot-v4-newchat.is-active', timeout=8000)
                    page.wait_for_selector('.bot-matter-row', timeout=8000)
                    page.wait_for_timeout(400)

                    # Shot 0: Free unbound chat landing (Light) — no forced matter focus, unified 'all' view without 3-tab bar
                    assert page.locator('.bot-above-focus-chip').count() == 0, "Free chat landing must not force-bind a matter"
                    assert page.locator('.bot-v4-tabs').count() == 0, "Legacy 3-tab bar must be removed"
                    assert page.evaluate("() => botState.tab === 'all'"), "Default view must be unified 'all'"
                    assert page.locator('.bot-v4-filter-bar').count() == 0, "Default 'all' view must not show redundant filter strip"
                    # Unified 'all' view shows todo + tracking groups together in urgency order (e.g. urgent/decision before running)
                    grp_keys = page.evaluate("""() => Array.from(document.querySelectorAll('#botTaskPanel .bot-v4-grp[data-bot-key^="grp:"]')).map(el => el.dataset.botKey)""")
                    assert any(k in grp_keys for k in ("grp:urgent", "grp:decision", "grp:verify")), f"Unified all view missing todo groups: {grp_keys}"
                    assert "grp:running" in grp_keys, f"Unified all view missing running group: {grp_keys}"
                    assert grp_keys.index("grp:urgent") < grp_keys.index("grp:running"), f"Urgent group must precede running group: {grp_keys}"
                    assert "grp:digest" not in grp_keys and "grp:muted" not in grp_keys, f"Info items must be tucked in Inbox, not all view: {grp_keys}"
                    inbox_badge_txt = page.locator('.bot-v4-inbox-btn .bot-tool-badge').inner_text().strip()
                    assert inbox_badge_txt == "2", f"Inbox icon badge should reflect 2 seeded info items, got: {inbox_badge_txt!r}"

                    # Filter popover deduplication contract (flat non-empty sub-types; aggregate shown only when >=2 non-empty subs and distinct from all)
                    dedup_check = page.evaluate("""() => {
                        const fmt = (res) => ({
                            primary: res.primaryOpts.map(o => `${o.label}:${o.count}`),
                            subs: res.subCandidates.map(o => `${o.label}:${o.count}`),
                        });
                        return {
                            screenshotCase: fmt(_buildBotFilterMenuOptions({ all: 12, todo: 2, todo_urgent: 1, todo_decision: 1, tracking: 10, tracking_running: 10 }, 'all', 'all')),
                            bothSingleSub: fmt(_buildBotFilterMenuOptions({ all: 12, todo: 1, todo_verify: 1, tracking: 11, tracking_running: 11 }, 'all', 'all')),
                            sameAsAll: fmt(_buildBotFilterMenuOptions({ all: 10, todo: 0, tracking: 10, tracking_blocked: 2, tracking_running: 8 }, 'all', 'all')),
                            selectedKeep: fmt(_buildBotFilterMenuOptions({ all: 12, todo: 2, todo_urgent: 1, todo_decision: 1, tracking: 10, tracking_running: 10 }, 'tracking', 'all')),
                        };
                    }""")
                    assert dedup_check["screenshotCase"] == {
                        "primary": ["全部任务:12", "仅待处理:2"],
                        "subs": ["急件:1", "待拍板:1", "执行中:10"],
                    }, f"Filter dedup failed for single-sub tracking case: {dedup_check['screenshotCase']}"
                    assert dedup_check["bothSingleSub"] == {
                        "primary": ["全部任务:12"],
                        "subs": ["待验收:1", "执行中:11"],
                    }, f"Filter dedup failed for single-sub both buckets: {dedup_check['bothSingleSub']}"
                    assert dedup_check["sameAsAll"] == {
                        "primary": ["全部任务:10"],
                        "subs": ["卡住 / 超时:2", "执行中:8"],
                    }, f"Filter dedup failed when aggregate equals all: {dedup_check['sameAsAll']}"
                    assert dedup_check["selectedKeep"]["primary"] == ["全部任务:12", "仅待处理:2", "仅进行中:10"], (
                        f"Selected aggregate must stay visible: {dedup_check['selectedKeep']}"
                    )

                    # Verify high-concurrency animation load-shedding dataset toggles at >=3 running sessions
                    load_check = page.evaluate("""() => {
                        const prev = botState.workspace?.counts?.tracking_running;
                        if (botState.workspace?.counts) botState.workspace.counts.tracking_running = 5;
                        _syncRunningLoadDataset();
                        const highVal = document.documentElement.dataset.runningLoad;
                        if (botState.workspace?.counts) botState.workspace.counts.tracking_running = prev;
                        _syncRunningLoadDataset();
                        return { highVal, restoredVal: document.documentElement.dataset.runningLoad };
                    }""")
                    assert load_check["highVal"] == "high", f"Expected data-running-load=high at >=3 running sessions: {load_check}"

                    # Filter popover + Inbox toggle from free chat must NEVER hijack center chat view or enter a secondary filter bar
                    page.locator('.bot-v4-filter-btn').click()
                    fpop = page.locator('#apPopover.bot-v4-filter-pop')
                    fpop.wait_for(state="visible", timeout=5000)
                    page.screenshot(path=str(OUT_DIR / "00b-bot-v4-filter-popover-light.png"))
                    fpop.locator('[data-filter-tab="tracking"][data-filter-sub="all"]').click()
                    page.wait_for_function("() => botState.tab === 'tracking' && botState.workspace?.tab === 'tracking' && !_botWsPromise", timeout=8000)
                    assert page.locator('.bot-v4-filter-bar').count() == 0, "Filtered view must stay flat in-place without a level-2 filter bar"
                    assert page.locator('.bot-rp-pulse-grp').count() == 0, "Filtered tracking view must not inject a secondary Bot pulse section"
                    assert page.locator('.bot-completed-grp').count() == 0, "Filtered tracking view must hide archived completed group"
                    assert page.locator('.bot-v4-filter-btn .bot-tool-dot').count() == 1, "Filtered view must highlight topbar filter button"
                    assert page.locator('.bot-v4-filter-btn').get_attribute('data-active-filter') == "仅进行中"
                    assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Filtering to 进行中 from chat must not hijack center view"
                    assert page.locator('[data-graph-host="compact"]').count() == 0, "DAG must not auto-open when filtering to 进行中"

                    # Inbox toggle -> info items, then toggle back restores previous view cleanly
                    page.locator('.bot-v4-inbox-btn').click()
                    page.wait_for_selector('.bot-v4-inbox-bar', timeout=8000)
                    page.wait_for_function("() => botState.tab === 'info' && botState.workspace?.tab === 'info' && !_botWsPromise", timeout=8000)
                    assert page.locator('.bot-v4-inbox-bar').count() == 1, "Inbox mode must show slim inbox header"
                    inbox_grps = page.evaluate("""() => Array.from(document.querySelectorAll('#botTaskPanel .bot-v4-grp[data-bot-key^="grp:"]')).map(el => ({
                        key: el.dataset.botKey,
                        headless: el.classList.contains('is-headless'),
                        mutedGrp: el.classList.contains('is-muted-grp'),
                        hasHead: Boolean(el.querySelector('.bot-v4-grp-head')),
                        headText: (el.querySelector('.bot-v4-grp-lbl')?.innerText || '').trim(),
                        rows: el.querySelectorAll('.bot-matter-row').length,
                    }))""")
                    inbox_keys = [g["key"] for g in inbox_grps]
                    assert inbox_keys == ["grp:digest", "grp:muted"], f"Inbox must place flat digest above bottom muted group: {inbox_grps}"
                    assert inbox_grps[0]["headless"] and not inbox_grps[0]["hasHead"] and inbox_grps[0]["rows"] >= 1, f"Inbox digest must render flat without redundant header: {inbox_grps[0]}"
                    assert inbox_grps[1]["mutedGrp"] and inbox_grps[1]["hasHead"] and "已静默过滤" in inbox_grps[1]["headText"] and inbox_grps[1]["rows"] >= 1, f"Inbox muted must remain separated at bottom with header: {inbox_grps[1]}"
                    assert page.locator('.bot-v4-inbox-btn .bot-tool-badge').count() == 0, "Active Inbox icon hides redundant badge"
                    assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Opening Inbox from chat must not hijack center view"
                    page.screenshot(path=str(OUT_DIR / "00c-bot-v4-inbox-light.png"))
                    page.locator('.bot-v4-inbox-btn').click()
                    page.wait_for_function("() => botState.tab === 'tracking' && botState.workspace?.tab === 'tracking' && !_botWsPromise", timeout=8000)
                    assert page.locator('.bot-v4-inbox-btn .bot-tool-badge').inner_text().strip() == "2"
                    page.locator('.bot-v4-filter-btn').click()
                    fpop.wait_for(state="visible", timeout=5000)
                    fpop.locator('[data-filter-tab="all"][data-filter-sub="all"]').click()
                    page.wait_for_function("() => botState.tab === 'all' && botState.workspace?.tab === 'all' && !_botWsPromise", timeout=8000)
                    assert page.locator('.bot-v4-filter-bar').count() == 0, "Resetting filter must return cleanly to default 'all' view"
                    assert page.locator('.bot-v4-filter-btn .bot-tool-dot').count() == 0, "Resetting filter must clear topbar filter dot"
                    assert page.evaluate("() => botState.rightMode === 'chat' && !botState.selectedMatterId"), "Resetting filter must stay in chat"

                    # Keyboard navigation inside filter popover (ArrowDown + Enter -> 仅待处理, then reset)
                    page.locator('.bot-v4-filter-btn').click()
                    fpop.wait_for(state="visible", timeout=5000)
                    page.keyboard.press("ArrowDown")
                    page.keyboard.press("Enter")
                    page.wait_for_function("() => botState.tab === 'todo' && botState.workspace?.tab === 'todo' && !_botWsPromise", timeout=8000)
                    assert page.locator('.bot-v4-filter-bar').count() == 0, "Keyboard filter selection must stay flat without level-2 bar"
                    assert page.locator('.bot-v4-filter-btn').get_attribute('data-active-filter') == "仅待处理"
                    page.locator('.bot-v4-filter-btn').click()
                    fpop.wait_for(state="visible", timeout=5000)
                    fpop.locator('[data-filter-tab="all"][data-filter-sub="all"]').click()
                    page.wait_for_function("() => botState.tab === 'all' && botState.workspace?.tab === 'all' && !_botWsPromise", timeout=8000)

                    _assert_v4_invariants(page, check_alignment=True)
                    page.screenshot(path=str(OUT_DIR / "00-bot-v4-free-chat-light.png"))

                    # Shot 1: Click first matter -> Matter conversation (Light) + focus chip
                    page.locator('.bot-matter-row').first.click()
                    page.wait_for_selector('.bot-above-focus-chip', timeout=8000)
                    page.wait_for_timeout(350)
                    _assert_v4_invariants(page, check_alignment=True)
                    page.wait_for_function("() => Boolean(botState.activeDetail?.next_matter?.id)")
                    assert page.get_by_role("button", name=re.compile(r"^下一件")).count() == 0
                    original_matter = page.evaluate("() => botState.activeDetail.matter.id")
                    next_matter = page.evaluate("() => botState.activeDetail.next_matter.id")
                    page.locator(f'.bot-matter-row[data-key="{next_matter}"]').click()
                    page.wait_for_function("(id) => botState.activeDetail?.matter?.id === id", arg=next_matter)
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.locator(".bot-mob-rail-btn").first.wait_for(state="visible")
                    assert page.get_by_role("button", name=re.compile(r"^下一件")).count() == 0
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.locator(f'.bot-matter-row[data-key="{original_matter}"]').click()
                    page.wait_for_function("(id) => botState.activeDetail?.matter?.id === id", arg=original_matter)
                    page.wait_for_selector(".bot-above-focus-chip", timeout=8000)
                    page.screenshot(path=str(OUT_DIR / "01-bot-v4-matter-light.png"))

                    # Verify clicking × on focus chip returns cleanly to unbound free chat
                    page.locator('[data-cmd="botclearmatterfocus"]').click()
                    page.wait_for_selector('.bot-v4-newchat.is-active', timeout=5000)
                    assert page.locator('.bot-above-focus-chip').count() == 0, "Clearing focus chip must stay in unbound free chat"

                    # Re-select first matter for pill '+' and Dark mode verification
                    page.locator('.bot-matter-row').first.click()
                    page.wait_for_selector('.bot-above-focus-chip', timeout=8000)
                    page.wait_for_timeout(250)

                    # Shot 7: The Secretary uses the shared execution selector.
                    trigger = page.locator('[data-picker-trigger="agentExecAgent"]')
                    trigger.click()
                    picker = page.locator('#apPopover.is-exec-cascade')
                    picker.wait_for()
                    assert picker.get_by_role("menuitemradio", name="Codex").count()
                    page.screenshot(path=str(OUT_DIR / "07-bot-shared-model-picker.png"))
                    page.keyboard.press("Escape")
                    picker.wait_for(state="detached")

                    # Shot 2: Matter conversation (Dark)
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(250)
                    _assert_v4_invariants(page, check_alignment=True)
                    page.screenshot(path=str(OUT_DIR / "02-bot-v4-matter-dark.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(200)

                    # Shot 3: Tracking 20-node DAG compact smart-fold + embedded Agent Core (linked n16) + executive summary (unlinked n11)
                    # Plan A: filtering to 进行中 must preserve current center matter even across quiet polls; clicking the task enters DAG
                    prev_open_matter = page.evaluate("() => botState.selectedMatterId")
                    assert prev_open_matter, "Expected an open todo matter before filtering to 进行中"
                    page.locator('.bot-v4-filter-btn').click()
                    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="tracking"][data-filter-sub="all"]').click()
                    page.wait_for_function("() => botState.tab === 'tracking' && botState.workspace?.tab === 'tracking' && !_botWsPromise", timeout=8000)
                    assert page.evaluate("() => botState.selectedMatterId") == prev_open_matter, "Filtering to 进行中 must not hijack current open matter"
                    page.evaluate("async () => { await loadBotWorkspace(true, { quiet: true }); }")
                    assert page.evaluate("() => botState.selectedMatterId") == prev_open_matter, "Quiet poll on another tab must not hijack current open matter"
                    page.locator(f'.bot-matter-row [data-cmd="botselectmatter"][data-key="{m_track["id"]}"]').click()
                    page.wait_for_selector('[data-graph-host="compact"]', timeout=8000)
                    page.wait_for_selector('.bot-node-status-bar', timeout=8000)
                    page.wait_for_selector('.bot-node-health-pill', timeout=8000)
                    page.wait_for_selector('.bot-v4-main.is-embedded-core #sessionScroll', timeout=8000)
                    page.wait_for_selector('.bot-dag-target-bar [data-cmd="botdagswitchglobal"]', timeout=8000)
                    page.wait_for_selector('.bot-diff-add', timeout=8000)
                    page.wait_for_timeout(400)
                    _assert_v4_invariants(page, check_alignment=True)
                    pill_delta = page.evaluate("""() => {
                      const sr = document.querySelector('.bot-node-status-pill')?.getBoundingClientRect();
                      const hr = document.querySelector('.bot-node-health-pill')?.getBoundingClientRect();
                      return (sr && hr) ? Math.abs(sr.height - hr.height) : 99;
                    }""")
                    assert pill_delta <= 1.0, f"Status & health pills must share identical height: {pill_delta}"

                    # Verify upstream context strip expands with per-status glyph tones & collapses cleanly
                    page.locator('.bot-node-ctx-btn').click()
                    page.wait_for_selector('.bot-up-list .bot-up-chip', timeout=5000)
                    up_tones = page.evaluate("""() => Array.from(document.querySelectorAll('.bot-up-list .bot-up-chip-glyph')).map(el => el.className)""")
                    assert any('is-done' in c for c in up_tones) and any('is-running' in c for c in up_tones), f"Upstream chips must reflect real node statuses: {up_tones}"
                    page.locator('.bot-node-ctx-btn').click()
                    page.wait_for_function("() => !document.querySelector('.bot-up-list')", timeout=5000)

                    # Verify unlinked DAG node (n11) still renders compact executive summary with logs collapsed by default
                    page.locator('.bot-tree-child[data-node="n11"]').click()
                    page.wait_for_selector('.bot-node-result-sec', timeout=8000)
                    page.wait_for_selector('.bot-node-logs-toggle[aria-expanded="false"]', timeout=8000)
                    assert page.locator('.bot-node-term-box').count() == 0, "Realtime log box must be collapsed by default"
                    polish_metrics = page.evaluate("""() => {
                      const logsBtn = document.querySelector('.bot-node-logs-toggle');
                      const logsHint = logsBtn?.querySelector('.bot-node-logs-hint');
                      const statusPill = document.querySelector('.bot-node-status-pill');
                      const healthPill = document.querySelector('.bot-node-health-pill');
                      const sr = statusPill?.getBoundingClientRect();
                      const hr = healthPill?.getBoundingClientRect();
                      return {
                        hasLogsSvg: Boolean(logsBtn?.querySelector('.bot-node-logs-ico svg.bot-logs-ico')),
                        hasChevronSvg: Boolean(logsHint?.querySelector('svg.bot-chev-ico')),
                        hintText: (logsHint?.textContent || '').trim(),
                        pillHeightDelta: (sr && hr) ? Math.abs(sr.height - hr.height) : 99,
                      };
                    }""")
                    assert polish_metrics["hasLogsSvg"] and polish_metrics["hasChevronSvg"], f"Logs toggle must render SVG icons: {polish_metrics}"
                    assert polish_metrics["hintText"] == "", f"Logs expand control must be icon-only without text: {polish_metrics}"
                    assert polish_metrics["pillHeightDelta"] <= 1.0, f"Status & health pills must share identical height: {polish_metrics}"

                    # Expand realtime logs on demand on unlinked node, then switch back to linked n16 for live SSE & wheel scroll check
                    page.locator('.bot-node-logs-toggle').click()
                    page.wait_for_selector('.bot-node-logs-toggle[aria-expanded="true"]', timeout=5000)
                    page.wait_for_selector('.bot-node-logs-hint.is-open svg.bot-chev-ico', timeout=5000)
                    page.wait_for_selector('.bot-node-term-box', timeout=5000)
                    page.screenshot(path=str(OUT_DIR / "03c-bot-v4-logs-expanded.png"))
                    page.locator('.bot-node-logs-toggle').click()
                    page.wait_for_selector('.bot-node-logs-toggle[aria-expanded="false"]', timeout=5000)

                    # Return to linked running node n16 (embedded Agent Core)
                    page.locator('.bot-tree-child[data-node="n16"]').click()
                    page.wait_for_selector('.bot-v4-main.is-embedded-core #sessionScroll', timeout=8000)
                    page.wait_for_timeout(200)
                    density_metrics = page.evaluate("""() => {
                      const shell = document.querySelector('.bg-canvas-shell.is-compact');
                      const vp = shell?.querySelector('.bg-stage-viewport');
                      const streamScroll = document.getElementById('sessionScroll');
                      const rootEl = document.getElementById('root');
                      const tree = document.querySelector('.bot-tree-children.is-relational');
                      const stages = Array.from(document.querySelectorAll('.bot-tree-stage-row')).map(el => el.dataset.stage);
                      const vpR = vp?.getBoundingClientRect();
                      const nodeRs = Array.from(shell?.querySelectorAll('.bg-node') || []).map(el => el.getBoundingClientRect());
                      const minTopGap = (vpR && nodeRs.length) ? Math.min(...nodeRs.map(r => r.top - vpR.top)) : -1;
                      const minBotGap = (vpR && nodeRs.length) ? Math.min(...nodeRs.map(r => vpR.bottom - r.bottom)) : -1;
                      return {
                        shellH: shell ? Math.round(shell.getBoundingClientRect().height) : 0,
                        minTopGap: Math.round(minTopGap),
                        minBotGap: Math.round(minBotGap),
                        rootOverflowY: rootEl ? getComputedStyle(rootEl).overflowY : '',
                        streamOverflowY: streamScroll ? getComputedStyle(streamScroll).overflowY : '',
                        hasRelationalTree: Boolean(tree),
                        stages,
                      };
                    }""")
                    assert density_metrics["hasRelationalTree"], f"Missing relational tree in left rail: {density_metrics}"
                    assert density_metrics["stages"] == ["0", "1", "2", "3"], f"Left tree stages not in causal order: {density_metrics}"
                    assert 104 <= density_metrics["shellH"] <= 206, f"Compact graph shell height out of dense range: {density_metrics}"
                    assert density_metrics["minTopGap"] >= 6 and density_metrics["minBotGap"] >= 6, f"Compact graph nodes cramped against viewport edges: {density_metrics}"
                    assert density_metrics["rootOverflowY"] == "hidden", f"#root must keep overflow-y hidden in Bot v4: {density_metrics}"
                    assert density_metrics["streamOverflowY"] == "auto", f"Embedded core pane must scroll vertically: {density_metrics}"

                    # Verify real mouse-wheel scrolling works on #sessionScroll even during live SSE updates
                    for extra_i in range(22):
                        stream_bus.publish(t_e2e, "text_delta", {"delta": f"\n[14:18:{extra_i:02d}] scroll verification line {extra_i} " + ("detail " * 8)})
                    page.wait_for_timeout(250)
                    sc_box = page.locator('#sessionScroll').bounding_box()
                    assert sc_box is not None
                    page.evaluate("() => { const sc = document.getElementById('sessionScroll'); window.__botScrollRef = sc; if (sc) sc.scrollTop = 0; }")
                    page.mouse.move(sc_box["x"] + sc_box["width"] / 2, sc_box["y"] + 48)
                    page.mouse.wheel(0, 260)
                    page.wait_for_timeout(180)
                    stream_bus.publish(t_e2e, "text_delta", {"delta": "\n[14:18:55] live tick while scrolled"})
                    page.wait_for_timeout(180)
                    scroll_check = page.evaluate("""() => {
                      const sc = document.getElementById('sessionScroll');
                      return {
                        sameDom: sc === window.__botScrollRef,
                        scrollH: sc ? sc.scrollHeight : 0,
                        clientH: sc ? sc.clientHeight : 0,
                        scrollTop: sc ? sc.scrollTop : 0,
                      };
                    }""")
                    assert scroll_check["sameDom"], f"Live SSE tick replaced #sessionScroll DOM node: {scroll_check}"
                    assert scroll_check["scrollH"] > scroll_check["clientH"] and scroll_check["scrollTop"] > 0, f"Embedded core pane failed to scroll via wheel: {scroll_check}"
                    page.evaluate("() => { const sc = document.getElementById('sessionScroll'); if (sc) sc.scrollTop = 0; }")
                    # Verify collapsed stage branch expands inline with 0px top-edge jitter
                    stg0_btn = page.locator('.bot-tree-stage-row[data-stage="0"]').first
                    assert stg0_btn.get_attribute("aria-expanded") == "false"
                    stg0_top_before = stg0_btn.bounding_box()["y"]
                    stg0_btn.click()
                    page.wait_for_selector('.bot-tree-stage-row[data-stage="0"][aria-expanded="true"]', timeout=5000)
                    stg0_top_after = page.locator('.bot-tree-stage-row[data-stage="0"]').first.bounding_box()["y"]
                    assert abs(stg0_top_after - stg0_top_before) <= 0.5, f"Stage row shifted vertically on expand: {stg0_top_before} -> {stg0_top_after}"
                    stg0_btn.click()
                    page.wait_for_selector('.bot-tree-stage-row[data-stage="0"][aria-expanded="false"]', timeout=5000)

                    # Verify running status glyph (spinner arc, never refresh arrow) + matter-level caret size & collapse/expand
                    tree_ux = page.evaluate("""() => {
                      const runIco = document.querySelector('.bg-st-ico.is-running');
                      const caretBtn = document.querySelector('.bot-matter-row.has-tree .bot-tree-caret-btn');
                      const caretSvg = caretBtn?.querySelector('svg.bot-chev-ico');
                      const cRect = caretBtn?.getBoundingClientRect();
                      const sRect = caretSvg?.getBoundingClientRect();
                      return {
                        hasTrack: Boolean(runIco?.querySelector('.bg-st-track')),
                        hasArc: Boolean(runIco?.querySelector('.bg-st-arc')),
                        runTitle: runIco?.querySelector('title')?.textContent || '',
                        caretW: cRect ? Math.round(cRect.width) : 0,
                        caretH: cRect ? Math.round(cRect.height) : 0,
                        svgW: sRect ? Math.round(sRect.width) : 0,
                        svgH: sRect ? Math.round(sRect.height) : 0,
                      };
                    }""")
                    assert tree_ux["hasTrack"] and tree_ux["hasArc"], f"Running icon must be spinner arc: {tree_ux}"
                    assert tree_ux["runTitle"] == "执行中", f"Running icon missing semantic title: {tree_ux}"
                    assert tree_ux["caretW"] >= 20 and tree_ux["caretH"] >= 20, f"Matter caret hit area too small: {tree_ux}"
                    assert tree_ux["svgW"] >= 13 and tree_ux["svgH"] >= 13, f"Matter chevron SVG too small: {tree_ux}"

                    # Verify sibling top-level single-task and multi-task rows align on the exact same title rail,
                    # status icons live on group titles instead of per-row, and project sub-lines are removed
                    rail_align = page.evaluate("""() => {
                      const treeRow = document.querySelector('.bot-matter-row.has-tree');
                      const singleRow = document.querySelector('.bot-matter-row.has-caret-slot');
                      const treeWrap = document.querySelector('.bot-matter-wrap.is-expanded');
                      const treeBox = document.querySelector('.bot-tree-children.is-relational');
                      const cTree = treeRow?.querySelector('.bot-tree-caret-btn')?.getBoundingClientRect();
                      const tTree = treeRow?.querySelector('.bot-row-title')?.getBoundingClientRect();
                      const tSingle = singleRow?.querySelector('.bot-row-title')?.getBoundingClientRect();
                      const bTree = treeBox?.getBoundingClientRect();
                      const mParent = treeRow?.querySelector('.bot-row-meta')?.getBoundingClientRect();
                      const mSingle = singleRow?.querySelector('.bot-row-meta')?.getBoundingClientRect();
                      const mChild = document.querySelector('.bot-tree-child .bot-row-meta')?.getBoundingClientRect();
                      const mStage = document.querySelector('.bot-tree-stage-row .bot-row-meta')?.getBoundingClientRect();
                      const metaRights = [mParent, mSingle, mChild, mStage].filter(Boolean).map(r => r.right);
                      const metaRightSpan = metaRights.length >= 2 ? (Math.max(...metaRights) - Math.min(...metaRights)) : 999;
                      return {
                        hasBoth: Boolean(treeRow && singleRow && treeWrap && treeBox),
                        topRowGlyphCount: document.querySelectorAll('.bot-matter-row .bot-row-glyph').length,
                        sublineProjCount: Array.from(document.querySelectorAll('.bot-matter-row .bot-row-proj')).filter(el => !el.closest('.bot-row-top-line')).length,
                        inlineProjCount: document.querySelectorAll('.bot-matter-row .bot-row-top-line > .bot-row-proj').length,
                        visibleInlineProjCount: Array.from(document.querySelectorAll('.bot-matter-row .bot-row-top-line > .bot-row-proj')).filter(el => getComputedStyle(el).display !== 'none').length,
                        grpGlyphCount: document.querySelectorAll('.bot-v4-grp-head .bot-grp-glyph').length,
                        titleDelta: (tTree && tSingle) ? Math.abs(tTree.left - tSingle.left) : 999,
                        metaRightSpan,
                        trunkUnderCaret: Boolean(cTree && bTree && bTree.left >= cTree.left && bTree.left <= cTree.right),
                        singleWeight: singleRow ? parseFloat(getComputedStyle(singleRow).fontWeight) : 0,
                      };
                    }""")
                    assert rail_align["hasBoth"], f"Missing tree/single rows for alignment check: {rail_align}"
                    assert rail_align["topRowGlyphCount"] == 0, f"Top-level matter rows must not repeat status glyphs: {rail_align}"
                    assert rail_align["sublineProjCount"] == 0, f"Top-level matter rows must not render redundant project sub-lines: {rail_align}"
                    assert rail_align["inlineProjCount"] >= 1 and rail_align["visibleInlineProjCount"] == 0, f"All-lines view must keep inline project tags hidden until hover: {rail_align}"
                    assert rail_align["grpGlyphCount"] >= 1, f"Group headers must display status glyphs: {rail_align}"
                    assert rail_align["titleDelta"] <= 1.0, f"Top-level title columns misaligned: {rail_align}"
                    assert rail_align["metaRightSpan"] <= 1.0, f"Right-side meta columns misaligned: {rail_align}"
                    assert rail_align["trunkUnderCaret"], f"Tree trunk must drop from parent caret, not left gutter: {rail_align}"
                    assert rail_align["singleWeight"] <= 460, f"Unselected single-task row should not inherit heavy button weight: {rail_align}"

                    # Clicking a sibling matter below an expanded tree must NOT auto-collapse the tree above and yank the clicked row upward
                    single_row_below = page.locator('.bot-matter-row.has-caret-slot').first
                    single_y_before = single_row_below.bounding_box()["y"]
                    single_row_below.click()
                    page.wait_for_timeout(300)
                    single_y_after = page.locator('.bot-matter-row.has-caret-slot').first.bounding_box()["y"]
                    assert abs(single_y_after - single_y_before) <= 0.5, f"Sibling row jumped vertically when selected below expanded tree: {single_y_before} -> {single_y_after}"
                    assert page.locator('.bot-tree-children.is-relational').count() == 1, "Previously expanded tree above should stay expanded when selecting sibling below"
                    # Re-select the 20-node tracking matter to continue DAG verification
                    page.locator('.bot-matter-row.has-tree .bot-matter-main').first.click()
                    page.wait_for_selector('[data-graph-host="compact"]', timeout=8000)
                    page.wait_for_timeout(300)

                    matter_row = page.locator('.bot-matter-row.has-tree').first
                    matter_caret = matter_row.locator('.bot-tree-caret-btn')
                    assert matter_caret.get_attribute("aria-expanded") == "true"
                    matter_top_expanded = matter_row.bounding_box()["y"]
                    matter_caret.click()
                    page.wait_for_selector('.bot-matter-row.has-tree .bot-tree-caret-btn[aria-expanded="false"]', timeout=5000)
                    assert page.locator('.bot-tree-children.is-relational').count() == 0, "Selected matter tree did not collapse on caret click"
                    matter_top_collapsed = page.locator('.bot-matter-row.has-tree').first.bounding_box()["y"]
                    assert abs(matter_top_collapsed - matter_top_expanded) <= 0.5, f"Matter row jumped vertically on collapse: {matter_top_expanded} -> {matter_top_collapsed}"
                    matter_caret.click()
                    page.wait_for_selector('.bot-matter-row.has-tree .bot-tree-caret-btn[aria-expanded="true"]', timeout=5000)
                    assert page.locator('.bot-tree-children.is-relational').count() == 1, "Selected matter tree did not re-expand on caret click"
                    matter_top_reexpanded = page.locator('.bot-matter-row.has-tree').first.bounding_box()["y"]
                    assert abs(matter_top_reexpanded - matter_top_collapsed) <= 0.5, f"Matter row jumped vertically on expand: {matter_top_collapsed} -> {matter_top_reexpanded}"

                    # Clicking already-selected matter title also toggles collapse/expand cleanly
                    matter_main = page.locator('.bot-matter-row.has-tree .bot-matter-main').first
                    matter_main.click()
                    page.wait_for_selector('.bot-matter-row.has-tree .bot-tree-caret-btn[aria-expanded="false"]', timeout=5000)
                    assert page.locator('.bot-tree-children.is-relational').count() == 0, "Selected matter tree did not collapse on title re-click"
                    matter_main.click()
                    page.wait_for_selector('.bot-matter-row.has-tree .bot-tree-caret-btn[aria-expanded="true"]', timeout=5000)

                    # Clicking section group header collapses and re-expands the group
                    grp_lbl = page.locator('.bot-v4-grp-lbl').first
                    assert grp_lbl.get_attribute("aria-expanded") == "true"
                    grp_lbl.click()
                    page.wait_for_selector('.bot-v4-grp-lbl[aria-expanded="false"]', timeout=5000)
                    grp_lbl.click()
                    page.wait_for_selector('.bot-v4-grp-lbl[aria-expanded="true"]', timeout=5000)

                    # Verify compact DAG floating rail does not crowd or overlap topbar caption
                    rail_gap = page.evaluate("""() => {
                      const rail = document.querySelector('[data-graph-host="compact"] .bg-left-rail')?.getBoundingClientRect();
                      const cap = document.querySelector('[data-graph-host="compact"] .bg-topbar-left')?.getBoundingClientRect();
                      if (!rail || !cap) return null;
                      return { gapX: Number((cap.left - rail.right).toFixed(2)), topDiff: Number(Math.abs(cap.top - rail.top).toFixed(2)) };
                    }""")
                    assert rail_gap is not None and rail_gap["gapX"] >= 10, f"Compact DAG topbar too close to left floating rail: {rail_gap}"

                    page.screenshot(path=str(OUT_DIR / "03-bot-v4-20nodes-compact.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(180)
                    page.screenshot(path=str(OUT_DIR / "03b-bot-v4-20nodes-compact-dark.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(150)
                    _assert_spinner_animation_stability(page, m_track["id"], t_e2e)
                    _assert_live_input_stability(page, m_track["id"])

                    # Shot 4: Tracking 20-node DAG panoramic full canvas + lineage highlight + barycenter alignment
                    page.locator('.bg-rail-btn[data-mode="panoramic"]').click()
                    page.wait_for_selector('[data-graph-host="panoramic"]', timeout=8000)
                    page.wait_for_timeout(600)
                    pano_metrics = page.evaluate("""() => {
                      const box = id => document.querySelector(`[data-graph-host="panoramic"] .bg-node[data-node-id="${id}"]`)?.getBoundingClientRect();
                      const n16 = box('n16'), n18 = box('n18'), n13 = box('n13'), n19 = box('n19'), n20 = box('n20');
                      const pill = document.querySelector('.bg-pano-status-pill')?.textContent || '';
                      const tipOpen = Boolean(document.querySelector('#apTooltip.is-open'));
                      const rail = document.querySelector('[data-graph-host="panoramic"] .bg-left-rail')?.getBoundingClientRect();
                      const pills = document.querySelector('[data-graph-host="panoramic"] .bg-filter-pills')?.getBoundingClientRect();
                      const activeFilter = document.querySelector('[data-graph-host="panoramic"] .bg-fpill.is-active')?.dataset?.filter || '';
                      const laneHeadGaps = Array.from(document.querySelectorAll('[data-graph-host="panoramic"] .bg-swimlane')).map(lane => {
                        const col = lane.dataset.stageCol;
                        const head = lane.querySelector('.bg-swimlane-head')?.getBoundingClientRect();
                        const firstCard = document.querySelector(`[data-graph-host="panoramic"] .bg-node[data-col="${col}"]`)?.getBoundingClientRect();
                        return (head && firstCard) ? Number((firstCard.top - head.bottom).toFixed(1)) : 999;
                      });
                      const minLaneHeadGap = laneHeadGaps.length ? Math.min(...laneHeadGaps) : -999;
                      if (!n16 || !n18 || !n13 || !n19 || !n20 || !rail || !pills) return { ok: false };
                      return {
                        ok: true,
                        pill,
                        tipOpen,
                        activeFilter,
                        minLaneHeadGap,
                        railGapX: Number((pills.left - rail.right).toFixed(2)),
                        cardW: Math.round(n16.width),
                        n19AlignedToN16: Math.abs((n19.top + n19.height / 2) - (n16.top + n16.height / 2)),
                        n18AlignedToN13: Math.abs((n18.top + n18.height / 2) - (n13.top + n13.height / 2)),
                        verticalGapN19ToN20: Math.round(n20.top - n19.bottom),
                      };
                    }""")
                    assert pano_metrics.get("ok"), f"Missing panoramic nodes: {pano_metrics}"
                    assert not pano_metrics["tipOpen"], f"Stale tooltip stayed open over panoramic canvas: {pano_metrics}"
                    assert pano_metrics["railGapX"] >= 10, f"Panoramic filter bar too close to left floating rail: {pano_metrics}"
                    assert pano_metrics["minLaneHeadGap"] >= 10, f"Panoramic first node crowded against swimlane header: {pano_metrics}"
                    assert pano_metrics["activeFilter"] == "all", f"Expected panoramic default filter 'all': {pano_metrics}"
                    assert pano_metrics["cardW"] >= 180, f"Panoramic cards too narrow to match design proportions: {pano_metrics}"
                    assert pano_metrics["verticalGapN19ToN20"] >= 36, f"Vertical arrow gap too tight: {pano_metrics}"
                    assert pano_metrics["n19AlignedToN16"] <= 24, f"n19 not aligned with n16: {pano_metrics}"
                    assert pano_metrics["n18AlignedToN13"] <= 24, f"n18 not aligned with n13: {pano_metrics}"
                    _assert_v4_invariants(page, check_alignment=False)
                    page.screenshot(path=str(OUT_DIR / "04-bot-v4-20nodes-panoramic.png"))

                    # Verify panoramic zoom + reset re-centers cleanly and cross-mode filter stays normalized
                    initial_tf = page.evaluate("() => document.querySelector('[data-graph-host=\"panoramic\"] .bg-stage-world')?.style?.transform || ''")
                    page.locator('.bg-rail-btn[data-cmd="botgraphzoom"][data-delta="0.15"]').click()
                    page.wait_for_timeout(120)
                    zoomed_tf = page.evaluate("() => document.querySelector('[data-graph-host=\"panoramic\"] .bg-stage-world')?.style?.transform || ''")
                    assert zoomed_tf != initial_tf, f"Panoramic zoom-in did not update transform: {initial_tf} vs {zoomed_tf}"
                    page.locator('.bg-rail-btn[data-cmd="botgraphzoom"][data-delta="reset"]').click()
                    page.wait_for_timeout(120)
                    reset_tf = page.evaluate("() => document.querySelector('[data-graph-host=\"panoramic\"] .bg-stage-world')?.style?.transform || ''")
                    assert reset_tf == initial_tf, f"Panoramic fit/reset did not restore auto-fit centering: {reset_tf} vs {initial_tf}"
                    page.locator('[data-graph-host="panoramic"] .bg-fpill[data-filter="done"]').click()
                    page.wait_for_timeout(80)
                    page.locator('.bg-rail-btn[data-mode="compact"]').click()
                    page.wait_for_selector('[data-graph-host="compact"]', timeout=8000)
                    compact_active = page.evaluate("() => document.querySelector('[data-graph-host=\"compact\"] .bg-fpill.is-active')?.dataset?.filter || ''")
                    assert compact_active == "focus", f"Compact filter failed to normalize from panoramic 'done': {compact_active}"
                    page.locator('[data-graph-host="compact"] .bg-fpill[data-filter="focus"]').click()
                    page.locator('.bg-rail-btn[data-mode="panoramic"]').click()
                    page.wait_for_selector('[data-graph-host="panoramic"]', timeout=8000)
                    pano_norm = page.evaluate("() => document.querySelector('[data-graph-host=\"panoramic\"] .bg-fpill.is-active')?.dataset?.filter || ''")
                    assert pano_norm == "lineage", f"Panoramic filter failed to normalize from compact 'focus': {pano_norm}"
                    page.locator('[data-graph-host="panoramic"] .bg-fpill[data-filter="all"]').click()

                    # Shot 5: Left-anchor collapse (40px) + blocked node `prod-whitelist` + unblock bar
                    page.locator('.bg-rail-btn[data-mode="collapsed"]').click()
                    page.wait_for_selector('[data-graph-host="collapsed"]', timeout=8000)
                    page.locator('.bot-tree-child[data-node="n13"]').click()
                    page.wait_for_selector('.bot-unblock-bar', timeout=8000)
                    page.wait_for_timeout(300)
                    _assert_v4_invariants(page, check_alignment=True)
                    page.screenshot(path=str(OUT_DIR / "05-bot-v4-collapsed-blocked.png"))

                    # Shot 6: Settings > Bot Habits & Global Rules dual-tab page — per-Bot tone habit, Global Rules filter correction, trajectory, quick confirm & lessons
                    page.locator("#settingsTriggerBtn").click()
                    page.locator('#apSettingsQuickMenu [data-cmd="botopenrules"]').click()
                    page.wait_for_selector('.bot-rules-inner', timeout=8000)
                    page.wait_for_timeout(300)
                    _assert_v4_invariants(page, check_alignment=False)
                    # Check the inline quick entry aligns with the rules cards.
                    rules_align = page.evaluate("""() => {
                      const inner = document.querySelector('.bot-rules-inner');
                      const comp = document.querySelector('.bot-rules-quick');
                      if (!inner || !comp) return null;
                      const ir = inner.getBoundingClientRect();
                      const fr = comp.getBoundingClientRect();
                      return { left: Math.abs(ir.left - fr.left), right: Math.abs(ir.right - fr.right) };
                    }""")
                    assert rules_align is not None and rules_align["left"] <= 1.5 and rules_align["right"] <= 1.5, f"Rules/quick entry misalignment: {rules_align}"

                    # Switch to Global Rules tab for filter create + secretary filter correction
                    page.locator('[data-cmd="botrulestab"][data-key="global"]').click()
                    page.wait_for_selector('.bot-verify-policy-row', timeout=5000)

                    # 6a. Manual filter create flow (zero bare <select>, richPicker scope)
                    page.locator('.bot-rules-quick [data-cmd="bothabitnew"]').click()
                    page.wait_for_selector('.bot-habit-editor[data-habit-editor="new"]', timeout=5000)
                    _assert_v4_invariants(page, check_alignment=False)
                    page.locator('#botHabitKeywordsInput').fill('周报, 月度汇总')
                    page.locator('[data-cmd="bothabitformaction"][data-key="digest"]').click()
                    page.locator('[data-cmd="bothabitnewsave"]').click()
                    page.wait_for_selector('.bot-habit-title:has-text("周报")', timeout=5000)

                    # 6b. Correct secretary-learned habit ("Staging") -> origin becomes 已修正 + revision trajectory expands
                    staging_item = page.locator('.bot-habit-item', has_text='Staging').first
                    staging_item.locator('[data-cmd="bothabitedit"]').click()
                    page.wait_for_selector('.bot-habit-editor', timeout=5000)
                    page.locator('[data-cmd="bothabitformaction"][data-key="digest"]').click()
                    page.locator('#botHabitTitleInput').fill('Staging 压测告警 → 折叠摘要')
                    page.locator('#botHabitReasonInput').fill('偶发线上压测误报需保留摘要回看')
                    page.locator('[data-cmd="bothabitsave"]').click()
                    page.wait_for_selector('.bot-habit-title[title*="已修正"]', timeout=5000)
                    staging_item = page.locator('.bot-habit-item', has_text='Staging').first
                    staging_item.locator('[data-cmd="bothabitrevtoggle"]').click()
                    page.wait_for_selector('.bot-habit-rev-drawer .bot-rev-item', timeout=5000)

                    # Expand Global Rules "修正与经验" section -> verify anti-recurrence badge & lesson
                    page.locator('[data-cmd="botlessonsfold"]').click()
                    page.wait_for_selector('.bot-lessons-list .bot-lesson-row', timeout=5000)
                    assert page.locator('.bot-prevent-badge').count() >= 1, "Missing 防复发 badge in 修正与经验 section"

                    # 6c. Switch to per-Bot Habits tab and save from the inline preview.
                    page.locator('[data-cmd="botrulestab"][data-key="bot"]').click()
                    page.locator('#botRulesQuickInput').fill('回老板的消息先给结论和数据')
                    page.locator('#botRulesQuickInput').press('Enter')
                    page.wait_for_selector('.bot-quick-confirm-bar', timeout=5000)
                    assert page.locator('.bot-quick-title:has-text("对老板")').count() >= 1, "Quick confirm strip did not parse tone rule cleanly"
                    page.screenshot(path=str(OUT_DIR / "06a-bot-v4-rules-quick-confirm.png"))
                    page.locator('[data-cmd="botquickconfirm"]').click()
                    page.wait_for_selector('.bot-habit-title:has-text("对老板")', timeout=5000)

                    assert page.locator('.bot-turn-model-chip').count() == 0, "Turn model chip should not appear in rules quick-entry mode"
                    page.evaluate("() => { const t = document.getElementById('toast'); if (t) { t.classList.remove('show'); t.textContent = ''; } }")
                    page.wait_for_timeout(200)
                    _assert_v4_invariants(page, check_alignment=False)
                    page.screenshot(path=str(OUT_DIR / "06-bot-v4-rules-habits.png"))
                    page.locator('[data-cmd="botrulestab"][data-key="global"]').click()
                    page.locator('.bot-lessons-sec').first.scroll_into_view_if_needed()
                    page.wait_for_timeout(150)
                    page.screenshot(path=str(OUT_DIR / "06d-bot-v4-rules-lessons-expanded.png"))

                    # 6e. Dark theme Rules & Lessons visual check
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(200)
                    _assert_v4_invariants(page, check_alignment=False)
                    page.screenshot(path=str(OUT_DIR / "06b-bot-v4-rules-habits-dark.png"))
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(150)

                    # 6f. Mobile 390x844 Rules & Lessons visual check
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(250)
                    _assert_v4_invariants(page, check_alignment=False)
                    page.screenshot(path=str(OUT_DIR / "06c-bot-v4-rules-habits-mobile.png"))
                    page.set_viewport_size({"width": 1440, "height": 900})
                    page.wait_for_timeout(200)

                    # Verify approving first pending proposal moves it to active list
                    page.locator('.bot-rule-row.is-proposal [data-cmd="botpropop"][data-op="approve"]').first.click()
                    page.wait_for_timeout(450)

                    # Shot 10: Direct task dispatch from Bot -> keeps current conversation focus, syncs new task directly into unified 'all' view
                    page.locator('.bot-v4-filter-btn').click()
                    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="todo"][data-filter-sub="all"]').click()
                    page.wait_for_function("() => botState.tab === 'todo' && botState.workspace?.tab === 'todo' && !_botWsPromise", timeout=8000)
                    assert page.evaluate("() => botState.rightMode === 'rules'"), "Filtering from Rules view must not hijack Rules view"
                    page.wait_for_selector('.bot-matter-row', timeout=8000)
                    page.locator('.bot-matter-row').first.click()
                    page.wait_for_selector('.bot-above-focus-chip', timeout=8000)
                    page.evaluate("() => { if (typeof botState !== 'undefined' && botState.thread) botState.thread.execAgent = 'codex'; if (typeof activeThread !== 'undefined' && activeThread) activeThread.execAgent = 'codex'; }")
                    page.locator('#agentInput').fill('帮我排查 Bot 直接提交任务后的列表同步问题')
                    with page.expect_response(lambda res: "/api/bot/thread/record-task" in res.url and res.ok):
                        page.locator('#agentForm button[type="submit"]').click()
                    page.wait_for_function("() => !isChatSending && !_botWsPromise", timeout=8000)
                    assert page.evaluate("() => botState.tab === 'todo'"), "Dispatch should preserve current filter instead of hijacking focus"
                    page.locator('.bot-v4-filter-btn').click()
                    page.locator('#apPopover.bot-v4-filter-pop [data-filter-tab="all"][data-filter-sub="all"]').click()
                    page.wait_for_function("() => botState.tab === 'all' && botState.workspace?.tab === 'all' && !_botWsPromise", timeout=8000)
                    dispatched_row = page.locator('.bot-matter-row', has_text='排查 Bot 直接提交').first
                    dispatched_row.wait_for(state="visible", timeout=8000)
                    dispatched_row.click()
                    page.wait_for_function("() => (botState.activeDetail?.matter?.title || '').includes('排查 Bot 直接提交')", timeout=8000)
                    assert page.locator('.bot-matter-row.is-active').inner_text().find('排查 Bot 直接提交') >= 0, "Newly dispatched task not highlighted in Bot left rail"
                    assert page.locator('.bot-v4-main.is-embedded-core #sessionScroll').count() == 1, "Single-task tracking matter should render embedded Agent Core in-place"
                    assert page.locator('[data-cmd="botmatteract"][data-action="open_task"]').count() == 0, "Legacy open_task jump button should be removed in fused Bot view"
                    _assert_v4_invariants(page, check_alignment=True)
                    page.screenshot(path=str(OUT_DIR / "10-bot-v4-direct-dispatch-tracking.png"))

                    # Shot 8: Mobile 390x844 (collapsed 40px graph strip + full-width live stream + pill composer)
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.evaluate(f"() => {{ const t = document.getElementById('toast'); if (t) {{ t.classList.remove('show'); t.textContent = ''; }} if (typeof hideApTooltip === 'function') hideApTooltip(); if (typeof botState !== 'undefined') {{ botState.rightMode = 'tracking'; botState.tab = 'tracking'; botState.selectedMatterId = '{m_track['id']}'; botState.mobileRailOpen = false; }} if (typeof BOT_GRAPH_STATE !== 'undefined') {{ BOT_GRAPH_STATE.modeByMatter = {{}}; }} if (typeof loadBotMatterDetail === 'function') loadBotMatterDetail('{m_track['id']}', '', false); }}")
                    page.wait_for_selector('.bot-v4-shell', timeout=8000)
                    page.wait_for_selector('.bot-mob-rail-btn', timeout=8000)
                    page.wait_for_timeout(450)
                    mob_polish = page.evaluate("""() => {
                      const railBtn = document.querySelector('.bot-mob-rail-btn');
                      const pillSpan = document.querySelector('.bot-inline-node-lbl > span');
                      const ctxCaret = document.querySelector('.bot-node-ctx-btn .bot-ctx-caret');
                      const ctxLabel = document.querySelector('.bot-node-ctx-btn .bot-ctx-label');
                      const cr = ctxCaret?.getBoundingClientRect();
                      const lr = ctxLabel?.getBoundingClientRect();
                      return {
                        hasRailSvg: Boolean(railBtn?.querySelector('svg.bot-mob-rail-ico')),
                        hasRawTrigram: (railBtn?.textContent || '').includes('☰'),
                        pillOverflow: pillSpan ? getComputedStyle(pillSpan).textOverflow : '',
                        ctxSameLine: (cr && lr) ? Math.abs((cr.top + cr.height / 2) - (lr.top + lr.height / 2)) <= 3 : true,
                      };
                    }""")
                    assert mob_polish["hasRailSvg"] and not mob_polish["hasRawTrigram"], f"Mobile rail button must use SVG icon: {mob_polish}"
                    assert mob_polish["pillOverflow"] == "ellipsis", f"Mobile inline node pill must truncate with ellipsis: {mob_polish}"
                    assert mob_polish["ctxSameLine"], f"Mobile upstream caret & label must remain on same line: {mob_polish}"
                    _assert_v4_invariants(page, check_alignment=True)
                    page.screenshot(path=str(OUT_DIR / "08-bot-v4-mobile-390.png"))

                    # Shot 8b: Mobile 390x844 slide-over matter drawer with unified topbar tools + Inbox badge
                    page.locator('.bot-mob-rail-btn').first.click()
                    page.wait_for_selector('#botTaskPanel.is-mobile-open', timeout=5000)
                    page.wait_for_timeout(280)
                    mob_rail_audit = page.evaluate("""() => {
                      const rail = document.getElementById('botTaskPanel');
                      const top = rail?.querySelector('.bot-v4-rail-top');
                      const shell = rail?.querySelector('.bot-v4-line-shell');
                      const tools = rail?.querySelector('.bot-v4-rail-tools');
                      const rr = rail?.getBoundingClientRect();
                      const sr = shell?.getBoundingClientRect();
                      const tr = tools?.getBoundingClientRect();
                      return {
                        railOverflow: rail ? (rail.scrollWidth > rail.clientWidth + 1) : true,
                        topOverflow: top ? (top.scrollWidth > top.clientWidth + 1) : true,
                        shellWidth: sr ? Math.round(sr.width) : 0,
                        toolsRightWithinRail: (rr && tr) ? (tr.right <= rr.right + 1) : false,
                      };
                    }""")
                    assert not mob_rail_audit["railOverflow"] and not mob_rail_audit["topOverflow"], f"Mobile rail topbar overflowed: {mob_rail_audit}"
                    assert mob_rail_audit["shellWidth"] >= 96 and mob_rail_audit["toolsRightWithinRail"], f"Mobile rail topbar cramped/clipped: {mob_rail_audit}"
                    page.screenshot(path=str(OUT_DIR / "08b-bot-v4-mobile-rail-390.png"))

                    ctx.close()
                    browser.close()
            finally:
                srv.shutdown()
                srv.server_close()
    print(f"[verify_bot_ui] Veeco Bot v4 visual & E2E checks passed -> {OUT_DIR}")


if __name__ == "__main__":
    run()
