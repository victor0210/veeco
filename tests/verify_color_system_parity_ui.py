"""Playwright E2E & visual verification: Agent workbench color parity across Bot workspace,
Plan confirmation card, Plan-mode QA dock, Slash popover (including light+skin-codex),
and clean zero-outline focus contract on all text inputs."""
from __future__ import annotations

import json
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

from workbench import goals_plans, providers
from workbench.server import handler
from workbench.store import Store, confirm, create_candidate, finish, now

OUT_DIR = Path(
    os.environ.get("APLIOT_TASK_WORKSPACE")
    or tempfile.mkdtemp(prefix="veeco_color_parity_ui_")
)
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _assert_clean_focus(page, input_sel: str, box_sel: str | None = None, label: str = "") -> None:
    st = page.evaluate(
        """([inpSel, boxSel]) => {
          const inp = document.querySelector(inpSel);
          if (!inp) return null;
          inp.focus();
          const cs = getComputedStyle(inp);
          const box = boxSel ? inp.closest(boxSel) : null;
          const bcs = box ? getComputedStyle(box) : null;
          return {
            outlineStyle: cs.outlineStyle,
            boxShadow: cs.boxShadow,
            borderTopWidth: cs.borderTopWidth,
            boxOutlineStyle: bcs ? bcs.outlineStyle : 'none',
            boxShadowBox: bcs ? bcs.boxShadow : 'none',
            boxBg: bcs ? bcs.backgroundColor : null,
          };
        }""",
        [input_sel, box_sel],
    )
    assert st is not None, f"[{label}] missing input selector: {input_sel}"
    assert st["outlineStyle"] == "none", f"[{label}] unexpected input outline: {st}"
    assert st["boxShadow"] == "none", f"[{label}] unexpected input boxShadow: {st}"
    assert st["boxOutlineStyle"] == "none", f"[{label}] unexpected container outline: {st}"


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="veeco_color_parity_") as tmp, patch.dict(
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
    ):
        store = Store(Path(tmp))
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.update_onboarding_state(
                db, store.root, {"completed": True, "line": "personal"}, local_desktop=True
            )
            tid_plan = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "配色统一与 Plan 方案确认测试",
                    "body": "核对 Plan 确认卡与按钮配色",
                    "criteria": "视觉一致",
                    "flow": "quick",
                    "agent": "codex",
                    "mode": "plan",
                },
            )
            confirm(db, [{"id": tid_plan, "version": 1}])
            plan_json = json.dumps(
                {
                    "summary": "统一 Bot 页面、Plan 选择区与输入框聚焦态，全部映射 Agent 工作台核心 Token。",
                    "steps": [
                        {
                            "id": "s1",
                            "title": "Bot 表面与文字色阶对齐",
                            "detail": "#181818 / #1F1F1F / #222222 / #262626",
                            "enabled": True,
                            "risk": "read",
                        },
                        {
                            "id": "s2",
                            "title": "清理输入框聚焦多余外框",
                            "detail": "聚焦输入态零 outline 与零合成外圈",
                            "enabled": True,
                            "risk": "write",
                        },
                    ],
                    "questions": [
                        {
                            "id": "q1",
                            "question": "Bot 侧栏与画布的配色基调采用哪一种？",
                            "options": [
                                {"label": "纯中性炭灰阶（与工作台同源）", "recommended": True},
                                {"label": "保留偏蓝深灰"},
                            ],
                        }
                    ],
                    "criteria": [{"text": "亮暗双色与 Codex 皮肤零色差", "enabled": True}],
                },
                ensure_ascii=False,
            )
            goals_plans.on_plan_stage_finished(db, tid_plan, f"```json\n{plan_json}\n```")

            tid_qa = create_candidate(
                db,
                {
                    "line": "personal",
                    "title": "交互式问答卡配色测试",
                    "body": "核对 Plan-mode QA 选择区",
                    "criteria": "视觉一致",
                    "flow": "quick",
                    "agent": "codex",
                },
            )
            confirm(db, [{"id": tid_qa, "version": 1}])
            db.execute(
                "UPDATE tasks SET status='running', lease='lease-qa', expires=?, updated=? WHERE id=?",
                (now() + 300, now(), tid_qa),
            )
            qa_body = (
                "请确认以下两个选项：\n\n"
                '[VEECO_QUESTION]{"questions":['
                '{"question":"Bot 页面底色与卡片层级采用哪种方案？","options":['
                '{"label":"纯中性炭灰阶（#181818 / #1F1F1F / #222222）","detail":"与 Agent 工作台同源","recommended":true},'
                '{"label":"保留独立偏蓝暗色"}'
                ']}'
                '],"context":"统一全站视觉基线。","category":"preference","risk":"low","cost":"low"}[/VEECO_QUESTION]'
            )
            finish(
                db,
                {"id": tid_qa, "line": "personal", "flow": "quick", "lease": "lease-qa", "stage": 0, "runner": "codex"},
                {"output": qa_body},
            )

        with (
            patch("workbench.server.desktop.owner_browser", return_value=True),
            patch("workbench.server.wake_workers", return_value=None),
        ):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            port = srv.server_address[1]
            th = threading.Thread(target=srv.serve_forever, daemon=True)
            th.start()
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)
                    ctx = browser.new_context(
                        viewport={"width": 1440, "height": 900},
                        color_scheme="dark",
                        device_scale_factor=2,
                    )
                    page = ctx.new_page()
                    console_errors: list[str] = []
                    page.on("pageerror", lambda err: console_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda msg: console_errors.append(msg.text)
                        if msg.type == "error" and "Content Security Policy" in msg.text
                        else None,
                    )

                    page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
                    page.wait_for_function(
                        "() => typeof data !== 'undefined' && data && Array.isArray(data.tasks)",
                        timeout=10000,
                    )
                    page.evaluate(
                        "() => { localStorage.setItem('veeco.theme', 'dark'); document.documentElement.dataset.theme = 'dark'; }"
                    )
                    page.wait_for_timeout(250)

                    # 1. Bot workspace dark parity & clean focus
                    page.wait_for_selector(".bot-v4-shell", timeout=6000)
                    bot_dark = page.evaluate(
                        """() => ({
                          shellBg: getComputedStyle(document.querySelector('.bot-v4-shell')).backgroundColor,
                          railBg: getComputedStyle(document.querySelector('.bot-v4-rail')).backgroundColor,
                          tbBg: getComputedStyle(document.querySelector('#appTitlebar')).backgroundColor,
                          pillBg: getComputedStyle(document.querySelector('.bot-pill-box')).backgroundColor,
                        })"""
                    )
                    assert bot_dark["shellBg"] == "rgb(24, 24, 24)", f"Bot dark canvas mismatch: {bot_dark}"
                    assert bot_dark["railBg"] == "rgb(31, 31, 31)", f"Bot dark rail mismatch: {bot_dark}"
                    assert bot_dark["tbBg"] == "rgb(31, 31, 31)", f"Bot dark titlebar mismatch: {bot_dark}"
                    assert bot_dark["pillBg"] == "rgb(38, 38, 38)", f"Bot dark pill rest bg mismatch: {bot_dark}"
                    _assert_clean_focus(page, ".bot-pill-box textarea", ".bot-pill-box", "bot-pill-dark")
                    page.screenshot(path=str(OUT_DIR / "color_bot_dark.png"))

                    # Bot hover card dark
                    av = page.locator(".bot-avatar-btn").first
                    if av.count():
                        av.hover()
                        page.wait_for_timeout(350)
                        hc_bg = page.evaluate(
                            "() => { const el = document.querySelector('#apBotHoverCard'); return el ? getComputedStyle(el).backgroundColor : null; }"
                        )
                        assert hc_bg == "rgb(37, 37, 37)", f"Bot hover card dark bg mismatch: {hc_bg}"
                        page.mouse.move(700, 400)
                        page.wait_for_timeout(150)

                    # Bot right rail matter preview card (#apPreviewCard) dark
                    bot_row = page.locator("#botTaskPanel .bot-matter-row").first
                    assert bot_row.count() > 0, "Expected at least one bot matter row in right rail"
                    bot_row.hover()
                    page.wait_for_selector("#apPreviewCard.is-card.is-open", timeout=3000)
                    page.wait_for_timeout(150)
                    bot_preview_dark = page.evaluate(
                        """() => {
                          const el = document.querySelector('#apPreviewCard');
                          const t = el?.querySelector('.ap-tip-card-title');
                          const r = el?.querySelector('.ap-tip-card-row');
                          return el ? {
                            isDark: el.classList.contains('is-dark'),
                            bg: getComputedStyle(el).backgroundColor,
                            titleColor: t ? getComputedStyle(t).color : null,
                            rowColor: r ? getComputedStyle(r).color : null,
                          } : null;
                        }"""
                    )
                    assert bot_preview_dark and bot_preview_dark["isDark"], f"Bot preview card missing is-dark: {bot_preview_dark}"
                    assert bot_preview_dark["bg"] == "rgb(37, 37, 37)", f"Bot preview card dark bg mismatch: {bot_preview_dark}"
                    assert bot_preview_dark["titleColor"] == "rgb(248, 248, 250)", f"Bot preview card dark title mismatch: {bot_preview_dark}"
                    assert bot_preview_dark["rowColor"] == "rgb(189, 189, 196)", f"Bot preview card dark row mismatch: {bot_preview_dark}"
                    page.screenshot(path=str(OUT_DIR / "color_bot_preview_dark.png"))
                    page.mouse.move(700, 400)
                    page.wait_for_timeout(150)

                    # 2. Plan confirmation card dark + clean focus + left sidebar preview card dark
                    page.evaluate("(id) => openSession('task', id)", tid_plan)
                    page.wait_for_selector(".ap-plan-card", timeout=6000)

                    # Left sidebar preview card (#apPreviewCard) dark
                    sb_row = page.locator(".sb-tree-row [data-tip-card='1'], .sb-tree-row[data-tip-card='1']").first
                    assert sb_row.count() > 0, "Expected at least one sidebar tree row with data-tip-card"
                    sb_row.hover()
                    page.wait_for_selector("#apPreviewCard.is-card.is-open", timeout=3000)
                    page.wait_for_timeout(150)
                    sb_preview_dark = page.evaluate(
                        """() => {
                          const el = document.querySelector('#apPreviewCard');
                          const t = el?.querySelector('.ap-tip-card-title');
                          const r = el?.querySelector('.ap-tip-card-row');
                          return el ? {
                            isDark: el.classList.contains('is-dark'),
                            bg: getComputedStyle(el).backgroundColor,
                            titleColor: t ? getComputedStyle(t).color : null,
                            rowColor: r ? getComputedStyle(r).color : null,
                          } : null;
                        }"""
                    )
                    assert sb_preview_dark and sb_preview_dark["isDark"], f"Sidebar preview card missing is-dark: {sb_preview_dark}"
                    assert sb_preview_dark["bg"] == "rgb(37, 37, 37)", f"Sidebar preview card dark bg mismatch: {sb_preview_dark}"
                    assert sb_preview_dark["titleColor"] == "rgb(248, 248, 250)", f"Sidebar preview card dark title mismatch: {sb_preview_dark}"
                    assert sb_preview_dark["rowColor"] == "rgb(189, 189, 196)", f"Sidebar preview card dark row mismatch: {sb_preview_dark}"
                    page.screenshot(path=str(OUT_DIR / "color_sidebar_preview_dark.png"))
                    page.mouse.move(700, 400)
                    page.wait_for_timeout(150)
                    page.locator(".ap-mcq-opt").first.click()
                    page.wait_for_timeout(120)
                    plan_dark = page.evaluate(
                        """() => {
                          const card = document.querySelector('.ap-plan-card');
                          const opt = document.querySelector('.ap-mcq-opt.is-selected');
                          return {
                            cardBg: getComputedStyle(card).backgroundColor,
                            optBg: opt ? getComputedStyle(opt).backgroundColor : null,
                            optInk: opt ? getComputedStyle(opt).color : null,
                          };
                        }"""
                    )
                    assert plan_dark["cardBg"] == "rgb(34, 34, 34)", f"Plan card dark bg mismatch: {plan_dark}"
                    assert plan_dark["optBg"] == "rgb(244, 244, 245)", f"Plan selected opt bg mismatch: {plan_dark}"
                    assert plan_dark["optInk"] == "rgb(24, 24, 24)", f"Plan selected opt ink mismatch: {plan_dark}"
                    _assert_clean_focus(page, ".ap-plan-custom-inp", None, "plan-custom-dark")
                    _assert_clean_focus(page, ".session-composer-box textarea", ".session-composer-box", "session-composer-dark")
                    page.screenshot(path=str(OUT_DIR / "color_plan_dark.png"))

                    # 3. QA interactive dock dark + clean focus
                    page.evaluate("(id) => openSession('task', id)", tid_qa)
                    page.wait_for_selector(".ap-qa-card", timeout=6000)
                    qa_dark = page.evaluate(
                        """() => ({
                          cardBg: getComputedStyle(document.querySelector('.ap-qa-card')).backgroundColor,
                          rowBg: getComputedStyle(document.querySelector('.ap-qa-input-row')).backgroundColor,
                        })"""
                    )
                    assert qa_dark["cardBg"] == "rgb(34, 34, 34)", f"QA card dark bg mismatch: {qa_dark}"
                    assert qa_dark["rowBg"] == "rgb(38, 38, 38)", f"QA input row dark bg mismatch: {qa_dark}"
                    _assert_clean_focus(page, ".ap-qa-custom-inp", ".ap-qa-input-row", "qa-custom-dark")
                    page.screenshot(path=str(OUT_DIR / "color_qa_dark.png"))

                    # 4. Light theme + .skin-codex: slash popover .is-dark MUST stay high-contrast light ink on #252525!
                    page.evaluate(
                        """() => {
                          localStorage.setItem('veeco.theme', 'light');
                          document.documentElement.dataset.theme = 'light';
                          const sh = document.querySelector('.session-shell');
                          if (sh) sh.classList.add('skin-codex');
                        }"""
                    )
                    page.evaluate("(id) => openSession('task', id)", tid_plan)
                    page.wait_for_selector(".session-composer-box textarea", timeout=6000)
                    page.evaluate(
                        """() => {
                          const sh = document.querySelector('.session-shell');
                          if (sh) sh.classList.add('skin-codex');
                        }"""
                    )
                    ta = page.locator(".session-composer-box textarea").first
                    ta.click()
                    ta.fill("/")
                    ta.dispatch_event("input")
                    page.wait_for_selector(".ap-slash-popover", timeout=4000)
                    slash_codex = page.evaluate(
                        """() => {
                          const pop = document.querySelector('.ap-slash-popover');
                          return {
                            isDark: pop.classList.contains('is-dark'),
                            bg: getComputedStyle(pop).backgroundColor,
                            color: getComputedStyle(pop).color,
                          };
                        }"""
                    )
                    assert slash_codex["isDark"], f"Expected .ap-slash-popover.is-dark under skin-codex: {slash_codex}"
                    assert slash_codex["bg"] == "rgb(37, 37, 37)", f"Slash dark bg mismatch: {slash_codex}"
                    assert slash_codex["color"] == "rgb(248, 248, 250)", f"Slash light+codex ink leaked dark: {slash_codex}"
                    page.screenshot(path=str(OUT_DIR / "color_slash_light_codex.png"))
                    page.keyboard.press("Escape")

                    # 5. Pure Light mode: Plan card + QA dock + Bot workspace
                    page.evaluate(
                        """() => {
                          const sh = document.querySelector('.session-shell');
                          if (sh) sh.classList.remove('skin-codex');
                          localStorage.setItem('veeco.theme', 'light');
                          document.documentElement.dataset.theme = 'light';
                        }"""
                    )
                    page.wait_for_timeout(150)
                    plan_light_bg = page.evaluate("() => getComputedStyle(document.querySelector('.ap-plan-card')).backgroundColor")
                    assert plan_light_bg == "rgb(255, 255, 255)", f"Plan card light bg mismatch: {plan_light_bg}"
                    page.screenshot(path=str(OUT_DIR / "color_plan_light.png"))

                    # Left sidebar preview card (#apPreviewCard) light
                    sb_row_light = page.locator(".sb-tree-row [data-tip-card='1'], .sb-tree-row[data-tip-card='1']").first
                    if sb_row_light.count():
                        sb_row_light.hover()
                        page.wait_for_selector("#apPreviewCard.is-card.is-open", timeout=3000)
                        page.wait_for_timeout(150)
                        sb_preview_light = page.evaluate(
                            """() => {
                              const el = document.querySelector('#apPreviewCard');
                              const t = el?.querySelector('.ap-tip-card-title');
                              return el ? {
                                isLight: el.classList.contains('is-light'),
                                bg: getComputedStyle(el).backgroundColor,
                                titleColor: t ? getComputedStyle(t).color : null,
                              } : null;
                            }"""
                        )
                        assert sb_preview_light and sb_preview_light["isLight"], f"Sidebar preview card missing is-light: {sb_preview_light}"
                        assert sb_preview_light["bg"] == "rgb(255, 255, 255)", f"Sidebar preview card light bg mismatch: {sb_preview_light}"
                        assert sb_preview_light["titleColor"] == "rgb(23, 23, 23)", f"Sidebar preview card light title mismatch: {sb_preview_light}"
                        page.screenshot(path=str(OUT_DIR / "color_sidebar_preview_light.png"))
                        page.mouse.move(700, 400)
                        page.wait_for_timeout(150)

                    page.locator('.sb-rail-btn[data-nav="bot"], .sb-bot-pin').first.click()
                    page.wait_for_selector(".bot-v4-shell", timeout=6000)
                    page.wait_for_timeout(200)
                    bot_light = page.evaluate(
                        """() => ({
                          shellBg: getComputedStyle(document.querySelector('.bot-v4-shell')).backgroundColor,
                          railBg: getComputedStyle(document.querySelector('.bot-v4-rail')).backgroundColor,
                          tbBg: getComputedStyle(document.querySelector('#appTitlebar')).backgroundColor,
                        })"""
                    )
                    assert bot_light["shellBg"] == "rgb(255, 255, 255)", f"Bot light canvas mismatch: {bot_light}"
                    assert bot_light["railBg"] == "rgb(247, 247, 248)", f"Bot light rail mismatch: {bot_light}"
                    assert bot_light["tbBg"] == "rgb(247, 247, 248)", f"Bot light titlebar mismatch: {bot_light}"
                    page.screenshot(path=str(OUT_DIR / "color_bot_light.png"))

                    # 6. Mobile 390x844 overflow check
                    page.set_viewport_size({"width": 390, "height": 844})
                    page.wait_for_timeout(200)
                    overflow_x = page.evaluate("() => document.documentElement.scrollWidth > window.innerWidth + 2")
                    assert not overflow_x, "Mobile 390x844 horizontal overflow detected"
                    page.screenshot(path=str(OUT_DIR / "color_bot_mobile.png"))

                    assert not console_errors, f"Uncaught page/CSP errors: {console_errors}"
                    browser.close()
                print(f"PASS: color system, Plan/QA & focus parity verified. Screenshots in {OUT_DIR}")
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    main()
