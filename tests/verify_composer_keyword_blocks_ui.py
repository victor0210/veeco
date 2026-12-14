"""Playwright E2E & visual verification for composer slash / skill / @ / #task keyword highlight blocks."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PIL import Image, ImageChops
from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now


def _inspect_composer_highlights(page, textarea_sel: str) -> dict:
    return page.evaluate(
        """(sel) => {
          const ta = document.querySelector(sel);
          if (!ta) return null;
          const wrap = ta.closest('.kb-mention-wrap');
          const bd = wrap ? wrap.querySelector('.kb-mention-backdrop') : null;
          if (!wrap || !bd) return null;
          const csTa = getComputedStyle(ta);
          const csBd = getComputedStyle(bd);
          const rTa = ta.getBoundingClientRect();
          const rBd = bd.getBoundingClientRect();
          const marks = Array.from(bd.querySelectorAll('.kb-mention-hl')).map(m => {
            const mr = m.getBoundingClientRect();
            const mcs = getComputedStyle(m);
            return {
              text: m.textContent,
              className: m.className,
              chipLeft: mr.left,
              chipRight: mr.right,
              fontMatch: mcs.font === csTa.font && mcs.letterSpacing === csTa.letterSpacing,
              after: getComputedStyle(m, '::after').content,
              top: mr.top,
              bottom: mr.bottom,
              width: mr.width,
              height: mr.height,
              bg: mcs.backgroundColor,
              ink: mcs.color,
              borderW: mcs.borderTopWidth,
              radius: mcs.borderRadius,
              clippedLeft: mr.left < rBd.left - 0.5,
              clippedTop: mr.top < rBd.top - 0.5,
            };
          });
          return {
            hasKwHl: wrap.classList.contains('has-kw-hl'),
            taFill: csTa.webkitTextFillColor,
            taColor: csTa.color,
            spellcheck: ta.spellcheck,
            caret: csTa.caretColor,
            textMatch: bd.textContent === ta.value,
            bdColor: csBd.color,
            fontMatch: csTa.fontSize === csBd.fontSize
              && csTa.lineHeight === csBd.lineHeight
              && csTa.paddingLeft === csBd.paddingLeft
              && csTa.paddingTop === csBd.paddingTop,
            rectDrift: Math.abs(rTa.left - rBd.left) + Math.abs(rTa.top - rBd.top) + Math.abs(rTa.width - rBd.width),
            marks,
          };
        }""",
        textarea_sel,
    )


def _check_skill(page, skill: str) -> None:
    state = _inspect_composer_highlights(page, ".bot-pill-box #agentInput")
    assert state["hasKwHl"] and state["textMatch"] and not state["spellcheck"], state
    assert state["fontMatch"] and state["rectDrift"] == 0, state
    assert state["taFill"] == state["taColor"] == "rgba(0, 0, 0, 0)", state
    assert state["caret"] != state["taColor"], state
    mark, = state["marks"]
    assert mark["text"] == skill and "is-slash-skill" in mark["className"], mark
    assert mark["fontMatch"] and mark["after"] == "none", mark
    assert mark["bg"] == "rgb(5, 150, 105)" and mark["ink"] == "rgb(255, 255, 255)", mark


def _check_glyph_pixels(page) -> None:
    """Compare the actual glyphs with native input on the same neutral surface."""
    wrap = page.locator(".bot-pill-box .kb-mention-wrap")
    neutral = """
        .bot-pill-box .kb-mention-backdrop, .bot-pill-box .kb-mention-hl {
            color: white !important; background: transparent !important; box-shadow: none !important;
        }
    """
    hide = ".bot-pill-box .kb-mention-backdrop { visibility: hidden; }"
    native = """ .bot-pill-box .kb-mention-wrap #agentInput {
        color: white !important; -webkit-text-fill-color: white !important;
    }"""

    def capture(css):
        wrap.evaluate("""(_, css) => {
          const sheet = new CSSStyleSheet();
          sheet.replaceSync(css);
          document.adoptedStyleSheets.push(sheet);
        }""", neutral + css)
        try:
            return Image.open(BytesIO(wrap.screenshot(animations="disabled"))).convert("RGB")
        finally:
            wrap.evaluate("() => { document.adoptedStyleSheets.pop(); }")

    mirror = capture("")
    empty = capture(hide)
    reference = capture(hide + native)
    blank = capture(hide + " #agentInput { opacity: 0 !important; }")
    assert ImageChops.difference(empty, blank).getbbox() is None, "Native input still paints through the mirror"
    bounds = ImageChops.difference(reference, blank).getbbox()
    assert bounds and bounds == ImageChops.difference(mirror, blank).getbbox()
    # Allow one level of channel rounding from layer compositing, no pixel shift.
    assert max(hi for _, hi in ImageChops.difference(mirror, reference).getextrema()) <= 1


def run() -> None:
    out_dir = Path(os.environ.get("VEECO_KW_BLOCK_SHOTS", "/tmp/veeco-kw-block-shots"))
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp, patch.dict(
        os.environ,
        {
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_DISABLE_REMOTE_ACCESS": "1",
            "APLIOT_DISABLE_UPDATE_CHECK": "1",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(tmp, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(tmp, "skills-home"),
        },
    ):
        skill = "/vmeg-outreach-skill"
        for slug in ("veeco-dev-skill", skill[1:]):
            skill_dir = Path(tmp) / "skills-home" / ".agents" / "skills" / slug
            skill_dir.mkdir(parents=True)
            (skill_dir / "SKILL.md").write_text(
                f"---\nname: {slug}\ndescription: Test composer highlighting\n---\n# {slug}\n",
                encoding="utf-8",
            )

        store = Store(Path(tmp))
        with patch("workbench.providers._find_cli_binary", return_value=None):
            with store.tx() as db:
                db.execute("INSERT OR IGNORE INTO lines(id, name) VALUES('personal', '个人工作')")
                providers.save_provider(
                    db,
                    store.root,
                    {
                        "id": "conn_kw_test",
                        "label": "Gemini 4 Carbon",
                        "provider": "openai",
                        "base_url": "http://127.0.0.1:1/v1",
                        "api_key": "test-key",
                        "model": "gemini-4-carbon",
                        "models": ["gemini-4-carbon"],
                        "enabled": True,
                        "is_default": True,
                    },
                )
                providers.update_onboarding_state(
                    db, store.root, {"completed": True, "line": "personal"}, local_desktop=True
                )
                db.execute(
                    "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                    (
                        "knowledge:sources",
                        json.dumps(
                            [
                                {
                                    "id": "kb_spec",
                                    "name": "产品规范库",
                                    "connector": "local_fs",
                                    "enabled": True,
                                    "scope": "global",
                                }
                            ]
                        ),
                    ),
                )
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("kw-block-code"), now() + 900))
                db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("kw-block-mob"), now() + 900))

            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            base_url = f"http://127.0.0.1:{srv.server_port}"

            page_errors: list[str] = []
            try:
                with patch("workbench.server.desktop.owner_browser", return_value=True), patch(
                    "workbench.server.wake_workers", return_value=None
                ), sync_playwright() as p:
                    browser = p.chromium.launch(headless=True)

                    # ── 1. Desktop Dark Mode: Exact user screenshot scenario (/goal in Vixi pill composer) ──
                    ctx = browser.new_context(viewport={"width": 1360, "height": 880}, device_scale_factor=2)
                    page = ctx.new_page()
                    page.on("pageerror", lambda err: page_errors.append(str(err)))
                    page.on(
                        "console",
                        lambda m: page_errors.append(f"console.{m.type}: {m.text}")
                        if m.type == "error" and "status of 401" not in m.text
                        else None,
                    )

                    page.goto(base_url + "/#pair=kw-block-code", wait_until="domcontentloaded")
                    page.wait_for_function("() => typeof data !== 'undefined' && Boolean(data)", timeout=10000)
                    page.evaluate(
                        """async () => {
                          if (typeof applyTheme === 'function') applyTheme('dark');
                          if (typeof applyBubbleSkin === 'function') applyBubbleSkin('codex');
                          if (typeof command === 'function') command('page', 'bot');
                          if (typeof loadSkills === 'function') await loadSkills(true);
                          if (!Array.isArray(data.knowledge_sources) || !data.knowledge_sources.length) {
                            data.knowledge_sources = [{ id: 'kb_spec', name: '产品规范库', enabled: true }];
                          }
                        }"""
                    )
                    page.wait_for_selector(".bot-pill-box #agentInput", timeout=10000)
                    page.wait_for_timeout(120)

                    ta = page.locator("#agentInput")
                    original = ta.evaluate("el => el.getAttribute('spellcheck')")
                    ta.press_sequentially(skill[:6])
                    assert not ta.evaluate("el => el.spellcheck")
                    ta.press_sequentially(skill[6:])
                    menu = page.locator("#apSlashPopover")
                    menu.wait_for(state="visible")
                    _check_skill(page, skill)
                    top = menu.bounding_box()
                    box = page.locator(".bot-pill-box").bounding_box()
                    page.screenshot(path=str(out_dir / "skill-menu.png"), clip={
                        "x": box["x"] - 6, "y": top["y"] - 6, "width": box["width"] + 12,
                        "height": box["y"] + box["height"] - top["y"] + 12,
                    })
                    ta.press("Enter")
                    menu.wait_for(state="hidden")
                    assert ta.input_value() == skill + " "
                    _check_skill(page, skill)
                    page.locator(".bot-pill-box").screenshot(path=str(out_dir / "skill-selected.png"))
                    _check_glyph_pixels(page)
                    ta.fill("请用 " + skill[:7])
                    menu.locator(f'[data-slash-cmd="{skill[1:]}"]').click()
                    assert ta.input_value() == "请用 " + skill + " "
                    _check_skill(page, skill)
                    ta.fill("前文\n" * 18 + skill + " ")
                    ta.evaluate("el => { el.scrollTop = el.scrollHeight; }")
                    page.wait_for_function("""() => {
                      const ta = document.querySelector('.bot-pill-box #agentInput');
                      const bd = ta.closest('.kb-mention-wrap').querySelector('.kb-mention-backdrop');
                      return ta.scrollTop > 0 && ta.scrollTop === bd.scrollTop;
                    }""", timeout=3000)
                    _check_skill(page, skill)
                    _check_glyph_pixels(page)
                    ta.fill("kb-mention-hl")
                    plain = _inspect_composer_highlights(page, "#agentInput")
                    assert not plain["hasKwHl"] and plain["taFill"] != "rgba(0, 0, 0, 0)", plain
                    assert ta.evaluate("el => el.getAttribute('spellcheck')") == original

                    # Also check a standalone built-in command with the popup dismissed.
                    page.locator("#agentInput").click()
                    page.fill("#agentInput", "/goal")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(80)
                    m_goal_dark = _inspect_composer_highlights(page, ".bot-pill-box #agentInput")
                    assert m_goal_dark and m_goal_dark["hasKwHl"], m_goal_dark
                    assert m_goal_dark["fontMatch"] and m_goal_dark["rectDrift"] <= 1.0, m_goal_dark
                    assert len(m_goal_dark["marks"]) == 1 and m_goal_dark["marks"][0]["text"] == "/goal", m_goal_dark
                    assert "is-slash-cmd" in m_goal_dark["marks"][0]["className"], m_goal_dark
                    assert m_goal_dark["marks"][0]["bg"] == "rgb(37, 99, 235)", m_goal_dark
                    assert m_goal_dark["marks"][0]["ink"] == "rgb(255, 255, 255)", m_goal_dark
                    assert m_goal_dark["marks"][0]["borderW"] == "0px", m_goal_dark
                    assert not m_goal_dark["marks"][0]["clippedLeft"] and not m_goal_dark["marks"][0]["clippedTop"], m_goal_dark
                    page.screenshot(path=str(out_dir / "01-bot-pill-goal-dark.png"))
                    page.locator(".bot-pill-box").screenshot(path=str(out_dir / "01b-bot-pill-goal-dark-closeup.png"))

                    # Multi-keyword combination: /goal + /veeco-dev-skill + @产品规范库 + @static/agent.js + #task1
                    page.fill(
                        "#agentInput",
                        "/goal 本周完成 v0.3.0 验收，按 /veeco-dev-skill 对照 @产品规范库 @static/agent.js #task1",
                    )
                    page.wait_for_timeout(80)
                    m_multi_dark = _inspect_composer_highlights(page, ".bot-pill-box #agentInput")
                    assert m_multi_dark and len(m_multi_dark["marks"]) == 5, m_multi_dark
                    assert [x["text"] for x in m_multi_dark["marks"]] == [
                        "/goal",
                        "/veeco-dev-skill",
                        "@产品规范库",
                        "@static/agent.js",
                        "#task1",
                    ], m_multi_dark
                    # Ensure adjacent single-space solid tags (@产品规范库, @static/agent.js, #task1) keep crisp positive gaps and 100% opaque solid fills
                    assert m_multi_dark["marks"][2]["chipRight"] + 1.5 <= m_multi_dark["marks"][3]["chipLeft"], m_multi_dark
                    assert m_multi_dark["marks"][3]["chipRight"] + 1.5 <= m_multi_dark["marks"][4]["chipLeft"], m_multi_dark
                    for mk in m_multi_dark["marks"]:
                        assert mk["bg"].startswith("rgb(") and mk["borderW"] == "0px", mk
                    page.locator(".bot-pill-box").screenshot(path=str(out_dir / "02-bot-pill-multi-keywords-dark.png"))

                    # Verify sent user bubble pill rendering (_renderBotUserMsgInnerHtml -> .bot-user-bubble .kb-mention-pill)
                    sent_pills = page.evaluate(
                        """() => {
                          const html = typeof _renderBotUserMsgInnerHtml === 'function'
                            ? _renderBotUserMsgInnerHtml({ content: '/goals 请按 /veeco-dev-skill 核对 @产品规范库 @static/agent.js', attachments: [] })
                            : '';
                          const tmp = document.createElement('div');
                          tmp.innerHTML = html;
                          return Array.from(tmp.querySelectorAll('.kb-mention-pill')).map(el => ({
                            text: el.textContent,
                            cls: el.className,
                          }));
                        }"""
                    )
                    assert [p["text"] for p in sent_pills] == [
                        "/goals",
                        "/veeco-dev-skill",
                        "@产品规范库",
                        "@static/agent.js",
                    ], sent_pills

                    # ── 2. Desktop Light Mode & /stop Danger Tone ──
                    page.evaluate(
                        "() => { document.documentElement.dataset.theme = 'light'; localStorage.setItem('apliot_theme', 'light'); }"
                    )
                    page.wait_for_timeout(100)
                    page.locator(".bot-pill-box").screenshot(path=str(out_dir / "03-bot-pill-multi-keywords-light.png"))

                    page.fill("#agentInput", "/stop")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(60)
                    m_stop = _inspect_composer_highlights(page, ".bot-pill-box #agentInput")
                    assert m_stop and len(m_stop["marks"]) == 1 and "is-slash-danger" in m_stop["marks"][0]["className"], m_stop
                    page.locator(".bot-pill-box").screenshot(path=str(out_dir / "04-bot-pill-stop-light.png"))

                    # ── 3. Pixel Office Omni Dock (#officeOmniInput) ──
                    page.evaluate("() => { if (typeof command === 'function') command('page', 'office'); }")
                    page.wait_for_selector("#officeOmniInput", timeout=10000)
                    page.locator("#officeOmniInput").click()
                    page.fill("#officeOmniInput", "/plan 梳理上线前回归检查清单并核对 @static/slash_plan.js ")
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(80)
                    m_omni = _inspect_composer_highlights(page, "#officeOmniInput")
                    assert m_omni and m_omni["fontMatch"] and m_omni["rectDrift"] <= 1.0, m_omni
                    assert [x["text"] for x in m_omni["marks"]] == ["/plan", "@static/slash_plan.js"], m_omni
                    page.locator("#officeOmniDock").screenshot(path=str(out_dir / "05-office-omni-plan-light.png"))
                    ctx.close()

                    # ── 4. Mobile 390x844 Grok Bot Shell ──
                    mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
                    mob = mob_ctx.new_page()
                    mob.on("pageerror", lambda err: page_errors.append(str(err)))
                    mob.goto(base_url + "/#pair=kw-block-mob", wait_until="domcontentloaded")
                    mob.wait_for_function("() => typeof data !== 'undefined' && Boolean(data)", timeout=10000)
                    mob.evaluate(
                        """async () => {
                          if (typeof applyTheme === 'function') applyTheme('dark');
                          if (typeof loadSkills === 'function') await loadSkills(true);
                          if (typeof command === 'function') command('page', 'bot');
                        }"""
                    )
                    mob.wait_for_selector(".bot-pill-box #agentInput", timeout=10000)
                    mob.fill("#agentInput", "请用 " + skill + " 检查换行和光标位置" * 3)
                    mob.keyboard.press("Escape")
                    _check_skill(mob, skill)
                    mob.locator(".bot-pill-box").screenshot(path=str(out_dir / "skill-mobile.png"))
                    mob.fill("#agentInput", "/goal 移动端关键词高亮块适配")
                    mob.wait_for_timeout(80)
                    m_mob = _inspect_composer_highlights(mob, ".bot-pill-box #agentInput")
                    assert m_mob and m_mob["fontMatch"] and m_mob["rectDrift"] <= 1.0, m_mob
                    assert len(m_mob["marks"]) == 1 and m_mob["marks"][0]["text"] == "/goal", m_mob
                    assert mob.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth + 1")
                    mob.screenshot(path=str(out_dir / "06-mobile-390x844-bot-goal-dark.png"))
                    mob_ctx.close()

                    browser.close()
            finally:
                srv.shutdown()

            assert not page_errors, f"Unexpected frontend errors: {page_errors}"
            print(f"[verify_composer_keyword_blocks_ui] PASS ({out_dir})")


if __name__ == "__main__":
    run()
