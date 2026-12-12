"""Unit & contract tests for moving 团队与飞书 from right task panel footer into left unified rail."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TeamLeftRailNavTests(unittest.TestCase):
    def test_team_entry_lives_in_left_unified_rail_not_right_task_panel(self) -> None:
        bot_js = (ROOT / "static" / "bot.js").read_text(encoding="utf-8")

        self.assertIn('id="railTeamBtn"', bot_js)
        self.assertLess(
            bot_js.index('id="vuRailUpdateBtn"'),
            bot_js.index('<div class="bot-group-foot">'),
            "Update download button must stay above .bot-group-foot divider",
        )
        foot_start = bot_js.index('<div class="bot-group-foot">')
        foot_end = bot_js.index("</${tag}>", foot_start)
        foot_block = bot_js[foot_start:foot_end]

        self.assertIn('data-cmd="botgrouptoggleoverview"', foot_block)
        self.assertIn('id="railTeamBtn"', foot_block)
        self.assertIn('data-cmd="page" data-key="team"', foot_block)
        self.assertIn('id="railSchedulesBtn"', foot_block)
        self.assertIn('id="settingsTriggerBtn"', foot_block)
        self.assertLess(foot_block.index('id="railTeamBtn"'), foot_block.index('id="settingsTriggerBtn"'))

        right_panel_match = re.search(
            r'<aside id="botTaskPanel"[\s\S]*?</aside>`',
            bot_js,
        )
        self.assertIsNotNone(right_panel_match, "Expected #botTaskPanel template in static/bot.js")
        right_panel_block = right_panel_match.group(0)
        self.assertNotIn('data-key="team"', right_panel_block)
        self.assertNotIn("团队与飞书", right_panel_block)
        self.assertNotIn('class="bot-v4-rail-foot"', right_panel_block)


if __name__ == "__main__":
    unittest.main()
