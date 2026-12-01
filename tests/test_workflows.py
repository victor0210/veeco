import tempfile
import unittest

from workbench.agents import work_once
from workbench.server import mutate, snapshot
from workbench.store import Store, Problem, confirm, create_candidate, one


class PersonalWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        self.definition = dict(line="personal", name="客户问题跟进", instructions="整理本次问题。",
                               criteria="逐项注明来源", flow="brief", agent="auto",
                               reviewer="codex", request_id="first")

    def test_run_reuses_settings_and_requires_confirmation(self):
        with self.store.tx() as db:
            workflow = mutate(db,"/api/workflow/create",self.definition)["id"]
            self.assertEqual(workflow,mutate(db,"/api/workflow/create",self.definition)["id"])
            req = dict(id=workflow,version=1,request_id="run",title="本周问题",body="新的问题",
                       line="other",target="previous-target")
            cid = mutate(db,"/api/workflow/use",req)["id"]
            c = one(db,"SELECT * FROM candidates WHERE id=?",(cid,))
            self.assertEqual((c["status"],c["line"],c["target"]),("pending","personal",None))
            self.assertEqual(c["body"],"整理本次问题。\n\n本次材料\n新的问题")
            self.assertEqual(c["reviewer"],"codex")
            self.assertEqual(snapshot(db)["candidates"][0]["origin"],"客户问题跟进")
            self.assertIsNone(db.execute("SELECT 1 FROM tasks").fetchone())
            mutate(db,"/api/workflow/edit",{**self.definition,"id":workflow,"version":1,"criteria":"新标准"})
            self.assertEqual(mutate(db,"/api/workflow/use",req)["id"],cid)
            with self.assertRaises(Problem):
                mutate(db,"/api/workflow/use",{**req,"request_id":"new"})
            mutate(db,"/api/workflow/archive",dict(id=workflow,version=2))
            self.assertEqual(snapshot(db)["workflows"],[])
            self.assertEqual(one(db,"SELECT criteria FROM candidates")["criteria"],"逐项注明来源")
            confirm(db,[dict(id=cid,version=1)])
            self.assertEqual(one(db,"SELECT id FROM tasks")["id"],cid)

    def test_origin_must_be_completed_and_in_the_same_line(self):
        with self.store.tx() as db:
            tid=create_candidate(db,dict(line="personal",title="第一次",body="旧输入",flow="archive"))
            confirm(db,[dict(id=tid,version=1)])
            with self.assertRaises(Problem):
                mutate(db,"/api/workflow/create",{**self.definition,"origin":tid})
        for _ in range(2):
            self.assertTrue(work_once(self.store,{"local"}))
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('other','其他')")
            with self.assertRaises(Problem):
                mutate(db,"/api/workflow/create",{**self.definition,"origin":tid,"line":"other"})
            wid=mutate(db,"/api/workflow/create",{**self.definition,"origin":tid,"flow":"archive"})["id"]
            cid=mutate(db,"/api/workflow/use",dict(id=wid,version=1,request_id="2",title="第二次",body="新输入"))["id"]
            self.assertEqual(one(db,"SELECT body FROM candidates WHERE id=?",(cid,))["body"],"新输入")

    def test_v2_upgrade_preserves_data(self):
        with self.store.tx() as db:
            tid=create_candidate(db,dict(line="personal",title="旧候选"))
            db.execute("DROP TABLE workflows")
            db.execute("PRAGMA user_version=2")
        with Store(self.store.root).tx() as db:
            state=snapshot(db)
            self.assertEqual(state["workflows"],[])
            self.assertEqual(state["candidates"][0]["id"],tid)

    def test_direct_confirmation_is_atomic_and_retries_are_idempotent(self):
        import concurrent.futures
        with self.store.tx() as db:
            wid=mutate(db,"/api/workflow/create",self.definition)["id"]
        req=dict(id=wid,version=1,request_id="week-one",body="本周材料")
        def run():
            with self.store.tx() as db:
                return mutate(db,"/api/workflow/run",req)["id"]
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            attempts=[pool.submit(run) for _ in range(2)]
            ids={attempt.result() for attempt in attempts}
        self.assertEqual(len(ids),1)
        with self.store.tx() as db:
            self.assertEqual(one(db,"SELECT count(*) AS n FROM tasks")["n"],1)
            self.assertEqual(one(db,"SELECT count(*) AS n FROM events WHERE kind='confirmed'")["n"],1)
            self.assertEqual(one(db,"SELECT title FROM candidates")["title"],"客户问题跟进 · 第 1 次")
            cid=mutate(db,"/api/workflow/run",{**req,"request_id":"week-two","body":"不同材料"})["id"]
            second=one(db,"SELECT title,body,target FROM candidates WHERE id=?",(cid,))
            self.assertEqual(second["title"],"客户问题跟进 · 第 2 次")
            self.assertNotIn("本周材料",second["body"])
            self.assertIsNone(second["target"])

    def test_stale_settings_and_saved_draft_cannot_be_silently_confirmed(self):
        with self.store.tx() as db:
            wid=mutate(db,"/api/workflow/create",self.definition)["id"]
            req=dict(id=wid,version=1,request_id="draft",body="材料")
            cid=mutate(db,"/api/workflow/use",req)["id"]
            with self.assertRaises(Problem):
                mutate(db,"/api/workflow/run",req)
            mutate(db,"/api/workflow/edit",{**self.definition,"id":wid,"version":1,"criteria":"新条件"})
            with self.assertRaises(Problem):
                mutate(db,"/api/workflow/run",{**req,"request_id":"new-click"})
            self.assertEqual(one(db,"SELECT id,status FROM candidates"),{"id":cid,"status":"pending"})
            self.assertIsNone(db.execute("SELECT id FROM tasks").fetchone())

    def test_shared_agent_slot_obeys_cancel_and_releases(self):
        from unittest.mock import patch
        from workbench.agents import antigravity_slot
        with tempfile.TemporaryDirectory() as folder, patch("workbench.agents.tempfile.gettempdir",return_value=folder):
            with antigravity_slot(lambda:True):
                checks=iter([True,False])
                with patch("workbench.agents.time.sleep"),self.assertRaises(Problem):
                    with antigravity_slot(lambda:next(checks)):
                        self.fail("两个调用同时获得同一账号的运行位置")
            with antigravity_slot(lambda:True):
                pass

    def test_assignment_confirmation_and_draft_stay_distinct(self):
        from workbench.server import mutate
        with self.store.tx() as db:
            params=dict(line="personal",title="交办验收",body="本次材料",request_id="draft")
            pending=mutate(db,"/api/candidate",params)["id"]
            with self.assertRaises(Problem):
                mutate(db,"/api/candidate/run",params)
            self.assertEqual(one(db,"SELECT status FROM candidates WHERE id=?",(pending,))["status"],"pending")
            params.update(request_id="confirmed",prediction="一次通过")
            tid=mutate(db,"/api/candidate/run",params)["id"]
            self.assertEqual(mutate(db,"/api/candidate/run",params)["id"],tid)
            self.assertEqual(one(db,"SELECT count(*) AS n FROM tasks")["n"],1)
            self.assertEqual(one(db,"SELECT prediction FROM forecasts WHERE task=?",(tid,))["prediction"],"一次通过")
