"""Local semantic schedule contract, from model fields through manual confirmation."""
from datetime import datetime, timezone
import tempfile
import unittest
from unittest.mock import patch

from workbench import mcp_server, schedules, secretary_schedule as scheduler
from workbench.store import Problem, Store


MESSAGE = "从明天起，每天上午十点提醒我核对导入记录。"
DAILY = dict(repeat_kind="daily", time_of_day="10:00", start="tomorrow")


def decision(data):
    return dict(intent="workspace", slots=["schedule_proposal"], request=MESSAGE, schedule=data)


def ts(day, hour=0, minute=0):
    return int(datetime(2030, 2, day, hour, minute, tzinfo=timezone.utc).timestamp())


class SecretaryScheduleTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(schedules, "_resolve_tz", return_value=timezone.utc))
        self.enterContext(patch.object(schedules, "now", return_value=ts(6, 8)))
        self.enterContext(patch.object(scheduler, "now", return_value=ts(6, 8)))

    def save(self, db, fields=DAILY, text=MESSAGE):
        payload = scheduler.proposal(text, "personal", scheduler.spec(decision(fields)))
        return mcp_server.save_proposal(db, kind="schedule_proposal", line="personal", payload=payload)["id"]

    def test_shape_rejects_invalid_or_missing_fields_and_permission_overrides(self):
        self.assertEqual(scheduler.spec(dict(intent="workspace", slots=["schedule_list"])), {})
        for extra in ("agent", "session_kind", "line", "project", "instructions", "exec_mode", "confirm_mode",
                      "target", "delete", "action", "end", "duration_days", "cron_expr", "timezone"):
            with self.subTest(extra=extra):
                self.assertIsNone(scheduler.spec({**decision(DAILY), extra: "override"}))
                self.assertIsNone(scheduler.spec(decision({**DAILY, extra: "override"})))
        invalid = [
            {}, None, [], {"repeat_kind": "daily"}, dict(DAILY, repeat_kind="custom"),
            dict(DAILY, weekday=1), dict(DAILY, start="2030-02-29"), dict(DAILY, start=""),
            dict(DAILY, repeat_kind="once", delay_minutes=3), dict(repeat_kind="once", time_of_day="14:30"),
            dict(repeat_kind="once", delay_minutes=0), dict(repeat_kind="once", delay_minutes=True),
            dict(DAILY, repeat_kind="weekly"), dict(DAILY, repeat_kind="hourly", interval_hours=1),
            dict(repeat_kind="hourly", time_of_day="00:00", interval_hours=7),
        ]
        for time in ("9:00", "12:60", "24:00", "00:00 ", "10:30:00", "１０:３０", True, 9, [], None):
            invalid.append(dict(DAILY, time_of_day=time))
        for kind, key, hi in (("weekly", "weekday", 7), ("hourly", "interval_hours", 24),
                              ("monthly", "day_of_month", 31)):
            for value in (None, -1, 0, hi + 1, "1", True, 1.0, [1]):
                invalid.append(dict(repeat_kind=kind, time_of_day="00:00", **{key: value}))
        for fields in invalid:
            with self.subTest(fields=fields):
                self.assertIsNone(scheduler.spec(decision(fields)))
                with self.assertRaises(Problem):
                    scheduler.proposal(MESSAGE, "personal", fields)

    def test_native_cadences_and_delay(self):
        for fields, first in (
            (DAILY, ts(7, 10)),
            (dict(DAILY, start="2030-02-10"), ts(10, 10)),
            (dict(repeat_kind="daily", time_of_day="00:00", start="tomorrow"), ts(7)),
            (dict(repeat_kind="weekly", weekday=5, time_of_day="15:15"), ts(8, 15, 15)),
            (dict(repeat_kind="weekly", weekday=7, time_of_day="09:00"), ts(10, 9)),
            (dict(repeat_kind="monthly", day_of_month=31, time_of_day="11:59"), ts(28, 11, 59)),
            (dict(repeat_kind="hourly", interval_hours=2, time_of_day="00:15"), ts(6, 8, 15)),
            (dict(repeat_kind="once", time_of_day="18:00", start="today"), ts(6, 18)),
            (dict(repeat_kind="once", delay_minutes=75), ts(6, 9, 15)),
        ):
            with self.subTest(fields=fields), self.store.tx() as db:
                pid = self.save(db, fields, "请按约定时间提醒我核对记录。")
                rec = mcp_server.get_proposal(db, pid)
                self.assertEqual(rec["status"], "pending")
                self.assertEqual(rec["payload"]["next_run_at"], first)
                self.assertIn("本地时间", rec["payload"]["summary"])
                self.assertEqual(rec["payload"]["instructions"], "请按约定时间提醒我核对记录。")
                sid = mcp_server.confirm_proposal(db, pid)["result_id"]
                row = db.execute("SELECT next_run_at,confirm_mode,timezone FROM schedules WHERE id=?", (sid,)).fetchone()
                self.assertEqual(tuple(row), (first, "pending", ""))

    def test_late_or_invalid_confirmation_does_not_schedule(self):
        with self.assertRaises(Problem):
            scheduler.proposal(MESSAGE, "personal", dict(repeat_kind="once", start="today", time_of_day="08:00"))
        with self.store.tx() as db:
            pid = self.save(db, dict(repeat_kind="once", delay_minutes=5))
            for overrides in ({"confirm_mode": "auto"}, {"agent": "codex"}, {"not_before": 0}, {"line": "b"}):
                with self.subTest(overrides=overrides), self.assertRaises(Problem):
                    mcp_server.confirm_proposal(db, pid, overrides)
            with patch.object(schedules, "now", return_value=ts(6, 8, 6)), self.assertRaises(Problem):
                mcp_server.confirm_proposal(db, pid)
            self.assertEqual(mcp_server.get_proposal(db, pid)["status"], "pending")
            self.assertEqual(db.execute("SELECT count(*) FROM schedules").fetchone()[0], 0)

    def test_bound_survives_restart_toggle_edit_and_elapsed_due_time(self):
        with self.store.tx() as db:
            pid = self.save(db)
            self.assertFalse(db.execute("SELECT 1 FROM schedules").fetchone())
            first = mcp_server.confirm_proposal(db, pid)
            self.assertTrue(mcp_server.confirm_proposal(db, pid)["idempotent"])
            sid = first["result_id"]
            self.assertEqual(db.execute("SELECT COUNT(*) FROM schedules").fetchone()[0], 1)
        st = Store(self.store.root)
        with st.tx() as db:
            with self.assertRaises(Problem):
                schedules.mutate(db, "run_now", {"id": sid})
            with self.assertRaises(Problem):
                schedules.mutate(db, "edit", {"id": sid, "repeat_kind": "once", "run_at": ts(6, 14)})
            update = schedules.mutate(db, "edit", {"id": sid, "time_of_day": "11:45"})
            self.assertEqual(update["next_run_at"], ts(7, 11, 45))
            schedules.mutate(db, "toggle", {"id": sid, "status": "paused"})
            schedules.mutate(db, "edit", {"id": sid, "time_of_day": "12:10"})
            resumed = schedules.mutate(db, "toggle", {"id": sid, "status": "active"})
            self.assertEqual(resumed["next_run_at"], ts(7, 12, 10))
            # A stale editor calculated a first run before the approved lower bound.
            db.execute("UPDATE schedules SET next_run_at=? WHERE id=?", (ts(6, 12, 10), sid))
        self.assertEqual(schedules.tick_due(st, ts(6, 15)), 0)
        self.assertEqual(schedules.tick_due(st, ts(7, 12, 9)), 0)
        self.assertEqual(schedules.tick_due(st, ts(7, 12, 10)), 1)
        self.assertEqual(schedules.tick_due(st, ts(7, 12, 10)), 0)
        with st.tx() as db:
            self.assertFalse(db.execute("SELECT 1 FROM tasks").fetchone())
            candidate = db.execute("SELECT status,body FROM candidates").fetchone()
            self.assertEqual(tuple(candidate), ("pending", MESSAGE))
            schedules.mutate(db, "delete", {"id": sid})
            self.assertFalse(db.execute("SELECT 1 FROM meta WHERE key=?", ("schedule_not_before:" + sid,)).fetchone())

    def test_list_filters_by_line_and_shows_paused_after_many_active_items(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('b','另一个项目')")
            self.assertIn("还没有配置定时任务", scheduler.list_text(db, "personal"))
            for i in range(8):
                created = schedules.mutate(db, "create", dict(line="personal", title=f"提示{i}",
                                                               instructions="示例", time_of_day="12:00"))
            schedules.mutate(db, "toggle", {"id": created["id"], "status": "paused"})
            schedules.mutate(db, "create", dict(line="b", title="外部事项", instructions="例子"))
            text = scheduler.list_text(db, "personal")
            self.assertIn("提示7", text)
            self.assertIn("已暂停", text)
            self.assertIn("7", text)
            self.assertNotIn("外部事项", text)
            self.assertIn("外部事项", scheduler.list_text(db, ""))
            self.assertFalse(db.execute("SELECT 1 FROM candidates").fetchone())
