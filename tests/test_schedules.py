import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from workbench import schedules
from workbench.agents import work_once
from workbench.line_context import delete_line
from workbench.server import mutate, snapshot
from workbench.store import Problem, Store, confirm, create_candidate, delete_item, one


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.tz = ZoneInfo("Asia/Shanghai")

    def _ts(self, y, m, d, hh, mm):
        return int(datetime(y, m, d, hh, mm, 0, tzinfo=self.tz).timestamp())

    def test_compute_next_run_all_cadences(self):
        base = self._ts(2026, 3, 15, 10, 20)  # Sunday (isoweekday=7)

        # once: future vs past
        fut = self._ts(2026, 3, 16, 9, 0)
        self.assertEqual(schedules.compute_next_run({"repeat_kind": "once", "run_at": fut, "timezone": "Asia/Shanghai"}, base), fut)
        self.assertEqual(schedules.compute_next_run({"repeat_kind": "once", "run_at": base - 10, "timezone": "Asia/Shanghai"}, base), 0)

        # hourly (every 1h at :15 -> 11:15; every 4h at :00 -> 12:00)
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "hourly", "interval_hours": 1, "time_of_day": "00:15", "timezone": "Asia/Shanghai"}, base),
            self._ts(2026, 3, 15, 11, 15),
        )
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "hourly", "interval_hours": 4, "time_of_day": "00:00", "timezone": "Asia/Shanghai"}, base),
            self._ts(2026, 3, 15, 12, 0),
        )

        # daily: before vs after time_of_day
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "daily", "time_of_day": "11:30", "timezone": "Asia/Shanghai"}, base),
            self._ts(2026, 3, 15, 11, 30),
        )
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "daily", "time_of_day": "09:00", "timezone": "Asia/Shanghai"}, base),
            self._ts(2026, 3, 16, 9, 0),
        )

        # weekly: Monday (1) -> 2026-03-16
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "weekly", "weekday": 1, "time_of_day": "09:00", "timezone": "Asia/Shanghai"}, base),
            self._ts(2026, 3, 16, 9, 0),
        )

        # monthly clamping: Feb 31 -> Feb 28 (non-leap year 2026)
        feb_start = self._ts(2026, 2, 1, 8, 0)
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "monthly", "day_of_month": 31, "time_of_day": "09:00", "timezone": "Asia/Shanghai"}, feb_start),
            self._ts(2026, 2, 28, 9, 0),
        )

        # custom 5-field cron: weekday 09:30 -> Monday 2026-03-16 09:30
        self.assertEqual(
            schedules.compute_next_run({"repeat_kind": "custom", "cron_expr": "30 9 * * 1-5", "timezone": "Asia/Shanghai"}, base),
            self._ts(2026, 3, 16, 9, 30),
        )

        # invalid cron raises Problem
        with self.assertRaises(Problem):
            schedules.compute_next_run({"repeat_kind": "custom", "cron_expr": "bad cron", "timezone": "Asia/Shanghai"}, base)

    def test_create_edit_toggle_delete_and_idempotency(self):
        t0 = self._ts(2026, 3, 15, 8, 0)
        with self.store.tx() as db:
            # Past once rejected
            with self.assertRaises(Problem):
                schedules.mutate(db, "create", {
                    "line": "personal",
                    "instructions": "提醒我检查证书",
                    "repeat_kind": "once",
                    "once_date": "2026-03-15",
                    "once_time": "07:00",
                    "timezone": "Asia/Shanghai",
                }, now_ts=t0)

            res = schedules.mutate(db, "create", {
                "line": "personal",
                "instructions": "每天巡检一次线上服务\n并给出结论",
                "repeat_kind": "daily",
                "time_of_day": "09:00",
                "timezone": "Asia/Shanghai",
                "request_id": "req-1",
            }, now_ts=t0)
            sid = res["id"]
            self.assertEqual(res["next_run_at"], self._ts(2026, 3, 15, 9, 0))
            # Idempotent retry
            self.assertEqual(
                schedules.mutate(db, "create", {
                    "line": "personal",
                    "instructions": "每天巡检一次线上服务\n并给出结论",
                    "repeat_kind": "daily",
                    "time_of_day": "09:00",
                    "timezone": "Asia/Shanghai",
                    "request_id": "req-1",
                }, now_ts=t0)["id"],
                sid,
            )
            row = one(db, "SELECT * FROM schedules WHERE id=?", (sid,))
            self.assertEqual(row["title"], "每天巡检一次线上服务")

            # Stale version edit rejected with 409
            with self.assertRaises(Problem):
                schedules.mutate(db, "edit", {"id": sid, "version": 99, "instructions": "x"}, now_ts=t0)

            # Edit updates next_run_at & version
            edited = schedules.mutate(db, "edit", {
                "id": sid,
                "version": 1,
                "title": "每日服务巡检",
                "instructions": "检查线上状态",
                "repeat_kind": "daily",
                "time_of_day": "10:30",
                "timezone": "Asia/Shanghai",
            }, now_ts=t0)
            self.assertEqual(edited["next_run_at"], self._ts(2026, 3, 15, 10, 30))

            # Pause & resume
            schedules.mutate(db, "toggle", {"id": sid, "version": 2, "status": "paused"}, now_ts=t0)
            self.assertEqual(one(db, "SELECT status FROM schedules WHERE id=?", (sid,))["status"], "paused")
            schedules.mutate(db, "toggle", {"id": sid, "version": 3, "status": "active"}, now_ts=t0)
            self.assertEqual(one(db, "SELECT status FROM schedules WHERE id=?", (sid,))["status"], "active")

            # Delete
            schedules.mutate(db, "delete", {"id": sid}, now_ts=t0)
            self.assertEqual(snapshot(db)["schedules"], [])

    def test_tick_due_standalone_auto_pending_and_once_completion(self):
        t0 = self._ts(2026, 3, 15, 8, 0)
        with self.store.tx() as db:
            auto_id = mutate(db, "/api/schedule/create", {
                "line": "personal",
                "title": "每日汇总",
                "instructions": "整理今天重点事项",
                "repeat_kind": "daily",
                "time_of_day": "09:00",
                "timezone": "Asia/Shanghai",
                "confirm_mode": "auto",
            })["id"]
            # Force next_run_at to deterministic timestamp for test
            due_ts = self._ts(2026, 3, 15, 9, 0)
            db.execute("UPDATE schedules SET next_run_at=? WHERE id=?", (due_ts, auto_id))

            pend_id = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "待确认周报",
                "instructions": "输出本周报告",
                "repeat_kind": "once",
                "once_date": "2026-03-15",
                "once_time": "09:00",
                "timezone": "Asia/Shanghai",
                "confirm_mode": "pending",
            }, now_ts=t0)["id"]

        # Fire at 09:00
        self.assertEqual(schedules.tick_due(self.store, now_ts=due_ts), 2)
        # Re-running tick at same ts is idempotent
        self.assertEqual(schedules.tick_due(self.store, now_ts=due_ts), 0)

        with self.store.tx() as db:
            auto_row = one(db, "SELECT * FROM schedules WHERE id=?", (auto_id,))
            self.assertEqual(auto_row["run_count"], 1)
            self.assertEqual(auto_row["status"], "active")
            self.assertEqual(auto_row["next_run_at"], self._ts(2026, 3, 16, 9, 0))
            self.assertEqual(one(db, "SELECT count(*) AS n FROM tasks")["n"], 1)
            self.assertEqual(one(db, "SELECT status FROM candidates WHERE id=?", (auto_row["last_task_id"],))["status"], "confirmed")

            pend_row = one(db, "SELECT * FROM schedules WHERE id=?", (pend_id,))
            self.assertEqual(pend_row["status"], "completed")
            self.assertEqual(pend_row["next_run_at"], 0)
            self.assertEqual(one(db, "SELECT status FROM candidates WHERE id=?", (pend_row["last_task_id"],))["status"], "pending")
            # Origin label resolved in snapshot
            cands = snapshot(db)["candidates"]
            self.assertEqual(cands[0]["origin"], "待确认周报")

            # Resuming expired once fails cleanly
            with self.assertRaises(Problem):
                schedules.mutate(db, "toggle", {"id": pend_id, "status": "active"}, now_ts=due_ts + 10)

    def test_session_linked_followup_defers_when_running_and_clears_on_delete(self):
        t0 = self._ts(2026, 3, 15, 8, 0)
        with self.store.tx() as db:
            tid = create_candidate(db, {"line": "personal", "title": "原始任务", "body": "初始正文", "flow": "archive"})
            confirm(db, [{"id": tid, "version": 1}])
            # Create cross-line validation failure
            db.execute("INSERT INTO lines(id,name) VALUES('other','其他')")
            with self.assertRaises(Problem):
                schedules.mutate(db, "create", {
                    "line": "other",
                    "instructions": "跟进",
                    "session_kind": "task",
                    "session_id": tid,
                }, now_ts=t0)

        # Complete initial archive task so it becomes 'done'
        for _ in range(2):
            self.assertTrue(work_once(self.store, {"local"}))

        with self.store.tx() as db:
            sid = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "每小时跟进",
                "instructions": "请补充最新一轮内容",
                "repeat_kind": "hourly",
                "interval_hours": 1,
                "hourly_minute": 0,
                "timezone": "Asia/Shanghai",
                "session_kind": "task",
                "session_id": tid,
                "session_mode": "followup",
            }, now_ts=t0)["id"]

            # run_now triggers a followup turn inside the same task
            res = schedules.mutate(db, "run_now", {"id": sid}, now_ts=t0 + 60)
            self.assertEqual(res["task_id"], tid)
            t_row = one(db, "SELECT status FROM tasks WHERE id=?", (tid,))
            self.assertEqual(t_row["status"], "queued")
            turns = db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0]
            self.assertEqual(turns, 2)

            # While running, manual run_now rejects 409 and automatic tick defers by 30s
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (tid,))
            with self.assertRaises(Problem):
                schedules.mutate(db, "run_now", {"id": sid}, now_ts=t0 + 120)
            due_ts = self._ts(2026, 3, 15, 9, 0)
            db.execute("UPDATE schedules SET next_run_at=? WHERE id=?", (due_ts, sid))

        self.assertEqual(schedules.tick_due(self.store, now_ts=due_ts), 0)
        with self.store.tx() as db:
            deferred = one(db, "SELECT next_run_at, last_error FROM schedules WHERE id=?", (sid,))
            self.assertEqual(deferred["next_run_at"], due_ts + 30)
            self.assertIn("重试", deferred["last_error"])

            # Deleting linked task unlinks schedule cleanly
            delete_item(db, "task", tid)
            unlinked = one(db, "SELECT session_kind, session_id, last_task_id FROM schedules WHERE id=?", (sid,))
            self.assertEqual((unlinked["session_kind"], unlinked["session_id"], unlinked["last_task_id"]), ("", "", ""))

            # Deleting line cascades schedules & runs
            sid_other = schedules.mutate(db, "create", {
                "line": "other",
                "title": "其他线定时任务",
                "instructions": "测试级联删除",
                "repeat_kind": "daily",
                "time_of_day": "09:00",
                "timezone": "Asia/Shanghai",
            }, now_ts=t0)["id"]
            schedules.mutate(db, "run_now", {"id": sid_other}, now_ts=t0 + 180)
            delete_line(db, "other")
            self.assertEqual(db.execute("SELECT count(*) FROM schedules WHERE line='other'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM schedule_runs WHERE schedule_id=?", (sid_other,)).fetchone()[0], 0)

    def test_goal_linked_schedule_backfills_candidate_goal_and_exposes_in_detail(self):
        from workbench import goals_plans

        t0 = self._ts(2026, 3, 15, 8, 0)
        due_ts = self._ts(2026, 3, 15, 9, 0)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('other','其他项目')")
            db.execute(
                "INSERT INTO goals(id,line,title,metric,due) VALUES('goal-demo-1','personal','示例专项','完成验收','2026-04-01')"
            )
            db.execute(
                "INSERT INTO goals(id,line,title,metric,due) VALUES('goal-demo-2','personal','其他专项','完成验收','2026-04-01')"
            )
            db.execute(
                "INSERT INTO goals(id,line,title,metric,due) VALUES('goal-other','other','跨线专项','完成验收','2026-04-01')"
            )

            # Cross-line goal link is rejected
            with self.assertRaises(Problem):
                schedules.mutate(db, "create", {
                    "line": "personal",
                    "instructions": "跨线复盘",
                    "session_kind": "goal",
                    "session_id": "goal-other",
                }, now_ts=t0)

            auto_sid = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "专项自动巡检",
                "instructions": "检查专项进度",
                "repeat_kind": "daily",
                "time_of_day": "09:00",
                "timezone": "Asia/Shanghai",
                "confirm_mode": "auto",
                "session_kind": "goal",
                "session_id": "goal-demo-1",
            }, now_ts=t0)["id"]

            pend_sid = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "专项待确认汇总",
                "instructions": "生成待确认周报",
                "repeat_kind": "once",
                "once_date": "2026-03-15",
                "once_time": "09:00",
                "timezone": "Asia/Shanghai",
                "confirm_mode": "pending",
                "session_kind": "goal",
                "session_id": "goal-demo-1",
            }, now_ts=t0)["id"]

            # Legacy goal_due_<gid> row with empty session_kind/session_id
            legacy_sid = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "目标到期复盘",
                "instructions": "到期复盘说明",
                "repeat_kind": "once",
                "once_date": "2026-03-15",
                "once_time": "09:00",
                "timezone": "Asia/Shanghai",
                "confirm_mode": "auto",
                "request_id": "goal_due_goal-demo-1",
            }, now_ts=t0)["id"]

            other_goal_sid = schedules.mutate(db, "create", {
                "line": "personal",
                "title": "其他专项定时",
                "instructions": "检查其他专项",
                "repeat_kind": "daily",
                "time_of_day": "10:00",
                "timezone": "Asia/Shanghai",
                "session_kind": "goal",
                "session_id": "goal-demo-2",
            }, now_ts=t0)["id"]

        self.assertEqual(schedules.tick_due(self.store, now_ts=due_ts), 3)

        with self.store.tx() as db:
            auto_tid = one(db, "SELECT last_task_id FROM schedules WHERE id=?", (auto_sid,))["last_task_id"]
            pend_cid = one(db, "SELECT last_task_id FROM schedules WHERE id=?", (pend_sid,))["last_task_id"]
            legacy_tid = one(db, "SELECT last_task_id FROM schedules WHERE id=?", (legacy_sid,))["last_task_id"]

            self.assertEqual(one(db, "SELECT goal FROM candidates WHERE id=?", (auto_tid,))["goal"], "goal-demo-1")
            self.assertEqual(one(db, "SELECT goal FROM candidates WHERE id=?", (pend_cid,))["goal"], "goal-demo-1")
            self.assertEqual(one(db, "SELECT goal FROM candidates WHERE id=?", (legacy_tid,))["goal"], "goal-demo-1")

            detail = goals_plans.get_goal_detail(db, "goal-demo-1")
            self.assertEqual({t["id"] for t in detail["tasks"]}, {auto_tid, legacy_tid})
            self.assertEqual({c["id"] for c in detail["pending_candidates"]}, {pend_cid})
            detail_sched_ids = {s["id"] for s in detail["schedules"]}
            self.assertEqual(detail_sched_ids, {auto_sid, pend_sid, legacy_sid})
            self.assertNotIn(other_goal_sid, detail_sched_ids)

            # Manual run_now also backfills goal
            manual_tid = schedules.mutate(db, "run_now", {"id": auto_sid}, now_ts=due_ts + 60)["task_id"]
            self.assertEqual(one(db, "SELECT goal FROM candidates WHERE id=?", (manual_tid,))["goal"], "goal-demo-1")

            # Deleting linked goal falls back gracefully to standalone candidate (goal IS NULL)
            db.execute("DELETE FROM goals WHERE id='goal-demo-2'")
            fallback_tid = schedules.mutate(db, "run_now", {"id": other_goal_sid}, now_ts=due_ts + 120)["task_id"]
            self.assertIsNone(one(db, "SELECT goal FROM candidates WHERE id=?", (fallback_tid,))["goal"])
