import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch

from workbench import goals_plans
from workbench.server import mutate
from workbench.store import Problem, Store


class WeeklyGoalTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.day = "2026-12-11"
        clock = patch.object(goals_plans, "now", side_effect=lambda: int(datetime.fromisoformat(self.day + "T12:00").timestamp()))
        clock.start()
        self.addCleanup(clock.stop)

    def test_weekly_lifecycle(self):
        title = "每周完成四次健身"
        with self.store.tx() as db:
            proposal = goals_plans.build_goal_proposal({"line": "personal", "intent": title, "due": "2026-12-15", "line_name": "个人"})
            self.assertEqual(proposal["weekly_target"], 4)
            self.assertEqual(proposal["milestones"], [])
            payload = {**proposal, "request_id": "weekly-test"}
            launched = mutate(db, "/api/goal/launch", payload)
            gid = launched["id"]
            self.assertEqual(mutate(db, "/api/goal/launch", payload)["id"], gid)
            self.assertFalse(launched["first_task_id"] or launched["schedule_id"])

            def act(action, **kwargs):
                goal = goals_plans.get_goal_detail(db, gid)
                return mutate(db, "/api/goal/action", {"id": gid, "revision": goal["revision"], "action": action, **kwargs})["goal"]

            with self.assertRaises(Problem):
                act("checkin", day="2026-12-12")
            check = act("checkin", day=self.day)
            self.assertEqual(check["weekly"]["count"], 1)
            with self.assertRaises(Problem):
                act("checkin", day=self.day, revision=check["revision"]-1)
            self.assertEqual(act("undo_checkin", day=self.day)["weekly"]["count"], 0)
            for _ in range(4):
                check = act("checkin", day=self.day)
            self.assertEqual(check["status"], "active")
            self.assertFalse(check["weekly"]["can_complete"])
            act("pause")
            with self.assertRaises(Problem):
                act("checkin", day=self.day)
            act("resume")
            self.day = "2026-12-15"
            listed = goals_plans.list_enriched_goals(db)[0]
            self.assertEqual((listed["done_count"], listed["weekly"]["weeks_met"]), (0, 1))
            with self.assertRaises(Problem):
                act("complete")
            for _ in range(4):
                act("checkin", day=self.day)
            self.assertEqual(act("complete")["status"], "done")
            self.assertEqual(db.execute("SELECT count(*) FROM candidates WHERE goal=?", (gid,)).fetchone()[0], 0)

    def test_legacy_final_review_is_not_a_checkin(self):
        with self.store.tx() as db:
            g = mutate(db, "/api/goal/launch", {"line": "personal", "title": "旧目标"})
            gid, tid = g["id"], g["first_task_id"]
            db.execute("UPDATE goals SET title='每周完成四次健身' WHERE id=?", (gid,))
            db.execute("UPDATE goal_specs SET status='review' WHERE goal=?", (gid,))
            db.execute("UPDATE candidates SET external=? WHERE id=?", (f"goal:{gid}:final_review", tid))
            db.execute("ALTER TABLE goal_specs DROP COLUMN weekly_target")
            goals_plans.ensure_schema_columns(db)
            goals_plans.on_goal_task_finished(db, tid)
            goals_plans.on_goal_task_verified(db, tid)
            goals_plans.reconcile_verified_review_goals(db)
            view = goals_plans.get_goal_detail(db, gid)
            self.assertEqual((view["status"], view["done_count"], view["total_count"]), ("active", 0, 4))
            self.assertEqual(view["auto_briefing"], "本周本人已记录 0/4 次")
            self.assertFalse(view["final_review_task_id"])
            self.assertEqual(len(view["tasks"]), 1)

    def test_other_goal_types(self):
        with self.store.tx() as db:
            for title, scope in (("每周完成四次健身", "org"), ("开发每周四次健身打卡功能", "personal")):
                item = mutate(db, "/api/goal/launch", {"line": "personal", "scope": scope, "title": title})
                self.assertNotIn("weekly", item["goal"])
                self.assertTrue(item["first_task_id"])
            custom = mutate(db, "/api/goal/launch", {"line": "personal", "title": "看望家人", "weekly_target": 2})
            self.assertEqual(custom["goal"]["weekly"]["target"], 2)
