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
