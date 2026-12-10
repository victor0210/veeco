"""Playwright E2E & visual verification for high-density semantic @ mention popover (#apAtPopover)."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright

from workbench import knowledge, line_context, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate

OUT_DIR = Path(
    os.environ.get("APLIOT_TASK_WORKSPACE")
    or tempfile.mkdtemp(prefix="veeco_at_popover_ui_")
)
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _seed_workspace(proj_dir: Path) -> None:
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "app.py").write_text("print('veeco')\n", encoding="utf-8")
    (proj_dir / "LICENSE").write_text("MIT License\n", encoding="utf-8")
    (proj_dir / "VERSION").write_text("1.2.3\n", encoding="utf-8")
    (proj_dir / "README.md").write_text("# Veeco\n", encoding="utf-8")
    (proj_dir / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    (proj_dir / "docs").mkdir(exist_ok=True)
    (proj_dir / "docs" / "design_spec.md").write_text("# Design Spec\n", encoding="utf-8")
    (proj_dir / "static").mkdir(exist_ok=True)
    (proj_dir / "static" / "agent.js").write_text("console.log('ok');\n", encoding="utf-8")
    (proj_dir / "static" / "app.css").write_text("body{}\n", encoding="utf-8")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco_at_popover_") as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
        },
    ), patch(
        "workbench.providers._find_cli_binary",
        side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
    ), patch(
        "workbench.server.desktop.owner_browser",
        return_value=True,
    ), patch(
        "workbench.server.wake_workers",
        return_value=None,
    ):
        proj_dir = Path(tmp) / "demo-project"
        _seed_workspace(proj_dir)

        store = Store(Path(tmp))
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(
                db, store.root, {"completed": True, "line": "personal"}, local_desktop=True
            )
            line_context.save_line_context(
                db,
                {"line": "personal", "root_path": str(proj_dir)},
            )
            feishu_kb = knowledge.configure(
                db,
                "add",
                {
                    "line": "personal",
                    "name": "Demo Workspace Wiki",
                    "connector": "feishu_doc",
                    "provider": "feishu",
                    "locator": "wiki_demo_token_001",
                },
            )
            knowledge.bind_sources(db, "line", "personal", [feishu_kb["id"]])
            knowledge.configure(
                db,
                "add",
                {
                    "line": "personal",
                    "name": "API 规范文档",
                    "connector": "public_web",
                    "provider": "web",
                    "locator": "https://example.com/api",
                },
            )
            tid_done = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "梳理移动端交互验收标准",
                    "body": "核对移动端核心页面",
                    "criteria": "交付清单",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_done, "version": 1}])
            db.execute("UPDATE tasks SET status='done' WHERE id=?", (tid_done,))
            tid_run = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "排查构建产物打包耗时",
                    "body": "定位慢步骤",
                    "criteria": "给出耗时分布",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_run, "version": 1}])

        srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        base = f"http://127.0.0.1:{port}/"
        errors: list[str] = []

        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch()
                ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
                page = ctx.new_page()
                page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                page.on(
                    "console",
                    lambda m: errors.append(f"console.{m.type}: {m.text}")
                    if m.type == "error"
                    and "favicon" not in m.text.lower()
                    and "401 (unauthorized)" not in m.text.lower()
                    else None,
                )

                # 1) Dark theme (default Bot workspace)
                page.goto(base, wait_until="domcontentloaded")
                page.evaluate(
                    """() => {
                      localStorage.setItem('apliot.theme.v1', 'dark');
                      localStorage.setItem('apliot.bubbleSkin.v1', 'default');
                      document.documentElement.dataset.theme = 'dark';
                    }"""
                )
                page.reload(wait_until="networkidle")
                page.locator("#agentInput").wait_for(state="visible", timeout=15000)
                page.evaluate("() => { if (typeof botState !== 'undefined') botState.line = 'personal'; if (typeof line !== 'undefined') line = 'personal'; }")

                inp = page.locator("#agentInput")
                inp.click()
                inp.fill("@")
                page.locator("#apAtPopover .ap-at-item").first.wait_for(state="visible", timeout=8000)
                page.locator("#apAtPopover .ap-at-item", has_text="app.py").wait_for(state="visible", timeout=8000)
                page.wait_for_timeout(180)

                metrics = page.evaluate(
                    """() => {
                      const pop = document.getElementById('apAtPopover');
                      const items = [...pop.querySelectorAll('.ap-at-item')];
                      const heights = items.map(el => Math.round(el.getBoundingClientRect().height * 10) / 10);
                      const popRect = pop.getBoundingClientRect();
                      const formRect = document.getElementById('agentForm').getBoundingClientRect();
                      const visibleCount = items.filter(el => {
                        const r = el.getBoundingClientRect();
                        return r.top >= popRect.top - 1 && r.bottom <= popRect.bottom + 1;
                      }).length;
                      const byTitle = {};
                      for (const el of items) {
                        const t = el.querySelector('.ap-at-title')?.textContent?.trim() || '';
                        const sub = el.querySelector('.ap-at-sub')?.textContent?.trim() || '';
                        const badge = el.querySelector('.ap-at-badge')?.textContent?.trim() || '';
                        const badgeCls = el.querySelector('.ap-at-badge')?.className || '';
                        const icoCls = el.querySelector('.ap-at-ico')?.className || '';
                        const hasFeishu = Boolean(el.querySelector('.icon-feishu'));
                        const ftCls = el.querySelector('.ft-ico')?.className || '';
                        byTitle[t] = { sub, badge, badgeCls, icoCls, hasFeishu, ftCls };
                      }
                      const popCs = getComputedStyle(pop);
                      const titleFs = parseFloat(getComputedStyle(items[0].querySelector('.ap-at-title')).fontSize);
                      return {
                        isDark: pop.classList.contains('is-dark'),
                        bg: popCs.backgroundColor,
                        color: popCs.color,
                        titleFs,
                        maxRowH: Math.max(...heights),
                        avgRowH: Math.round((heights.reduce((a, b) => a + b, 0) / heights.length) * 10) / 10,
                        totalItems: items.length,
                        visibleCount,
                        leftDelta: Math.abs(popRect.left - formRect.left),
                        gapAboveForm: Math.round((formRect.top - popRect.bottom) * 10) / 10,
                        byTitle,
                      };
                    }"""
                )
                print("DARK_METRICS:", metrics)
                assert metrics["isDark"], f"Expected .is-dark on dark theme: {metrics}"
                assert metrics["titleFs"] <= 12.1, f"Title font too large: {metrics['titleFs']}"
                assert metrics["maxRowH"] <= 30.0, f"Row height too tall (low density): {metrics['maxRowH']}"
                assert metrics["visibleCount"] >= 7, f"Too few visible rows in popover: {metrics['visibleCount']}"
                assert metrics["leftDelta"] <= 4.0, f"Popover left misaligned: {metrics['leftDelta']}"
                assert metrics["gapAboveForm"] >= 2.0, f"Popover overlaps composer: {metrics['gapAboveForm']}"
                assert metrics["byTitle"]["Demo Workspace Wiki"]["hasFeishu"], "Expected Feishu brand icon for Demo Workspace Wiki"
                assert "is-ok" in metrics["byTitle"]["Demo Workspace Wiki"]["badgeCls"], "Expected green ok badge for 已共享"
                assert metrics["byTitle"]["app.py"]["sub"] == "", f"Root file should not repeat filename: {metrics['byTitle']['app.py']}"
                assert "is-py" in metrics["byTitle"]["app.py"]["ftCls"], f"Expected Python ft-ico: {metrics['byTitle']['app.py']}"
                assert metrics["byTitle"]["app.py"]["badge"] == "Python"
                assert metrics["byTitle"]["LICENSE"]["sub"] == ""
                assert "is-license" in metrics["byTitle"]["LICENSE"]["ftCls"]
                assert metrics["byTitle"]["LICENSE"]["badge"] == "协议"
                assert metrics["byTitle"]["VERSION"]["sub"] == ""
                assert "is-ver" in metrics["byTitle"]["VERSION"]["ftCls"]
                assert metrics["byTitle"]["VERSION"]["badge"] == "版本"

                page.screenshot(path=str(OUT_DIR / "01_at_popover_dark.png"))
                # Zoomed crop around popover + composer
                box = page.evaluate(
                    """() => {
                      const p = document.getElementById('apAtPopover').getBoundingClientRect();
                      const f = document.getElementById('agentForm').getBoundingClientRect();
                      return {
                        x: Math.max(0, Math.floor(Math.min(p.left, f.left) - 16)),
                        y: Math.max(0, Math.floor(p.top - 16)),
                        width: Math.min(720, Math.ceil(Math.max(p.right, f.left + 440) - Math.min(p.left, f.left) + 32)),
                        height: Math.ceil(f.bottom - p.top + 28),
                      };
                    }"""
                )
                page.screenshot(path=str(OUT_DIR / "01b_at_popover_dark_crop.png"), clip=box)

                # Test nested file query shows parent dir inline (no filename duplication)
                inp.fill("@design_spec")
                page.locator("#apAtPopover .ap-at-item", has_text="design_spec.md").wait_for(state="visible", timeout=5000)
                nested_info = page.evaluate(
                    """() => {
                      const el = [...document.querySelectorAll('#apAtPopover .ap-at-item')].find(x => x.textContent.includes('design_spec.md'));
                      return {
                        title: el?.querySelector('.ap-at-title')?.textContent?.trim(),
                        sub: el?.querySelector('.ap-at-sub')?.textContent?.trim(),
                        badge: el?.querySelector('.ap-at-badge')?.textContent?.trim(),
                        ftCls: el?.querySelector('.ft-ico')?.className,
                      };
                    }"""
                )
                assert nested_info["title"] == "design_spec.md", nested_info
                assert nested_info["sub"] == "docs/", nested_info
                assert nested_info["badge"] == "MD", nested_info
                assert "is-md" in (nested_info["ftCls"] or ""), nested_info

                # Test keyboard Enter selection
                inp.press("Enter")
                assert "@docs/design_spec.md " in inp.input_value(), inp.input_value()

                # 2) Light theme verification
                page.evaluate(
                    """() => {
                      localStorage.setItem('apliot.theme.v1', 'light');
                      localStorage.setItem('apliot.bubbleSkin.v1', 'default');
                      document.documentElement.dataset.theme = 'light';
                    }"""
                )
                page.reload(wait_until="networkidle")
                page.wait_for_function("() => typeof render === 'function' && typeof data !== 'undefined' && data", timeout=15000)
                page.evaluate("() => { page = 'bot'; if (typeof botState !== 'undefined') botState.line = 'personal'; if (typeof line !== 'undefined') line = 'personal'; render(); }")
                page.locator("#agentInput").wait_for(state="visible", timeout=15000)
                page.locator("#agentInput").click()
                page.locator("#agentInput").fill("@")
                page.locator("#apAtPopover .ap-at-item", has_text="app.py").wait_for(state="visible", timeout=8000)
                page.wait_for_timeout(150)
                light_info = page.evaluate(
                    """() => {
                      const pop = document.getElementById('apAtPopover');
                      const cs = getComputedStyle(pop);
                      return { isLight: pop.classList.contains('is-light'), bg: cs.backgroundColor, color: cs.color };
                    }"""
                )
                print("LIGHT_METRICS:", light_info)
                assert light_info["isLight"], light_info
                page.screenshot(path=str(OUT_DIR / "02_at_popover_light_crop.png"), clip=box)

                # 3) Light HTML theme + Codex dark skin parity (on sessionView .session-shell.skin-codex)
                page.evaluate(
                    """() => {
                      localStorage.setItem('apliot.theme.v1', 'light');
                      localStorage.setItem('apliot.bubbleSkin.v1', 'codex');
                      document.documentElement.dataset.theme = 'light';
                    }"""
                )
                page.reload(wait_until="networkidle")
                page.wait_for_function("() => typeof openSession === 'function' && typeof data !== 'undefined' && data", timeout=15000)
                page.evaluate("(tid) => openSession('task', tid)", tid_done)
                page.locator("#sessionFollowupInput").wait_for(state="visible", timeout=15000)
                page.locator("#sessionFollowupInput").click()
                page.locator("#sessionFollowupInput").fill("@")
                page.locator("#apAtPopover .ap-at-item", has_text="app.py").wait_for(state="visible", timeout=8000)
                page.wait_for_timeout(150)
                codex_info = page.evaluate(
                    """() => {
                      const pop = document.getElementById('apAtPopover');
                      const cs = getComputedStyle(pop);
                      const pyCs = getComputedStyle(pop.querySelector('.ft-ico.is-py'));
                      const turnItem = pop.querySelector('.ap-at-item[data-at-kind="turn"]');
                      return {
                        isDark: pop.classList.contains('is-dark'),
                        bg: cs.backgroundColor,
                        color: cs.color,
                        pyColor: pyCs.color,
                        turnSub: turnItem?.querySelector('.ap-at-sub')?.textContent?.trim() || '',
                      };
                    }"""
                )
                print("CODEX_LIGHT_HOST_METRICS:", codex_info)
                assert codex_info["isDark"], f"Expected dark popover on codex skin: {codex_info}"
                assert codex_info["bg"] == "rgb(37, 37, 37)", codex_info
                assert codex_info["color"] == "rgb(248, 248, 250)", codex_info
                assert codex_info["turnSub"] == "", f"Turn item should not duplicate user prompt as sub: {codex_info}"
                codex_box = page.evaluate(
                    """() => {
                      const p = document.getElementById('apAtPopover').getBoundingClientRect();
                      const f = document.getElementById('sessionFollowupForm').getBoundingClientRect();
                      return {
                        x: Math.max(0, Math.floor(Math.min(p.left, f.left) - 16)),
                        y: Math.max(0, Math.floor(p.top - 16)),
                        width: Math.min(720, Math.ceil(Math.max(p.right, f.left + 440) - Math.min(p.left, f.left) + 32)),
                        height: Math.ceil(f.bottom - p.top + 28),
                      };
                    }"""
                )
                page.screenshot(path=str(OUT_DIR / "03_at_popover_codex_crop.png"), clip=codex_box)

                # 4) Mobile 390x844 viewport
                page.set_viewport_size({"width": 390, "height": 844})
                page.evaluate(
                    """() => {
                      localStorage.setItem('apliot.theme.v1', 'dark');
                      localStorage.setItem('apliot.bubbleSkin.v1', 'default');
                      document.documentElement.dataset.theme = 'dark';
                    }"""
                )
                page.reload(wait_until="networkidle")
                page.wait_for_function("() => typeof openSession === 'function' && typeof data !== 'undefined' && data", timeout=15000)
                page.evaluate("(tid) => openSession('task', tid)", tid_done)
                page.locator("#sessionFollowupInput").wait_for(state="visible", timeout=15000)
                page.locator("#sessionFollowupInput").click()
                page.locator("#sessionFollowupInput").fill("@")
                page.locator("#apAtPopover .ap-at-item", has_text="app.py").wait_for(state="visible", timeout=8000)
                page.wait_for_timeout(150)
                mob_info = page.evaluate(
                    """() => {
                      const r = document.getElementById('apAtPopover').getBoundingClientRect();
                      return { left: r.left, right: r.right, width: r.width, top: r.top, bottom: r.bottom };
                    }"""
                )
                print("MOBILE_METRICS:", mob_info)
                assert mob_info["left"] >= 8 and mob_info["right"] <= 382, mob_info
                page.screenshot(path=str(OUT_DIR / "04_at_popover_mobile.png"))

                browser.close()
        finally:
            srv.shutdown()
            srv.server_close()

        assert not errors, f"Console/Page errors: {errors}"
        print(f"OK — all @ popover UI checks passed. Screenshots saved to {OUT_DIR}")


if __name__ == "__main__":
    main()
