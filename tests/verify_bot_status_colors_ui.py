"""Playwright UI verification for Bot right-panel status group header colors (dark, light, mobile)."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright
from workbench import providers, secretary_prep, secretary_store
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, digest, now


def run_verify(out_dir: Path | None = None) -> None:
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="veeco-bot-status-colors-") as td, patch.dict(os.environ, {
        "APLIOT_DISABLE_LARK_PROBE": "1",
        "APLIOT_DISABLE_REMOTE_ACCESS": "1",
        "APLIOT_DISABLE_UPDATE_CHECK": "1",
        "APLIOT_BROWSER_POOL_DIR": os.path.join(td, "browser-pool"),
    }):
        store = Store(td)
        ts = now()
        with patch.object(
            providers,
            "_find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ), store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(db, store.root, {"completed": True, "line": "personal"}, local_desktop=True)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("grp-colors"), ts + 900))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", ("veeco", "veeco"))
            db.execute("INSERT OR REPLACE INTO lines(id,name,share,learn) VALUES(?,?,0,1)", ("vmeg", "vmeg-core"))

            t_run = create_candidate(db, {"line": "veeco", "title": "目标进度树图与右侧推进流联调", "body": "联调验证", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_run, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 30, t_run))

            t_run2 = create_candidate(db, {"line": "vmeg", "title": "排查订阅取消后扣款原因", "body": "排查原因", "flow": "quick", "agent": "codex"})
            confirm(db, [{"id": t_run2, "version": 1}])
            db.execute("UPDATE tasks SET status='running', updated=? WHERE id=?", (ts - 25, t_run2))

            secretary_prep.sync_matters_from_sources(db, store_root=store.root)

            seeds = [
                ("veeco", "todo", "urgent", "线上支付回调异常排查", "紧急", 95),
                ("vmeg", "tracking", "blocked", "飞书权限审批超时未回", "阻塞 18h", 92),
                ("veeco", "todo", "decision", "v0.3.0 目标树拆分方案待确认", "待定", 85),
                ("veeco", "todo", "verify", "右侧状态色区分样式实现与核验", "待核验", 80),
                ("veeco", "tracking", "followup", "移动端 390x844 视觉细节追踪", "跟进中", 65),
                ("veeco", "tracking", "waiting_ext", "等设计同学确认图标规范", "2h", 60),
                ("veeco", "todo", "recent_done", "补齐三端静态资源白名单校验", "刚刚", 55),
                ("veeco", "archived", "done", "历史已归档的常规构建任务", "昨天", 10),
            ]
            for line, bucket, sub, title, meta, pri in seeds:
                secretary_store.upsert_matter(
                    db,
                    line=line,
                    bucket=bucket,
                    sub_bucket=sub,
                    title=title,
                    one_line_meta=meta,
                    digest_md=title,
                    priority_score=pri,
                )

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        url = f"http://127.0.0.1:{port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                console_errors: list[str] = []
                page.on("pageerror", lambda err: console_errors.append(str(err)))
                page.goto(url)
                resp = page.request.post(f"{url}/api/pair", data={"code": "grp-colors", "device": "verify-grp-colors"})
                assert resp.ok, resp.status
                page.reload()
                page.wait_for_function("() => Boolean(data)")
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); command('page', 'bot'); }")
                page.wait_for_function("() => botState.threadLoaded && botState.loaded")
                page.wait_for_selector('[data-bot-key="grp:running"] .bot-v4-grp-head.is-running', timeout=8000)
                page.wait_for_timeout(200)

                def collect_colors() -> dict:
                    return page.evaluate("""() => {
                      const ids = ['urgent', 'blocked', 'decision', 'running', 'followup', 'waiting_ext', 'recent_done', 'completed'];
                      const out = {};
                      for (const id of ids) {
                        const sec = document.querySelector(`[data-bot-key="grp:${id}"]`);
                        const head = sec?.querySelector('.bot-v4-grp-head');
                        const glyph = head?.querySelector('.bot-grp-glyph');
                        const svg = glyph?.querySelector('svg');
                        const lbl = head?.querySelector('.bot-v4-grp-lbl');
                        const cnt = head?.querySelector('.bot-v4-grp-cnt');
                        out[id] = head ? {
                          cls: head.className,
                          head: getComputedStyle(head).color,
                          glyph: glyph ? getComputedStyle(glyph).color : '',
                          svg: svg ? getComputedStyle(svg).color : '',
                          lbl: lbl ? getComputedStyle(lbl).color : '',
                          cnt: cnt ? getComputedStyle(cnt).color : '',
                        } : null;
                      }
                      return out;
                    }""")

                dark = collect_colors()
                assert "is-recent-done" in dark["recent_done"]["cls"], dark["recent_done"]
                assert "is-running" in dark["running"]["cls"], dark["running"]
                assert "is-followup" in dark["followup"]["cls"], dark["followup"]
                assert "is-waiting-ext" in dark["waiting_ext"]["cls"], dark["waiting_ext"]
                assert dark["urgent"]["head"] == "rgb(248, 113, 113)", dark["urgent"]
                assert dark["blocked"]["head"] == "rgb(248, 113, 113)", dark["blocked"]
                assert dark["decision"]["head"] == "rgb(251, 191, 36)", dark["decision"]
                assert dark["recent_done"]["glyph"] == dark["recent_done"]["head"] == "rgb(110, 231, 183)", dark["recent_done"]
                assert dark["running"]["glyph"] == "" and dark["running"]["svg"] == "", dark["running"]
                assert dark["running"]["head"] == dark["running"]["lbl"] == dark["running"]["cnt"], dark["running"]
                assert dark["running"]["head"] != dark["completed"]["head"] and dark["running"]["head"] != dark["followup"]["head"], dark
                assert dark["followup"]["head"] == dark["followup"]["glyph"] and dark["followup"]["head"] != dark["completed"]["head"], dark["followup"]
                assert dark["waiting_ext"]["head"] == dark["waiting_ext"]["glyph"] and dark["waiting_ext"]["head"] != dark["completed"]["head"], dark["waiting_ext"]
                assert dark["completed"]["head"] == "rgb(156, 156, 164)", dark["completed"]
                if out_dir is not None:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "status-colors-dark-panel.png"))

                page.evaluate("() => { applyTheme('light'); applyBubbleSkin('auto'); render(); }")
                page.wait_for_timeout(200)
                light = collect_colors()
                assert light["urgent"]["head"] == "rgb(220, 38, 38)", light["urgent"]
                assert light["decision"]["head"] == "rgb(180, 83, 9)", light["decision"]
                assert light["recent_done"]["glyph"] == light["recent_done"]["head"] == "rgb(4, 120, 87)", light["recent_done"]
                assert light["running"]["glyph"] == "" and light["running"]["svg"] == "", light["running"]
                assert light["running"]["head"] == "rgb(37, 99, 235)" and light["running"]["lbl"] == light["running"]["cnt"] == light["running"]["head"], light["running"]
                assert light["followup"]["head"] != light["running"]["head"] and light["followup"]["head"] != light["completed"]["head"], light
                assert light["waiting_ext"]["head"] != light["decision"]["head"] and light["waiting_ext"]["head"] != light["completed"]["head"], light
                assert light["completed"]["head"] == "rgb(142, 142, 147)", light["completed"]
                if out_dir is not None:
                    page.locator("#botTaskPanel").screenshot(path=str(out_dir / "status-colors-light-panel.png"))

                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate("() => { applyTheme('dark'); applyBubbleSkin('codex'); botState.mobileRailOpen = true; render(); }")
                page.wait_for_timeout(150)
                mob_overflow = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 1")
                assert not mob_overflow, "Mobile viewport has horizontal overflow"
                if out_dir is not None:
                    page.screenshot(path=str(out_dir / "status-colors-mobile-390.png"))

                assert not console_errors, f"Unexpected page errors: {console_errors}"
                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()
    print("PASS: verify_bot_status_colors_ui")


if __name__ == "__main__":
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    run_verify(out)
