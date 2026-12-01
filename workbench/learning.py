"""Bounded, line-local routing policy. Signals are observations, never new permissions."""
from .store import Problem, field, now, one, rows

POLICY = "line-stage-v1"
ORDER = (
    "codex", "claude", "antigravity", "deepseek", "grokbot",
    "model:openai", "model:anthropic", "model:gemini", "model:grok", "model:qwen", "model:deepseek", "model:custom",
)


def choose(db,line,flow,stage,available):
    choices = [a for a in ORDER if a in available]
    if not choices:
        return None
    if not one(db,"SELECT learn FROM lines WHERE id=?",(line,))["learn"]:
        return choices[0]
    history = rows(db,"""SELECT agent,ok FROM observations WHERE line=? AND flow=? AND stage=?
                         ORDER BY id DESC LIMIT 40""",(line,flow,stage))
    def score(agent):
        sample=[r["ok"] for r in history if r["agent"]==agent]
        return (2+sum(sample))/(3+len(sample))
    return max(choices,key=score)


def observe(db,job,ok,why):
    db.execute("""INSERT INTO observations(line,flow,stage,agent,ok,reason,task,created,policy)
                  VALUES(?,?,?,?,?,?,?,?,?)""",
               (job["line"],job["flow"],job["stage"],job["runner"],int(ok),why[:300],job["id"],now(),POLICY))


def compare(db,task):
    t = one(db,"SELECT tasks.*,c.flow FROM tasks JOIN candidates c ON c.id=tasks.id WHERE tasks.id=?",(task,))
    forecast=db.execute("SELECT * FROM forecasts WHERE task=?",(task,)).fetchone()
    rejected=db.execute("SELECT count(*) FROM events WHERE task=? AND kind='rejected'",(task,)).fetchone()[0]
    return {"expected":forecast["prediction"] if forecast else None,"signal":forecast["signal"] if forecast else "",
            "actual":("需要返工" if rejected else "一次通过") if t["status"]=="done" else "尚未交付",
            "rejected":rejected}


def feedback(db,data):
    task=field(data,"id",64)
    t=one(db,"SELECT * FROM tasks WHERE id=?",(task,))
    if t["status"]!="done":
        raise Problem("交付后可记录反馈")
    rating=data.get("rating")
    if rating not in ("useful","revise"):
        raise Problem("请选择使用结果")
    lesson=str(data.get("lesson","")).strip()[:1000]
    old=db.execute("SELECT version FROM feedback WHERE task=?",(task,)).fetchone()
    version=old[0] if old else 0
    if data.get("version",0)!=version:
        raise Problem("反馈已更新，请刷新",409)
    db.execute("INSERT OR REPLACE INTO feedback VALUES(?,?,?,?,?)",(task,rating,lesson,version+1,now()))


def prompt_tip(db,task):
    """Latch at most one trial per confirmed task, including across worker restarts."""
    existing=db.execute("SELECT lesson FROM trials WHERE task=?",(task["id"],)).fetchone()
    if existing:
        tip=db.execute("SELECT id,advice FROM tips WHERE id=? AND state IN ('trial','active')",(existing[0],)).fetchone()
    else:
        tip=db.execute("""SELECT id,advice FROM tips WHERE line=? AND flow=? AND origin!=?
                    AND state IN ('trial','active') ORDER BY created DESC,rowid DESC LIMIT 1""",
                      (task["line"],task["flow"],task["id"])).fetchone()
        if tip:
            db.execute("INSERT INTO trials(task,lesson) VALUES(?,?)",(task["id"],tip["id"]))
    return {"id":tip["id"],"body":"沿用任务原有范围和验收标准。可参考的历史检查项："+tip["advice"]} if tip else None


def settle_tip(db,task):
    from . import workflow_hub
    from .store import uid
    if not workflow_hub.get_stage_runtime(db, "distill").get("enabled", True):
        return
    line=one(db,"SELECT c.line,c.flow,l.learn FROM candidates c JOIN lines l ON l.id=c.line WHERE c.id=?",(task,))
    if not line["learn"]:
        return
    rejection=db.execute("SELECT body FROM events WHERE task=? AND kind='rejected' ORDER BY id DESC LIMIT 1",(task,)).fetchone()
    trial=db.execute("SELECT lesson FROM trials WHERE task=?",(task,)).fetchone()
    if trial:
        db.execute("UPDATE trials SET first_pass=? WHERE task=?",(int(not rejection),task))
        outcomes=[r[0] for r in db.execute("SELECT first_pass FROM trials WHERE lesson=? AND first_pass IS NOT NULL ORDER BY rowid DESC LIMIT 5",(trial[0],))]
        state="retired" if outcomes[:2]==[0,0] else ("active" if len(outcomes)>=3 and all(outcomes[:3]) else None)
        if state:
            db.execute("UPDATE tips SET state=? WHERE id=? AND state IN ('trial','active')",(state,trial[0]))
    if rejection:
        suggestion="开工前核对之前的验收缺项："+rejection[0][:360]
        db.execute("""INSERT OR IGNORE INTO tips(id,line,flow,origin,advice,state,created)
                   VALUES(?,?,?,?,?,'trial',?)""",(uid(),line["line"],line["flow"],task,suggestion,now()))
