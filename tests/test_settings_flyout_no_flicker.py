"""Contract & regression tests for flicker-free Quick Settings 'What's new' flyout (#apSettingsQuickFlyout)."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SettingsFlyoutNoFlickerTests(unittest.TestCase):
    def test_flyout_css_gates_entry_animation_and_bridges_gap(self) -> None:
        css = (ROOT / "static" / "app.css").read_text(encoding="utf-8")
        base_match = re.search(r"\.ap-sqm-flyout\s*\{([^}]*)\}", css)
        self.assertIsNotNone(base_match, ".ap-sqm-flyout rule must exist")
        self.assertNotIn(
            "animation:",
            base_match.group(1),
            ".ap-sqm-flyout base rule must not carry unconditional animation (replays on DOM patch)",
        )
        self.assertRegex(
            css,
            r"\.ap-sqm-flyout\.is-open\.is-entering\s*\{[^}]*animation:\s*ap-sqm-pop-in",
            "Entry animation must only run on .ap-sqm-flyout.is-open.is-entering",
        )
        self.assertIn(".ap-sqm-gap-bridge", css)
        self.assertIn(".ap-settings-quick-menu.is-flyout-open .ap-sqm-gap-bridge", css)

    def test_quick_menu_patches_in_place_and_dedupes_connection_heartbeat(self) -> None:
        app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        app_upd_js = (ROOT / "static" / "app_update.js").read_text(encoding="utf-8")
        views_js = (ROOT / "static" / "views.js").read_text(encoding="utf-8")

        self.assertIn("function _buildSettingsQuickMenuModel()", app_js)
        self.assertIn("function _syncSqmFlyoutVisibility(pop,nextOpen)", app_js)
        self.assertIn('data-sqm-slot="ver-right"', app_js)
        self.assertIn('data-sqm-slot="fly-list"', app_js)
        self.assertIn('class="ap-sqm-gap-bridge"', app_js)

        fn_start = app_js.index("function refreshSettingsQuickMenuInPlace(){")
        fn_end = app_js.index("function toggleSettingsQuickMenu(", fn_start)
        fn_body = app_js[fn_start:fn_end]
        self.assertIn('card.querySelector(\'[data-sqm-slot="ver-right"]\')', fn_body)
        self.assertIn("_syncSqmFlyoutVisibility(pop,_sqmFlyoutOpen);", fn_body)

        conn_start = app_js.index("function setConnectionState(tone,label,title){")
        conn_body = app_js[conn_start : conn_start + 420]
        self.assertIn("if(_lastConnLiveSig!==sig)", conn_body)

        theme_start = views_js.index("function applyTheme(mode,persist=true){")
        theme_end = views_js.index("function currentBubbleSkin(", theme_start)
        theme_body = views_js[theme_start:theme_end]
        self.assertIn("refreshSettingsQuickMenuInPlace()", theme_body)

        self.assertIn("globalScope.refreshSettingsQuickMenuInPlace()", app_upd_js)


if __name__ == "__main__":
    unittest.main()
