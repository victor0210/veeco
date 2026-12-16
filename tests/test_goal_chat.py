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
