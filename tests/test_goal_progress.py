"""Progress is evidence for the user, never a task completion signal."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench import agents, artifacts, goal_progress, goals_plans as gp, task_background
from workbench.store import Problem, Store, claim, now, task_action


COUNT = dict(mode="count", label="已核验频道", unit="个", target=50)


class GoalProgressTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, {"APLIOT_AGENT_MODE": "local", "APLIOT_DISABLE_UPDATE_CHECK": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.store = Store(tmp.name)

    def draft(self, db, plan, owner="agent", canvas=False):
        return gp.launch_goal(db,dict(line="personal",title="Measurable test",mode="planning",canvas=canvas,
            milestones=[dict(id="a",phase_id="p",title="First",flow="research",owner_type=owner,
                             progress_plan=plan),dict(id="b",phase_id="p",title="Second",deps=["a"])]))["goal"]

    def test_measures_round_trip_no_forged_progress(self):
        for canvas in (True,False):
            with self.store.tx() as db:
                goal=self.draft(db,COUNT,canvas=canvas)
                self.assertEqual(goal["nodes"][0]["progress_plan"],COUNT)
                goal=gp.apply_goal_pm_chat_turn(db,dict(goal_id=goal["id"],revision=goal["revision"],text="rename"),
                    dict(operation="replace_plan",milestones=[dict(id="a",title="Renamed",phase_id="p",
                        progress_report={"value":50})]))["goal"]
                self.assertEqual(goal["nodes"][0]["progress_plan"],COUNT)
                self.assertNotIn("progress_report",goal["nodes"][0])
                plan=dict(mode="steps",steps=["Review","Send for approval"])
                result=gp.update_goal_node(db,dict(goal_id=goal["id"],revision=goal["revision"],
                                              node_id="a",progress_plan=plan))["goal"]
                self.assertEqual(result["nodes"][0]["progress_plan"],plan)
                with self.assertRaises(Problem):
                    gp.update_goal_node(db,dict(goal_id=goal["id"],revision=result["revision"],
                                              node_id="a",progress_plan=dict(COUNT,target=-1)))

    def test_human_100_does_not_release_dependencies_or_grant_approval(self):
        for canvas in (False,True):
            with self.store.tx() as db:
                goal=self.draft(db,dict(mode="percent",label="Coverage"),"me",canvas)
                gid=goal["id"]
                req=dict(id=gid,action="report_progress",node_id="a",value=100,revision=goal["revision"])
                with self.assertRaises(Problem):
                    gp.goal_action(db,req)
                active=gp.goal_action(db,dict(req,action="finalize"))["goal"]
                req["revision"]=active["revision"]
                for bad in (dict(req,value=101),dict(req,node_id="b"),dict(req,value=True),dict(req,revision=None)):
                    with self.assertRaises(Problem):
                        gp.goal_action(db,bad)
                reported=gp.goal_action(db,req)["goal"]
                self.assertEqual(100,reported["nodes"][0]["progress_report"]["value"])
                self.assertEqual(0,reported["done_count"])
                self.assertFalse(reported["tasks"])
                with self.assertRaises(Problem):
                    gp.goal_action(db,req)

    def test_live_measure_is_attempt_bound_private_and_never_verifies_delivery(self):
        with self.store.tx() as db:
            goal=self.draft(db,COUNT)
            gid=goal["id"]
            gp.goal_action(db,dict(id=gid,action="finalize",revision=goal["revision"]))
            job=claim(db,{"codex","antigravity","claude","local"})
            self.assertIsNotNone(job)
            config=goal_progress.worker_contract(db,job)
            self.assertEqual(COUNT,config["plan"])
            self.assertIn("已核验频道",job["body"])
            ws=artifacts.task_workspace(self.store.root,"personal",job["id"])
            job.update(goal_report=config,workspace_dir=str(ws))
            prompt=agents._build_prompt(job,True,False,[])
            self.assertIn(config["file"],prompt)
            self.assertNotIn(job["lease"],prompt)
            path=ws/config["file"]
            def current():
                return gp.get_goal_detail(db,gid,store_root=self.store.root)["nodes"][0]
            self.assertNotIn("progress_report",current())
            self.assertNotIn("50%",current()["status_text"])
            self.assertEqual(0,current()["pct"])
            for value in (-1,True,"9",2**54,None):
                path.write_text(json.dumps({"value":value}))
                self.assertNotIn("progress_report",current())
            for value in (0,17,50,51):
                path.write_text(json.dumps({"value":value,"status":"done","secret":"hidden"}))
                node=current()
                self.assertEqual(value,node["progress_report"]["value"])
                self.assertEqual({"value","updated"},set(node["progress_report"]))
                self.assertEqual("running",node["status"])
            self.assertFalse(task_background.activity_map(db,self.store.root))
            self.assertFalse(artifacts.scan_and_sync_artifacts(db,self.store.root,"personal",job["id"]))
            os.utime(path,(now()-90000,now()-90000))
            self.assertNotIn("progress_report",current())
            path.unlink()
            alt=Path(self.store.root)/"elsewhere"
            alt.write_text('{"value":40}')
            path.symlink_to(alt)
            self.assertNotIn("progress_report",current())
            path.unlink()
            path.write_text('{"value":12}')
            task_action(db,job["id"],"pause",{"revision":db.execute("SELECT revision FROM tasks WHERE id=?",(job["id"],)).fetchone()[0]})
            self.assertNotIn("progress_report",current())
            task_action(db,job["id"],"resume",{"revision":db.execute("SELECT revision FROM tasks WHERE id=?",(job["id"],)).fetchone()[0]})
            again=claim(db,{"codex","antigravity","claude","local"})
            self.assertNotEqual(config["file"],goal_progress.worker_contract(db,again)["file"])
            self.assertNotIn("progress_report",current())

    def test_unknown_target_and_ordered_steps(self):
        plan=goal_progress.normalize(dict(mode="count",label="件数",value=3))
        self.assertNotIn("target",plan)
        self.assertNotIn("value",plan)
        self.assertFalse(goal_progress.valid_value(dict(mode="steps",steps=["a","b"]),3))
        self.assertEqual({"mode":"auto"},goal_progress.normalize(dict(mode="steps",steps=["a","a"])))
