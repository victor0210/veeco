"""No provider calls. Exercise actual Store transactions and receipt boundaries."""
import tempfile
import unittest
from pathlib import Path

from workbench import acceptance, artifacts, send_receipts, task_queue, providers
from workbench.server import mutate
from workbench.store import (Store, Problem, claim, finish, one, set_archived,
                             task_turns, eligible_reviewers, get_review_recovery_info)
from workbench.goals_plans import get_goal_detail, list_enriched_goals


class DeliveryIntegrity(unittest.TestCase):
    pool = {"antigravity", "codex"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.db = self.enterContext(self.store.tx())

    def create(self, **extra):
        data = dict(line="personal",title="重构并补单测与独立验收",body="修改列表功能并补充独立验收和单测",
                    flow="auto",agent="codex",reviewer="auto",request_id="create")
        data.update(extra)
        return mutate(self.db,"/api/candidate/run",data)["id"]

    def task(self, tid):
        return one(self.db, "SELECT * FROM tasks WHERE id=?", (tid,))

    def delivered(self):
        tid = self.create()
        j = claim(self.db,self.pool)
        finish(self.db,j,{"output":"完整报告"})
        r = claim(self.db,self.pool)
        self.assertEqual((r["phase"],r["runner"]),("独立验收","antigravity"))
        finish(self.db,r,{"pass":True,"output":"已验收"})
        return tid

    def proposal(self, tid):
        return dict(id=tid,request_id="append",condition="新输入不能被清空",stage=0,
                    confirmed=True,base_version=0,revision=self.task(tid)["revision"])

    def test_confirm_only_then_review_without_reexecuting(self):
        tid=self.delivered()
        data=self.proposal(tid)
        old=one(self.db,"SELECT * FROM deliveries WHERE task=?",(tid,))
        path="/api/task/acceptance"
        with self.assertRaises(Problem):
            mutate(self.db,path,dict(data,confirmed=False,request_id="cancel"))
        self.assertEqual(acceptance.read(self.db,tid)["version"],0)
        self.assertTrue(mutate(self.db,path,data)["queued"])
        self.assertTrue(mutate(self.db,path,data)["replayed"])
        with self.assertRaises(Problem):
            mutate(self.db,path,dict(data,request_id="stale"))
        job=claim(self.db,self.pool)
        self.assertEqual(job["runner"],"antigravity")
        item=job["acceptance_items"][0]
        self.assertIn(item["condition"],job["criteria"])
        finish(self.db,job,dict(output="独立核验",checks=[dict(id=item["id"],status="pass",evidence="run.log")],**{"pass":True}))
        self.assertEqual(self.task(tid)["status"],"done")
        self.assertEqual(one(self.db,"SELECT * FROM deliveries WHERE task=?",(tid,)),old)
        self.assertEqual(acceptance.read(self.db,tid)["checks"][0]["status"],"pass")

    def test_missing_evidence_blocks_false_green(self):
        tid=self.delivered()
        mutate(self.db,"/api/task/acceptance",self.proposal(tid))
        job=claim(self.db,self.pool)
        finish(self.db,job,{"pass":True,"output":"OK"})
        self.assertEqual(self.task(tid)["status"],"blocked")
        self.assertEqual(acceptance.read(self.db,tid)["checks"][0]["status"],"untested")

    def test_first_amendment_during_review(self):
        tid = self.create()
        finish(self.db, claim(self.db, self.pool), {"output":"报告"})
        review = claim(self.db, self.pool)
        mutate(self.db, "/api/task/acceptance", self.proposal(tid))
        finish(self.db, review, {"pass":True,"output":"旧版通过"})
        self.assertEqual(self.task(tid)["status"], "queued")
        self.assertEqual(claim(self.db, self.pool)["acceptance_version"], 1)

    def test_running_lease_unchanged(self):
        tid=self.create()
        job=claim(self.db,self.pool)
        before=self.task(tid)
        mutate(self.db,"/api/task/acceptance",self.proposal(tid))
        self.assertEqual(before,self.task(tid))
        finish(self.db,job,{"output":"完成"})
        self.assertEqual(len(claim(self.db,self.pool)["acceptance_items"]),1)

    def test_followup_replay_after_revision_change(self):
        tid=self.delivered()
        p=dict(id=tid,request_id="follow",revision=self.task(tid)["revision"],prompt="你好")
        mutate(self.db,"/api/task/followup",p)
        replay=mutate(self.db,"/api/task/followup",p)
        self.assertTrue(replay["replayed"])
        self.assertEqual(len([x for x in task_turns(self.db,tid) if x["role"]=="user"]),2)
        self.assertIn("完整报告",[x["text"] for x in task_turns(self.db,tid)])

    def test_queue_replay_after_consumption_and_conflict(self):
        tid=self.create()
        p=dict(id=tid,text="补充",request_id="queue")
        send=lambda body: mutate(self.db,"/api/task/queue/add",body,sinfo={"id":"one"})
        item=send(p)["queued_messages"][0]
        task_queue.pop_all_queued(self.db,tid)
        self.assertEqual(send(p)["msg_id"],item["id"])
        self.assertFalse(task_queue.list_queue(self.db,tid))
        with self.assertRaises(Problem):
            send(dict(p,text="改变"))
        self.assertEqual(send_receipts.lookup(self.db,p,{"id":"two"})["status"],"missing")
        self.assertEqual(send_receipts.lookup(self.db,p,{"id":"one"})["status"],"accepted")

    def test_chat_dispatch_has_single_owner(self):
        payload=dict(request_id="new",message="test")
        reserve=lambda:send_receipts.reserve(self.db,"/api/agent/chat",payload,{})
        key,_=reserve()
        with self.assertRaises(Problem):
            reserve()
        send_receipts.complete(self.db,key,{"thread":{"id":"owner"},"state":{"secret":True}})
        self.assertEqual(reserve()[1],{"thread_id":"owner"})

    def test_reject_disabled_and_expired(self):
        cfg=providers._load_config(self.db)
        cfg.update(cli_overrides={"enabled_agents":{"claude":False}},
                   cli_health={"antigravity":{"health_status":"auth_required","last_error":"subscription expired"}})
        providers._save_config(self.db,cfg)
        self.assertEqual(eligible_reviewers(self.db,self.pool|{"claude"}),{"codex"})

    def test_single_engine_never_reviews_itself(self):
        tid=self.create()
        finish(self.db,claim(self.db,{"codex"}),{"output":"report"})
        self.assertIsNone(claim(self.db,{"codex"}))
        self.assertEqual(self.task(tid)["status"],"blocked")
        self.assertTrue(get_review_recovery_info(self.db,tid,available_runners=self.pool))

    def test_explicit_same_engine_rejected(self):
        tid=self.create(reviewer="codex")
        finish(self.db,claim(self.db,self.pool),{"output":"report"})
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(self.task(tid)["status"],"blocked")

    def test_no_billing_failover(self):
        tid=self.create()
        finish(self.db,claim(self.db,self.pool),{"output":"report"})
        finish(self.db,claim(self.db,self.pool),error="insufficient_quota: credit balance is too low")
        self.assertEqual(self.task(tid)["status"],"blocked")
        self.assertIsNone(claim(self.db,self.pool|{"claude"}))
        self.assertEqual(one(self.db,"SELECT output FROM steps WHERE task=?",(tid,))["output"],"report")

    def test_archive_excluded_without_erasing_history(self):
        gid=mutate(self.db,"/api/goal",dict(line="personal",title="目标",metric="进度"))["id"]
        tid=self.create(goal=gid,flow="quick")
        finish(self.db,claim(self.db,self.pool),error="fixture failure")
        set_archived(self.db,"task",tid)
        detail=get_goal_detail(self.db,gid)
        self.assertIn(tid,[t["id"] for t in detail["tasks"]])
        for g in [detail,next(x for x in list_enriched_goals(self.db) if x["id"]==gid)]:
            self.assertEqual(g["blocked_count"],0)
            self.assertNotEqual(g["status"],"blocked")

    def test_previous_file_survives_overwrite_and_delete(self):
        tid=self.create()
        ws=artifacts.task_workspace(self.root,"personal",tid)
        for name in ("report.txt","other.txt"):
            (ws/name).write_text("original")
        scan=lambda n:artifacts.scan_and_sync_artifacts(self.db,self.root,"personal",tid,stage=0,round_no=n)
        old=scan(1)
        artifacts.preserve_previous_round(ws,old,2)
        (ws/"report.txt").write_text("new")
        (ws/"other.txt").unlink()
        scan(2)
        self.assertEqual(len(artifacts.list_task_artifacts(self.db,self.root,tid)),3)
        for item in old:
            self.assertEqual(artifacts.load_raw_artifact(self.db,self.root,item["id"])[0],b"original")

    def test_partial_failure_rechecks_only_affected_stages(self):
        tid = self.create(flow="build")
        for i in range(3):
            job = claim(self.db, self.pool)
            self.assertEqual(job["stage"], i)
            finish(self.db, job, {"output": "阶段报告"})
        finish(self.db, claim(self.db, self.pool), {"pass":True, "output":"初验通过"})
        def amend(n, stage):
            data = dict(self.proposal(tid), base_version=n, stage=stage,
                        condition=f"新增条件 {n}", request_id=f"extra-{n}")
            mutate(self.db, "/api/task/acceptance", data)
        amend(0, 0)
        amend(1, 2)
        job = claim(self.db, self.pool)
        self.assertEqual([i["stage"] for i in job["acceptance_items"]], [0,2])
        checks = [dict(id=i["id"],status="pass" if i["stage"] == 0 else "fail",evidence="fixture.log")
                  for i in job["acceptance_items"]]
        finish(self.db, job, {"pass":False, "output":"部分未通过", "checks":checks})
        self.assertEqual(self.task(tid)["status"], "blocked")
        amend(2, 2)
        state = acceptance.read(self.db, tid)
        self.assertEqual([i["status"] for i in state["checks"]], ["pass","fail"])
        self.assertEqual([i["stage"] for i in acceptance.checklist(state, ["调研","设计","研发","测试与验收"])], [2,2])

    def check_role_default(self, default, route=""):
        from unittest.mock import patch
        cfg = providers._load_config(self.db)
        cfg.update(routing={"mode":"role", "reviewer":default},
                   cli_overrides={"enabled_agents":{"claude":False}})
        providers._save_config(self.db, cfg)
        tid = self.create()
        finish(self.db, claim(self.db, self.pool), {"output":"报告"})
        with patch("workbench.workflow_hub.get_stage_runtime", return_value={"id":"review","dispatch_rules":[{}]}), patch(
                "workbench.workflow_hub.evaluate_stage_dispatch", return_value={"selected_agent":route}) as dispatch:
            job = claim(self.db, self.pool | {"claude"})
        dispatch.assert_called_once()
        self.assertIsNotNone(job, self.task(tid)["reason"])
        self.assertEqual(job["runner"], "antigravity")

    def test_disabled_role_default(self):
        self.check_role_default("claude")

    def test_executor_role_default(self):
        self.check_role_default("codex")

    def test_disabled_dispatch_rule(self):
        self.check_role_default("codex", "claude")

    def test_pending_receipt_survives_process_exit(self):
        import subprocess
        import sys
        root = self.root / "crash"
        root.mkdir()
        # The separate worker exits after the simulated provider starts, before complete().
        script = """
import os, sys
from pathlib import Path
from workbench.store import Store
from workbench import send_receipts
root = Path(sys.argv[1])
with Store(root).tx() as db:
    send_receipts.reserve(db, '/api/agent/chat', dict(message='test',request_id='crash'), {})
(root/'provider-starts').write_text('1')
os._exit(17)
"""
        child = subprocess.run([sys.executable, "-c", script, str(root)], timeout=15)
        self.assertEqual(child.returncode, 17)
        payload = dict(message="test",request_id="crash")
        with Store(root).tx() as db:
            self.assertEqual(send_receipts.lookup(db,payload,{})["status"],"pending")
            with self.assertRaises(Problem):
                send_receipts.reserve(db,"/api/agent/chat",payload,{})
        self.assertEqual((root/"provider-starts").read_text(),"1")

    def test_followup_does_not_confirm_new_criteria(self):
        tid = self.delivered()
        before = one(self.db, "SELECT criteria FROM candidates WHERE id=?", (tid,))
        mutate(self.db,"/api/task/followup",dict(id=tid,request_id="extra",
            prompt="请补充一个验收例子",revision=self.task(tid)["revision"]))
        self.assertEqual(acceptance.read(self.db,tid)["version"],0)
        self.assertEqual(one(self.db,"SELECT criteria FROM candidates WHERE id=?", (tid,)),before)
        history = task_turns(self.db,tid)
        self.assertIn("修改列表功能并补充独立验收和单测",[turn["text"] for turn in history])
        self.assertIn("完整报告",[turn["text"] for turn in history])
