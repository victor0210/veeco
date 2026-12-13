"""Unit & contract tests for unified single left rail, 2-level Codex-style settings menu, and Bot schedule chat."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from workbench import agent_core, bot_group, providers, schedules
from workbench.store import Store

ROOT = Path(__file__).resolve().parents[1]


class UnifiedRailAndSettingsMenuTests(unittest.TestCase):
    def test_index_html_retires_double_rail_and_outer_toggles(self) -> None:
        html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIn('<aside id="sidebar" class="sidebar" hidden></aside>', html)
        for retired in ('class="sb-rail"', 'class="sb-pane"', 'id="notchPetToggle"', 'id="themeToggle"', 'id="sidebarResizeHandle"'):
            self.assertNotIn(retired, html)

    def test_frontend_wires_quick_settings_menu_and_knowledge_settings_tab(self) -> None:
        views_js = (ROOT / "static" / "views.js").read_text(encoding="utf-8")
        app_js = (ROOT / "static" / "app.js").read_text(encoding="utf-8")
        bot_js = (ROOT / "static" / "bot.js").read_text(encoding="utf-8")

        self.assertIn("id:'set-sec-knowledge'", views_js)
        self.assertIn("return 'set-sec-knowledge';", views_js)
        self.assertIn("apSettingsQuickMenu", app_js)
        self.assertIn("apSettingsQuickFlyout", app_js)
        self.assertIn("case 'togglesettingsmenu':", app_js)
        self.assertNotIn("快速跳转与搜索", app_js)
        self.assertIn('data-cmd="jump"', views_js)
        self.assertNotIn('data-cmd="togglesidebar"', views_js)
        self.assertNotIn("切换侧边栏", views_js)
        self.assertIn("if(k==='b'&&e.shiftKey){e.preventDefault();command('tbrightpanel','');return;}", app_js)
        self.assertNotIn("if(k==='b'){e.preventDefault();toggleSidebarPane();", app_js)
        self.assertIn("id=\"railSchedulesBtn\"", bot_js)
        self.assertIn("id=\"vuRailUpdateBtn\"", bot_js)
        self.assertIn("id=\"settingsTriggerBtn\"", bot_js)
        self.assertLess(
            bot_js.index("id=\"vuRailUpdateBtn\""),
            bot_js.index("<div class=\"bot-group-foot\">"),
            "Update download button must sit above .bot-group-foot divider so fixed bottom tools never shift",
        )

    def test_bot_chat_manages_schedules_via_natural_language(self) -> None:
        with tempfile.TemporaryDirectory(prefix="veeco-sched-chat-") as tmp, patch(
            "workbench.providers._find_cli_binary",
            side_effect=lambda exe: f"/usr/local/bin/{exe}" if exe == "codex" else None,
        ):
            store = Store(Path(tmp))
            with store.tx() as db:
                providers.save_cli_settings(db, store.root, {"agent": "codex", "enabled": True})
                gp = bot_group.build_group_payload(db, line="personal", store_root=store.root)
                master = next(m for m in gp["members"] if m.get("is_master"))
                tid = master["thread_id"]
                schedules.mutate(
                    db,
                    "create",
                    {
                        "title": "每周五产品周报汇总",
                        "line": "personal",
                        "repeat_kind": "daily",
                        "time_of_day": "17:30",
                        "instructions": "汇总本周产品进展",
                        "confirm_mode": "auto",
                    },
                    store_root=store.root,
                )

            request = "每天早上 9 点帮我巡检构建状态"
            runner = Mock(side_effect=[
                json.dumps({"intent": "workspace", "slots": ["schedule_list"]}),
                json.dumps({"intent": "workspace", "slots": ["schedule_proposal"], "request": request,
                            "schedule": {"repeat_kind": "daily", "time_of_day": "09:00"}}),
            ])
            res_list = agent_core.chat_turn(
                store,
                thread_id=tid,
                line_override="personal",
                user_text="看看我的定时任务",
                page_context="bot", cli_agent="codex", cli_qa_runner_fn=runner, include_state=False,
            )
            reply_msg = res_list["assistant_message"]["content"]
            self.assertIn("每周五产品周报汇总", reply_msg)
            self.assertIn("运行中", reply_msg)

            res_create = agent_core.chat_turn(
                store,
                thread_id=tid,
                line_override="personal",
                user_text=request,
                page_context="bot", cli_agent="codex", cli_qa_runner_fn=runner, include_state=False,
            )
            self.assertEqual([json.loads(call.kwargs["user_text"])["当前消息"] for call in runner.call_args_list],
                             ["看看我的定时任务", request])
            with store.read() as db:
                self.assertEqual(len(schedules.listing(db)), 1)
            cards = res_create["assistant_message"]["cards"]
            self.assertTrue(any(c.get("type") == "schedule_proposal" or c.get("kind") == "schedule_proposal" for c in cards), cards)


if __name__ == "__main__":
    unittest.main()
