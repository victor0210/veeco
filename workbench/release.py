"""Operator-installed release targets. A lost response never authorizes a second send."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

from .store import Problem,archive,digest,event,now,one,pack,uid


def probe(dest, item):
    if dest["kind"]=="folder":
        file = Path(dest["path"])/(item["task"]+".txt")
        if not file.exists():
            return {"state":"absent"}
        checksum = digest(file.read_bytes().decode())
        return {"state":"delivered" if checksum==item["hash"] else "conflict","receipt":file.name,"hash":checksum}
    return invoke(dest,"verify",item)


def invoke(dest, operation, item):
    from .projects import call_target
    return call_target(dest,operation,{k:item[k] for k in ("task","body","hash")})


def send(dest,item):
    if dest["kind"] != "folder":
        invoke(dest,"publish",item)
        return
    folder = Path(dest["path"])
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(item["body"].encode())
            tmp.flush()
            os.fsync(tmp.fileno())
            os.link(name,folder/(item["task"]+".txt"))
        finally:
            name.unlink(missing_ok=True)


def release_once(store):
    with store.tx() as db:
        row = db.execute("""SELECT r.* FROM releases r JOIN tasks t ON r.task=t.id
                    WHERE t.status='publishing' AND r.state!='done' AND r.expires<=? ORDER BY t.updated LIMIT 1""",(now(),)).fetchone()
        if row is None:
            return False
        item = dict(row)
        dest = one(db,"SELECT * FROM targets WHERE id=?",(item["target"],))
        attempt = uid()
        fresh = item["state"]=="ready"
        db.execute("UPDATE releases SET attempt=?,expires=?,state='checking',tries=tries+1 WHERE task=?",
                   (attempt,now()+200,item["task"]))
    error = None
    try:
        check = probe(dest,item)
        if check.get("state")=="absent" and fresh:
            send(dest,item)
            check = probe(dest,item)
        if check.get("state")!="delivered" or check.get("hash")!=item["hash"] or not check.get("receipt"):
            raise Problem("目标尚未提供匹配的交付回执；等待核对，未重复发送")
        receipt = str(check["receipt"])[:500]
    except Exception as exc:
        error = str(exc)[:300] if isinstance(exc,Problem) else "目标核实失败 · "+type(exc).__name__
    with store.tx() as db:
        active = one(db,"SELECT * FROM releases WHERE task=?",(item["task"],))
        if active["attempt"] != attempt:
            return True
        if error:
            blocked = active["tries"]>=3
            db.execute("UPDATE releases SET expires=? WHERE task=?",(now()+15,item["task"]))
            db.execute("UPDATE tasks SET status=?,reason=?,updated=? WHERE id=?",
                       ("blocked" if blocked else "publishing",error,now(),item["task"]))
            event(db,item["task"],"verify",error)
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", item["task"])
            except Exception:
                pass
        else:
            verdict = one(db,"SELECT output FROM steps WHERE task=? ORDER BY stage DESC LIMIT 1",(item["task"],))["output"]
            archive(db,item["task"],item["body"],verdict,dest["name"])
            db.execute("UPDATE releases SET state='done',receipt=? WHERE task=?",(receipt,item["task"]))
            db.execute("UPDATE tasks SET status='done',reason='',updated=? WHERE id=?",(now(),item["task"]))
            event(db,item["task"],"receipt",receipt)
            cand = db.execute("SELECT goal FROM candidates WHERE id=?", (item["task"],)).fetchone()
            if cand and cand["goal"]:
                from . import goals_plans
                goals_plans.on_goal_task_finished(db, item["task"])
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", item["task"])
            except Exception:
                pass
    return True
