"""Real chat/queue transactions with deterministic, tool-free intent votes."""
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from workbench import agents, agent_core, bot_group, bot_hub, line_routing, store, task_queue, turn_grant


class TaskRecallTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"HOME":root, "PATH":""}, clear=True))
        self.enterContext(patch("subprocess.Popen", side_effect=AssertionError("process")))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("network")))
        self.enterContext(patch.object(agent_core, "agent_status", return_value={
            "preferred_runtime":"local-deterministic", "default_model":"demo", "has_enabled_agent":True}))
        self.enterContext(patch.object(agent_core.providers, "resolve_active_provider", return_value=None))
        self.enterContext(patch.object(line_routing, "_resolve_routing_engine", return_value=None))
        self.wake = self.enterContext(patch.object(agents, "wake_workers"))
        self.store = store.Store(root)
        with self.store.tx() as db:
            self.thread = bot_hub.ensure_bot_thread(db, store_root=root)["id"]
            db.executemany("INSERT INTO lines(id,name) VALUES(?,?)", [("ocean","Ocean"),("sketch","Sketch")])
            self.a = self.task(db, "ocean", "Outreach 视频频道筛选")
            self.b = self.task(db, "sketch", "Outreach 进度展示组件")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pin:task:"+self.a, "1"))
            db.execute("INSERT INTO deliveries VALUES(?,?,?,?)",
                       (self.a,"已开启后台跟踪，目标 1000 个频道","hash",store.now()))
        self.text = "帮我把 outreach 的进度监控起"

    def task(self, db, line, title):
        tid = store.create_candidate(db, {"line":line, "title":title, "agent":"codex", "flow":"brief"})
        bot_group.stamp_task_owner_bot(db, tid, "master")
        store.confirm(db, [{"id":tid, "version":1}])
        db.execute("UPDATE tasks SET status='done', updated=? WHERE id=?", (store.now()-864000,tid))
        return tid

    def send(self, text, *votes, during=None, **opts):
        self.inputs = []
        def reply(**kw):
            self.inputs.append(json.loads(kw["user_text"]))
            if len(self.inputs)==2 and during:
                with self.store.tx() as db:
                    during(db)
            return json.dumps(votes[len(self.inputs)-1], ensure_ascii=False)
        res = agent_core.chat_turn(self.store, self.thread, text, page_context="bot",
            cli_agent="codex", cli_qa_runner_fn=reply, remember_selection=False, include_state=False, **opts)
        self.assertEqual(len(votes), len(self.inputs))
        return res

    def first(self, **extra):
        return dict({"intent":"continue_task","task_id":self.a,"request":self.text,
                     "project":"Ocean","confidence":"high"}, **extra)

    def second(self, **extra):
        return dict({"intent":"continue_task","task_id":self.a,"direct_order":True,"confidence":"high"}, **extra)

    def statuses(self):
        with self.store.read() as db:
            return dict(db.execute("SELECT id,status FROM tasks"))

    def test_workspace_cards_survive_greetings_and_continue_original(self):
        msg = self.send("最近交付", {"intent":"workspace","slots":["deliverables"]})
        self.assertEqual(msg["assistant_message"]["cards"][0]["component"], "veeco.task_status")
        for _ in range(3):
            self.send("hello", {"intent":"chat","answer":"Hi!"})
        res = self.send(self.text,self.first(),self.second())
        index = {c["task_id"]:c for c in self.inputs[0]["已有任务索引"]}
        self.assertTrue(index[self.a]["近期展示"])
        self.assertTrue(index[self.a]["置顶"])
        self.assertEqual(set(index),{self.a,self.b})
        self.assertEqual(res["followup"]["task_id"], self.a)
        self.assertEqual(self.statuses(), {self.a:"queued",self.b:"done"})
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM schedules").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM candidates").fetchone()[0],2)
            self.assertEqual(json.loads(db.execute("SELECT body FROM events WHERE task=? AND kind='turn_user' ORDER BY id DESC",
                                                  (self.a,)).fetchone()[0])["prompt"],self.text)
        self.wake.assert_called()

    def test_running_append_steers_immediately_and_cancels_before_wake(self):
        order: list[str] = []
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='running',lease='lease1' WHERE id=?", (self.a,))
        with patch.object(agents, "cancel_task_process", side_effect=lambda tid, **kw: (order.append("cancel"), True)[1]) as mock_cancel:
            self.wake.side_effect = lambda: order.append("wake")
            res = self.send(self.text, self.first(), self.second())
        self.assertEqual(res["followup"]["mode"], "steered")
        self.assertTrue(res.get("interrupted"))
        mock_cancel.assert_called_once_with(self.a, expected_lease="lease1")
        self.assertIn("cancel", order)
        self.assertIn("wake", order)
        self.assertLess(order.index("cancel"), order.index("wake"))
        with self.store.read() as db:
            self.assertEqual(len(task_queue.list_queue(db, self.a)), 0)
            self.assertEqual(tuple(db.execute("SELECT status,lease FROM tasks WHERE id=?", (self.a,)).fetchone()),
                             ("queued", ""))

        # Explicit /queue enqueues without cancelling
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='running',lease='lease2' WHERE id=?", (self.a,))
        with patch.object(agents, "cancel_task_process") as mock_cancel_q:
            res_q = self.send("/queue " + self.text, self.first(), self.second())
        self.assertEqual(res_q["followup"]["mode"], "queued")
        mock_cancel_q.assert_not_called()
        with self.store.read() as db:
            self.assertEqual(len(task_queue.list_queue(db, self.a)), 1)
            self.assertEqual(db.execute("SELECT lease FROM tasks WHERE id=?", (self.a,)).fetchone()[0], "lease2")

    def test_question_dissent_and_low_confidence_do_not_continue(self):
        res=self.send("How is Outreach going?",{"intent":"followup","task_id":self.a,"answer":"Last delivery."})
        self.assertEqual(res["assistant_message"]["cards"][0]["id"],self.a)
        self.send(self.text,self.first(confidence="low"))
        self.send(self.text,self.first(),self.second(task_id=self.b))
        self.send(self.text,self.first(),self.second(direct_order=False))
        self.send(self.text,self.first(request="restart everything"))
        self.send(self.text,self.first(project="Sketch"))
        self.send(self.text,self.first(draft_only=True))
        self.send(self.text,self.first(task_id="unknown"))
        self.assertEqual(self.statuses(),{self.a:"done",self.b:"done"})
        self.wake.assert_not_called()

    def test_revision_archive_and_mode_change_during_review_block_writes(self):
        for sql in ("UPDATE tasks SET revision=revision+1 WHERE id=?",
                    "INSERT OR REPLACE INTO meta VALUES('task_mode:'||?, 'sandbox')",
                    "INSERT INTO meta VALUES('archive:task:'||?, '1')"):
            res = self.send(self.text,self.first(),self.second(),during=lambda db:db.execute(sql,(self.a,)))
            self.assertFalse(res.get("followup"))
        self.assertEqual(self.statuses(),{self.a:"done",self.b:"done"})

    def test_manual_mode_protected_and_pending_tasks_cannot_be_resumed(self):
        with self.store.tx() as db:
            bot_hub.update_config(db,{"auto_start_low_risk":False})
        self.send(self.text,self.first())
        with self.store.tx() as db:
            bot_hub.update_config(db,{"auto_start_low_risk":True})
            db.execute("INSERT INTO meta VALUES(?,?)",(turn_grant.KEY+self.a,"{}"))
            db.execute("INSERT INTO meta VALUES(?,?)",("task_question:"+self.b,"{}"))
        self.send(self.text,self.first())
        self.assertFalse(any(c["可续办"] for c in self.inputs[0]["已有任务索引"]))
        self.assertEqual(self.statuses(),{self.a:"done",self.b:"done"})

    def test_archive_or_other_member_manual_task_not_recalled(self):
        with self.store.tx() as db:
            peer=bot_group.create_member(db,{"name":"Peer","line":"ocean"},store_root=self.store.root)
            bot_group.stamp_task_owner_bot(db,self.a,peer["id"],overwrite=True)
            db.execute("INSERT INTO meta VALUES(?,?)",("archive:task:"+self.b,"1"))
        self.send(self.text,{"intent":"clarify","answer":"Which one?"})
        self.assertNotIn("已有任务索引",self.inputs[0])

    def test_explicit_schedule_stays_a_schedule(self):
        text="请另外创建一个定时，每周一上午九点汇报 Outreach 视频频道进度"
        res=self.send(text,{"intent":"workspace","slots":["schedule_proposal"],"request":text,
            "project":"Ocean","schedule":{"repeat_kind":"weekly","weekday":1,"time_of_day":"09:00"}})
        self.assertEqual(res["assistant_message"]["cards"][0]["kind"],"schedule_proposal")
        self.assertEqual(self.statuses(),{self.a:"done",self.b:"done"})


    def test_pinned_and_active_are_recalled_without_a_shared_title_or_recent_card(self):
        with self.store.tx() as db:
            db.execute("UPDATE tasks SET status='running' WHERE id=?", (self.b,))
        self.text="继续跟踪之前提到的频道筛选情况"
        with self.store.tx() as db:
            db.execute("UPDATE candidates SET title='Outreach leads' WHERE id=?", (self.a,))
        res=self.send(self.text,self.first(),self.second())
        self.assertEqual(res["followup"]["task_id"],self.a)
        entries={e["task_id"]:e for e in self.inputs[0]["已有任务索引"]}
        self.assertIn("频道",entries[self.a]["上轮交付（非实时）"])
        self.assertIn(self.b,entries)

    def test_existing_approved_plan_cannot_be_removed_by_a_new_round(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO task_plans(task,status) VALUES(?,'approved')",(self.a,))
        self.send(self.text,self.first())
        with self.store.read() as db:
            self.assertEqual(db.execute("SELECT status FROM task_plans WHERE task=?",(self.a,)).fetchone()[0],"approved")
        self.assertEqual(self.statuses()[self.a],"done")

    def test_pinned_member_recall_rechecks_original_receipt_and_current_member_line(self):
        with self.store.tx() as db:
            peer=bot_group.create_member(db,{"name":"Peer","line":"ocean"},store_root=self.store.root)
        master=self.thread
        self.thread=peer["thread_id"]
        cmd="整理海报登记记录"
        r=self.send(cmd,{"intent":"execute","request":cmd,"project":"Ocean","summary":cmd,
                         "title":cmd,"flow":"brief","auto_start":True},line_override="ocean")
        cid=r["assistant_message"]["cards"][0]["id"]
        self.thread=master
        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)",("pin:task:"+cid,"1"))
            db.execute("UPDATE tasks SET status='done' WHERE id=?",(cid,))
        self.text="继续整理海报登记"
        first=self.first(task_id=cid)
        def rebind(db):
            db.execute("UPDATE bot_group_members SET line='sketch' WHERE id=?",(peer["id"],))
        res=self.send(self.text,first,self.second(task_id=cid),during=rebind)
        self.assertFalse(res.get("followup"))
        self.assertEqual(self.statuses()[cid],"done")
        self.send(self.text,{"intent":"clarify","answer":"Which?"})
        self.assertNotIn(cid,str(self.inputs))

    def test_unattributed_manual_task_cannot_be_selected_by_id(self):
        with self.store.tx() as db:
            db.execute("DELETE FROM meta WHERE key=?", (bot_group.BOT_TASK_OWNER_META_PREFIX+self.a,))
        msg=self.send(self.text,self.first())
        self.assertNotIn(self.a,str(self.inputs))
        self.assertFalse(msg["assistant_message"]["cards"])
        self.assertEqual(self.statuses()[self.a],"done")
