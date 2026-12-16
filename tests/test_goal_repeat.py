"""Exercise the real schedule tick, draft activation and stop conditions in a temporary store."""
import os
import tempfile
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

from workbench import goals_plans as gp, schedules
from workbench.store import Problem, Store


class GoalRepeatTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env=patch.dict(os.environ,{"APLIOT_AGENT_MODE":"local"})
        env.start()
        self.addCleanup(env.stop)
        self.store=Store(folder.name)
        self.zone="America/New_York"
        self.base=int(datetime(2027,3,5,8,tzinfo=ZoneInfo(self.zone)).timestamp())
        clock=patch("workbench.goal_repeat.now",return_value=self.base)
        clock.start()
        self.addCleanup(clock.stop)
        self.payload=dict(action="repeat",operation="enable",confirmed=True,timezone=self.zone,weekday=1,
                          time_of_day="09:00",instructions="Read the last seven days, avoid duplicates")
        with self.store.tx() as db:
            data=dict(title="Weekly pilot",line="personal",mode="planning",canvas=True,
                      boundaries=["Never send without approval"],criteria=["Verify"],
                      milestones=[dict(id="a",title="Measure",owner_type="me",phase_id="p",
                                       progress_plan=dict(mode="count",label="Qualified",unit="contacts")),
                                  dict(id="b",title="Send",risk="external",phase_id="p",deps=["a"])])
            self.gid=gp.launch_goal(db,data)["id"]

    def read(self,gid=None):
        with self.store.read() as db:
            return gp.get_goal_detail(db,gid or self.gid)

    def act(self,action="repeat",gid=None,**data):
        gid=gid or self.gid
        with self.store.tx() as db:
            g=gp.get_goal_detail(db,gid)
            return gp.goal_action(db,dict({"action":action,"id":gid,"revision":g["revision"]},**data))["goal"]

    def test_explicit_authorization_full_run_isolation_dst_and_cumulative_cap(self):
        with self.assertRaises(Problem):
            self.act(**dict(self.payload,confirmed=False))
        self.assertIsNone(self.read()['repeat'])
        self.assertEqual('armed',self.act(**self.payload,counter='a',limit=5)['repeat']['status'])
        self.assertEqual(0,schedules.tick_due(self.store,self.base+10*86400))
        activated=self.act('finalize')
        first=activated['repeat']['next_at']
        self.act('report_progress',node_id='a',value=2)
        self.act('report_progress',node_id='a',value=3)
        self.assertEqual(3,self.read()['repeat']['amount'])
        self.assertEqual(1,schedules.tick_due(self.store,first))
        self.assertEqual(0,schedules.tick_due(self.store,first))
        rule=self.read()['repeat']
        self.assertEqual(167*3600,rule['next_at']-first)
        self.assertEqual(2,rule['total'])
        child=self.read(rule['runs'][0]['child'])
        self.assertNotEqual(self.gid,child['id'])
        self.assertFalse(child['tasks'])
        self.assertEqual('active',child['status'])
        self.assertEqual(['a'],child['nodes'][1]['deps'])
        self.assertIn('last seven days',child['brief'])
        self.assertEqual('me',child['nodes'][1]['owner_type'])
        self.assertNotIn('progress_report',child['nodes'][0])
        self.assertEqual(self.gid,child['repeat']['root'])
        with self.assertRaises(Problem):
            self.act(**self.payload,gid=child['id'])
        self.act('report_progress',gid=child['id'],node_id='a',value=2)
        self.assertEqual('limit',self.read()['repeat']['reason'])
        self.assertEqual(0,schedules.tick_due(self.store,rule['next_at']))
        self.assertEqual('active',self.read()['status'])

    def test_deadline_missed_windows_and_paused_rule(self):
        self.act(**self.payload,until="2027-04-01T00:00")
        first=self.act('finalize')['repeat']['next_at']
        self.act(operation="pause")
        self.assertEqual(0,schedules.tick_due(self.store,first))
        self.act(operation="resume")
        self.assertEqual(1,schedules.tick_due(self.store,first+15*86400))
        self.assertEqual("2027-03-22",self.read()['repeat']['runs'][0]['slot'])
        self.assertEqual(0,schedules.tick_due(self.store,first+40*86400))
        self.assertEqual('deadline',self.read()['repeat']['reason'])

    def test_failed_slot_no_orphan_and_no_nested_repeat(self):
        self.act(**self.payload)
        first=self.act('finalize')['repeat']['next_at']
        with patch.object(gp,"goal_action",side_effect=RuntimeError('stop')):
            self.assertEqual(0,schedules.tick_due(self.store,first))
        with self.store.read() as db:
            self.assertEqual(1,db.execute("SELECT count(*) FROM goals").fetchone()[0])
        self.assertEqual(1,self.read()['repeat']['total'])
        self.assertEqual('paused',self.read()['repeat']['status'])
        self.act(operation="stop")
        self.assertEqual(0,schedules.tick_due(self.store,first+20*86400))

    def test_agent_runs_fresh_each_week(self):
        with self.store.tx() as db:
            g=gp.launch_goal(db,dict(line='personal',title='Research',mode='planning',canvas=True,
                milestones=[dict(id="collect",title="Read current inputs",owner_type="agent")]))["goal"]
        self.act(**self.payload,gid=g["id"])
        initial=self.act("finalize",gid=g["id"])
        self.assertEqual(1,len(initial["tasks"]))
        self.assertEqual(1,schedules.tick_due(self.store,initial["repeat"]["next_at"]))
        other=self.read(self.read(g["id"])["repeat"]["runs"][0]["child"])
        self.assertEqual(1,len(other["tasks"]))
        self.assertNotEqual(initial["tasks"][0]["id"],other["tasks"][0]["id"])
        self.assertEqual("queued",other["tasks"][0]["status"])

    def test_draft_change_requires_new_confirmation(self):
        self.act(**self.payload)
        with self.store.tx() as db:
            gp.update_goal_node(db,dict(goal_id=self.gid,node_id="a",title="Different task"))
        with self.assertRaises(Problem):
            self.act('finalize')
        self.assertEqual('planning',self.read()['status'])

    def test_counter_already_reported_before_enabling(self):
        self.act("finalize")
        self.act("report_progress",node_id="a",value=5)
        self.assertEqual("limit",self.act(**self.payload,counter="a",limit=5)["repeat"]["reason"])
        self.assertEqual(0,schedules.tick_due(self.store,self.base+7*86400))

    def test_running_agent_report_stops_before_next_slot(self):
        from workbench import goal_progress, artifacts
        from workbench.store import claim
        with self.store.tx() as db:
            gid=gp.launch_goal(db,dict(line="personal",title="Live counter",mode="planning",canvas=True,
                milestones=[dict(id="a",title="Check",owner_type="agent",flow="research",
                                  progress_plan=dict(mode="count",label="Verified"))]))["id"]
        self.act(gid=gid,**self.payload,counter="a",limit=4)
        first=self.act("finalize",gid=gid)["repeat"]["next_at"]
        with self.store.tx() as db:
            job=claim(db,{"codex","antigravity","local","claude"})
            contract=goal_progress.worker_contract(db,job)
            path=artifacts.task_workspace(self.store.root,"personal",job["id"])/contract["file"]
            path.write_text('{"value":4}')
        self.assertEqual(0,schedules.tick_due(self.store,first))
        self.assertEqual("limit",self.read(gid)["repeat"]["reason"])

    def test_reconfirm_before_first_cycle_can_change_counter_and_limit(self):
        self.act(**self.payload)
        self.act(**self.payload,counter="a",limit=10)
        self.act(operation="stop")
        with self.store.tx() as db:
            current=gp.get_goal_detail(db,self.gid)
            gp.update_goal_node(db,dict(goal_id=self.gid,node_id="a",revision=current["revision"],
                progress_plan=dict(mode="count",label="New metric",unit="items")))
        saved=self.act(**self.payload,counter="a",limit=12)
        self.assertEqual("New metric",saved["repeat"]["rule"]["plan"]["label"])
        self.assertEqual("active",self.act("finalize")["repeat"]["status"])

    def test_old_run_table_is_migrated(self):
        with self.store.tx() as db:
            db.execute("ALTER TABLE goal_runs DROP COLUMN note")
            gp.ensure_schema_columns(db)
            self.assertIn('note',[r[1] for r in db.execute("pragma table_info(goal_runs)")])

    def test_removed_counter_does_not_silently_remove_stop_condition(self):
        first=self.act(**self.payload,counter="a",limit=10)
        with self.store.tx() as db:
            gp.update_goal_node(db,dict(goal_id=self.gid,node_id="a",revision=first["revision"],
                                         progress_plan=dict(mode="auto")))
        with self.assertRaises(Problem):
            self.act(**self.payload)
        self.assertEqual(10,self.read()["repeat"]["rule"]["limit"])
        self.act(**self.payload,clear_limit=True)
        self.assertNotIn("limit",self.read()["repeat"]["rule"])

    def test_legacy_first_round_must_not_start_external_risk_as_agent(self):
        with self.store.tx() as db:
            gid=gp.launch_goal(db,dict(line="personal",title="Manual review",mode="planning",scope="org",
                milestones=[dict(id="a",title="Contact",owner_type="agent",risk="external")]))["id"]
        with self.assertRaises(Problem):
            self.act(**self.payload,gid=gid)
        self.assertIsNone(self.read(gid)["repeat"])
        self.assertEqual([],self.read(gid)["tasks"])

    def test_legacy_optional_criterion_preserved_without_prior_evidence(self):
        with self.store.tx() as db:
            gid=gp.launch_goal(db,dict(line="personal",title="Review",mode="planning",scope="org",
                criteria=["Verify",dict(text="Optional",required=False,checked=False,
                                       status="passed",evidence="Old result")],
                milestones=[dict(id="a",title="Review",owner_type="me")]))["id"]
        self.act(**self.payload,gid=gid)
        first=self.act("finalize",gid=gid)["repeat"]["next_at"]
        self.assertEqual(1,schedules.tick_due(self.store,first))
        child=self.read(self.read(gid)["repeat"]["runs"][0]["child"])
        criterion=child["criteria"][1]
        self.assertFalse(criterion["required"])
        self.assertFalse(criterion["checked"])
        self.assertEqual("pending",criterion["status"])
        self.assertFalse(criterion["evidence"])
