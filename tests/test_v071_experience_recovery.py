"""Isolated regression fixtures for ACP recovery, single-run stop, and fail-closed capability."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import agent_core, agents, goals_plans, native_agent, schedules, secretary_graph, secretary_prep, secretary_store, task_sessions
from workbench.server import mutate
from workbench.store import (
    Problem, Store, claim, confirm, create_candidate, finish, get_stage_recovery_info,
    one, task_action, task_phases, maybe_escalate_task_to_build, is_transient_retryable_error,
    is_failover_eligible_error,
)

ERR = "ACP 需人工恢复：未返回文本输出（stopReason=end_turn；工具事件=2）实际副作用尚未核实"
READY = {"antigravity", "codex", "claude"}

class ExperienceRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.store = Store(self.root / "data")

    def _task(self, db, *, title="Fixture", flow="research"):
        tid = create_candidate(db, {"line":"personal","title":title,"body":"Research fixture",
                                   "flow":flow,"agent":"antigravity","reviewer":"claude"})
        confirm(db, [{"id":tid, "version":1}])
        return tid

    def test_single_node_retry_preserves_plan_and_earlier_artifact(self):
        with self.store.tx() as db:
            tid = self._task(db)
            phases = ["调研", "设计", "研发", "独立验收"]
            db.execute("DELETE FROM meta WHERE key=?", ("task_stage_specs:"+tid,))
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("task_phases:"+tid,json.dumps(phases)))
            j0 = claim(db, READY)
            self.assertEqual(j0["stage"],0)
            finish(db,j0,{"output":"fixture previous evidence"})
            artifact = self.root / "stage0.txt"
            artifact.write_text("previous evidence")
            j1 = claim(db, READY)
            self.assertEqual(j1["stage"],1)
            finish(db,j1,error=ERR)
            t = one(db,"SELECT * FROM tasks WHERE id=?",(tid,))
            self.assertEqual((t["status"],t["stage"],t["tries"]),("blocked",1,1))
            rec = get_stage_recovery_info(db,tid,available_runners=READY)
            self.assertFalse(rec["can_retry_review"])
            self.assertTrue(rec["can_retry_stage"])
            self.assertIn("codex",rec["alternative_runners"])
            self.assertIsNone(maybe_escalate_task_to_build(db,tid,"实现并部署新代码",source="interject"))
            # Actual Bot node input stores material without silently replanning or replaying.
            reply, cancels, graph = agent_core._interject_node(
                db, {"id":tid,"line":"personal","status":"blocked","reason":ERR,
                     "revision":t["revision"],"flow":"research","label":"设计","matter":"","node":""},
                "实现并部署新代码",attachment_ids=[],referenced_task_ids=[])
            self.assertIn("已保留",reply)
            self.assertEqual(cancels,[])
            self.assertIsNone(graph)
            self.assertEqual(one(db,"SELECT status,stage FROM tasks WHERE id=?",(tid,))["status"],"blocked")
            self.assertEqual(task_phases(db,tid,"research"),phases)
            with self.assertRaises(Problem):
                task_action(db,tid,"config",{"revision":t["revision"],"agent":"codex"})
            for rejected in ("model:openai","unknown","gemini"):
                with self.assertRaises(Problem):
                    task_action(db,tid,"retry_stage",{"revision":t["revision"],"expected_stage":1,"runner":rejected,"_available_runners":READY})
            with self.assertRaises(Problem):
                task_action(db,tid,"retry_review",{"revision":t["revision"]})
            # Observed stage must match even if the caller somehow has the newest revision.
            for wrong_stage in (None, 0, 2, "1"):
                with self.assertRaises(Problem):
                    task_action(db,tid,"retry_stage",{"revision":t["revision"],"expected_stage":wrong_stage,
                               "runner":"codex","_available_runners":READY})
            with self.assertRaises(Problem):
                task_action(db,tid,"retry_stage",{"revision":t["revision"]-1,"expected_stage":1})
            with self.assertRaises(Problem):
                task_action(db,tid,"resume",{"revision":t["revision"]})
            with patch("workbench.agents.available",return_value={"antigravity","claude"}):
                # Client cannot claim a missing engine is available.
                with self.assertRaises(Problem):
                    mutate(db,"/api/task/action",{"id":tid,"action":"retry_stage",
                           "revision":t["revision"],"expected_stage":1,"runner":"codex","_available_runners":list(READY)})
            with patch("workbench.agents.available",return_value=READY):
                res = mutate(db,"/api/task/action",{"id":tid,"action":"retry_stage",
                             "revision":t["revision"],"expected_stage":1,"runner":"codex"})
            self.assertEqual(res["stage"],1)
            c = one(db,"SELECT agent,reviewer FROM candidates WHERE id=?",(tid,))
            self.assertEqual((c["agent"],c["reviewer"]),("antigravity","claude"))
            self.assertEqual(task_phases(db,tid,"research"),phases)
            self.assertEqual(one(db,"SELECT output FROM steps WHERE task=? AND stage=0",(tid,))["output"],"fixture previous evidence")
            self.assertEqual(artifact.read_text(),"previous evidence")
            self.assertIsNone(db.execute("SELECT 1 FROM deliveries WHERE task=?",(tid,)).fetchone())
            self.assertEqual(claim(db,READY)["runner"],"codex")

    def test_stop_history_preserves_schedule_and_artifacts(self):
        with self.store.tx() as db:
            tid = self._task(db,flow="brief")
            other = self._task(db,title="Unrelated")
            j = claim(db,READY)
            self.assertEqual(j["id"],tid)
            finish(db,j,{"output":"previous output"})
            j = claim(db,READY)
            # Depending on queued priorities, construct only fixture status after first output.
            db.execute("UPDATE tasks SET status='blocked',reason=? WHERE id=?",(ERR,tid))
            db.execute("INSERT INTO meta VALUES(?,?)",("takeover:"+tid,"{}"))
            db.execute("INSERT INTO meta VALUES(?,?)",("task_question:"+tid,"{}"))
            db.execute("INSERT INTO schedules(id,line,title,instructions,next_run_at,last_task_id,created,updated) VALUES('S','personal','Daily','Fixture',2000000000,?,10,11)",(tid,))
            db.execute("INSERT INTO schedule_runs(id,schedule_id,scheduled_for,started_at,task_id) VALUES('R','S',1,2,?)",(tid,))
            sched_before = dict(one(db,"SELECT * FROM schedules WHERE id='S'"))
            run_before = dict(one(db,"SELECT * FROM schedule_runs WHERE id='R'"))
            other_before = dict(one(db,"SELECT * FROM tasks WHERE id=?",(other,)))
            steps = [tuple(r) for r in db.execute("SELECT * FROM steps WHERE task=?",(tid,))]
            artifact = self.root / "stage-partial.txt"
            artifact.write_bytes(b"retained partial")
            rev = one(db,"SELECT revision FROM tasks WHERE id=?",(tid,))["revision"]
            mutate(db,"/api/task/action",{"id":tid,"action":"stop","revision":rev})
            t = one(db,"SELECT * FROM tasks WHERE id=?",(tid,))
            self.assertEqual((t["status"],t["reason"]),("paused","已手动停止"))
            task_action(db,tid,"stop",{"revision":t["revision"]})
            self.assertEqual(dict(one(db,"SELECT * FROM schedules WHERE id='S'")),sched_before)
            self.assertEqual(dict(one(db,"SELECT * FROM schedule_runs WHERE id='R'")),run_before)
            self.assertEqual(dict(one(db,"SELECT * FROM tasks WHERE id=?",(other,))),other_before)
            self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM steps WHERE task=?",(tid,))],steps)
            self.assertEqual(artifact.read_bytes(),b"retained partial")
            self.assertIsNone(db.execute("SELECT 1 FROM meta WHERE key IN (?,?)",("takeover:"+tid,"task_question:"+tid)).fetchone())
            self.assertEqual(schedules.listing(db)[0]["recent_runs"][0]["task_status"],"paused")

    def test_goal_resume_does_not_revive_individually_stopped_run(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO goals(id,line,title,metric,due) VALUES('G','personal','Fixture goal','','')")
            goals_plans.ensure_default_goal_spec(db,"G","Fixture goal","")
            db.execute("UPDATE goal_specs SET status='paused',canvas=0 WHERE goal='G'")
            stopped = self._task(db,title="Stopped")
            paused = self._task(db,title="Paused by goal")
            db.execute("UPDATE candidates SET goal='G' WHERE id IN (?,?)",(stopped,paused))
            db.execute("UPDATE tasks SET status='blocked',reason=? WHERE id=?",(ERR,stopped))
            rev = one(db,"SELECT revision FROM tasks WHERE id=?",(stopped,))["revision"]
            task_action(db,stopped,"stop",{"revision":rev})
            db.execute("UPDATE tasks SET status='paused',reason='目标已暂停' WHERE id=?",(paused,))
            goals_plans.goal_action(db,{"id":"G","action":"resume"})
            stopped_row=one(db,"SELECT status,reason FROM tasks WHERE id=?",(stopped,))
            self.assertEqual((stopped_row["status"],stopped_row["reason"]),("paused","已手动停止"))
            self.assertEqual(one(db,"SELECT status FROM tasks WHERE id=?",(paused,))["status"],"queued")

    def test_legacy_dag_and_matter_retry_cannot_replay_acp_or_wake_downstream(self):
        with self.store.tx() as db:
            tid = self._task(db)
            db.execute("UPDATE tasks SET status='blocked',reason=? WHERE id=?",(ERR,tid))
            mat = secretary_store.upsert_matter(db,matter_id="M",line="personal",bucket="tracking",
                    sub_bucket="blocked",title="Fixture",one_line_meta="0/2",source_fingerprint=f"task:{tid}")
            secretary_store.link_source_to_matter(db,mat["id"],"task",tid)
            for nid,idx,status in (("A",0,"blocked"),("B",1,"waiting")):
                db.execute("""INSERT INTO bot_task_nodes(id,matter_id,line,stage_idx,stage_label,slug,title,
                           status,linked_task_id,error_summary,updated_at)
                           VALUES(?,'M','personal',?,'stage','slug','fixture',?,?,?,1)""",
                           (nid,idx,status,tid,ERR if idx==0 else ""))
            db.execute("INSERT INTO bot_task_edges(id,matter_id,src_node_id,dst_node_id) VALUES('e','M','A','B')")
            original = [dict(r) for r in db.execute("SELECT * FROM bot_task_nodes ORDER BY id")]
            for op in ("pause","resume","retry","complete","unblock"):
                with self.assertRaises(Problem):
                    secretary_graph.control_node(db,"M","A",op)
            # Even stale downstream controls must not mutate the linked active task.
            with self.assertRaises(Problem):
                secretary_graph.control_node(db,"M","B","complete")
            with self.assertRaises(Problem):
                secretary_prep.execute_matter_action(db,"M",{"action":"retry_task","task_id":tid,
                                                             "revision":mat["revision"]})
            self.assertEqual([dict(r) for r in db.execute("SELECT * FROM bot_task_nodes ORDER BY id")],original)
            self.assertEqual(one(db,"SELECT status FROM tasks WHERE id=?",(tid,))["status"],"blocked")
            # A normal blocked matter remains compatible with the legacy retry action.
            db.execute("UPDATE tasks SET reason='fixture generic error' WHERE id=?",(tid,))
            secretary_prep.execute_matter_action(db,"M",{"action":"retry_task","task_id":tid,
                                                         "revision":mat["revision"]})
            self.assertEqual(one(db,"SELECT status FROM tasks WHERE id=?",(tid,))["status"],"queued")

    def test_controlled_read_only_never_falls_through_to_full(self):
        for runner in ("gemini","grokbot","cli:custom"):
            with self.assertRaises(Problem) as exc:
                agents.run_agent({"runner":runner,"exec_mode":"sandbox","body":"fixture"},lambda:True)
            self.assertIn("无工具通道",str(exc.exception))
        for mode in ("read_only","unknown"):
            with self.assertRaises(Problem):
                agents.run_agent({"runner":"local","exec_mode":mode,"body":"fixture"},lambda:True)
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                mutate(db,"/api/candidate",{"request_id":"R","line":"personal","title":"test",
                                           "exec_mode":"read_only","agent":"codex","body":"fixture"})
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0],0)
            tid = self._task(db)
            db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)",("task_mode:"+tid,"read_only"))
            self.assertIsNone(claim(db,READY))
            t=one(db,"SELECT status,reason FROM tasks WHERE id=?",(tid,))
            self.assertEqual(t["status"],"blocked")
            self.assertIn("受控只读未启用",t["reason"])
        self.assertFalse(is_transient_retryable_error(ERR+" HTTP 503"))
        self.assertFalse(is_failover_eligible_error(ERR+" HTTP 503"))

    def test_native_sandbox_advertises_no_host_tools_even_when_supplied(self):
        fake = {"text":"fixture answer","tool_calls":[],"usage":{}}
        with (
            patch("workbench.native_agent.stream_provider_turn",return_value=fake) as provider,
            patch("workbench.native_agent.mcp_hub.list_hub_tools") as hub,
            patch("workbench.native_agent.cua.driver_bin") as cua_bin,
        ):
            r=native_agent.run_native_agent_stage(
                {"id":"fixture","flow":"research","_mcp_has_hub_tools":True},"fixture",False,lambda:True,
                provider_cfg={"model":"fixture"},effective_mode="sandbox",work_dir=self.root,
                store_root=str(self.root/"data"),use_cua=True,
                finalize=lambda txt,last:{"output":txt})
            self.assertEqual(r["output"],"fixture answer")
            self.assertIsNone(provider.call_args.kwargs["tools"])
            hub.assert_not_called()
            cua_bin.assert_not_called()

if __name__ == "__main__":
    unittest.main()
