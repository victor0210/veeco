"""Reproduce completed-task rework against a real isolated Store, without a provider."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench import secretary_prep as sp, secretary_store as ss, task_queue, artifacts, uploads, rework, agent_core
from workbench.store import Store, Problem, claim, finish, one, task_turns, continue_task
from workbench.server import mutate


class CompletedReworkTests(unittest.TestCase):
    pool = {"codex", "antigravity"}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = Store(self.root)
        self.db = self.enterContext(self.store.tx())

    def delivered(self, *, title="测试返工"):
        tid = mutate(self.db, "/api/candidate/run", dict(
            line="personal", title=title, body="修复旧问题并验证", request_id=title,
            flow="build", agent="codex", reviewer="antigravity",
        ))["id"]
        for idx in range(4):
            j = claim(self.db, self.pool)
            self.assertEqual(j["stage"], idx)
            if idx == 3:
                finish(self.db, j, {"output": "旧版验收结果", "pass": True})
            else:
                finish(self.db, j, {"output": f"旧阶段{idx}结果"})
        self.assertEqual(self.task(tid)["status"], "done")
        ws = artifacts.task_workspace(self.root, "personal", tid)
        (ws / "report.txt").write_text("原始产物")
        artifacts.scan_and_sync_artifacts(self.db, self.root, "personal", tid, stage=3, round_no=1)
        return tid

    def task(self, tid):
        return one(self.db, "SELECT * FROM tasks WHERE id=?", (tid,))

    def matter(self, tid, *, primary=True):
        m = ss.upsert_matter(self.db, line="personal", bucket="todo",
            sub_bucket="verify", title="测试返工", source_fingerprint=f"task:{tid}" if primary else "")
        ss.link_source_to_matter(self.db, m["id"], "task", tid)
        return m

    def reject(self, m, **extra):
        return sp.execute_matter_action(self.db, m["id"], dict(
            action="reject_rework", revision=m["revision"], **extra))

    def claim_continuation(self, tid):
        # A promotion may be committed before the next dispatch poll.
        for _ in range(3):
            j = claim(self.db, self.pool)
            if j is not None:
                self.assertEqual(j["id"], tid)
                return j
        self.fail("the previously delivered task never acquired a new lease")

    def assert_history(self, tid, old_delivery, old_artifacts):
        self.assertTrue(any(x["role"]=="assistant" and x["text"]==old_delivery["body"]
                            for x in task_turns(self.db, tid)))
        for item in old_artifacts:
            self.assertEqual(artifacts.load_raw_artifact(self.db, self.root, item["id"])[0],
                             b"\xe5\x8e\x9f\xe5\xa7\x8b\xe4\xba\xa7\xe7\x89\xa9")

    def test_click_without_note_waits_then_amendment_claims_once(self):
        tid = self.delivered()
        old = one(self.db, "SELECT * FROM deliveries WHERE task=?", (tid,))
        arts = artifacts.list_task_artifacts(self.db, self.root, tid)
        m = self.matter(tid)
        self.reject(m)
        self.assertEqual(self.task(tid)["status"], "waiting")
        self.assertIsNone(claim(self.db, self.pool))
        self.assertEqual(len(task_turns(self.db, tid)), 2)
        q = task_queue.enqueue_message(self.db, tid, "新增验收：必须能打开报告")
        j = self.claim_continuation(tid)
        self.assertEqual(j["stage"], 0)
        self.assertFalse(task_queue.list_queue(self.db, tid))
        turns = task_turns(self.db, tid)
        self.assertEqual(len([x for x in turns if x["role"]=="user"]), 2)
        self.assertIn("新增验收：必须能打开报告", turns[-1]["text"])
        self.assertIsNone(claim(self.db, self.pool))
        self.assert_history(tid, old, arts)
        with self.assertRaises(Problem):
            self.reject(m)

    def test_legacy_queued_terminal_recovers_ordered_requirements(self):
        tid = self.delivered()
        old = one(self.db, "SELECT * FROM deliveries WHERE task=?", (tid,))
        arts = artifacts.list_task_artifacts(self.db, self.root, tid)
        self.db.execute("UPDATE tasks SET status='queued',reason='legacy rework' WHERE id=?", (tid,))
        task_queue.enqueue_message(self.db, tid, "first amendment")
        task_queue.enqueue_message(self.db, tid, "second amendment")
        self.claim_continuation(tid)
        self.assertFalse(task_queue.list_queue(self.db, tid))
        u = [x for x in task_turns(self.db, tid) if x["role"]=="user"]
        self.assertEqual(len(u), 2)
        self.assertLess(u[-1]["text"].index("first amendment"), u[-1]["text"].index("second amendment"))
        self.assert_history(tid, old, arts)

    def test_explicit_note_becomes_new_round(self):
        tid = self.delivered()
        m = self.matter(tid)
        self.reject(m, note="Please fix report preview and test it.")
        self.claim_continuation(tid)
        self.assertTrue(any("Please fix report preview" in x["text"] for x in task_turns(self.db, tid) if x["role"]=="user"))

    def test_legacy_missing_delivery_does_not_consume_queue(self):
        tid = self.delivered()
        self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
        self.db.execute("DELETE FROM deliveries WHERE task=?", (tid,))
        q = task_queue.enqueue_message(self.db, tid, "rework requested")
        self.assertIsNone(claim(self.db, self.pool))
        self.assertEqual(task_queue.list_queue(self.db, tid), q)
        self.assertEqual(len([x for x in task_turns(self.db, tid) if x["role"]=="user"]), 1)

    def test_stale_task_revision_does_not_change_delivered_task(self):
        tid=self.delivered(); m=self.matter(tid); before=self.task(tid)
        with self.assertRaises(Problem):
            self.reject(m, task_revision=before["revision"]-1)
        self.assertEqual(self.task(tid),before)

    def test_failed_continuation_rolls_back_even_after_transition(self):
        tid=self.delivered()
        old=one(self.db,"SELECT * FROM deliveries WHERE task=?", (tid,))
        self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
        q=task_queue.enqueue_message(self.db,tid,"new requirement")
        def inject_failure(db,tid,data,**kwargs):
            continue_task(db,tid,data,**kwargs)
            raise Problem("fixture failure")
        with patch("workbench.store.continue_task", side_effect=inject_failure):
            self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(task_queue.list_queue(self.db,tid),q)
        self.assertEqual(one(self.db,"SELECT * FROM deliveries WHERE task=?", (tid,)),old)
        self.assertEqual(self.task(tid)["status"],"blocked")
        self.assertEqual(len([x for x in task_turns(self.db,tid) if x["role"]=="user"]),1)
        self.assertFalse(self.db.execute("SELECT 1 FROM events WHERE task=? AND kind='rework_snapshot'",(tid,)).fetchone())

    def test_cross_line_attachment_never_consumed(self):
        tid=self.delivered(); self.reject(self.matter(tid))
        self.db.execute("INSERT INTO lines(id,name) VALUES('different','Different')")
        att=uploads.save_upload_bytes(self.db,self.root,"different",b"private test note","note.txt",allow_file=True)
        q=task_queue.enqueue_message(self.db,tid,"different line",attachment_ids=[att["id"]])
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(task_queue.list_queue(self.db,tid),q)
        self.assertEqual(self.task(tid)["status"],"blocked")

    def test_same_line_attachment_preserved_in_new_round(self):
        tid=self.delivered(); self.reject(self.matter(tid))
        att=uploads.save_upload_bytes(self.db,self.root,"personal",b"authorized test note","note.txt",allow_file=True)
        task_queue.enqueue_message(self.db,tid,"follow file",attachment_ids=[att["id"]])
        self.claim_continuation(tid)
        u=[x for x in task_turns(self.db,tid) if x["role"]=="user"]
        self.assertEqual([a["id"] for a in u[-1]["attachments"]],[att["id"]])
        self.assertFalse(task_queue.list_queue(self.db,tid))

    def test_legacy_active_lease_is_not_modified(self):
        tid=self.delivered()
        self.db.execute("UPDATE tasks SET status='queued',lease='fixture-active' WHERE id=?", (tid,))
        q=task_queue.enqueue_message(self.db,tid,"do not interrupt")
        before=self.task(tid)
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(self.task(tid),before)
        self.assertEqual(task_queue.list_queue(self.db,tid),q)

    def test_legacy_outbound_target_is_not_replayed(self):
        tid=self.delivered()
        self.db.execute("INSERT INTO targets(id,line,name,path,kind) VALUES('out','personal','test','','project')")
        self.db.execute("UPDATE candidates SET target='out' WHERE id=?", (tid,))
        self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
        q=task_queue.enqueue_message(self.db,tid,"should not republish")
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(task_queue.list_queue(self.db,tid),q)
        self.assertEqual(len([x for x in task_turns(self.db,tid) if x["role"]=="user"]),1)

    def test_direct_reply_to_reject_preserves_build_and_history(self):
        tid=self.delivered(); old=one(self.db,"SELECT * FROM deliveries WHERE task=?", (tid,))
        self.reject(self.matter(tid))
        cont=continue_task(self.db,tid,{"prompt":"fix this","revision":self.task(tid)["revision"]})
        self.assertEqual(cont["round"],2)
        self.assertEqual(one(self.db,"SELECT flow FROM candidates WHERE id=?",(tid,))["flow"],"build")
        self.assertTrue(self.db.execute("SELECT 1 FROM events WHERE task=? AND kind='rework_snapshot'",(tid,)).fetchone())
        self.assertIn(old["body"],[x["text"] for x in task_turns(self.db,tid)])
        self.assertEqual(self.claim_continuation(tid)["stage"],0)

    def test_legacy_terminal_immediate_steer_does_not_remove_queue(self):
        tid=self.delivered(); self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
        q=task_queue.enqueue_message(self.db,tid,"already queued")
        with self.assertRaises(Problem):
            mutate(self.db,"/api/task/queue/steer",dict(id=tid,msg_id=q[0]["id"],revision=self.task(tid)["revision"]))
        self.assertEqual(task_queue.list_queue(self.db,tid),q)
        self.claim_continuation(tid)
        self.assertFalse(task_queue.list_queue(self.db,tid))

    def test_legacy_terminal_empty_queue_waits_no_model(self):
        tid=self.delivered(); self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(self.task(tid)["status"],"waiting")
        stamp=self.task(tid)["revision"]
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(self.task(tid)["revision"],stamp)
        self.assertEqual(len([x for x in task_turns(self.db,tid) if x["role"]=="user"]),1)

    def test_malformed_queue_never_consumes_valid_prefix(self):
        tid=self.delivered(); self.db.execute("UPDATE tasks SET status='queued' WHERE id=?", (tid,))
        q=task_queue.enqueue_message(self.db,tid,"valid")
        bad=json.dumps(q+[{"text":"missing stable id"}])
        self.db.execute("UPDATE meta SET value=? WHERE key=?", (bad,"task_queue:"+tid))
        self.assertIsNone(claim(self.db,self.pool))
        self.assertEqual(self.db.execute("SELECT value FROM meta WHERE key=?",("task_queue:"+tid,)).fetchone()[0],bad)

    def test_waiting_projection_and_direct_node_reply(self):
        tid=self.delivered(); self.reject(self.matter(tid))
        sp.sync_matters_from_sources(self.db)
        m=ss.find_matter_by_link(self.db,"task",tid)
        self.assertEqual((m["bucket"],m["sub_bucket"]),("todo","decision"))
        self.assertEqual(m["one_line_meta"],"等待返工要求")
        self.assertEqual(m["actions"][0]["label"],"补充返工要求")
        t=self.task(tid)
        target={**t,"flow":"build","label":"测试与验收","matter":"","node":""}
        reply,_,_=agent_core._interject_node(self.db,target,"新增测试",attachment_ids=[],referenced_task_ids=[],delivery_mode="steer")
        self.assertTrue(task_queue.list_queue(self.db,tid))
        self.claim_continuation(tid)
        self.assertIn("新增测试",[u["text"] for u in task_turns(self.db,tid) if u["role"]=="user"][-1])

    def test_ambiguous_matter_cannot_restart_unrelated_task(self):
        a=self.delivered(title="first"); b=self.delivered(title="second")
        m=self.matter(a, primary=False)
        ss.link_source_to_matter(self.db,m["id"],"task",b)
        with self.assertRaises(Problem): self.reject(m)
        self.assertEqual(self.task(a)["status"],"done")
        self.assertEqual(self.task(b)["status"],"done")


if __name__ == "__main__":
    unittest.main()
