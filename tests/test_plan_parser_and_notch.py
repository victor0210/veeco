"""Tests for Plan output DSML/XML cleanup, current-turn fallback headline, and Notch waiting-approval status."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from workbench import goals_plans, server
from workbench.store import Store, confirm, create_candidate, event, now


class PlanParserAndNotchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_parse_plan_output_strips_dsml_and_tool_markup(self) -> None:
        leaked = (
            "< ｜ DSML ｜ calls>\n"
            "<｜｜DSML｜｜ invoke name=\"Bash\">\n"
            "<｜DSML｜function_calls>\n"
            "<｜DSML｜invoke name=\"Bash\">\n"
            "<｜DSML｜parameter name=\"command\">curl wttr.in</｜DSML｜parameter>\n"
            "</｜DSML｜invoke>\n"
            "</｜DSML｜function_calls>\n"
        )
        parsed = goals_plans.parse_plan_output(
            leaked,
            fallback_title="今天天气怎么样",
            fallback_criteria="完整回应交办内容，注明依据和待验证事项",
        )
        self.assertNotIn("DSML", parsed["summary"])
        self.assertNotIn("<", parsed["summary"])
        self.assertIn("今天天气怎么样", parsed["summary"])
        self.assertEqual(parsed["criteria"], [])
        self.assertEqual(len(parsed["steps"]), 1)
        self.assertIn("今天天气怎么样", parsed["steps"][0]["title"])

    def test_parse_plan_output_strips_thinking_before_json(self) -> None:
        raw = (
            "<thinking>先整理两个步骤</thinking>\n"
            "<tool_call>ignored</tool_call>\n"
            "```json\n"
            + json.dumps(
                {
                    "summary": "先查本地天气接口再汇总建议",
                    "criteria": ["注明观测时间与数据来源"],
                    "questions": [],
                    "steps": [
                        {"id": "s1", "title": "查询实时天气", "detail": "调用 wttr.in 获取温度与风速", "risk": "low"},
                        {"id": "s2", "title": "输出穿衣与出行建议", "detail": "1-2 句直给结论", "risk": "low"},
                    ],
                },
                ensure_ascii=False,
            )
            + "\n```"
        )
        parsed = goals_plans.parse_plan_output(raw, fallback_title="今天天气怎么样")
        self.assertEqual(parsed["summary"], "先查本地天气接口再汇总建议")
        self.assertEqual([c["text"] for c in parsed["criteria"]], ["注明观测时间与数据来源"])
        self.assertEqual([s["title"] for s in parsed["steps"]], ["查询实时天气", "输出穿衣与出行建议"])

    def test_on_plan_stage_finished_uses_current_body_not_stale_title(self) -> None:
        with self.store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="今天天气怎么样",
                    flow="brief",
                    criteria="完整回应交办内容，注明依据和待验证事项",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            goals_plans.on_plan_stage_finished(db, cid, "< ｜ DSML ｜ calls>")
            plan = goals_plans.get_task_plan(db, cid)
            self.assertIsNotNone(plan)
            self.assertEqual(plan["status"], "awaiting_confirm")
            self.assertNotIn("DSML", plan["summary"])
            self.assertNotIn("hello", plan["summary"])
            self.assertIn("今天天气怎么样", plan["summary"])
            self.assertIn("今天天气怎么样", plan["steps"][0]["title"])
            self.assertNotIn("hello", plan["steps"][0]["title"])
            self.assertEqual(plan["criteria"], [])

    def test_notch_status_classifies_plan_confirm_as_pending_not_running(self) -> None:
        with self.store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="今天天气怎么样",
                    flow="brief",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            goals_plans.on_plan_stage_finished(db, cid, "< ｜ DSML ｜ calls>")
            # Simulate an older leaked event body to verify _humanize_notch_activity also stays clean
            event(db, cid, "plan_ready", "< ｜ DSML ｜ calls>")

            st = server.build_notch_status(db, self.store.root)
            self.assertEqual(st["running_count"], 0)
            self.assertEqual(st["pending_count"], 1)
            self.assertEqual(st["attention_count"], 1)
            self.assertEqual(len(st["tasks"]), 1)
            entry = st["tasks"][0]
            self.assertEqual(entry["id"], cid)
            self.assertEqual(entry["bucket"], "attention")
            self.assertEqual(entry["status"], "pending")
            self.assertNotIn("DSML", entry["activity"])
            self.assertIn("待批准", entry["activity"])

    def test_legacy_corrupted_plan_row_auto_heals_on_read(self) -> None:
        with self.store.connect() as db:
            cid = create_candidate(
                db,
                dict(
                    line="personal",
                    title="hello",
                    body="今天天气怎么样",
                    flow="brief",
                    agent="claude",
                    reviewer="claude",
                ),
            )
            confirm(db, [dict(id=cid, version=1)])
            goals_plans.init_task_plan(db, cid, "brief", autonomy="auto")
            db.execute(
                "UPDATE task_plans SET status='awaiting_confirm', summary=?, steps_json=?, criteria_json=?, raw_plan=? WHERE task=?",
                (
                    "< ｜ DSML ｜ calls>",
                    json.dumps([{"id": "s1", "title": "执行并完成：hello", "detail": "按计划完成核心改动与本地核验", "risk": "low", "enabled": True, "done": False}], ensure_ascii=False),
                    json.dumps([{"id": "c1", "text": "完整回应交办内容，注明依据和待验证事项", "checked": True, "evidence": ""}], ensure_ascii=False),
                    "< ｜ DSML ｜ calls>",
                    cid,
                ),
            )
            healed = goals_plans.get_task_plan(db, cid)
            self.assertIsNotNone(healed)
            self.assertNotIn("DSML", healed["summary"])
            self.assertIn("今天天气怎么样", healed["summary"])
            self.assertIn("今天天气怎么样", healed["steps"][0]["title"])
            self.assertNotIn("hello", healed["steps"][0]["title"])
            self.assertEqual(healed["criteria"], [])


if __name__ == "__main__":
    unittest.main()
