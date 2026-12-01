import concurrent.futures
import io
import json
import tempfile
import threading
import unittest
from email.message import Message
from pathlib import Path
from unittest.mock import patch

from workbench.agents import work_once
from workbench.learning import choose,compare,feedback
from workbench.release import release_once
from workbench.server import handler,mutate
from workbench.store import *
from workbench.triage import enrich_once


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name)
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES('b','乙')")

    def candidate(self,line="personal",flow="archive",**extra):
        with self.store.tx() as db:
            return create_candidate(db,dict(line=line,title="月度报告",body="甲乙\n",flow=flow,**extra))

    def yes(self,cid,**extra):
        with self.store.tx() as db:
            confirm(db,[dict(id=cid,version=1,**extra)])

    def read(self,sql,args=()):
        with self.store.tx() as db:
            return rows(db,sql,args)

    def run_archive(self,cid):
        self.yes(cid,prediction="一次通过",signal="校验一致")
        for i in range(2):
            self.assertTrue(work_once(self.store,{"local"}))

    def test_confirmation_and_double_device(self):
        cid=self.candidate()
        self.assertFalse(work_once(self.store,{"local"}))
        with concurrent.futures.ThreadPoolExecutor(2) as ex:
            list(ex.map(self.yes,[cid,cid]))
        self.assertEqual(len(self.read("SELECT id FROM tasks")),1)
        self.assertEqual(len(self.read("SELECT id FROM events WHERE kind='confirmed'")),1)

    def test_stale_and_batch_rollback(self):
        a,b=self.candidate(),self.candidate("b")
        with self.assertRaises(Problem),self.store.tx() as db:
            confirm(db,[{"id":a,"version":1},{"id":b,"version":1}])
        self.assertFalse(self.read("SELECT id FROM tasks"))
        with self.store.tx() as db:
            mutate(db,"/api/candidate/edit",dict(id=a,version=1,title="变更",body="新范围",criteria="新标准"))
        with self.assertRaises(Problem):
            self.yes(a)

    def test_pause_fences_old_owner_and_old_device(self):
        cid=self.candidate()
        self.yes(cid)
        with self.store.tx() as db:
            job=claim(db,{"local"})
            rev=one(db,"SELECT revision FROM tasks")["revision"]
            task_action(db,cid,"pause",{"revision":rev})
        with self.assertRaises(Problem),self.store.tx() as db:
            finish(db,job,{"output":"旧结果"})
        with self.assertRaises(Problem),self.store.tx() as db:
            task_action(db,cid,"resume",{"revision":rev})
        self.assertFalse(self.read("SELECT * FROM steps"))

    def test_restart_keeps_steps_and_scope(self):
        cid=self.candidate()
        self.yes(cid)
        work_once(self.store,{"local"})
        self.store=Store(self.temp.name)
        work_once(self.store,{"local"})
        out=self.read("SELECT * FROM deliveries")[0]
        self.assertEqual(out["body"],"甲乙\n")
        self.assertEqual(out["hash"],digest("甲乙\n"))
        self.assertEqual(len(self.read("SELECT * FROM notes")),1)

    def test_sources_duplicate_scope_wake(self):
        cid=self.candidate()
        self.yes(cid)
        with self.store.tx() as db:
            src=mutate(db,"/api/source",dict(line="personal",name="群 A",kind="wechat",scope="会话 A"))
            src=one(db,"SELECT * FROM sources WHERE id=?",(src["id"],))
            task_action(db,cid,"wait",{"revision":1,"source":src["id"]})
            msg={"message_id":"m1","body":"样例来了","task":cid}
            ingest(db,src,msg)
            ingest(db,src,msg)
            self.assertEqual(one(db,"SELECT status FROM tasks")["status"],"queued")
            self.assertEqual(len(rows(db,"SELECT * FROM events WHERE kind='material'")),1)
        other=self.candidate("b")
        self.yes(other)
        with self.assertRaises(Problem),self.store.tx() as db:
            ingest(db,src,{"message_id":"wrong","body":"补充","task":other})

    def test_release_file_and_unknown_not_resent(self):
        dest=Path(self.temp.name)/"export"
        dest.mkdir()
        with self.store.tx() as db:
            db.execute("INSERT INTO targets VALUES('out','personal','内部交付',?,'folder')",(str(dest),))
        cid=self.candidate(target="out")
        self.run_archive(cid)
        self.assertFalse(self.read("SELECT * FROM notes"))
        with patch("workbench.release.send",side_effect=TimeoutError) as sender:
            release_once(self.store)
            with self.store.tx() as db:
                db.execute("UPDATE releases SET expires=0")
            release_once(self.store)
            self.assertEqual(sender.call_count,1)
        (dest/(cid+".txt")).write_text("甲乙\n")
        with self.store.tx() as db:
            db.execute("UPDATE releases SET expires=0")
        self.assertTrue(release_once(self.store))
        self.assertEqual(len(self.read("SELECT * FROM notes")),1)
        self.assertFalse(release_once(self.store))

    def test_folder_publish_readback(self):
        with self.store.tx() as db:
            db.execute("INSERT INTO targets VALUES('out','personal','交付',?,'folder')",(self.temp.name,))
        cid=self.candidate(target="out")
        self.run_archive(cid)
        self.assertTrue(release_once(self.store))
        self.assertEqual((Path(self.temp.name)/(cid+".txt")).read_text(),"甲乙\n")
        self.assertEqual(self.read("SELECT status FROM tasks")[0]["status"],"done")

    def test_scope_and_specific_reference(self):
        a=self.candidate()
        self.run_archive(a)
        b=self.candidate("b")
        self.yes(b)
        with self.store.tx() as db:
            job=claim(db,{"local"},"b")
            self.assertEqual(job["notes"],[])
            rev=one(db,"SELECT revision FROM tasks WHERE id=?",(b,))["revision"]
            task_action(db,b,"pause",{"revision":rev})
            note=one(db,"SELECT id FROM notes")["id"]
            for op,fields in [("reference",{"note":note}),("resume",{})]:
                rev=one(db,"SELECT revision FROM tasks WHERE id=?",(b,))["revision"]
                task_action(db,b,op,{"revision":rev,**fields})
            self.assertEqual(claim(db,{"local"},"b")["notes"][0]["id"],note)

    def test_learning_explicit_scope_and_predictions(self):
        cid=self.candidate(flow="brief",agent="auto",reviewer="auto")
        self.yes(cid,prediction="一次通过")
        with self.store.tx() as db:
            job=claim(db,{"antigravity","codex"})
            self.assertEqual(job["runner"],"codex")
            finish(db,job,error="连接超时")
            self.assertEqual(choose(db,"personal","brief",0,{"antigravity","codex"}),"antigravity")
            self.assertEqual(choose(db,"b","brief",0,{"antigravity","codex"}),"codex")
            db.execute("UPDATE lines SET learn=0 WHERE id='personal'")
            self.assertEqual(choose(db,"personal","brief",0,{"antigravity","codex"}),"codex")
        b=self.candidate("b")
        self.run_archive(b)
        with self.store.tx() as db:
            self.assertEqual(compare(db,b)["actual"],"一次通过")
            feedback(db,{"id":b,"rating":"useful","lesson":"保留编码说明"})
            with self.assertRaises(Problem):
                feedback(db,{"id":b,"rating":"revise","version":0})
        third=self.candidate("b",flow="brief",agent="codex")
        self.yes(third)
        with self.store.tx() as db:
            self.assertEqual(claim(db,{"codex","antigravity"},"b")["runner"],"codex")

    def test_triage_only_proposes(self):
        with self.store.tx() as db:
            src=mutate(db,"/api/source",dict(line="b",name="OKR",kind="okr",scope="Q1"))
            src=one(db,"SELECT * FROM sources WHERE id=?",(src["id"],))
            ingest(db,src,dict(body="准备两份资料",message_id="m"))
        parsed={"items":[dict(title=t,body=t,criteria="准确") for t in ["报告","测试清单"]]}
        with patch("workbench.triage.available",return_value={"antigravity"}),patch("workbench.triage.run_agent",return_value={"output":pack(parsed)}):
            enrich_once(self.store)
        self.assertEqual(len(self.read("SELECT id FROM candidates WHERE status='pending'")),2)
        self.assertFalse(self.read("SELECT id FROM tasks"))

    def test_stop_task_action_and_line_stop_endpoint(self):
        t1=self.candidate("personal")
        t2=self.candidate("personal")
        t_rel=self.candidate("personal")
        t_other=self.candidate("b")
        for cid in (t1,t2,t_rel,t_other):
            self.yes(cid)
        with self.store.tx() as db:
            claim(db,{"local"},"personal")
            db.execute("INSERT INTO targets VALUES('rel_t','personal','发布',?,'folder')",(self.temp.name,))
            db.execute("INSERT INTO releases(task,target,state) VALUES(?,?, 'sending')",(t_rel,"rel_t"))
            db.execute("UPDATE tasks SET status='publishing' WHERE id=?",(t_rel,))
            rev1=one(db,"SELECT revision FROM tasks WHERE id=?",(t1,))["revision"]
            task_action(db,t1,"stop",{"revision":rev1})
            row1=one(db,"SELECT status,reason,revision FROM tasks WHERE id=?",(t1,))
            self.assertEqual(row1["status"],"paused")
            self.assertEqual(row1["reason"],"已手动停止")
            self.assertGreater(row1["revision"],rev1)
            # Idempotent on already paused task
            task_action(db,t1,"stop",{"revision":row1["revision"]})
            self.assertEqual(one(db,"SELECT revision FROM tasks WHERE id=?",(t1,))["revision"],row1["revision"])
            # Reject stopping task with in-flight release
            rev_rel=one(db,"SELECT revision FROM tasks WHERE id=?",(t_rel,))["revision"]
            with self.assertRaises(Problem) as exc_rel:
                task_action(db,t_rel,"stop",{"revision":rev_rel})
            self.assertEqual(exc_rel.exception.status,409)
            # Resume t1 so line stop can stop both t1 and t2
            task_action(db,t1,"resume",{"revision":row1["revision"]})

        cls=handler(self.store)
        def invoke(path,payload=None,cookie=""):
            h=object.__new__(cls)
            h.path=path
            h.headers=Message()
            if cookie:
                h.headers["Cookie"]=cookie
            if payload is not None:
                raw=json.dumps(payload,ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"]="application/json"
                h.headers["Content-Length"]=str(len(raw))
                h.rfile=io.BytesIO(raw)
            else:
                h.rfile=io.BytesIO()
            captured=[]
            h.reply=lambda code,body,mime="application/json",headers=None:captured.append((code,body,mime,headers or {}))
            h.safe(payload is not None)
            return captured[0]

        code,_,_,_=invoke("/api/line/stop",{"line":"personal"})
        self.assertEqual(code,401)

        with self.store.tx() as db:
            db.execute("INSERT INTO meta VALUES(?,?)",("pair:"+digest("stop-code"),now()+300))
        code,_,_,hdrs=invoke("/api/pair",{"code":"stop-code"})
        self.assertEqual(code,200)
        cookie_val=hdrs["Set-Cookie"].split(";",1)[0]

        seen_post_commit=[]
        def fake_cancel(tid):
            with self.store.tx() as db:
                st=one(db,"SELECT status FROM tasks WHERE id=?",(tid,))["status"]
            seen_post_commit.append((tid,st))

        with patch("workbench.server.cancel_task_process",side_effect=fake_cancel):
            with self.store.tx() as db:
                rev1=one(db,"SELECT revision FROM tasks WHERE id=?",(t1,))["revision"]
            code,_,_,_=invoke("/api/task/action",{"id":t1,"action":"stop","revision":rev1},cookie=cookie_val)
            self.assertEqual(code,200)
            self.assertEqual(seen_post_commit,[(t1,"paused")])

            seen_post_commit.clear()
            with self.store.tx() as db:
                rev_other=one(db,"SELECT revision FROM tasks WHERE id=?",(t_other,))["revision"]
            code,_,_,_=invoke("/api/task/action",{"id":t_other,"action":"pause","revision":rev_other},cookie=cookie_val)
            self.assertEqual(code,200)
            self.assertEqual(seen_post_commit,[(t_other,"paused")])

            seen_post_commit.clear()
            code,res,_,_=invoke("/api/line/stop",{"line":"personal"},cookie=cookie_val)
            self.assertEqual(code,200)
            self.assertEqual(res["count"],1)
            self.assertEqual(res["stopped_task_ids"],[t2])
            self.assertEqual(seen_post_commit,[(t2,"paused")])
            self.assertIn("state",res)

        t_done=self.candidate("b")
        self.run_archive(t_done)
        with self.store.tx() as db:
            rev_done=one(db,"SELECT revision FROM tasks WHERE id=?",(t_done,))["revision"]
            with self.assertRaises(Problem) as exc_done:
                task_action(db,t_done,"stop",{"revision":rev_done})
            self.assertEqual(exc_done.exception.status,409)

    def test_rename_item_line_thread_task_and_candidate(self) -> None:
        from email.message import Message
        import io
        from workbench import agent_core
        from workbench.server import handler

        cand_id = self.candidate(external="ren-cand")
        task_id = self.candidate(external="ren-task")
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES(?,?)", ("l-other", "其他项目"))
            confirm(db, [{"id": task_id, "version": 1}])
            rev_before = one(db, "SELECT revision FROM tasks WHERE id=?", (task_id,))["revision"]
            th = agent_core.create_thread(db, line="personal", title="旧会话名")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("ren-code"), now() + 300))

        cls = handler(self.store)

        def invoke(path, payload, cookie=""):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            h.headers["Content-Type"] = "application/json"
            h.headers["Content-Length"] = str(len(raw))
            h.rfile = io.BytesIO(raw)
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(True)
            return captured[0]

        c401, _, _, _ = invoke("/api/item/rename", {"kind": "line", "id": "personal", "title": "新名"})
        self.assertEqual(c401, 401)

        _, _, _, hdrs = invoke("/api/pair", {"code": "ren-code"})
        cookie_val = hdrs["Set-Cookie"].split(";", 1)[0]

        c_line, r_line, _, _ = invoke("/api/item/rename", {"kind": "line", "id": "personal", "title": "我的工作区"}, cookie=cookie_val)
        self.assertEqual(c_line, 200)
        self.assertEqual(r_line["title"], "我的工作区")
        self.assertEqual(next(x for x in r_line["state"]["lines"] if x["id"] == "personal")["name"], "我的工作区")

        c_dup, _, _, _ = invoke("/api/item/rename", {"kind": "line", "id": "l-other", "title": "我的工作区"}, cookie=cookie_val)
        self.assertEqual(c_dup, 409)

        c_th, r_th, _, _ = invoke("/api/item/rename", {"kind": "thread", "id": th["id"], "title": "新会话标题"}, cookie=cookie_val)
        self.assertEqual(c_th, 200)
        self.assertEqual(next(x for x in r_th["state"]["agent_threads"] if x["id"] == th["id"])["title"], "新会话标题")

        c_cand, r_cand, _, _ = invoke("/api/item/rename", {"kind": "candidate", "id": cand_id, "title": "新待确认标题"}, cookie=cookie_val)
        self.assertEqual(c_cand, 200)
        self.assertEqual(next(x for x in r_cand["state"]["candidates"] if x["id"] == cand_id)["title"], "新待确认标题")

        c_task, r_task, _, _ = invoke("/api/item/rename", {"kind": "task", "id": task_id, "title": "新任务标题"}, cookie=cookie_val)
        self.assertEqual(c_task, 200)
        task_snap = next(x for x in r_task["state"]["tasks"] if x["id"] == task_id)
        self.assertEqual(task_snap["title"], "新任务标题")
        self.assertGreater(task_snap["revision"], rev_before)

    def test_pin_and_unpin_across_kinds_and_cleanup(self) -> None:
        from email.message import Message
        import io
        from workbench import agent_core, line_context
        from workbench.server import handler

        cand_id = self.candidate(external="pin-cand")
        cand_promote_id = self.candidate(external="pin-promote")
        task_id = self.candidate(external="pin-task")
        with self.store.tx() as db:
            db.execute("INSERT INTO lines(id,name) VALUES(?,?)", ("l-pin", "置顶项目测试"))
            confirm(db, [{"id": task_id, "version": 1}])
            th = agent_core.create_thread(db, line="l-pin", title="置顶会话测试")
            db.execute("INSERT INTO meta VALUES(?,?)", ("pair:" + digest("pin-code"), now() + 300))

        cls = handler(self.store)

        def invoke(path, payload=None, cookie="", post=True):
            h = object.__new__(cls)
            h.path = path
            h.headers = Message()
            if cookie:
                h.headers["Cookie"] = cookie
            if post:
                raw = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
                h.headers["Content-Type"] = "application/json"
                h.headers["Content-Length"] = str(len(raw))
                h.rfile = io.BytesIO(raw)
            else:
                h.rfile = io.BytesIO(b"")
            captured = []
            h.reply = lambda code, body, mime="application/json", headers=None: captured.append((code, body, mime, headers or {}))
            h.safe(post)
            return captured[0]

        _, _, _, hdrs = invoke("/api/pair", {"code": "pin-code"})
        cookie_val = hdrs["Set-Cookie"].split(";", 1)[0]

        # Invalid kind / missing target
        c_bad, _, _, _ = invoke("/api/pin", {"kind": "bogus", "id": "personal", "pinned": True}, cookie=cookie_val)
        self.assertEqual(c_bad, 400)
        c_miss, _, _, _ = invoke("/api/pin", {"kind": "task", "id": "no-such-task", "pinned": True}, cookie=cookie_val)
        self.assertEqual(c_miss, 404)

        # Pin line, task, candidate, thread
        c1, r1, _, _ = invoke("/api/pin", {"kind": "line", "id": "l-pin", "pinned": True}, cookie=cookie_val)
        self.assertEqual(c1, 200)
        self.assertTrue(r1["pinned"])
        pin_ts_line = r1["pinned_at"]
        self.assertGreater(pin_ts_line, 0)
        # Idempotent re-pin keeps original timestamp
        c1b, r1b, _, _ = invoke("/api/pin", {"kind": "line", "id": "l-pin", "pinned": True}, cookie=cookie_val)
        self.assertEqual(c1b, 200)
        self.assertEqual(r1b["pinned_at"], pin_ts_line)

        c2, r2, _, _ = invoke("/api/pin", {"kind": "task", "id": task_id, "pinned": True}, cookie=cookie_val)
        c3, r3, _, _ = invoke("/api/pin", {"kind": "candidate", "id": cand_id, "pinned": True}, cookie=cookie_val)
        c4, r4, _, _ = invoke("/api/pin", {"kind": "candidate", "id": cand_promote_id, "pinned": True}, cookie=cookie_val)
        c5, r5, _, _ = invoke("/api/pin", {"kind": "thread", "id": th["id"], "pinned": True}, cookie=cookie_val)
        self.assertEqual((c2, c3, c4, c5), (200, 200, 200, 200))

        snap = r5["state"]
        self.assertEqual(next(x for x in snap["lines"] if x["id"] == "l-pin")["pinned_at"], pin_ts_line)
        self.assertGreater(next(x for x in snap["tasks"] if x["id"] == task_id)["pinned_at"], 0)
        self.assertGreater(next(x for x in snap["candidates"] if x["id"] == cand_id)["pinned_at"], 0)
        self.assertGreater(next(x for x in snap["agent_threads"] if x["id"] == th["id"])["pinned_at"], 0)

        # Detail endpoints also expose pinned_at
        ct, rt, _, _ = invoke("/api/task/" + task_id, cookie=cookie_val, post=False)
        self.assertEqual(ct, 200)
        self.assertGreater(rt["pinned_at"], 0)
        cth, rth, _, _ = invoke("/api/agent/thread/" + th["id"], cookie=cookie_val, post=False)
        self.assertEqual(cth, 200)
        self.assertGreater(rth["pinned_at"], 0)

        # Confirming a pinned candidate migrates pin:candidate -> pin:task
        with self.store.tx() as db:
            confirm(db, [{"id": cand_promote_id, "version": 1}])
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", ("pin:candidate:" + cand_promote_id,)).fetchone())
            self.assertIsNotNone(db.execute("SELECT value FROM meta WHERE key=?", ("pin:task:" + cand_promote_id,)).fetchone())

        # Unpin task
        cu, ru, _, _ = invoke("/api/pin", {"kind": "task", "id": task_id, "pinned": False}, cookie=cookie_val)
        self.assertEqual(cu, 200)
        self.assertFalse(ru["pinned"])
        self.assertEqual(ru["pinned_at"], 0)
        self.assertEqual(next(x for x in ru["state"]["tasks"] if x["id"] == task_id)["pinned_at"], 0)

        # Deleting line cleans up line and child thread pins
        with self.store.tx() as db:
            line_context.delete_line(db, "l-pin", force=True)
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", ("pin:line:l-pin",)).fetchone())
            self.assertIsNone(db.execute("SELECT value FROM meta WHERE key=?", ("pin:thread:" + th["id"],)).fetchone())
