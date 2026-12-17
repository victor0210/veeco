"""Rehearse against the real goal, dispatch and artifact APIs in isolated stores."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import artifacts, goal_journey as journey, goals_plans as gp
from workbench.store import Problem, Store, uid


class RehearsalTest(unittest.TestCase):
    def setUp(self):
        directory=tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env=patch.dict(os.environ,{"APLIOT_AGENT_MODE":"local","APLIOT_ARTIFACTS_DIR":""})
        env.start()
        self.addCleanup(env.stop)
        self.store=Store(directory.name)
        with self.store.tx() as db:
            self.g=gp.launch_goal(db,dict(title="Pilot",line="personal",canvas=True,mode="planning",
                phases=[dict(id="a",title="Collect"),dict(id="b",title="Review")],
                milestones=[
                    dict(id="collect",title="Collect",phase_id="a",owner_type="agent",
                         playbook=dict(output="batch",stop="reject duplicate")),
                    dict(id="clean",title="Check",phase_id="b",deps=["collect"]),
                    dict(id="sign",title="Approve",phase_id="b",deps=["clean"],risk="external")]))["goal"]

    def ctx(self,**kw):
        with self.store.read() as db:
            data=dict(id=self.g["id"],revision=self.g["revision"],confirmed=True,request_id=uid())
            return journey.prepare(db,self.store.root,{**data,**kw})

    def save(self,ctx,report):
        with self.store.tx() as db:
            journey.record(db,ctx,report)
            return gp.get_goal_detail(db,self.g["id"])["journey"]["runs"]

    def snapshot(self):
        with self.store.read() as db:
            return [[tuple(r) for r in db.execute("SELECT * FROM "+t)]
                    for t in ("goal_specs","goals","candidates","tasks","goal_repeats","goal_runs","task_artifacts")]

    def sample(self):
        with self.store.tx() as db:
            self.g=gp.goal_action(db,dict(id=self.g["id"],revision=self.g["revision"],action="finalize"))["goal"]
            tid=self.g["tasks"][0]["id"]
            db.execute("UPDATE tasks SET status='done' WHERE id=?",(tid,))
            self.path=artifacts.task_workspace(self.store.root,"personal",tid)/"fixture.csv"
            self.path.write_text("key,contact,pass,consent,sent\na,a@sample.invalid,1,0,1\nb,b@sample.invalid,1,0,0\nc,B@sample.invalid,1,0,0\nd,,1,0,0\ne,e@sample.invalid,0,0,0\n")
            artifacts.scan_and_sync_artifacts(db,self.store.root,"personal",tid)
            self.source=dict(artifact=journey.detail(db,self.g["id"])["files"][0]["id"],identity="key",
                             contact="contact",eligible="pass",eligible_yes="1",approved="consent",approved_yes="1",minimum=40)

    def test_branch_replay_has_no_dispatch_and_never_approves(self):
        before=self.snapshot()
        ctx=self.ctx(phase="b",simulate=True)
        report=journey.exercise(ctx)
        self.assertEqual(["clean","sign"],[c["id"] for c in report["checks"]])
        self.assertEqual(["collect"],report["checks"][0]["upstream"])
        self.assertTrue(report["checks"][1]["manual"])
        self.assertEqual("unchecked",report["status"])
        self.save(ctx,report)
        self.assertEqual(1,len(self.save(ctx,report)))
        self.assertEqual(before,self.snapshot())
        self.assertTrue(self.ctx(request_id=ctx["request"])["replay"])
        with self.assertRaises(Problem):
            self.ctx(confirmed=False)
        with self.assertRaises(Problem):
            self.ctx(phase="other")

    def test_failure_blocks_successors_and_invalidates_on_edit(self):
        ctx=self.ctx()
        ctx["engine"]={"cli_routing_spec":{}}
        result=json.dumps({"steps":[dict(id=n["id"],result="revise" if i==0 else "ok",
            input="mock",output="row",check="check") for i,n in enumerate(ctx["tasks"])]})
        with patch.dict(os.environ,{"APLIOT_AGENT_MODE":"auto"}),patch.object(gp,"_goal_model_text",return_value=result):
            report=journey.exercise(ctx)
        self.assertEqual(["revise","held","held"],[x["result"] for x in report["checks"]])
        self.save(ctx,report)
        with self.store.tx() as db:
            gp.update_goal_node(db,dict(goal_id=self.g['id'],node_id='collect',title='Revised'))
            self.assertFalse(journey.detail(db,self.g["id"])["runs"][0]["current"])
        with self.assertRaises(Problem):
            self.save(ctx,report)

    def test_real_indexed_table_no_production_mutation_or_raw_records(self):
        self.sample()
        before=self.snapshot()
        ctx=self.ctx(source=self.source)
        report=journey.exercise(ctx)
        self.assertEqual("review",report["status"])
        measured=report["measure"]
        self.assertEqual((5,4,1,0),tuple(measured[k] for k in ("total","contacts","usable","approved")))
        self.assertEqual(2,measured["rejected"]["duplicate"])
        runs=self.save(ctx,report)
        self.assertNotIn("@sample",json.dumps(runs))
        self.assertEqual(before,self.snapshot())
        with self.assertRaises(Problem):
            self.ctx(phase="b",source=self.source)
        with self.assertRaises(Problem):
            self.ctx(source={**self.source,"artifact":uid()})
        self.path.unlink()
        self.path.symlink_to("absent")
        with self.assertRaises(Problem):
            journey.exercise(ctx)

    def test_reject_wrong_line_and_changed_artifact(self):
        self.sample()
        ctx=self.ctx(source=self.source)
        report=journey.exercise(ctx)
        self.path.write_text("key,contact,pass,consent\nu,u,1,1\n")
        with self.store.tx() as db:
            db.execute("UPDATE task_artifacts SET sha256='different'")
        with self.assertRaises(Problem):
            self.save(ctx,report)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('other','Isolated')")
            db.execute("UPDATE task_artifacts SET line='other'")
        with self.assertRaises(Problem):
            self.ctx(source=self.source)

    def test_out_of_band_file_replacement_invalidates_original_check(self):
        self.sample()
        ctx=self.ctx(source=self.source)
        report=journey.exercise(ctx)
        self.assertTrue(self.save(ctx,report)[0]["current"])
        self.path.write_text("key,contact,pass,consent\nu,u,1,1\n")
        with self.store.read() as db:
            self.assertFalse(journey.detail(db,self.g['id'])['runs'][0]['current'])
        with self.assertRaises(Problem):
            journey.exercise(ctx)
        with self.assertRaises(Problem):
            self.save(ctx,report)

    def test_legacy_phase_matches_tree(self):
        with self.store.tx() as db:
            self.g=gp.launch_goal(db,dict(title="Legacy",line="personal",mode="planning",
                milestones=[dict(id="legacy",title="Review",owner_type="me")]))["goal"]
        ctx=self.ctx(phase=self.g["nodes"][0]["phase_id"])
        self.assertEqual(["legacy"],[m["id"] for m in ctx["tasks"]])

    def test_regular_legacy_draft_cannot_queue_external_agent(self):
        with self.store.tx() as db:
            g=gp.launch_goal(db,dict(title="Manual review",line="personal",mode="planning",
                milestones=[dict(id="a",title="Prepare",owner_type="agent"),
                            dict(id="b",title="Send",owner_type="agent",risk="external",deps=["a"])]))["goal"]
            with self.assertRaises(Problem):
                gp.goal_action(db,dict(id=g['id'],action="finalize",revision=g['revision']))
            self.assertEqual([],gp.get_goal_detail(db,g['id'])['tasks'])

    def test_mapping_proposal_contains_no_rows_or_dispatch(self):
        self.sample()
        before=self.snapshot()
        ctx=self.ctx(source=self.source,simulate=True)
        ctx["engine"]={"test": True}
        with patch.object(gp,"_goal_model_text",return_value=json.dumps(self.source)) as call:
            preview=journey.propose_columns(ctx)
            call.assert_not_called()
            with self.assertRaises(Problem):
                journey.propose_columns(ctx,["different"])
            call.assert_not_called()
            reply=journey.propose_columns(ctx,preview["preview"])
        self.assertEqual("key",reply["mapping"]["identity"])
        self.assertNotIn("@sample",call.call_args.args[-1])
        self.assertEqual(before,self.snapshot())

    def test_prior_sent_lookup_is_scoped_and_excludes_earlier_contacts(self):
        self.sample()
        prior=self.g["id"]
        ctx=self.ctx(source=dict(self.source,contacted="sent",contacted_yes="1"))
        self.save(ctx,journey.exercise(ctx))
        self.set_second_run(prior)
        isolated=self.ctx(source=self.source)
        self.assertEqual(0,journey.exercise(isolated)["measure"]["prior_batches"])
        with self.store.tx() as db:
            db.execute("INSERT INTO goal_runs(root,child,slot,scheduled) VALUES(?,?,?,?)",(prior,self.g["id"],"next",2))
        linked=journey.exercise(self.ctx(source=self.source))
        self.assertEqual(1,linked["measure"]["prior_batches"])
        self.assertEqual(1,linked["measure"]["rejected"]["prior"])
        self.assertEqual(0,linked["measure"]["usable"])

    def set_second_run(self,prior):
        with self.store.tx() as db:
            db.execute("INSERT INTO goal_runs(root,child,slot,scheduled) VALUES(?,?,?,?)",(prior,prior,"initial",1))
            g=gp.launch_goal(db,dict(title="Next",line="personal",canvas=True,mode="planning",
                milestones=[dict(id="next",title="Check",owner_type="agent")]))["goal"]
            self.g=gp.goal_action(db,dict(id=g["id"],revision=g["revision"],action="finalize"))["goal"]
            tid=self.g["tasks"][0]["id"]
            db.execute("UPDATE tasks SET status='done' WHERE id=?",(tid,))
            path=artifacts.task_workspace(self.store.root,"personal",tid)/"new.csv"
            path.write_text("key,contact,pass,consent\nu,a@sample.invalid,1,1\n")
            artifacts.scan_and_sync_artifacts(db,self.store.root,"personal",tid)
            self.source["artifact"]=journey.detail(db,self.g["id"])["files"][0]["id"]

    def test_late_parallel_handoffs_invalidate_an_earlier_preview(self):
        self.sample()
        original=self.g
        src=dict(self.source,contacted="sent",contacted_yes="1")
        self.set_second_run(original["id"])
        current=self.g
        with self.store.tx() as db:
            db.execute("INSERT INTO goal_runs(root,child,slot,scheduled) VALUES(?,?,?,?)",
                       (original["id"],current["id"],"next",2))
        ctx=self.ctx(source=self.source)
        self.assertTrue(self.save(ctx,journey.exercise(ctx))[0]["current"])
        self.g=original
        ctx=self.ctx(source=src)
        self.save(ctx,journey.exercise(ctx))
        with self.store.tx() as db:
            tid=original["tasks"][0]["id"]
            path=artifacts.task_workspace(self.store.root,"personal",tid)/"second.csv"
            path.write_text("key,contact,pass,consent,sent\nz,z@demo.invalid,1,1,1\n")
            artifacts.scan_and_sync_artifacts(db,self.store.root,"personal",tid)
            aid=next(f["id"] for f in journey.detail(db,original["id"])["files"] if f["name"]=="second.csv")
        for _ in range(13):
            ctx=self.ctx(source=dict(src,artifact=aid))
            self.save(ctx,journey.exercise(ctx))
        self.g=current
        with self.store.read() as db:
            self.assertFalse(journey.detail(db,current["id"])["runs"][0]["current"])
        measured=journey.exercise(self.ctx(source=self.source))["measure"]
        self.assertEqual((2,0),(measured["prior_batches"],measured["usable"]))

    def test_trial_prompt_distinguishes_real_links_from_replaced_inputs(self):
        ctx=self.ctx(phase="b")
        ctx["engine"]={"cli_routing_spec":{}}
        with patch.dict(os.environ,{"APLIOT_AGENT_MODE":"auto"}),patch.object(gp,"_goal_model_text",return_value="") as send:
            journey.exercise(ctx)
        clean,sign=json.loads(send.call_args.args[-1])["tasks"]
        self.assertEqual(["collect"],clean["fixture_ids"])
        self.assertEqual(["clean"],sign["deps"])
        self.assertEqual([],sign["fixture_ids"])
        self.assertTrue(sign["manual_gate"])
        self.assertEqual("pending",sign["recorded_status"])

    def test_overlap_policy_and_action_identity_are_independent(self):
        src=dict(identity="id",contact="ref",eligible="ok",eligible_yes="1",minimum=0)
        raw=b"id,ref,ok,op\na,x,1,k\na,y,1,l\nb,z,1,u\n"
        def check(policy,**extra):
            return journey._table(raw,"data.csv",dict(src,repeat_policy=policy,**extra))[0]
        undecided=check("undecided")
        self.assertEqual(undecided["pending"],{"duplicate":2})
        self.assertEqual(undecided["usable"],1)
        self.assertEqual(check("once")["usable"],2)
        actions=check("per_action",action_id="op")
        self.assertEqual((actions["usable"],actions["subjects"]),(3,2))
        self.assertIsNone(actions["approved"])
        with self.assertRaises(Problem):
            check("per_action")
        with self.assertRaises(Problem):
            journey._rule(dict(src,repeat_policy="invalid"))
        raw+=b"b,z,1,u\n"
        replay=check("per_action",action_id="op")
        self.assertEqual((replay["usable"],replay["rejected"]["replay"]),(3,1))
        self.assertEqual(replay["total"],replay["usable"]+sum(replay["rejected"].values()))

    def test_known_exclusions_and_completed_actions_win_over_repeat_policy(self):
        src=dict(identity="id",contact="ref",eligible="ok",eligible_yes="1",action_id="op",
                 minimum=0,repeat_policy="per_action",excluded="omit",excluded_yes="1",
                 contacted="done",contacted_yes="1",outcome="result",outcome_yes="1")
        header=b"id,ref,ok,op,omit,done,result\n"
        prior=header+b"a,x,1,u,0,1,1\n"
        measured,history=journey._table(prior,"data.csv",src)
        self.assertEqual((measured["usable"],measured["recorded_outcomes"]),(0,1))
        raw=header+b"a,x,1,u,0,0,0\na,x,1,v,0,0,0\nb,y,1,k,1,0,0\nb,z,1,l,0,0,0\n"
        checked,_=journey._table(raw,"data.csv",src,history)
        self.assertEqual(checked["rejected"],{"replay":1,"excluded":2})
        self.assertEqual(checked["usable"],1)
        self.assertEqual(checked["relations"]["prior"],2)
        unknown=journey._table(prior,"data.csv",dict(src,action_id="",repeat_policy="once"))[1]
        self.assertEqual(journey._table(raw,"data.csv",src,unknown)[0]["pending"],{"unverified_action":2})

    def test_shared_paths_do_not_prove_identity(self):
        rule=dict(identity="id",contact="ref",eligible="ok",eligible_yes="1",action_id="op",
                  repeat_policy="per_action",minimum=0)
        raw=b"id,ref,ok,op\na,x,1,u\nb,X,1,v\nc,y,1,w\nd,q,1,w\ne,i,1,\n"
        result,_=journey._table(raw,"data.csv",rule)
        self.assertEqual(result["pending"],{"shared":2,"conflict":2,"unverified_action":1})
        self.assertEqual((result["usable"],result["status"]),(0,"review"))

    def test_history_carries_exclusions_and_ambiguous_bindings(self):
        rule=dict(identity="id",contact="ref",eligible="ok",eligible_yes="1",action_id="op",
                  excluded="omit",excluded_yes="1",contacted="finished",contacted_yes="1",
                  repeat_policy="per_action",minimum=0)
        header=b"id,ref,ok,op,omit,finished\n"
        previous=header+b"a,x,1,A,1,0\nb,y,1,B,0,1\n"
        _,tokens=journey._table(previous,"data.csv",rule)
        raw=header+b"a,z,1,C,0,0\nc,y,1,D,0,0\n"
        for mode in ("per_action","once"):
            table,_=journey._table(raw,"data.csv",dict(rule,repeat_policy=mode),tokens)
            self.assertEqual(table["usable"],0)
            self.assertEqual(table["rejected"]["excluded"],1)
            self.assertEqual(table["pending"],{"shared":1})

    def test_exclusion_column_alone_is_valid_history(self):
        self.sample()
        prior=self.g["id"]
        src=dict(self.source,excluded="sent",excluded_yes="1")
        ctx=self.ctx(source=src)
        self.save(ctx,journey.exercise(ctx))
        self.set_second_run(prior)
        with self.store.tx() as db:
            db.execute("INSERT INTO goal_runs(root,child,slot,scheduled) VALUES(?,?,?,?)",(prior,self.g["id"],"next",2))
        result=journey.exercise(self.ctx(source=self.source))["measure"]
        self.assertEqual((result["prior_batches"],result["usable"],result["rejected"]["excluded"]),(1,0,1))

    def test_unknown_input_holds_only_consumers(self):
        tasks=[dict(id="a",deps=[]),dict(id="b",deps=[]),dict(id="c",deps=["a"]),dict(id="d",deps=["b"])]
        checks=[dict(id=t["id"],unsafe=False) for t in tasks]
        samples={t["id"]:dict(input="I",output="O",check="C",result="ok") for t in tasks}
        samples["a"]["result"]="unknown"
        self.assertEqual(journey.check_samples(tasks,checks,samples),"review")
        self.assertEqual([c["result"] for c in checks],["unknown","ok","held","ok"])

    def test_exercise_reports_progress_and_replay_safe(self):
        from workbench import goal_chat_progress
        lt=goal_chat_progress.LiveTurns()
        ctx=self.ctx()
        phases=[]
        trial_ctx={**ctx,"goal_detail":{"line":ctx["line"]},"goal_id":ctx["gid"],"request_id":ctx.get("request")}
        with lt.track("sess-1",trial_ctx,"w-1"):
            orig=trial_ctx.get("_progress")
            self.assertIsNotNone(orig)
            def spy(snap):
                phases.append(snap["phase"])
                orig(snap)
            trial_ctx["_progress"]=spy
            journey.exercise(trial_ctx)
        self.assertIn("prepare",phases)
        self.assertIn("verify",phases)
        # Idempotent replay dict omits "request"; must not raise KeyError.
        replay={"replay":True,"gid":ctx["gid"],"line":ctx["line"]}
        replay_ctx={**replay,"goal_detail":{"line":replay["line"]},"goal_id":replay["gid"],"request_id":replay.get("request")}
        with lt.track("sess-1",replay_ctx,"w-2"):
            self.assertEqual(journey.exercise(replay_ctx),{})

    def test_stage_batched_simulation_streams_live_node_results_and_preserves_partial(self):
        import json as _json
        from unittest.mock import patch
        from workbench import goal_chat_progress, goals_plans as gp

        tasks = [
            {"id": f"M{i}", "phase_id": "p1" if i <= 3 else "p2", "title": f"Task {i}", "deps": [] if i == 1 else [f"M{i-1}"]}
            for i in range(1, 8)
        ]
        checks = [{"id": t["id"], "phase": t["phase_id"], "title": t["title"], "upstream": [], "manual": False, "unsafe": False} for t in tasks]
        snaps = []
        seen_payloads = []

        def fake_model(_ctx, _sys, usr):
            obj = _json.loads(usr)
            seen_payloads.append(obj)
            steps = [
                {"id": t["id"], "input": "in", "output": f"out_{t['id']}", "check": "ok_chk", "result": "revise" if t["id"] == "M5" else "ok"}
                for t in obj["tasks"]
                if t["id"] != "M7"  # simulate 1 missing ID in stage 2 without wiping stage 1 or M4..M6!
            ]
            return _json.dumps({"steps": steps, "advice": "Fix M5"})

        with patch.dict("os.environ", {"APLIOT_AGENT_MODE": "auto"}):
            with patch.object(gp, "_goal_model_text", side_effect=fake_model):
                lt = goal_chat_progress.LiveTurns()
                pctx = {"goal_detail": {"line": "personal"}, "goal_id": "g1", "request_id": "r1"}
                with lt.track("s1", pctx, "w1"):
                    orig = pctx["_progress"]
                    pctx["_progress"] = lambda s: (snaps.append(dict(s)), orig(s))
                    out = journey._simulation({"_progress": pctx["_progress"]}, tasks, checks, None)

        self.assertEqual(len(seen_payloads), 2)
        self.assertIn("upstream_simulated_outputs", seen_payloads[1])
        self.assertEqual(seen_payloads[1]["upstream_simulated_outputs"]["M3"], "out_M3")
        self.assertIn("M1", out["examples"])
        self.assertIn("M5", out["examples"])
        self.assertTrue(any(s.get("active_phase") == "p1" and "M1" in (s.get("active_nodes") or []) for s in snaps))
        self.assertTrue(any((s.get("node_results") or {}).get("M1") == "ok" for s in snaps))
        self.assertTrue(any((s.get("node_results") or {}).get("M5") == "revise" for s in snaps))
