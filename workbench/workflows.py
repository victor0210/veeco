"""Personal workflow definitions. Each use produces one ordinary pending candidate."""
from .store import AGENTS, FLOWS, Problem, confirm, create_candidate, field, one, rows, uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows(
 id TEXT PRIMARY KEY, line TEXT NOT NULL REFERENCES lines, name TEXT NOT NULL,
 instructions TEXT NOT NULL, criteria TEXT NOT NULL, flow TEXT NOT NULL,
 agent TEXT NOT NULL, reviewer TEXT NOT NULL, origin TEXT REFERENCES tasks,
 request_key TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
 archived INTEGER NOT NULL DEFAULT 0, UNIQUE(line,request_key));
"""


def listing(db):
    return rows(db, """SELECT id,line,name,instructions,criteria,flow,agent,reviewer,origin,version
                       FROM workflows w WHERE archived=0 ORDER BY
                       (SELECT max(c.rowid) FROM candidates c WHERE c.line=w.line
                        AND c.source='workflow:'||w.id) DESC, w.rowid DESC""")


def settings(data):
    flow = field(data, "flow", 32)
    agent = field(data, "agent", 32)
    reviewer = field(data, "reviewer", 32)
    if flow not in FLOWS or agent not in AGENTS or reviewer not in AGENTS:
        raise Problem("未知的流程类型或执行者")
    instructions = "" if flow == "archive" else field(data, "instructions", 4000)
    if flow == "archive":
        criteria = "逐字保留原文并校验内容摘要"
    elif flow == "quick":
        raw_criteria = data.get("criteria")
        criteria = field(data, "criteria", 3000) if isinstance(raw_criteria, str) and raw_criteria.strip() else ""
    else:
        criteria = field(data, "criteria", 3000)
    return field(data, "name", 120), instructions, criteria, flow, agent, reviewer


def mutate(db, action, data):
    if action == "create":
        line = field(data, "line", 64)
        one(db, "SELECT id FROM lines WHERE id=?", (line,))
        key = field(data, "request_id", 120)
        existing = db.execute("SELECT id FROM workflows WHERE line=? AND request_key=?", (line,key)).fetchone()
        if existing:
            return {"id": existing["id"]}
        origin = data.get("origin") or None
        if origin:
            one(db, "SELECT id FROM tasks WHERE id=? AND line=? AND status='done'", (origin,line))
        wid = uid()
        db.execute("""INSERT INTO workflows(id,line,name,instructions,criteria,flow,agent,reviewer,origin,request_key)
                      VALUES(?,?,?,?,?,?,?,?,?,?)""", (wid,line,*settings(data),origin,key))
        return {"id":wid}

    workflow = one(db, "SELECT * FROM workflows WHERE id=?", (data["id"],))
    wid, line = workflow["id"], workflow["line"]
    source = "workflow:"+wid
    if action in ("use","run"):
        key = field(data,"request_id",120)
        old = db.execute("SELECT id,status FROM candidates WHERE line=? AND source=? AND external=?",
                         (line,source,key)).fetchone()
        if old:
            if action == "run" and old["status"] != "confirmed":
                raise Problem("本次材料已存为候选，请从待确认中核对",409)
            return {"id":old["id"]}
    if workflow["archived"] or workflow["version"] != data.get("version"):
        raise Problem("流程已更新或归档，请重新打开",409)
    if action == "archive":
        db.execute("UPDATE workflows SET archived=1,version=version+1 WHERE id=?", (wid,))
    elif action == "edit":
        db.execute("""UPDATE workflows SET name=?,instructions=?,criteria=?,flow=?,agent=?,reviewer=?,
                      version=version+1 WHERE id=?""", (*settings(data),wid))
    elif action in ("use","run"):
        body = field(data,"body",40000)
        if workflow["instructions"]:
            body = workflow["instructions"]+"\n\n本次材料\n"+body
        candidate = {k:workflow[k] for k in ("line","flow","criteria","agent","reviewer")}
        if data.get("title"):
            title = field(data,"title",180)
        else:
            count = db.execute("SELECT count(*) FROM candidates WHERE line=? AND source=?",(line,source)).fetchone()[0]
            title = f"{workflow['name']} · 第 {count+1} 次"
        candidate.update(title=title,body=body)
        cid = create_candidate(db,candidate,source,key)
        if action == "run":
            confirm(db,[{"id":cid,"version":1,"prediction":data.get("prediction"),"signal":data.get("signal","")}])
        return {"id":cid}
    else:
        raise Problem("未知的流程操作")
    return {"id":wid}
