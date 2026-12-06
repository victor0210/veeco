"""Playwright E2E + visual self-review script for unified Custom Dispatch (Composer entry + Skill templates quick preview + Fullscreen Skill editor)."""
import os
import tempfile
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright

from workbench import providers
from workbench.server import handler
from workbench.store import Store, digest, now

OUT_DIR = Path(os.environ.get("APLIOT_UI_SCREENSHOTS") or (Path(tempfile.gettempdir()) / "veeco_skill_dispatch_ui"))
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _assert_no_bare_selects(page, label: str) -> None:
    bare = page.evaluate("""() => {
      const bad = [];
      for (const s of document.querySelectorAll('select')) {
        const r = s.getBoundingClientRect();
        if (r.width > 2 && r.height > 2) {
          bad.push(s.id || s.name || s.outerHTML.slice(0, 80));
        }
      }
      return bad;
    }""")
    assert not bare, f"[{label}] Found visible bare <select> elements: {bare}"


def _assert_no_inline_styles_in_modal(page, label: str) -> None:
    hits = page.evaluate("""() => {
      const bad = [];
      const root = document.querySelector('#routingProfileModalBody');
      if (!root) return bad;
      for (const el of root.querySelectorAll('[style]')) {
        bad.push(el.tagName + '.' + (el.className || '') + ' -> ' + el.getAttribute('style'));
      }
      return bad;
    }""")
    assert not hits, f"[{label}] Found inline style attributes in modal: {hits}"


def main() -> None:
    tmp = tempfile.TemporaryDirectory()
    skills_home = tempfile.TemporaryDirectory()
    os.environ["APLIOT_AGENT_MODE"] = "local"
    os.environ["APLIOT_SKILLS_HOME"] = skills_home.name

    sample_dir = Path(skills_home.name) / ".agents" / "skills" / "demo-router-skill"
    sample_dir.mkdir(parents=True, exist_ok=True)
    (sample_dir / "SKILL.md").write_text(
        "---\nname: Demo Router Skill\ndescription: 示例调度 Skill\n---\n\n# Demo Router Skill\n- 复杂需求先思考拆解，再分派执行。\n",
        encoding="utf-8",
    )

    store = Store(tmp.name)
    with patch("workbench.providers._find_cli_binary", side_effect=lambda exe: f"/usr/local/bin/{exe}"):
        with store.tx() as db:
            providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
            providers.save_cli_settings(db, store.root, {"agent": "claude", "enabled": True})
            providers.save_cli_settings(db, store.root, {"agent": "antigravity", "enabled": True})
            providers.save_provider(db, store.root, {
                "id": "gemini",
                "api_key": "sk-test-gemini-ui",
                "model": "gemini-2.5-flash",
                "worker_enabled": True,
                "set_active": False,
            })
            # Seed a legacy orchestrator profile to test both top picker visibility and seamless hydration on edit
            providers.save_routing_policy(db, store.root, {
                "save_profile": {
                    "name": "Orchestrator(Neon-Sample)",
                    "kind": "orchestrator",
                    "orchestrator": "antigravity",
                    "executor": "codex",
                }
            })
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("desk-sd"), now() + 900))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("pair:" + digest("mob-sd"), now() + 900))

        server = ThreadingHTTPServer(("127.0.0.1", 0), handler(store, local_desktop=True))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"

        with patch("workbench.server.desktop.owner_browser", return_value=True), sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            ctx = browser.new_context(viewport={"width": 1360, "height": 880}, device_scale_factor=2)
            page = ctx.new_page()
            page_errors = []
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on("console", lambda msg: page_errors.append(f"console:{msg.text}") if ("Content Security Policy" in msg.text or msg.type == "error") else None)

            page.goto(url + "/#pair=desk-sd", wait_until="domcontentloaded")
            page.locator("#agentInput").wait_for(state="visible", timeout=10000)
            page.evaluate("applyTheme('dark'); render();")

            # 1) Directly open composer engine picker -> verify "+ 添加自定义调度…" right in top 调度 section!
            page.locator('[data-picker-trigger="agentExecAgent"]').click()
            page.locator("#apPopover").wait_for(state="visible")
            add_route_btn = page.locator('#apPopover [data-cmd="newroutingprofilemodal"]')
            add_route_btn.wait_for(state="visible")
            assert "添加自定义调度" in add_route_btn.inner_text()
            assert page.locator('#apPopover .ap-cascade-l1-opt', has_text="Orchestrator(Neon-Sample)").is_visible()
            page.screenshot(path=str(OUT_DIR / "01-composer-picker-add-entry-dark.png"))

            # Click "+ 添加自定义调度…" right from the composer dropdown
            add_route_btn.click()
            modal_body = page.locator("#routingProfileModalBody")
            modal_body.locator(".rpm-think-card").wait_for(state="visible")
            modal_body.locator(".rpm-pool-list .rpm-pool-item").first.wait_for(state="visible")
            modal_body.locator("#rpmDispatchSkill").wait_for(state="visible")
            page.wait_for_timeout(250)

            # Verify NO multi-mode switcher tabs exist anymore
            assert modal_body.locator(".rpm-mode-seg").count() == 0, "Mode switcher tabs must be removed"
            _assert_no_bare_selects(page, "unified-modal-dark")
            _assert_no_inline_styles_in_modal(page, "unified-modal-dark")

            # Verify wide two-column layout: Skill editor has generous height & Save footer is pinned inside viewport
            layout_check = page.evaluate("""() => {
              const dialog = document.getElementById('modal');
              const dRect = dialog.getBoundingClientRect();
              const ed = document.getElementById('rpmDispatchSkill');
              const eRect = ed.getBoundingClientRect();
              const saveBtn = document.querySelector('#routingProfileModalBody [data-cmd="saveroutingprofilemodal"]');
              const sRect = saveBtn.getBoundingClientRect();
              return {
                dialogWidth: dRect.width,
                editorHeight: eRect.height,
                editorWidth: eRect.width,
                saveVisibleInViewport: sRect.bottom <= window.innerHeight + 1 && sRect.top >= 0,
              };
            }""")
            assert layout_check["dialogWidth"] >= 960, f"Expected wide studio modal >=960px, got {layout_check}"
            assert layout_check["editorHeight"] >= 360, f"Skill editor still cramped: {layout_check}"
            assert layout_check["saveVisibleInViewport"], f"Save button pushed off viewport: {layout_check}"
            page.screenshot(path=str(OUT_DIR / "01b-modal-studio-dark.png"))

            # Verify default Thinking model, "+ 添加模型" trigger, and Skill templates strip
            think_txt = modal_body.locator('[data-picker-trigger="rpmThinkingPicker"]').inner_text()
            assert "Claude" in think_txt, f"Expected default Thinking model Claude, got: {think_txt}"
            add_pool_txt = modal_body.locator('[data-picker-trigger="rpmPoolAddPicker"]').inner_text().strip()
            assert "添加模型" in add_pool_txt, f"Expected '+ 添加模型' trigger label, got: {add_pool_txt}"
            assert modal_body.locator(".rpm-tpl-chip").count() == 5, "Expected 5 built-in Skill template chips"

            # Verify inline Edit <-> Preview toggle inside modal
            modal_body.locator('[data-cmd="rpmsetmodalskillview"][data-key="preview"]').click()
            modal_body.locator("#rpmSkillMdPreview").wait_for(state="visible")
            assert "VEECO_DISPATCH" in modal_body.locator("#rpmSkillMdPreview").inner_text()
            modal_body.locator('[data-cmd="rpmsetmodalskillview"][data-key="edit"]').click()
            modal_body.locator("#rpmDispatchSkill").wait_for(state="visible")

            # 2) Quick Preview a template WITHOUT overwriting editor text (fills full Skill pane cleanly)
            initial_skill = modal_body.locator("#rpmDispatchSkill").input_value()
            modal_body.locator('.rpm-tpl-chip[data-key="code_delivery"]').click()
            preview_box = modal_body.locator(".rpm-tpl-preview")
            preview_box.wait_for(state="visible")
            assert "深度研发" in preview_box.inner_text()
            assert modal_body.locator("#rpmDispatchSkill").input_value() == initial_skill, "Previewing template must not overwrite current editor text"
            page.screenshot(path=str(OUT_DIR / "02-modal-template-preview-dark.png"))

            # Apply template -> editor text updates & preview closes
            preview_box.locator('[data-cmd="rpmapplyskilltpl"]').click()
            preview_box.wait_for(state="detached")
            assert "深度研发与评审 Skill" in modal_body.locator("#rpmDispatchSkill").input_value()

            # Verify Markdown keyboard ergonomics: Tab indentation (does not jump focus) & smart Enter list continuation
            ed_loc = modal_body.locator("#rpmDispatchSkill")
            ed_loc.click()
            page.evaluate("""() => {
              const ta = document.getElementById('rpmDispatchSkill');
              ta.focus();
              ta.value = '- 第一条规则';
              ta.setSelectionRange(ta.value.length, ta.value.length);
            }""")
            page.keyboard.press("Enter")
            page.keyboard.type("第二条规则")
            page.keyboard.press("Tab")
            assert "- 第一条规则\n- 第二条规则  " == ed_loc.input_value(), f"Smart Enter/Tab failed: {ed_loc.input_value()!r}"
            # Re-apply code_delivery template for clean screenshot state
            modal_body.locator('.rpm-tpl-chip[data-key="code_delivery"]').click()
            modal_body.locator('.rpm-tpl-preview [data-cmd="rpmapplyskilltpl"]').click()
            modal_body.locator(".rpm-tpl-preview").wait_for(state="detached")

            # Customize name & note
            modal_body.locator("#routingProfileName").fill("研发全能 Skill 调度")
            modal_body.locator('.rpm-pool-note-input').first.fill("复杂架构思考、拆解规划与终审验收")

            # Verify Skill header actions are not clipped
            clip_check = page.evaluate("""() => {
              const body = document.getElementById('modalBody');
              const bRect = body.getBoundingClientRect();
              const out = [];
              for (const sel of ['[data-picker-trigger="rpmSkillImportPicker"]', '[data-cmd="rpmsyncdispatchskill"]', '[data-cmd="rpmtoggleskillfs"]']) {
                const el = document.querySelector('#routingProfileModalBody ' + sel);
                if (!el) continue;
                const r = el.getBoundingClientRect();
                if (r.right > bRect.right + 1 || r.left < bRect.left - 1) {
                  out.push({ sel, left: r.left, right: r.right, bLeft: bRect.left, bRight: bRect.right });
                }
              }
              return out;
            }""")
            assert not clip_check, f"Skill header actions clipped outside modal: {clip_check}"

            # 3) Enter Fullscreen Skill Studio -> verify left sidebar (templates + models), split editor + live preview
            modal_body.locator('[data-cmd="rpmtoggleskillfs"]').click()
            page.locator("dialog#modal.is-skill-fullscreen").wait_for(state="visible")
            modal_body.locator(".rpm-fs-shell").wait_for(state="visible")
            modal_body.locator(".rpm-fs-sidebar").wait_for(state="visible")
            modal_body.locator("#rpmSkillMdPreview").wait_for(state="visible")
            _assert_no_bare_selects(page, "skill-fullscreen-dark")
            _assert_no_inline_styles_in_modal(page, "skill-fullscreen-dark")

            # Verify clicking a template in fullscreen sidebar previews it in RIGHT pane WITHOUT crushing editor height!
            ed_height_before = modal_body.locator("#rpmDispatchSkill").bounding_box()["height"]
            modal_body.locator('.rpm-fs-tpl-item[data-key="research_writing"]').click()
            modal_body.locator(".rpm-fs-preview-pane .rpm-tpl-preview").wait_for(state="visible")
            ed_height_after = modal_body.locator("#rpmDispatchSkill").bounding_box()["height"]
            assert abs(ed_height_after - ed_height_before) <= 2, f"Template preview crushed fullscreen editor height: {ed_height_before} -> {ed_height_after}"
            page.screenshot(path=str(OUT_DIR / "03-skill-fullscreen-tpl-compare-dark.png"))

            # First Escape closes template preview (stays in fullscreen!), second Escape exits fullscreen back to modal
            page.keyboard.press("Escape")
            modal_body.locator(".rpm-fs-preview-pane .rpm-tpl-preview").wait_for(state="detached")
            assert page.locator("dialog#modal.is-skill-fullscreen").is_visible(), "First Escape should only close template preview"
            modal_body.locator("#rpmSkillMdPreview").wait_for(state="visible")

            # Verify clicking a model in sidebar inserts its reference cleanly into editor
            modal_body.locator(".rpm-fs-model-item").first.click()
            assert "`claude`" in modal_body.locator("#rpmDispatchSkill").input_value().lower()

            fs_extra = "\n\n## 自定义补充规则\n- 所有前端改动必须真图验收并通过回归测试。"
            cur_val = modal_body.locator("#rpmDispatchSkill").input_value()
            modal_body.locator("#rpmDispatchSkill").fill(cur_val + fs_extra)
            page.wait_for_timeout(120)
            assert "所有前端改动必须真图验收" in modal_body.locator("#rpmSkillMdPreview").inner_text()
            assert "行 ·" in modal_body.locator("#rpmDispatchSkillCount").inner_text()
            page.screenshot(path=str(OUT_DIR / "03b-skill-fullscreen-dark.png"))

            # Light theme check in fullscreen
            page.evaluate("applyTheme('light');")
            page.wait_for_timeout(120)
            page.screenshot(path=str(OUT_DIR / "04-skill-fullscreen-light.png"))
            page.evaluate("applyTheme('dark');")
            page.wait_for_timeout(100)

            # Pressing Escape in fullscreen (no template preview open) must exit fullscreen back to modal (NOT close modal!)
            page.keyboard.press("Escape")
            page.locator("dialog#modal.is-skill-fullscreen").wait_for(state="detached")
            assert page.locator("dialog#modal[open]").is_visible(), "Escape in fullscreen must return to modal, not close it"
            assert "所有前端改动必须真图验收" in modal_body.locator("#rpmDispatchSkill").input_value()

            # Light theme check on normal modal
            page.evaluate("applyTheme('light');")
            page.wait_for_timeout(100)
            page.screenshot(path=str(OUT_DIR / "05-modal-unified-light.png"))
            page.evaluate("applyTheme('dark');")
            page.wait_for_timeout(80)

            # Save directly from composer modal ("保存并使用") -> composer switches immediately!
            save_btn = modal_body.locator('[data-cmd="saveroutingprofilemodal"]')
            assert "保存并使用" in save_btn.inner_text()
            save_btn.click()
            page.locator("dialog#modal").wait_for(state="hidden")
            page.wait_for_timeout(150)
            assert "研发全能 Skill 调度" in page.locator('[data-picker-trigger="agentExecAgent"]').inner_text()

            # 4) Verify composer dropdown hover preview & editing legacy orchestrator profile seamlessly hydrates
            page.locator('[data-picker-trigger="agentExecAgent"]').click()
            page.locator("#apPopover").wait_for(state="visible")
            legacy_opt = page.locator('#apPopover .ap-cascade-l1-opt', has_text="Orchestrator(Neon-Sample)")
            legacy_opt.hover()
            page.locator("#apPopover .ap-cascade-panel.is-level-2").wait_for(state="visible")
            page.locator('#apPopover [data-cmd="editroutingprofile"]').click()
            modal_body.locator(".rpm-think-card").wait_for(state="visible")
            assert modal_body.locator(".rpm-mode-seg").count() == 0
            assert modal_body.locator("#routingProfileName").input_value() == "Orchestrator(Neon-Sample)"
            # Verify its models (antigravity + codex) were hydrated into pool
            pool_txt = modal_body.locator(".rpm-pool-list").inner_text()
            assert "Antigravity" in pool_txt and "Codex" in pool_txt, f"Legacy profile models not hydrated: {pool_txt}"
            modal_body.locator('[data-cmd="closemodal"]').click()
            page.locator("dialog#modal").wait_for(state="hidden")

            # 5) Mobile 390x844 verification: composer dropdown entry + modal + fullscreen editor
            mob_ctx = browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            mob = mob_ctx.new_page()
            mob.on("pageerror", lambda err: page_errors.append(f"[mobile] {err}"))
            mob.goto(url + "/#pair=mob-sd", wait_until="domcontentloaded")
            mob.wait_for_timeout(600)
            mob.evaluate("openRoutingProfileModal();")
            mob.locator("#routingProfileModalBody .rpm-think-card").wait_for(state="visible")
            mob.wait_for_timeout(150)
            mob.locator('#routingProfileModalBody .rpm-tpl-chip[data-key="fast_cost"]').click()
            mob.locator("#routingProfileModalBody .rpm-tpl-preview").wait_for(state="visible")
            _assert_no_bare_selects(mob, "mobile-390-modal")
            mob_overlap = mob.evaluate("""() => {
              const cfg = document.querySelector('#routingProfileModalBody .rpm-config-pane');
              const sk = document.querySelector('#routingProfileModalBody .rpm-skill-pane');
              if (!cfg || !sk) return null;
              const cr = cfg.getBoundingClientRect();
              const sr = sk.getBoundingClientRect();
              return { cfgBottom: cr.bottom, skillTop: sr.top };
            }""")
            assert mob_overlap and mob_overlap["cfgBottom"] <= mob_overlap["skillTop"] + 2, f"Mobile config & skill panes overlap: {mob_overlap}"
            assert not mob.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1"), "Mobile 390px modal overflow"
            assert not mob.evaluate("(() => { const b = document.getElementById('modalBody'); return b ? (b.scrollWidth > b.clientWidth + 2) : false; })()"), "Mobile 390px #modalBody overflow"
            mob.screenshot(path=str(OUT_DIR / "06-mobile-390-modal-preview.png"))

            # Fullscreen on mobile 390x844
            mob.locator('#routingProfileModalBody [data-cmd="rpmtoggleskillfs"]').click()
            mob.locator("dialog#modal.is-skill-fullscreen").wait_for(state="visible")
            mob.wait_for_timeout(150)
            assert not mob.evaluate("document.documentElement.scrollWidth > window.innerWidth + 1"), "Mobile 390px fullscreen overflow"
            mob.screenshot(path=str(OUT_DIR / "07-mobile-390-fullscreen.png"))

            assert not page_errors, f"JS runtime page errors detected: {page_errors}"
            browser.close()
        server.shutdown()
        server.server_close()

    tmp.cleanup()
    skills_home.cleanup()
    print(f"ALL UNIFIED SKILL DISPATCH UI CHECKS PASSED. Screenshots saved to: {OUT_DIR}")


if __name__ == "__main__":
    main()
