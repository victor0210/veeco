"""Append-only acceptance amendments for an existing task, bound to actual stages."""
import json
from .store import Problem, REVIEW_PHASES, field, now, one, pack, task_phases, task_stage_specs, uid


def read(db, tid):
    row = db.execute("SELECT value FROM meta WHERE key=?", ("acceptance:"+tid,)).fetchone()
    return json.loads(row[0]) if row else {"version": 0, "items": [], "checks": []}


def save(db, tid, state):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", ("acceptance:"+tid, pack(state)))


def amend(db, data):
    tid = field(data, "id", 120)
    task = one(db, """SELECT t.*,c.body,c.criteria,c.flow FROM tasks t
                      JOIN candidates c ON c.id=t.id WHERE t.id=?""", (tid,))
    state = read(db, tid)
    if data.get("confirmed") is not True:
        raise Problem("请先确认新增条件和影响阶段")
    if data.get("base_version") != state["version"] or data.get("revision") != task["revision"]:
        raise Problem("任务或验收条件已变化，请刷新后重新确认", 409)
    phases = task_phases(db, tid, task["flow"])
    specs = task_stage_specs(db, tid)
    index = data.get("stage")
    if type(index) is not int or not 0 <= index < len(phases) or task["flow"] == "archive":
        raise Problem("请选择本任务的执行阶段")
    if phases[index] in REVIEW_PHASES or (index < len(specs) and specs[index]["role"] == "review"):
        raise Problem("请选择验收前的阶段")
    text = field(data, "condition", 1200)
    if not text.strip():
        raise Problem("请填写新增条件")
    criteria = (str(task["criteria"] or "") + f"\n[{phases[index]}] " + text).strip()
    if len(criteria) > 3000:
        raise Problem("合并后的验收条件超过 3000 字，请精简后确认")
    original = db.execute("SELECT body FROM events WHERE task=? AND kind='turn_user' ORDER BY id LIMIT 1", (tid,)).fetchone()
    original_body = json.loads(original[0]).get("prompt") if original else None
    state.setdefault("original", {"body":original_body or task["body"], "criteria":task["criteria"]})
    state["version"] += 1
    item = dict(id=uid(), version=state["version"], stage=index, phase=phases[index],
                condition=text, created=now())
    state["items"].append(item)
    db.execute("UPDATE candidates SET criteria=?,version=version+1 WHERE id=?", (criteria, tid))
    # A completed build with an existing final review can be checked in place.
    # Do not replay execution, publication, or a running lease.
    if (task["status"] == "done" and phases[-1] in REVIEW_PHASES
            and not db.execute("SELECT 1 FROM releases WHERE task=?", (tid,)).fetchone()
            and not db.execute("SELECT 1 FROM meta WHERE key=?", ("archive:task:"+tid,)).fetchone()
            and db.execute("SELECT 1 FROM steps WHERE task=? AND stage=?", (tid,len(phases)-2)).fetchone()):
        state["review_only"] = state["version"]
        db.execute("""UPDATE tasks SET status='queued',stage=?,tries=0,wake=0,reason='',updated=?
                      WHERE id=?""", (len(phases)-1,now(),tid))
    save(db, tid, state)
    return {"id":tid,"version":state["version"],"queued":bool(state.get("review_only"))}


def checklist(state, phases):
    # A prior check is reusable only for a stage unaffected by later amendments.
    latest = {c["id"]:c for c in state["checks"]}
    touched = {i["stage"] for i in state["items"] if latest.get(i["id"],{}).get("status") != "pass"}
    return [i for i in state["items"] if i["stage"] in touched and i["stage"] < len(phases)
            and phases[i["stage"]] == i["phase"]]


def affected_authors(db, tid, phases):
    items = checklist(read(db, tid), phases)
    if not items:
        return set()
    stages = {item["stage"] for item in items}
    return {row[1] for row in db.execute("SELECT stage,agent FROM steps WHERE task=?", (tid,))
            if row[0] in stages}


def record(db, job, result):
    tid = job["id"]
    state = read(db, tid)
    version = job["acceptance_version"]
    if version != state["version"]:
        db.execute("UPDATE tasks SET status='queued',lease='',tries=0,wake=0,reason=?,updated=? WHERE id=?",
                   ("验收条件已更新，等待按最新版本复验",now(),tid))
        return True
    if not job["acceptance_items"]:
        return False
    authors = dict(db.execute("SELECT stage,agent FROM steps WHERE task=?", (tid,)))
    checks = result.get("checks")
    reported = {c["id"]: c for c in checks if isinstance(c,dict) and isinstance(c.get("id"),str)} if isinstance(checks,list) else {}
    ok = result.get("pass") is True
    for item in job["acceptance_items"]:
        c = reported.get(item["id"], {})
        evidence = str(c.get("evidence") or "").strip()[:4000]
        status = c.get("status") if evidence and c.get("status") in ("pass","fail") else "untested"
        ok = ok and status == "pass"
        state["checks"].append(dict(id=item["id"],version=version,status=status,evidence=evidence,
            executor=authors.get(item["stage"], ""),reviewer=job["runner"],at=now()))
    review_only = bool(state.get("review_only"))
    if ok:
        state.pop("review_only", None)
    save(db, tid, state)
    if review_only or not ok:
        # Never turn an incomplete checklist into an automatic rewrite of the report.
        db.execute("""UPDATE tasks SET status=?,stage=?,lease='',wake=0,tries=0,reason=?,updated=?
                      WHERE id=?""", ("done" if ok else "blocked", job["stage"]+int(ok),
                      "" if ok else "验收增补未通过或缺少证据，请查看逐项结果", now(),tid))
        return True
    return False
