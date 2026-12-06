import tempfile
import unittest
from pathlib import Path

from workbench import agents, server, store


class LiveActivityTimingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.db_store = store.Store(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def _make_task(self, db, *, status: str = "running", created: int = 1000, updated: int = 1000) -> str:
        cid = store.create_candidate(db, {
            "line": "personal",
            "title": "灵动岛计时回归测试",
            "body": "测试 run_started_at 透出",
            "flow": "brief",
            "agent": "antigravity",
        })
        db.execute("UPDATE candidates SET status='confirmed', created=? WHERE id=?", (created, cid))
        db.execute(
            "INSERT INTO tasks(id,line,status,stage,lease,expires,tries,reason,wake,priority,revision,created,updated) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, "personal", status, 0, "", 0, 1, "", 0, 1, 1, created, updated),
        )
        return cid

    def _add_ev(self, db, tid: str, kind: str, body: str, ts: int):
        db.execute(
            "INSERT INTO events(task,kind,body,created) VALUES(?,?,?,?)",
            (tid, kind, body, ts),
        )

    def test_run_started_map_handles_multi_round_pause_interrupt_and_queue(self):
        with self.db_store.tx() as db:
            t_queued = self._make_task(db, status="queued", created=1000, updated=1050)
            self._add_ev(db, t_queued, "confirmed", "ok", 1000)

            # Multi-stage single round: keeps earliest start of this round (2010), not stage-2 start (2080)
            t_multi_stage = self._make_task(db, status="running", created=2000, updated=2080)
            self._add_ev(db, t_multi_stage, "confirmed", "ok", 2000)
            self._add_ev(db, t_multi_stage, "start", "规划 · antigravity", 2010)
            self._add_ev(db, t_multi_stage, "start", "执行 · antigravity", 2080)

            # Multi-round followup: ignores Round 1 created/start (1000/1010) and returns Round 2 start (5020)
            t_followup = self._make_task(db, status="running", created=1000, updated=5020)
            self._add_ev(db, t_followup, "confirmed", "ok", 1000)
            self._add_ev(db, t_followup, "start", "执行 · antigravity", 1010)
            self._add_ev(db, t_followup, "delivered", "done", 1100)
            self._add_ev(db, t_followup, "turn_user", "{}", 5000)
            self._add_ev(db, t_followup, "followup", "round 2", 5000)
            self._add_ev(db, t_followup, "start", "执行 · antigravity", 5020)

            # Paused then resumed: uses post-resume start (6100)
            t_resumed = self._make_task(db, status="running", created=1000, updated=6100)
            self._add_ev(db, t_resumed, "start", "执行 · codex", 1020)
            self._add_ev(db, t_resumed, "pause", "", 1100)
            self._add_ev(db, t_resumed, "resume", "", 6090)
            self._add_ev(db, t_resumed, "start", "执行 · codex", 6100)

            # Mid-run interrupt supplement (material followed by new start) resets to 7200;
            # non-interrupt supplement (material without new start) keeps 7100.
            t_interrupt = self._make_task(db, status="running", created=7000, updated=7200)
            self._add_ev(db, t_interrupt, "start", "执行 · antigravity", 7100)
            self._add_ev(db, t_interrupt, "material", "补充要求", 7180)
            self._add_ev(db, t_interrupt, "start", "执行 · antigravity", 7200)

            t_append = self._make_task(db, status="running", created=7000, updated=7180)
            self._add_ev(db, t_append, "start", "执行 · antigravity", 7100)
            self._add_ev(db, t_append, "material", "补充背景", 7180)

            rows = store.rows(db, "SELECT id, status, created, updated FROM tasks")
            res = store.run_started_map(db, rows)

            self.assertEqual(res.get(t_queued, 0), 0)
            self.assertEqual(res[t_multi_stage], 2010)
            self.assertEqual(res[t_followup], 5020)
            self.assertEqual(res[t_resumed], 6100)
            self.assertEqual(res[t_interrupt], 7200)
            self.assertEqual(res[t_append], 7100)

            full_state = server.snapshot(db, store_root=self.root, lite=True)
            mobile_state = server.mobile_snapshot(db, store_root=self.root)

        full_by_id = {t["id"]: t for t in full_state["tasks"]}
        mobile_by_id = {t["id"]: t for t in mobile_state["tasks"]}

        self.assertEqual(full_by_id[t_followup]["run_started_at"], 5020)
        self.assertEqual(mobile_by_id[t_followup]["run_started_at"], 5020)
        self.assertEqual(full_by_id[t_queued]["run_started_at"], 0)
        self.assertEqual(mobile_by_id[t_queued]["run_started_at"], 0)

    def test_live_activity_preserves_started_at_and_exposes_mobile_fields(self):
        tid = "task_live_timing_probe"
        agents.clear_live_activity(tid)
        try:
            agents.set_live_activity(tid, phase="执行", runner="antigravity", current="分析代码中")
            first = agents.get_live_activity(tid)
            self.assertIsNotNone(first)
            self.assertGreater(first["started_at"], 0)
            self.assertGreaterEqual(first["elapsed_seconds"], 0)
            self.assertEqual(first["agent"], "antigravity")
            self.assertEqual(first["summary"], "分析代码中")

            agents.set_live_activity(tid, phase="执行", runner="antigravity", current="运行单元测试")
            second = agents.get_live_activity(tid)
            self.assertEqual(second["started_at"], first["started_at"])
            self.assertEqual(second["summary"], "运行单元测试")
        finally:
            agents.clear_live_activity(tid)


if __name__ == "__main__":
    unittest.main()
