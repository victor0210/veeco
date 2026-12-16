"""End-to-end execution verification using VMEG Lookalike 100k as stress scenario."""
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from workbench import artifacts, goal_journey as gj, goal_runs, goals_plans as gp
from workbench.store import Store, now

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "goal_vmeg_lookalike.json"


class VmegEndToEndExecutionTest(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "APLIOT_ARTIFACTS_DIR": ""})
        env.start()
        self.addCleanup(env.stop)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.store = Store(td.name)

    def _finish_task(self, db, tid: str, excerpt: str = "delivered") -> None:
        db.execute("INSERT OR REPLACE INTO deliveries(task,body) VALUES(?,?)", (tid, excerpt))
        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (now(), tid))
        gp.on_goal_task_finished(db, tid)

    def _csv_artifact(self, db, gid, tid, filename, csv_text):
        path = artifacts.task_workspace(self.store.root, "personal", tid) / filename
        path.write_text(csv_text, encoding="utf-8")
        artifacts.scan_and_sync_artifacts(db, self.store.root, "personal", tid)
        files = gj.detail(db, gid)["files"]
        return next(f["id"] for f in files if f["name"] == filename)

    def test_vmeg_12_node_full_execution_batches_windows_ledger_redo_and_complete(self):
        import json

        fx = json.loads(FIXTURE.read_text(encoding="utf-8"))
        ms = json.loads(json.dumps(fx["milestones_12"]))
        # Repair structure as user would via "加上依赖" (`add_dep`) & enable daily snapshot cadence on M11/M12.
        for m in ms:
            if m["id"] == "M11":
                m["deps"] = ["M9", "M10"]
                m["cadence"] = {"mode": "window", "at": "17:45"}
            elif m["id"] == "M12":
                m["cadence"] = {"mode": "window", "at": "18:00"}

        with self.store.tx() as db:
            g = gp.launch_goal(
                db,
                {
                    "line": "personal",
                    "mode": "planning",
                    "canvas": True,
                    "title": fx["title"],
                    "brief": fx["brief"],
                    "boundaries": fx["boundaries"],
                    "phases": fx["phases"],
                    "milestones": ms,
                    "criteria": fx["criteria"],
                },
            )["goal"]
            gid = g["id"]
            # Launch goal.
            g = gp.goal_action(db, {"id": gid, "action": "finalize", "revision": g["revision"]})["goal"]
            self.assertEqual(g["status"], "active")

            # Execute M1 -> M2/M3 -> M4/M5 (me) -> M6/M7 (me).
            m1_tid = next(n for n in g["nodes"] if n["id"] == "M1")["task_id"]
            self._finish_task(db, m1_tid, "画像与排除规则已就绪")
            g = gp.get_goal_detail(db, gid)
            for mid in ("M2", "M3"):
                self._finish_task(db, next(n for n in g["nodes"] if n["id"] == mid)["task_id"], f"{mid} 候选已核实")
            for mid in ("M4", "M5", "M6", "M7"):
                g = gp.get_goal_detail(db, gid)
                g = gp.update_goal_node(
                    db, {"goal_id": gid, "node_id": mid, "status": "done", "revision": g["revision"]}
                )["goal"]

            # Source batch nodes M9 (2 batches) & M10 (1 batch).
            m9_b1 = gp.update_goal_node(
                db, {"goal_id": gid, "node_id": "M9", "op": "add_batch", "label": "YouTube批1", "amount": 500, "revision": g["revision"]}
            )
            m9_b2 = gp.update_goal_node(
                db, {"goal_id": gid, "node_id": "M9", "op": "add_batch", "label": "YouTube批2", "amount": 600, "revision": m9_b1["goal"]["revision"]}
            )
            m10_b1 = gp.update_goal_node(
                db, {"goal_id": gid, "node_id": "M10", "op": "add_batch", "label": "官网邮件批1", "amount": 800, "revision": m9_b2["goal"]["revision"]}
            )

            # Complete M9 b1 and M10 b1; record b1 salted CSV ledger while M9 b2 is still running.
            self._finish_task(db, m9_b1["task_id"], "M9 批1回收 500")
            self._finish_task(db, m10_b1["task_id"], "M10 批1回收 800")

            aid_b1 = self._csv_artifact(
                db,
                gid,
                m9_b1["task_id"],
                "m9_b1.csv",
                "id,email,ok,sent,optout\nl1,lead1@co.com,yes,yes,no\nl2,lead2@co.com,yes,yes,no\n",
            )

        rule_cfg = {
            "identity": "id",
            "contact": "email",
            "eligible": "ok",
            "eligible_yes": "yes",
            "contacted": "sent",
            "contacted_yes": "yes",
            "excluded": "optout",
            "excluded_yes": "yes",
            "repeat_policy": "once",
            "minimum": 0,
        }
        with self.store.read() as db:
            rev_now = gp.get_goal_detail(db, gid)["revision"]
            t1 = gj.prepare(db, self.store.root, {"id": gid, "revision": rev_now, "request_id": "vmeg_l1", "confirmed": True, "commit_ledger": True, "run_key": "b1", "source": {**rule_cfg, "artifact": aid_b1}})
        rep1 = gj.exercise(t1)
        with self.store.tx() as db:
            gj.record(db, t1, rep1)

        with self.store.tx() as db:
            # Tick daily window at 18:10 while M9 b2 is still running -> BOTH M11 (`me` 17:45) and M12 (`agent` 18:00) trigger cleanly!
            act_ts = int(db.execute("SELECT value FROM meta WHERE key=?", (f"goal_activated:{gid}",)).fetchone()[0])
            win_ts = int(datetime.fromtimestamp(act_ts).replace(hour=18, minute=10, second=0, microsecond=0).timestamp())
            db.execute("UPDATE meta SET value=? WHERE key=?", (str(win_ts - 7200), f"goal_activated:{gid}"))
            self.assertEqual(goal_runs.tick_windows(db, stamp=win_ts), 2)
            g = gp.get_goal_detail(db, gid)
            m11 = next(n for n in g["nodes"] if n["id"] == "M11")
            m12 = next(n for n in g["nodes"] if n["id"] == "M12")
            self.assertEqual(m11["runs"][0]["status"], "pending")
            self.assertEqual(m11["runs"][0]["task_id"], "")
            self.assertEqual(m12["runs"][0]["status"], "running")
            self.assertTrue(m12["runs"][0]["task_id"])
            snap = goal_runs.window_snapshot_context(db, gid, m11, g["milestones"])
            self.assertIn("已到 1 批", snap)
            self.assertIn("未完成/待补 1 批", snap)

            # Confirm M11 daily snapshot, finish M12 daily window, finish M9 b2 & verify b2 ledger dedup + optout upgrade!
            gp.update_goal_node(db, {"goal_id": gid, "node_id": "M11", "run_key": m11["runs"][0]["run_key"], "status": "done", "revision": g["revision"]})
            self._finish_task(db, m12["runs"][0]["task_id"], "当日日结已出")
            self._finish_task(db, m9_b2["task_id"], "M9 批2回收 600")
            aid_b2 = self._csv_artifact(
                db,
                gid,
                m9_b2["task_id"],
                "m9_b2.csv",
                "id,email,ok,sent,optout\nl1,lead1@co.com,yes,no,no\nl2,lead2@co.com,yes,no,yes\nl3,lead3@co.com,yes,yes,no\n",
            )
        with self.store.read() as db:
            rev_b2 = gp.get_goal_detail(db, gid)["revision"]
            t2 = gj.prepare(db, self.store.root, {"id": gid, "revision": rev_b2, "request_id": "vmeg_l2", "confirmed": True, "commit_ledger": True, "run_key": "b2", "source": {**rule_cfg, "artifact": aid_b2}})
        rep2 = gj.exercise(t2)
        self.assertEqual(rep2["measure"]["prior_batch_duplicates"], 2)  # l1 & l2 already contacted in b1; l2 upgraded to excluded!
        self.assertEqual(rep2["measure"]["usable"], 0)
        with self.store.tx() as db:
            gj.record(db, t2, rep2)
            salt = goal_runs.get_salt(db, gid)
            h_l2 = goal_runs.hash_identity(salt, "i", "l2")
            self.assertEqual(goal_runs.check_ledger(db, gid, "personal", [h_l2])[h_l2]["status"], "excluded")
            # Close M9 & M10 sources -> cascades M11 #final -> M12 #final -> unlocks M8.
            g = gp.get_goal_detail(db, gid)
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "M9", "op": "close_source", "revision": g["revision"]})["goal"]
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "M10", "op": "close_source", "revision": g["revision"]})["goal"]

            # M11 should auto-materialize `#final` (pending for `me`); M8 should auto-dispatch after M9 & M10 closed!
            m11 = next(n for n in g["nodes"] if n["id"] == "M11")
            fin_11 = next(r for r in m11["runs"] if r["run_key"].endswith("#final"))
            gp.update_goal_node(db, {"goal_id": gid, "node_id": "M11", "run_key": fin_11["run_key"], "status": "done", "revision": g["revision"]})
            g = gp.get_goal_detail(db, gid)
            m12_fin = next(r for r in next(n for n in g["nodes"] if n["id"] == "M12")["runs"] if r["run_key"].endswith("#final"))
            self._finish_task(db, m12_fin["task_id"], "终盘日结已出")

            m8_tid1 = next(n for n in gp.get_goal_detail(db, gid)["nodes"] if n["id"] == "M8")["task_id"]
            self._finish_task(db, m8_tid1, "总账去重累计达标")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(g["status"], "review")

            # Bounce reversal (`redo_run`) on M10 b1 -> M8 stays `done` with `review_rework` card, M12 `#final` stale, review -> active!
            rd = gp.update_goal_node(db, {
                "goal_id": gid, "node_id": "M10", "op": "redo_run", "run_key": "b1",
                "reason": "2条硬退信冲回总账", "revision": g["revision"],
            })
            g = rd["goal"]
            self.assertEqual(g["status"], "active")
            rw = next(a for a in g["pending_approvals"] if a["kind"] == "review_rework" and a["node_id"] == "M8")
            g = gp.handle_goal_approval(db, {"id": gid, "approval_id": rw["id"], "action": "confirm", "revision": g["revision"]})["goal"]
            self._finish_task(db, rd["task_id"], "M10 b1 冲回后重算")
            # Confirm reopened M11 #final (attempt 2), auto-triggers M12 #final (attempt 2), finishes reopened M8, and completes goal!
            g = gp.get_goal_detail(db, gid)
            m11_fin2 = next(r for r in next(n for n in g["nodes"] if n["id"] == "M11")["runs"] if r["run_key"].endswith("#final"))
            self.assertEqual(m11_fin2["attempt"], 2)
            self.assertEqual(m11_fin2["status"], "pending")
            g = gp.update_goal_node(db, {"goal_id": gid, "node_id": "M11", "run_key": m11_fin2["run_key"], "status": "done", "revision": g["revision"]})["goal"]
            m12_fin2 = next(r for r in next(n for n in g["nodes"] if n["id"] == "M12")["runs"] if r["run_key"].endswith("#final"))
            self.assertEqual(m12_fin2["attempt"], 2)
            self.assertEqual(m12_fin2["status"], "running")
            self._finish_task(db, m12_fin2["task_id"], "终盘日结 v2")
            g = gp.get_goal_detail(db, gid)
            m8_tid2 = next(n for n in g["nodes"] if n["id"] == "M8")["task_id"]
            self.assertTrue(m8_tid2)
            self._finish_task(db, m8_tid2, "总账复核完毕")
            g = gp.get_goal_detail(db, gid)
            self.assertEqual(g["status"], "review")
            done_res = gp.goal_action(db, {"id": gid, "action": "complete", "revision": g["revision"]})
            self.assertEqual(done_res["goal"]["status"], "done")


if __name__ == "__main__":
    unittest.main()
