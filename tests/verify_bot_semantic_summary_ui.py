"""Playwright E2E & visual verification for Bot semantic status labels, inline summary expansion, and mobile deliveries."""
from __future__ import annotations

import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import bot_hub, line_context, providers
from workbench.server import handler
from workbench.store import Store, archive, confirm, create_candidate, digest, now

OUT_DIR = Path(os.environ.get("VEECO_SEMANTIC_SUMMARY_SHOTS", "/tmp/veeco-semantic-summary-shots"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _assert_ui_invariants(page) -> None:
    bare_selects = page.evaluate("""() => Array.from(document.querySelectorAll('select')).filter(s => {
      if (s.classList.contains('sr-only') || s.closest('.ap-picker, .is-custom-picker')) return false;
      const cs = getComputedStyle(s);
      const r = s.getBoundingClientRect();
      return cs.display !== 'none' && cs.visibility !== 'hidden' && r.width > 2 && r.height > 2;
    }).length""")
    assert bare_selects == 0, f"Found visible bare <select>: {bare_selects}"
    overflow = page.evaluate("() => document.documentElement.scrollWidth - document.documentElement.clientWidth")
    assert overflow <= 1, f"Horizontal overflow: {overflow}px"


def run_verify() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        proj_dir = root / "workspace" / "vmeg-core"
        proj_dir.mkdir(parents=True)
        store = Store(root / "data")
        with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe in ("codex", "claude") else None):
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("sem-ui"), now() + 1800))
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('vmeg-core', 'vmeg-core')")
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('veeco', 'veeco')")
                providers.update_onboarding_state(db, store.root, {"completed": True, "line": "vmeg-core"}, local_desktop=True)
                line_context.save_line_context(db, {"line": "vmeg-core", "root_path": str(proj_dir), "name": "vmeg-core"})

                th = bot_hub.ensure_bot_thread(db)
                stamp = now()

                # 1. Engineering build task (should show 已完成 + outcome strip 改动 3 个文件 · 查看改动)
                t_build = create_candidate(db, {
                    "line": "veeco",
                    "title": "优化顶栏按钮间距与对齐",
                    "body": "调整顶栏按钮间距到 8px 并补齐回归测试",
                    "flow": "build",
                })
                confirm(db, [{"id": t_build, "version": 1}])
                bot_hub.record_task_in_bot_thread(
                    db, thread_id=th["id"], user_text="优化顶栏按钮间距与对齐",
                    task_id=t_build, target_line="veeco", confirmed=True,
                )
                db.execute(
                    "INSERT INTO task_turn_changes(id, task, line, round, files_count, added, removed, summary_json, diff_json, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    ("tc_ui_1", t_build, "veeco", 1, 3, 28, 9, "[]", "{}", stamp, stamp),
                )
                archive(db, t_build, "已完成顶栏按钮间距统一（8px）并通过亮暗色回归校验。", "通过", "工作台")
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp, t_build))

                # 2. Formal artifact delivery task (should show 已交付 + outcome strip 产出 2 项文件 · 查看产物)
                t_deliv = create_candidate(db, {
                    "line": "vmeg-core",
                    "title": "导出本周用户留存分析表",
                    "body": "导出本周用户留存 CSV 交付物",
                    "flow": "brief",
                })
                confirm(db, [{"id": t_deliv, "version": 1}])
                bot_hub.record_task_in_bot_thread(
                    db, thread_id=th["id"], user_text="导出本周用户留存分析表",
                    task_id=t_deliv, target_line="vmeg-core", confirmed=True,
                )
                art_dir = root / "arts"
                art_dir.mkdir(parents=True, exist_ok=True)
                for idx in (1, 2):
                    fp = art_dir / f"retention_{idx}.csv"
                    fp.write_text("day,rate\n1,0.42\n", encoding="utf-8")
                    db.execute(
                        "INSERT INTO task_artifacts(id, task, line, rel_path, name, mime, kind, size, sha256, stage, round, created, updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (f"art_{idx}", t_deliv, "vmeg-core", fp.name, fp.name, "text/csv", "file", fp.stat().st_size, digest("x"), 0, 1, stamp, stamp),
                    )
                archive(db, t_deliv, "已生成本周用户留存 CSV 报表与趋势摘要。", "通过", "工作台")
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp + 1, t_deliv))

                # 3. Read-only progress query as the latest message (should show 已汇总 + inline summary card, NO 已交付!)
                t_sum = create_candidate(db, {
                    "line": "vmeg-core",
                    "title": "帮我看看 vmeg live-translation的进展到哪里了",
                    "body": "帮我看看 vmeg live-translation的进展到哪里了",
                    "flow": "auto",
                })
                confirm(db, [{"id": t_sum, "version": 1}])
                bot_hub.record_task_in_bot_thread(
                    db, thread_id=th["id"], user_text="帮我看看 vmeg live-translation的进展到哪里了",
                    task_id=t_sum, target_line="vmeg-core", confirmed=True,
                )
                deliv_sum = (
                    "## 核心结论\n"
                    "**live-translation** 主干联调已收尾，当前正在预发环境灰度验证。\n\n"
                    "- PR #412 已合并，WebRTC 实时字幕延迟由 620ms 降至 310ms\n"
                    "- 日语/韩语术语表词库已导入，待产品侧确认 2 条专有名词译法\n"
                    "- 计划明早完成回归压测后切 20% 流量\n\n"
                    "### 依据与备注\n"
                    "- 核对主干 commit 与预发看板\n"
                )
                archive(db, t_sum, deliv_sum, "", "工作台")
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (stamp + 2, t_sum))
                bot_hub.notify_bot_thread_task_attention(db, t_sum)

                # 4. Scrolled-away read-only query: original capsule is followed by newer chat, so Vixi appends ONE concise recap
                #    at the bottom, and the recap's linked capsule must stay compact (no duplicate inline summary block).
                t_scrolled = create_candidate(db, {
                    "line": "vmeg-core",
                    "title": "查一下发版版本号到哪了",
                    "body": "查一下发版版本号到哪了",
                    "flow": "auto",
                })
                confirm(db, [{"id": t_scrolled, "version": 1}])
                bot_hub.record_task_in_bot_thread(
                    db, thread_id=th["id"], user_text="查一下发版版本号到哪了",
                    task_id=t_scrolled, target_line="vmeg-core", confirmed=True,
                )
                db.execute(
                    "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
                    ("m_ui_newer_1", th["id"], "user", "顺便一会儿帮我看看另一个问题", "", "", "[]", "[]", now()),
                )
                archive(db, t_scrolled, "当前已发版至 v2.8.4。\n- iOS 与桌面端均已同步发布", "", "工作台")
                db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), t_scrolled))
                assert bot_hub.notify_bot_thread_task_attention(db, t_scrolled) is True

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{srv.server_port}"
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                    page = ctx.new_page()
                    console_errs: list[str] = []
                    page.on("pageerror", lambda err: console_errs.append(str(err)))
                    page.goto(base + "/", wait_until="networkidle")
                    page.evaluate("""async () => {
                      await fetch('/api/pair', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ code: 'sem-ui', device: 'sem-pw' })
                      });
                    }""")
                    page.reload(wait_until="networkidle")
                    page.wait_for_selector(".bot-task-followup-summary", timeout=10000)

                    # Verify DOM semantics
                    info = page.evaluate("""() => {
                      const cards = Array.from(document.querySelectorAll('.bot-task-followup')).map(el => ({
                        key: el.dataset.botKey || '',
                        semantic: el.dataset.semantic || '',
                        status: el.querySelector('.bot-task-followup-status')?.textContent?.trim() || '',
                        title: el.querySelector('.bot-task-followup-title')?.textContent?.trim() || '',
                        hasSummary: Boolean(el.querySelector('.bot-task-followup-summary')),
                        lead: el.querySelector('.bot-task-summary-lead')?.textContent?.trim() || '',
                        bullets: Array.from(el.querySelectorAll('.bot-task-summary-list li')).map(li => li.textContent.trim()),
                        outcomeStat: el.querySelector('.bot-task-outcome-stat')?.textContent?.trim() || '',
                        outcomeMore: el.querySelector('.bot-task-outcome-more')?.textContent?.trim() || '',
                      }));
                      const msgs = Array.from(document.querySelectorAll('.bot-chat-msg')).map(m => ({
                        text: m.innerText || '',
                        cardsCount: m.querySelectorAll('.bot-task-followup').length,
                        summaryCardsCount: m.querySelectorAll('.bot-task-followup-summary').length,
                      }));
                      return { cards, msgs };
                    }""")
                    cards = info["cards"]
                    msgs = info["msgs"]
                    sum_inline = [c for c in cards if "live-translation" in c["title"]]
                    assert len(sum_inline) == 1, f"Missing inline summary card: {cards}"
                    assert sum_inline[0]["semantic"] == "summary"
                    assert sum_inline[0]["status"] == "已汇总", f"Wrong summary status: {sum_inline[0]}"
                    assert sum_inline[0]["hasSummary"], "Summary card missing inline summary block"
                    assert "live-translation" in sum_inline[0]["lead"], f"Wrong lead: {sum_inline[0]}"
                    assert len(sum_inline[0]["bullets"]) == 3, f"Expected 3 bullets: {sum_inline[0]}"

                    # Verify scrolled-away Vixi recap message at bottom: contains v2.8.4 and its linked pill has NO duplicate summary box
                    recap_msgs = [m for m in msgs if "v2.8.4" in m["text"] and "查好啦" in m["text"]]
                    assert len(recap_msgs) == 1, f"Missing scrolled-away Vixi recap message: {msgs}"
                    assert recap_msgs[0]["cardsCount"] == 1 and recap_msgs[0]["summaryCardsCount"] == 0, f"Recap pill must stay compact: {recap_msgs[0]}"

                    by_sem = {c["semantic"]: c for c in cards if c["semantic"] in ("build", "delivery")}
                    assert "build" in by_sem, f"Missing build card: {cards}"
                    assert by_sem["build"]["status"] == "已完成", f"Wrong build status: {by_sem['build']}"
                    assert "改动 3 个文件" in by_sem["build"]["outcomeStat"]
                    assert "查看改动" in by_sem["build"]["outcomeMore"]

                    assert "delivery" in by_sem, f"Missing delivery card: {cards}"
                    assert by_sem["delivery"]["status"] == "已交付", f"Wrong delivery status: {by_sem['delivery']}"
                    assert "产出 2 项文件" in by_sem["delivery"]["outcomeStat"]
                    assert "查看产物" in by_sem["delivery"]["outcomeMore"]

                    # Dark mode screenshot
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "01-bot-semantic-dark.png"))

                    # Light mode screenshot
                    page.evaluate("() => { document.documentElement.dataset.theme = 'light'; }")
                    page.wait_for_timeout(200)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "02-bot-semantic-light.png"))

                    # Mobile 390x844 screenshot (Bot chat + Mobile deliveries no [object Object])
                    page.evaluate("() => { document.documentElement.dataset.theme = 'dark'; }")
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(300)
                    page.wait_for_selector(".bot-task-followup-summary", timeout=5000)
                    _assert_ui_invariants(page)
                    page.screenshot(path=str(OUT_DIR / "03-bot-semantic-mobile.png"))

                    # Check mobileDeliveriesView() on both 'unacked' and 'all' filters to verify ZERO "[object Object]"
                    mob_deliv_html = page.evaluate("""() => {
                      if (typeof mobileDeliveriesView !== 'function') return '';
                      const prev = typeof mobileCodexState !== 'undefined' ? mobileCodexState.deliveryFilter : 'unacked';
                      const h1 = mobileDeliveriesView();
                      if (typeof mobileCodexState !== 'undefined') mobileCodexState.deliveryFilter = 'all';
                      const h2 = mobileDeliveriesView();
                      if (typeof mobileCodexState !== 'undefined') mobileCodexState.deliveryFilter = prev;
                      return h1 + '\\n' + h2;
                    }""")
                    assert "[object Object]" not in mob_deliv_html, f"Found [object Object] in mobile deliveries: {mob_deliv_html[:400]}"
                    assert "live-translation" in mob_deliv_html and "已汇总" in mob_deliv_html, "Mobile deliveries missing summary content"

                    assert not console_errs, f"Console/page errors: {console_errs}"
                    browser.close()
                    print(f"PASS: verified semantic status, inline summary, dark/light/mobile shots -> {OUT_DIR}")
            finally:
                srv.shutdown()


if __name__ == "__main__":
    run_verify()
