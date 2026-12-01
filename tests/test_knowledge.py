import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import knowledge
from workbench.agents import work_once
from workbench.server import mutate, snapshot
from workbench.store import Store, Problem, claim, confirm, create_candidate, one, rows


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = Store(temp.name)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('other','研发')")
        config = patch.dict(os.environ, {"APLIOT_KNOWLEDGE_ROOT":str(Path(temp.name)/"docs")})
        config.start()
        self.addCleanup(config.stop)

    def add(self, name, writable=False, line="personal", provider="local"):
        with self.store.tx() as db:
            return mutate(db,"/api/knowledge/add",dict(line=line,provider=provider,name=name,
                          locator=name,writable=writable))["id"]

    def task(self, line="personal"):
        with self.store.tx() as db:
            task = create_candidate(db,dict(title="合成任务",line=line,flow="archive"))
            confirm(db,[dict(id=task,version=1)])
            return task

    def flush(self):
        for _ in range(20):
            if not knowledge.sync_once(self.store):
                return
        self.fail("知识队列未清空")

    def test_multi_source_context_and_append_readback(self):
        directory = Path(os.environ["APLIOT_KNOWLEDGE_ROOT"])/"personal"
        directory.mkdir(parents=True)
        (directory/"规范.md").write_text("接受条件须含版本号。")
        writer = self.add("经验.md",True)
        reader = self.add("规范.md")
        self.flush()
        self.task()
        for _ in range(2):
            self.assertTrue(work_once(self.store,{"local"}))
        self.flush()
        self.assertEqual((directory/"规范.md").read_text(),"接受条件须含版本号。")
        self.assertEqual((directory/"经验.md").read_text().count("Apliot-"),1)
        self.task()
        with self.store.tx() as db:
            job=claim(db,{"local"})
            imported=[x for x in job["notes"] if "revision" in x]
            self.assertEqual({x["id"] for x in imported},{writer,reader})
            self.assertEqual(len(knowledge.context(db,"other")),0)
            self.assertEqual(one(db,"SELECT state FROM knowledge_exports")["state"],"done")
            self.assertEqual(len(snapshot(db)["knowledge_sources"]),2)

    def test_disable_remove_and_stale_version(self):
        src=self.add("经验.md",True)
        self.task()
        for _ in range(2):
            work_once(self.store,{"local"})
        with self.store.tx() as db:
            mutate(db,"/api/knowledge/enabled",dict(id=src,version=1,value=False))
            self.assertEqual(rows(db,"SELECT * FROM knowledge_exports"),[])
            self.assertEqual(knowledge.context(db,"personal"),[])
            with self.assertRaises(Problem):
                mutate(db,"/api/knowledge/remove",dict(id=src,version=1))
            mutate(db,"/api/knowledge/remove",dict(id=src,version=2))
        self.assertFalse(knowledge.sync_once(self.store))

    def test_unknown_write_reconciles_without_resubmission(self):
        src=self.add("sharedDoc",True,provider="feishu")
        self.task()
        for _ in range(2):
            work_once(self.store,{"local"})
        remote=[]
        def operation(store,source,append=None):
            if append:
                remote.append(append)
                raise subprocess.TimeoutExpired(["lark-cli"],30)
            return "".join(remote)
        with patch("workbench.knowledge.document",side_effect=operation):
            self.flush()
            with self.store.tx() as db:
                self.assertEqual(one(db,"SELECT state FROM knowledge_exports")["state"],"sent")
                db.execute("UPDATE knowledge_sources SET due=0 WHERE id=?",(src,))
            self.flush()
        with self.store.tx() as db:
            self.assertEqual(one(db,"SELECT state FROM knowledge_exports")["state"],"done")
        self.assertEqual(len(remote),1)

    def test_document_commands_read_and_append_only(self):
        for provider in ("feishu","dingtalk"):
            src={"provider":provider,"locator":"example"}
            def execute(args,**kwargs):
                if "+fetch" in args or "read" in args:
                    result=({"data":{"document":{"content":"当前规则"}}} if provider=="feishu"
                            else {"data":{"markdown":"当前规则"}})
                else:
                    self.assertIn("append",args)
                    self.assertEqual((Path(kwargs["cwd"])/"note.md").read_text(),"经验")
                    result={"ok":True}
                return subprocess.CompletedProcess(args,0,json.dumps(result).encode(),b"")
            with patch("workbench.knowledge.subprocess.run",side_effect=execute):
                self.assertEqual(knowledge.cli_document(src),"当前规则")
                knowledge.cli_document(src,"经验")

    def test_unreadable_source_drops_context_and_does_not_block_delivery(self):
        self.add("暂未提供.md")
        self.flush()
        with self.store.tx() as db:
            self.assertEqual(knowledge.context(db,"personal"),[])
            self.assertIn("缺少",knowledge.listing(db)[0]["health"])
        self.task()
        for _ in range(2):
            self.assertTrue(work_once(self.store,{"local"}))
        with self.store.tx() as db:
            self.assertEqual(one(db,"SELECT status FROM tasks")["status"],"done")

    def test_existing_v1_database_retains_notes(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO notes VALUES('original','personal',NULL,'旧经验',123)")
            db.execute("DROP TABLE knowledge_exports")
            db.execute("DROP TABLE knowledge_sources")
            db.execute("PRAGMA user_version=1")
        reopened=Store(self.store.root)
        with reopened.tx() as db:
            self.assertEqual(one(db,"SELECT body FROM notes")["body"],"旧经验")
            self.assertEqual(knowledge.listing(db),[])
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],5)

    def test_provider_scope(self):
        for provider,locator in (("local","../secret.md"),("feishu","https://example.net/doc"),
                                 ("dingtalk","-invalid-flag")):
            with self.subTest(provider=provider),self.assertRaises(Problem):
                self.add(locator,provider=provider)
