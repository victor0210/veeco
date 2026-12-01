import datetime as dt
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from workbench import server
from workbench.application.im import weekly
from workbench.store import Store, Problem, confirm, one, rows

STAMP=int(dt.datetime.fromisoformat("2026-11-25T10:00:00-05:00").timestamp())
CHAT="oc_synthetic"


def item(key,body,kind="text",chat=CHAT,deleted=False):
    return dict(chat_id=chat,message_id=key,msg_type=kind,content=body,deleted=deleted)


class WeeklyCollectionTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.s=Store(folder.name)
        self.clock=patch.object(weekly,"now",return_value=STAMP)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        with self.s.tx() as db:
            self.sid=weekly.bind(db,dict(line="personal",group=CHAT))["id"]

    def poll(self,items):
        with self.s.tx() as db:
            db.execute("UPDATE weekly_bindings SET due=0")
        with patch.object(weekly,"call",return_value={"messages":items,"has_more":False}) as api:
            weekly.sync_once(self.s)
        return api.call_args.args[0]

    def test_window_dedup_edit_and_one_confirmed_snapshot(self):
        m=item("1","A-1 导出失败")
        args=self.poll([m,m,item("2","附件","image"),item("3","已撤回",deleted=True)])
        self.assertIn("2026-11-24T10:00:00-05:00",args)
        with self.s.tx() as db:
            old=one(db,"SELECT * FROM candidates")
            self.assertEqual(old["body"].count(m["content"]),1)
            self.assertIsNone(db.execute("SELECT id FROM tasks").fetchone())
            self.assertIsNone(db.execute("SELECT candidate FROM triage").fetchone())
        self.poll([m,m,item("2","附件","image"),item("3","已撤回",deleted=True)])
        with self.s.tx() as db:
            self.assertEqual(one(db,"SELECT version FROM candidates")["version"],1)
        self.poll([item("1","A-1 已修复"),item("4","B-1 新问题")])
        with self.s.tx() as db:
            with self.assertRaises(Problem):
                confirm(db,[dict(id=old["id"],version=1)])
            confirm(db,[dict(id=old["id"],version=2)])
            confirmed=one(db,"SELECT body FROM candidates")["body"]
            confirm(db,[dict(id=old["id"],version=2)])
        self.poll([item("4","B-1 状态更新")])
        with self.s.tx() as db:
            self.assertEqual(one(db,"SELECT body FROM candidates WHERE status='confirmed'")["body"],confirmed)
            self.assertEqual(len(rows(db,"SELECT id FROM candidates WHERE status='pending'")),1)
            self.assertEqual(len(rows(db,"SELECT id FROM tasks")),1)

    def test_recalls_withdraw_and_reappear(self):
        self.poll([item("1","示例")])
        self.poll([])
        with self.s.tx() as db:
            c=one(db,"SELECT * FROM candidates")
            with self.assertRaises(Problem):
                confirm(db,[dict(id=c["id"],version=c["version"])])
        self.poll([item("2","新的材料")])
        with self.s.tx() as db:
            self.assertEqual(len(rows(db,"SELECT id FROM candidates WHERE status='pending'")),1)

    def test_pagination_failure_publishes_nothing(self):
        with patch.object(weekly,"call",side_effect=[{"messages":[item("1","半页")],"has_more":True,"page_token":"a"},
                                                    subprocess.TimeoutExpired("lark-cli",30)]):
            weekly.sync_once(self.s)
        with self.s.tx() as db:
            self.assertFalse(server.snapshot(db)["candidates"])

    def test_wrong_chat_and_overflow(self):
        self.poll([item("1","其他群",chat="oc_other")])
        self.poll([item("2","x"*40001)])
        with self.s.tx() as db:
            self.assertFalse(server.snapshot(db)["candidates"])
            self.assertIn("过长",one(db,"SELECT health FROM sources")["health"])

    def test_disabled_or_ambiguous(self):
        with patch.object(weekly,"call",return_value={"chats":[dict(name="群",chat_id="oc_1"),dict(name="群",chat_id="oc_2")]}):
            with self.assertRaises(Problem):
                weekly.resolve("群")
        with self.s.tx() as db:
            server.mutate(db,"/api/source/toggle",dict(id=self.sid,enabled=False,previous=1))
        with patch.object(weekly,"call") as api:
            self.assertFalse(weekly.sync_once(self.s))
            api.assert_not_called()

    def test_multi_page_and_monday(self):
        monday=int(dt.datetime.fromisoformat("2026-11-23T08:00:00-05:00").timestamp())
        day,start,end=weekly.window(monday,monday-86400,"America/New_York")
        self.assertEqual(day,"2026-11-23")
        self.assertEqual(monday-start,8*3600)
        with patch.object(weekly,"call",side_effect=[{"messages":[item("a","一")],"has_more":True,"page_token":"p"},
                                                     {"messages":[item("a","一"),item("b","二")],"has_more":False}]) as api:
            messages,skipped=weekly.collect(CHAT,start,end)
            self.assertEqual((list(messages.values()),skipped),(["一","二"],0))
            self.assertIn("--page-token",api.call_args.args[0])
