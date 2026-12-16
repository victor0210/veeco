import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import goals_plans as gp
from workbench.store import Problem, Store


class ChatPlanTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env=patch.dict(os.environ,{"APLIOT_AGENT_MODE":"local"})
        env.start()
        self.addCleanup(env.stop)
        self.store=Store(tmp.name)
        with self.store.tx() as db:
            self.g=gp.launch_goal(db,dict(line="personal",canvas=True,mode="planning",title="First",milestones=[]))["goal"]

    def turn(self,result,**extra):
        data=dict(goal_id=self.g["id"],revision=self.g["revision"],text="继续核对",**extra)
        with self.store.read() as db:
            ctx=gp.read_goal_pm_chat_context(db,self.store.root,data)
        with self.store.tx() as db:
            self.g=gp.apply_goal_pm_chat_turn(db,data,result)["goal"]
            self.assertFalse(self.g["tasks"])
        return ctx

    def plan(self,name="Collect"):
        self.turn(dict(operation="replace_plan",reply="Updated",
             phases=[dict(id="p",title="Acquire"),dict(id="q",title="Review")],
             milestones=[dict(id="a",title=name,phase_id="p"),
                         dict(id="b",title="Clean",phase_id="p",deps=["a"]),
                         dict(id="c",title="Approve",phase_id="q",deps=["b"],owner_type="me")]))

    def test_saved_diagram_and_quote_survive_chat_and_reload(self):
        self.plan()
        original=self.g["chat_map"]
        version=original["version"]
        self.assertEqual(self.g["pm_feed"][-1]["diagram"],original)
        self.assertEqual(["b"],original["groups"][1]["tasks"][0]["deps"])
        ask=dict(operation="discuss",reply="Unchanged",diagram={"groups":[]})
        ctx=self.turn(ask,focus_id="p",focus_kind="group",focus_version=version)
        self.assertEqual(ctx["focus"],["a","b"])
        self.assertEqual(version,self.g["chat_map"]["version"])
        self.assertNotIn("diagram",self.g["pm_feed"][-1])
        self.assertEqual(self.g["pm_feed"][-2]["quote"]["title"],"Acquire")
        ctx=self.turn(ask,focus_id="b",focus_kind="task",focus_version=version)
        self.assertEqual(["b"],ctx["focus"])
        self.plan("Different")
        with self.store.read() as db:
            fresh=gp.get_goal_detail(db,self.g["id"])
        self.assertEqual(fresh["pm_feed"][-7]["diagram"],original)
        self.assertEqual(fresh["pm_feed"][-4]["quote"]["title"],"Clean")
        self.assertNotEqual(fresh["chat_map"]["version"],version)
        with self.assertRaises(Problem):
            self.turn(ask,focus_id="a",focus_kind="task",focus_version=version)

    def test_unknown_or_concurrently_changed_reference_fails_closed(self):
        self.plan()
        req=dict(goal_id=self.g["id"],text="change",focus_id="a",focus_kind="task",
                 revision=self.g["revision"],focus_version=self.g["chat_map"]["version"])
        with self.store.read() as db:
            for changes in [dict(focus_kind="invalid"),dict(focus_id="missing"),dict(revision=0)]:
                with self.assertRaises(Problem):
                    gp.read_goal_pm_chat_context(db,self.store.root,{**req,**changes})
        self.plan("Other")
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                gp.apply_goal_pm_chat_turn(db,req,dict(operation="discuss",reply="late"))


    def test_followup_includes_historical_scope_and_lost_response_replays(self):
        import json
        self.plan()
        request=dict(focus_id="b",focus_kind="task",request_id="one",
                     focus_version=self.g["chat_map"]["version"])
        old=self.g["revision"]
        self.turn(dict(operation="discuss",reply="Try deduplication"),**request)
        with self.store.read() as db:
            retry=dict(request,goal_id=self.g["id"],text="继续核对",revision=old)
            self.assertTrue(gp.read_goal_pm_chat_context(db,self.store.root,retry)["replay"])
            ctx=gp.read_goal_pm_chat_context(db,self.store.root,dict(goal_id=self.g["id"],text="Use that"))
        ctx["cli_routing_spec"]={"agent":"codex"}
        with patch.dict(os.environ,{"APLIOT_AGENT_MODE":"auto"}),patch.object(gp,"_goal_model_text",return_value='{"operation":"discuss","reply":"OK"}') as send:
            gp.compute_goal_pm_chat_turn(ctx)
        payload=json.loads(send.call_args.args[-1])
        self.assertEqual("b",payload["近期讨论"][-2]["quote"]["id"])
        self.assertIsNone(payload["本轮显式引用"])

    def test_choices_cannot_launch_or_override_authorization(self):
        self.plan()
        before=self.g
        questions=[{"question":"Initial batch?", "options":["20","50"],"reason":"Check quality first"}]
        injected=dict(operation="replace_plan", milestones=[dict(id="send",title="Send")],
                      criteria=["overwrite"],repeat_plan=dict(weekday=1),reply="Choose",decisions=questions)
        self.turn(injected,action="clarify_plan",request_id="clarify")
        self.assertEqual(before["milestones"],self.g["milestones"])
        self.assertFalse(self.g.get("repeat_hint"))
        entry=self.g["pm_feed"][-1]
        self.assertEqual(entry["decisions"],questions)
        answer=dict(action="answer_plan",message_id=entry["id"],request_id="submit",selections=[1])
        for invalid in ([-1],[2],[False],[],[{"custom":"   "}]):
            with self.assertRaises(Problem):
                self.turn(injected,**dict(answer,selections=invalid))
        with self.assertRaises(Problem):
            self.turn(injected,**dict(answer,message_id="fake"))
        with self.assertRaises(Problem):
            self.turn(injected,**answer)
        changed=dict(injected,milestones=[dict(m,owner_type="agent",risk="low") for m in self.g["milestones"]])
        with self.assertRaises(Problem):
            self.turn(changed,**answer)
        edited=dict(injected,decisions=[],milestones=[dict(m,body="Batch of 50") for m in self.g["milestones"]])
        ctx=self.turn(edited,**answer)
        self.assertEqual("Initial batch? · 50",ctx["text"])
        self.assertEqual("Initial batch? · 50",self.g["pm_feed"][-2]["body"])
        self.assertFalse(any(e.get("decisions") for e in self.g["pm_feed"]))
        self.assertEqual(before["criteria"],self.g["criteria"])
        self.assertFalse(self.g.get("repeat_hint"))
        self.assertEqual("planning",self.g["status"])
        self.assertEqual(self.g["milestones"][0]["body"],"Batch of 50")
        self.assertTrue(self.turn(edited,**answer)["replay"])
        with self.assertRaises(Problem):
            self.turn(edited,**dict(answer,request_id="again"))

    def test_choices_stale_after_concurrent_turn_and_cannot_edit_live_plan(self):
        self.plan()
        turn=dict(operation="discuss",reply="Select",decisions=[dict(question="Scope?",options=["A","B"])])
        self.turn(turn)
        q=dict(goal_id=self.g['id'],message_id=self.g['pm_feed'][-1]['id'],request_id='late',
               action='answer_plan',selections=[{"custom":"Choice C"}],revision=self.g['revision'])
        with self.store.read() as db:
            self.assertEqual(gp.read_goal_pm_chat_context(db,self.store.root,q)["text"],"Scope? · Choice C")
        self.turn(turn)
        with self.store.tx() as db:
            with self.assertRaises(Problem):
                gp.apply_goal_pm_chat_turn(db,q,turn)
            with self.assertRaises(Problem):
                gp.read_goal_pm_chat_context(db,self.store.root,{**q,"revision":self.g["revision"]})
            db.execute("UPDATE goal_specs SET status='active' WHERE goal=?",(self.g["id"],))
            with self.assertRaises(Problem):
                gp.apply_goal_pm_chat_turn(db,{**q,"revision":self.g["revision"],"action":"clarify_plan"},turn)
            self.assertEqual(0,db.execute("SELECT count(*) FROM tasks").fetchone()[0])

    def test_planning_choices_cannot_change_external_destination(self):
        with self.store.tx() as db:
            self.g=gp.launch_goal(db,dict(line="personal",mode="planning",scope="org",title="Old",
                milestones=[dict(id="a",title="Review",owner_type="external",owner_label="Group A",
                    owner_capability="primary",phase_id="p",risk="external")]))["goal"]
        self.turn(dict(operation="discuss",reply="Pick",decisions=[dict(question="Count",options=["10","20"])]))
        answer=dict(action="answer_plan",message_id=self.g["pm_feed"][-1]["id"],selections=[0],request_id="ext")
        for change in (dict(owner_label="Group B"),dict(owner_capability="secondary")):
            replacement=dict(self.g["milestones"][0],**change)
            with self.assertRaises(Problem):
                self.turn(dict(operation="replace_plan",milestones=[replacement]),**answer)
        self.turn(dict(operation="replace_plan",milestones=[dict(id="a",title="Review",body="10",
                     phase_id="p",owner_type="external")]),**answer)
        self.assertEqual(self.g["milestones"][0]["owner_capability"],"primary")

    def test_display_captions_do_not_rename_or_rewire_tasks(self):
        self.turn(dict(operation="replace_plan",reply="Ready",
            phases=[dict(id="p",title="Long phase",short_title="Phase")],
            milestones=[dict(id="a",phase_id="p",title="Original task",short_title="Check"),
                        dict(id="b",phase_id="p",title="Review draft",short_title="Review",deps=["a"])]))
        self.assertEqual(["Original task","Check"],self.g["chat_labels"]["tasks:a"])
        self.assertEqual("Original task",self.g["nodes"][0]["title"])
        self.assertEqual(["a"],self.g["nodes"][1]["deps"])
        ctx=self.turn(dict(operation="discuss",reply="OK"),focus_id="a",focus_kind="task",
                      focus_version=self.g["chat_map"]["version"])
        self.assertEqual("Original task",ctx["quote"]["title"])

    def test_partial_choice_keeps_phase_and_does_not_assume_a_default(self):
        self.plan()
        options = dict(question="Which format?", options=["A","B"], reason="Different handoff",
                       when="Before handoff", explicit=True)
        self.turn(dict(operation="discuss", reply="Which?", decisions=[
            dict(options, phase_id="p"), dict(options, phase_id="q"), dict(options, phase_id="missing")]))
        original = self.g["pm_feed"][-1]
        self.assertEqual([q["phase_id"] for q in original["decisions"]], ["p","q"])
        req = dict(action="answer_plan", request_id="partial", message_id=original["id"],
                   selections=[dict(custom="Text · A"),dict(defer=True)])
        revised = [dict(n,body="Text · A") if n["id"]=="a" else n for n in self.g["milestones"]]
        ctx = self.turn(dict(operation="replace_plan",reply="Updated",milestones=revised),**req)
        self.assertEqual(ctx["text"], "Which format? · Text · A")
        self.assertEqual(ctx["skipped_choices"][0]["phase_id"],"q")
        self.assertEqual(self.g["pm_feed"][-2]["answers"][0]["answer"], "Text · A")
        self.assertEqual(self.g["pm_feed"][-1]["changes"],["p"])
        self.assertEqual(self.g["pm_feed"][-1]["decisions"],[dict(options,phase_id="q")])
        self.assertTrue(self.turn({},**req)["replay"])
        with self.assertRaises(Problem):
            self.turn({},**dict(req,request_id="stale"))
        self.turn(dict(operation="discuss",reply="A clarification"))
        self.assertEqual(self.g["pm_feed"][-1]["decisions"], self.g["deferred"])
        self.assertEqual(self.g["status"],"planning")

    def test_defer_without_model_or_plan_mutation(self):
        self.plan()
        self.turn(dict(operation="discuss",reply="Pick",decisions=[
            dict(question="Owner?",phase_id="p",options=["A","B"])]))
        old=self.g
        payload=dict(action="answer_plan",request_id="skip",message_id=old["pm_feed"][-1]["id"],
                     selections=[dict(defer=True)],revision=old["revision"],goal_id=old["id"])
        with self.store.read() as db:
            ctx=gp.read_goal_pm_chat_context(db,self.store.root,payload)
        with patch.object(gp,"_compute_goal_pm_chat_turn",side_effect=AssertionError):
            result=gp.compute_goal_pm_chat_turn(ctx)
        with self.store.tx() as db:
            out=gp.apply_goal_pm_chat_turn(db,payload,result)
            self.assertFalse(out["mutated"])
            fresh=gp.get_goal_detail(db,old["id"])
            self.assertEqual(fresh["milestones"],old["milestones"])
            self.assertEqual(fresh["revision"],old["revision"]+1)
            self.assertEqual(fresh["deferred"][0]["phase_id"],"p")
            self.assertTrue(fresh["pm_feed"][-1]["decisions"])
            self.assertFalse(fresh["tasks"])
        self.g=fresh
        self.turn(dict(operation="replace_plan",milestones=old["milestones"],reply="Picked"),
                  action="answer_plan",request_id="resume",message_id=payload["message_id"],selections=[1])
        self.assertFalse(self.g.get("deferred"))

    def test_phase_deferral_survives_recheck_and_holds_only_that_branch(self):
        self.plan()
        self.turn(dict(operation="discuss", reply="Pick", decisions=[
            dict(question="Which format?",phase_id="q",options=["A","B"])]))
        self.turn({},action="answer_plan",message_id=self.g["pm_feed"][-1]["id"],
                  request_id="hold",selections=[dict(defer=True)])
        with self.assertRaises(Problem):
            self.turn(dict(operation="replace_plan",reply="Rename",milestones=[
                dict(n,phase_id="q2") if n["id"]=="c" else n for n in self.g["milestones"]]))
        with self.store.tx() as db:
            self.g=gp.update_goal_node(db,dict(goal_id=self.g["id"],node_id="a",
                                  revision=self.g["revision"],body="Updated"))["goal"]
        request=dict(action="review_changes",goal_id=self.g["id"],revision=self.g["revision"],request_id="review")
        with self.store.read() as db:
            ctx=gp.read_goal_pm_chat_context(db,self.store.root,request)
        result=gp.compute_goal_pm_chat_turn(ctx)
        with self.store.tx() as db:
            fresh=gp.apply_goal_pm_chat_turn(db,request,result)["goal"]
            self.assertEqual(fresh["pm_feed"][-1]["decisions"],fresh["deferred"])
            def action(g,act,**kw):
                return gp.goal_action(db,dict(id=g["id"],revision=g["revision"],action=act,**kw))["goal"]
            with self.assertRaisesRegex(Problem,"周期"):
                action(fresh,"repeat",operation="enable")
            started=action(fresh,"finalize")
            self.assertIn("q",started["canvas_holds"])
            self.assertNotIn("p",started["canvas_holds"])
            with self.assertRaises(Problem):
                action(started,"resume_phase",phase_id="q")
            resumed=action(started,"resume_phase",phase_id="q",reviewed_questions=["Which format?"])
            self.assertFalse(resumed.get("deferred"))
            self.assertFalse(resumed["canvas_holds"])
