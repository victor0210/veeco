import tempfile
import unittest
from unittest.mock import patch
from workbench.grok import receive
from workbench.store import Store,Problem,create_candidate,confirm,claim,now,one,digest
from workbench.sources import accept_batch
from workbench.server import mutate
from workbench.notify import notify_once


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=Store(tmp.name)

    def test_remote_callback_is_one_step_only(self):
        with self.s.tx() as db:
            tid=create_candidate(db,dict(line="personal",title="调研",agent="grokbot",flow="brief"))
            confirm(db,[dict(id=tid,version=1)])
            job=claim(db,{"grokbot"},"personal")
            db.execute("UPDATE tasks SET status='remote' WHERE id=?",(tid,))
            db.execute("INSERT INTO callbacks VALUES(?,?,?,?)",(digest("one-time"),tid,job["lease"],now()+60))
            receive(db,"one-time",{"output":"结果","pass":True})
            self.assertEqual(one(db,"SELECT stage,status FROM tasks"),{"stage":1,"status":"queued"})
            with self.assertRaises(Problem):
                receive(db,"one-time",{"output":"尝试重复回执"})
            self.assertFalse(db.execute("SELECT 1 FROM deliveries").fetchone())

    def test_cursors_compare_and_swap(self):
        with self.s.tx() as db:
            sid=mutate(db,"/api/source",dict(line="personal",name="邮件",kind="imap",scope="INBOX"))["id"]
            src=one(db,"SELECT * FROM sources WHERE id=?",(sid,))
        self.assertTrue(accept_batch(self.s,src,[("1","消息","原文")],"cursor1"))
        self.assertFalse(accept_batch(self.s,src,[("2","消息二","原文")],"cursor2"))
        with self.s.tx() as db:
            self.assertEqual(one(db,"SELECT cursor FROM sources")["cursor"],"cursor1")

    def test_notification_is_opt_in(self):
        with patch.dict("os.environ",{"APLIOT_NOTIFY_FEISHU_CHAT":""}),patch("workbench.application.im.feishu.subprocess.run") as send:
            notify_once(self.s)
            send.assert_not_called()

    def test_project_test_failure_prevents_release(self):
        from workbench.projects import execute_project
        stage={"id":"1","phase":"测试与验收","criteria":"真实测试通过","lease":"x","previous":[{"output":"版本 A"}],"materials":[]}
        with patch("workbench.projects.call_target",return_value={"pass":False,"evidence":"项目测试失败"}),patch("workbench.agents.run_agent") as model:
            self.assertEqual(execute_project(stage,{},model,lambda:True),{"pass":False,"output":"项目测试失败"})
            model.assert_not_called()

    def test_unsupported_schema_fails_closed(self):
        with self.s.tx() as db:
            db.execute("PRAGMA user_version=99")
        with self.assertRaises(RuntimeError):
            Store(self.s.root)

    def test_experience_trial_promotes_retires_and_does_not_cross_lines(self):
        from workbench.learning import settle_tip,prompt_tip
        from workbench.store import event
        with self.s.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('b','第二组织线')")
            def confirmed(line="personal"):
                tid=create_candidate(db,dict(line=line,title="验收样例"))
                confirm(db,[dict(id=tid,version=1)])
                return one(db,"SELECT * FROM candidates WHERE id=?",(tid,))
            original=confirmed()
            event(db,original["id"],"rejected","未注明版本号")
            settle_tip(db,original["id"])
            self.assertIsNone(prompt_tip(db,confirmed("b")))
            for should_pass in (True,True,True,False,False):
                task=confirmed()
                tip=prompt_tip(db,task)
                self.assertIn("版本号",tip["body"])
                self.assertEqual(prompt_tip(db,task)["id"],tip["id"])
                if not should_pass:
                    event(db,task["id"],"rejected","未注明版本号")
                settle_tip(db,task["id"])
                if db.execute("SELECT count(*) FROM trials").fetchone()[0]==3:
                    self.assertEqual(one(db,"SELECT state FROM tips")["state"],"active")
            self.assertEqual(one(db,"SELECT state FROM tips")["state"],"retired")
            self.assertIsNone(prompt_tip(db,confirmed()))
