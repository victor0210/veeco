"""Playwright UI + visual verification for Workflow Hub conditional dispatch & blocking guardrails."""
import json
import os
from pathlib import Path
import tempfile
import threading
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench.server import handler
from workbench.store import Store, digest, now


def _shot(page, out_dir: Path | None, name: str) -> None:
    if out_dir is None:
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(out_dir / f"{name}.png"))


def main() -> None:
    shot_env = os.environ.get("APLIOT_UI_SCREENSHOTS", "").strip()
    out_dir = Path(shot_env) if shot_env else None
    with tempfile.TemporaryDirectory() as folder, patch.dict(
        os.environ,
        {
            "APLIOT_AGENT_MODE": "local",
            "APLIOT_DISABLE_LARK_PROBE": "1",
            "APLIOT_CEO_LLM_PLAN": "0",
            "APLIOT_BROWSER_POOL_DIR": os.path.join(folder, "browser-pool"),
            "APLIOT_SKILLS_HOME": os.path.join(folder, "skills-home"),
        },
    ), sync_playwright() as pw:
        skills_home = Path(folder) / "skills-home"
        demo_sk = skills_home / ".codex" / "skills" / "ui-check"
        demo_sk.mkdir(parents=True, exist_ok=True)
        (demo_sk / "SKILL.md").write_text(
            "---\nname: UI Check\ndescription: Verify frontend visual quality\n---\n",
            encoding="utf-8",
        )
        store = Store(folder)
        with store.tx() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                ("onboarding:state", json.dumps({"completed": True, "dismissed": True, "step": 2})),
            )
            db.execute(
                "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                ("providers:cli", json.dumps({"claude": True, "codex": True, "antigravity": True, "gemini": False})),
            )
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("wf-desk"), now() + 900))
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("wf-mob"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base_url = f"http://127.0.0.1:{server.server_port}"
        browser = pw.chromium.launch(channel="chrome", headless=True)
        errors: list[str] = []

        def open_page(width: int, height: int, pair_code: str):
            pg = browser.new_page(viewport={"width": width, "height": height})
            pg.set_default_timeout(10000)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            pg.on(
                "console",
                lambda m: errors.append(f"console.{m.type}: {m.text}")
                if m.type == "error" or "Content Security Policy" in m.text
                else None,
            )
            pg.goto(f"{base_url}/#pair={pair_code}")
            pg.locator(".mc-home-page" if width <= 760 else "#agentForm, #officeCanvas").first.wait_for()
            pg.evaluate("document.documentElement.dataset.theme = 'dark'")
            pg.wait_for_timeout(180)
            return pg

        try:
            # 1. Desktop Dark (capture standard agent composer baseline before switching)
            desk = open_page(1440, 900, "wf-desk")
            std_metrics = desk.evaluate("""() => {
                const box = document.querySelector('#agentForm.composer-box');
                const btn = box?.querySelector('.composer-send-btn');
                const ta = box?.querySelector('textarea');
                if (!box || !btn || !ta) return null;
                const bcs = getComputedStyle(box);
                const scs = getComputedStyle(btn);
                const tcs = getComputedStyle(ta);
                return {
                    boxRadius: bcs.borderRadius,
                    boxBg: bcs.backgroundColor,
                    taFontSize: tcs.fontSize,
                    taMinH: parseFloat(tcs.minHeight) || 0,
                    btnW: Math.round(btn.getBoundingClientRect().width),
                    btnH: Math.round(btn.getBoundingClientRect().height),
                    btnBg: scs.backgroundColor,
                    btnColor: scs.color,
                    btnRadius: scs.borderRadius,
                };
            }""")
            _shot(desk, out_dir, "00-standard-agent-dark")
            desk.evaluate("if (typeof switchMainMode === 'function') switchMainMode('workflow');")
            desk.locator(".wf-comfy-wrap[data-wf-canvas-scope='main']").wait_for()

            # Verify workflow bottom composer matches standard dialog composer style
            assert desk.locator(".wf-omni-card.composer-box").count() == 1, "Workflow composer must use standard .composer-box"
            assert desk.locator(".wf-omni-card .composer-bar .composer-send-btn").count() == 1, "Workflow composer must use .composer-bar + .composer-send-btn"
            assert desk.locator(".wf-omni-card .btn-send, .wf-omni-card .omni-send").count() == 0, "Legacy .btn-send/.omni-send must be removed"
            wf_metrics = desk.evaluate("""() => {
                const box = document.querySelector('.wf-omni-card.composer-box');
                const btn = box?.querySelector('.composer-send-btn');
                const ta = box?.querySelector('#wfArchitectInput');
                const bcs = getComputedStyle(box);
                const scs = getComputedStyle(btn);
                const tcs = getComputedStyle(ta);
                return {
                    boxRadius: bcs.borderRadius,
                    boxBg: bcs.backgroundColor,
                    taFontSize: tcs.fontSize,
                    taMinH: parseFloat(tcs.minHeight) || 0,
                    btnW: Math.round(btn.getBoundingClientRect().width),
                    btnH: Math.round(btn.getBoundingClientRect().height),
                    btnBg: scs.backgroundColor,
                    btnColor: scs.color,
                    btnRadius: scs.borderRadius,
                };
            }""")
            if std_metrics:
                assert wf_metrics["boxRadius"] == std_metrics["boxRadius"], f"Radius mismatch: {wf_metrics} vs {std_metrics}"
                assert wf_metrics["taFontSize"] == std_metrics["taFontSize"], f"Font size mismatch: {wf_metrics} vs {std_metrics}"
                assert wf_metrics["btnW"] == std_metrics["btnW"] and wf_metrics["btnH"] == std_metrics["btnH"], f"Send btn size mismatch: {wf_metrics} vs {std_metrics}"
                assert wf_metrics["btnBg"] == std_metrics["btnBg"] and wf_metrics["btnColor"] == std_metrics["btnColor"], f"Send btn dark colors mismatch: {wf_metrics} vs {std_metrics}"
                assert wf_metrics["btnRadius"] == std_metrics["btnRadius"], f"Send btn radius mismatch: {wf_metrics} vs {std_metrics}"
            assert wf_metrics["taMinH"] >= 46, f"Workflow textarea min-height too cramped: {wf_metrics}"

            # Click first quick chip and verify textarea fills & auto-grows cleanly
            desk.locator(".wf-omni-chips .wf-mini-chip").first.click()
            chip_state = desk.evaluate("""() => {
                const ta = document.querySelector('#wfArchitectInput');
                return { valLen: ta?.value?.length || 0, h: Math.round(ta?.getBoundingClientRect().height || 0), scrollDiff: (ta?.scrollHeight || 0) - (ta?.clientHeight || 0) };
            }""")
            assert chip_state["valLen"] > 20 and chip_state["h"] >= 46 and chip_state["scrollDiff"] <= 4, f"Chip fill/auto-grow issue: {chip_state}"
            _shot(desk, out_dir, "01a-desktop-dark-chip-filled")
            desk.locator("#wfArchitectInput").fill("")

            # Apply smart_branch template
            desk.locator("[data-cmd='wfapplytpl'][data-key='smart_branch']").click()
            exec_node = desk.locator(".wf-cnode[data-wf-node-id='execute']")
            exec_node.wait_for()
            assert exec_node.locator(".wf-node-route-row").count() == 2, "Expected 2 route preview rows on smart_branch execute node"
            assert exec_node.locator(".wf-cnode-guard").count() == 1, "Expected guardrail shield badge on execute node"
            assert desk.locator(".wf-cnode[data-wf-node-id='verify'] .wf-cnode-guard").count() == 1, "Expected independent review badge on verify node"
            _shot(desk, out_dir, "01-desktop-dark-canvas")

            # Open execute inspector drawer (defaults to 'basic' tab) and verify width + 3 tabs
            exec_node.locator(".wf-cnode-body").click()
            drawer = desk.locator(".wf-node-drawer")
            drawer.wait_for()
            drawer_box = drawer.bounding_box()
            assert drawer_box and drawer_box["width"] >= 420, f"Expected widened ~424px drawer, got {drawer_box}"
            assert drawer.locator(".wf-insp-tab").count() == 3
            assert drawer.locator(".wf-form-grid").count() == 1
            _shot(desk, out_dir, "02a-desktop-dark-basic-tab")

            # Switch to 'routing' tab and verify controls + live focus preservation
            drawer.locator("[data-cmd='wfinspectortab'][data-key='routing']").click()
            bare_selects = desk.evaluate("""() => {
                const els = Array.from(document.querySelectorAll('.wf-node-drawer select'));
                return els.filter(el => !el.closest('.is-custom-picker') || getComputedStyle(el).opacity !== '0').length;
            }""")
            assert bare_selects == 0, f"Found {bare_selects} bare or visible <select> elements"
            assert drawer.locator(".wf-dispatch-box").count() == 1
            assert drawer.locator(".wf-guard-box").count() == 1

            first_when = drawer.locator(".wf-rule-when-in").first
            first_when.click()
            first_when.fill("前端 UI 页面、按钮样式与交互")
            focused_is_same = desk.evaluate("document.activeElement?.classList?.contains('wf-rule-when-in')")
            assert focused_is_same, "Typing rule condition must preserve input focus without full redraw"
            live_preview_txt = exec_node.locator(".wf-node-route-row .wf-route-cond").first.inner_text()
            assert "前端 UI 页面" in live_preview_txt

            guard_in = desk.locator("#wfGuardCustomInput")
            guard_in.fill("修改权限")
            guard_in.press("Enter")
            drawer.locator(".wf-guard-pill.is-on", has_text="修改权限").wait_for()
            _shot(desk, out_dir, "02-desktop-dark-inspector")

            # Switch to 'skills' tab, pick 'pin', search, and verify count badge never overlaps search input
            drawer.locator("[data-cmd='wfinspectortab'][data-key='skills']").click()
            drawer.locator(".wf-seg-btn[data-cmd='wfsetskillmode'][data-key='pin']").click()
            sk_in = drawer.locator("#wfStageSkillSearch")
            sk_in.wait_for()
            sk_in.fill("ui")
            in_box = sk_in.bounding_box()
            cnt_box = drawer.locator("#wfStageSkillCount").bounding_box()
            assert in_box and cnt_box and (in_box["x"] + in_box["width"]) <= (cnt_box["x"] + 1), (
                f"Skill search input overlaps count badge: input={in_box}, count={cnt_box}"
            )
            _shot(desk, out_dir, "02b-desktop-dark-skills-tab")

            # Switch back to 'routing' tab and assert removed dry-run simulator & real-test controls stay absent
            drawer.locator("[data-cmd='wfinspectortab'][data-key='routing']").click()
            assert desk.locator(".wf-hud-sim-btn, .wf-sim-drawer, [data-cmd='wftogglesim']").count() == 0, (
                "Dry-run simulator controls must not render on main workflow canvas"
            )
            assert desk.locator("[data-cmd='wfrealtest'], [data-cmd='wfobcompleteandrun']").count() == 0, (
                "Removed real-test buttons must not render on main workflow page"
            )

            # Close drawer, test NL architect conditional + blocking command
            desk.locator(".wf-node-drawer .wf-drawer-close").click()
            arch_in = desk.locator("#wfArchitectInput")
            arch_in.fill("前端页面给 Claude，后端接口给 Codex，涉及删文件自动阻断")
            arch_in.press("Enter")
            desk.locator(".wf-omni-preview").wait_for()
            diff_txt = desk.locator(".wf-omni-preview").inner_text()
            assert "条件分流" in diff_txt or "阻断" in diff_txt, f"Unexpected NL diff text: {diff_txt}"
            _shot(desk, out_dir, "04-desktop-dark-nl")

            # 2. Desktop Light theme parity with inspector visible & closed
            desk.evaluate("document.documentElement.dataset.theme = 'light'")
            desk.locator(".wf-omni-preview [data-cmd='wfarchitectclear']").click()
            _shot(desk, out_dir, "05a-desktop-light-canvas")
            exec_node.locator(".wf-cnode-body").click()
            desk.locator(".wf-node-drawer").wait_for()
            _shot(desk, out_dir, "05-desktop-light")

            desk_overflow = desk.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            assert not desk_overflow, "Desktop page must have zero horizontal overflow"

            # 3. Onboarding Step 2 Sandbox Dark — workflow topbar removed; launch via command/settings
            desk.evaluate("document.documentElement.dataset.theme = 'dark'")
            assert desk.locator("#root > header.topbar.is-office-bar").count() == 0, "Redundant workflow desktop topbar must be removed"
            desk.evaluate("command('wfsimnewuser')")
            desk.locator("[data-cmd='wfobscan']").click()
            next_btn = desk.locator(".wf-ob-foot [data-cmd='wfobstep'][data-key='2']:not([disabled])")
            next_btn.wait_for()
            next_btn.click()
            ob_scope = desk.locator("#workflowOnboardRoot")
            ob_scope.locator("[data-cmd='wfobapplytpl'][data-key='smart_branch']").click()
            assert ob_scope.locator(".wf-hud-sim-btn, .wf-sim-drawer, [data-cmd='wfobtogglesim']").count() == 0, (
                "Dry-run simulator controls must not render on onboarding step 2 canvas"
            )
            assert ob_scope.locator("[data-cmd='wfrealtest'], [data-cmd='wfobcompleteandrun']").count() == 0, (
                "Removed real-test buttons must not render on onboarding step 2"
            )
            _shot(desk, out_dir, "06-onboarding-step2")

            # 4. Mobile (390x844) parity check
            mob = open_page(390, 844, "wf-mob")
            mob.evaluate("if (typeof switchMainMode === 'function') switchMainMode('workflow');")
            mob.locator(".wf-comfy-wrap[data-wf-canvas-scope='main']").wait_for()
            mob.locator("[data-cmd='wfapplytpl'][data-key='smart_branch']").click()
            assert mob.locator(".wf-hud-sim-btn, .wf-sim-drawer, [data-cmd='wftogglesim']").count() == 0, (
                "Dry-run simulator controls must not render on mobile workflow canvas"
            )
            assert mob.locator("[data-cmd='wfrealtest'], [data-cmd='wfobcompleteandrun']").count() == 0, (
                "Removed real-test buttons must not render on mobile workflow page"
            )
            mob_exec = mob.locator(".wf-cnode[data-wf-node-id='execute']")
            mob_exec.wait_for()
            mob_exec.locator(".wf-cnode-body").click()
            mob.locator(".wf-node-drawer").wait_for()
            mob_overflow = mob.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
            assert not mob_overflow, "Mobile workflow page must have zero horizontal overflow"
            _shot(mob, out_dir, "07-mobile-inspector")

            mob.locator(".wf-node-drawer .wf-drawer-close").click()
            _shot(mob, out_dir, "08-mobile-canvas")

            assert not errors, f"Browser runtime/console errors detected: {errors}"
            print("PLAYWRIGHT_SMART_ROUTING_OK")
        finally:
            try:
                browser.close()
            except Exception:
                pass
            server.shutdown()


if __name__ == "__main__":
    main()
