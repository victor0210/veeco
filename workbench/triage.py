"""Enrich unconfirmed input. Only the owner endpoint creates formal tasks."""
import json

from . import workflow_hub
from .agents import available, run_agent
from .store import Problem, create_candidate, event, now, one, pack, rows, uid


def schedule(db,candidate,mode="inbox"):
    db.execute("INSERT OR IGNORE INTO triage(candidate,mode,state) VALUES(?,?,'ready')",(candidate,mode))


def enrich_once(store):
    with store.tx() as db:
        triage_cfg = workflow_hub.get_stage_runtime(db, "triage")
        if not triage_cfg.get("enabled", True):
            return False
        item = db.execute("""SELECT c.*,x.mode,x.tries FROM triage x JOIN candidates c ON c.id=x.candidate
                           WHERE c.status='pending' AND x.state IN ('ready','running') AND x.after<=?
                           ORDER BY c.created LIMIT 1""",(now(),)).fetchone()
        if not item:
            return False
        c=dict(item)
        agents=available()
        cfg_agent=str(triage_cfg.get("agent") or "auto")
        if cfg_agent != "auto" and cfg_agent in agents:
            agent=cfg_agent
        else:
            agent=next((a for a in ("antigravity","codex","claude","deepseek","grokbot") if a in agents),None)
            if not agent:
                agent=next((a for a in sorted(agents) if a != "local"),None)
        if not agent:
            return False
        lease=uid()
        db.execute("UPDATE triage SET state='running',after=?,lease=?,tries=tries+1 WHERE candidate=?",(now()+360,lease,c["id"]))
        waiting=rows(db,"""SELECT t.id,c.title FROM tasks t JOIN candidates c ON c.id=t.id
                        WHERE t.line=? AND t.status='waiting' AND t.reason=? LIMIT 25""",
                       (c["line"],"source:"+c["source"]))
        others=rows(db,"SELECT id,title FROM candidates WHERE line=? AND status='pending' AND id!=? ORDER BY created DESC LIMIT 15",(c["line"],c["id"]))
        triage_sk_ctx = {}
        triage_sm = str(triage_cfg.get("skill_mode") or "auto").strip().lower()
        triage_skills = list(triage_cfg.get("skills") or [])
        if (triage_sm == "pin" and triage_skills) or triage_sm == "off":
            try:
                from . import skills as skill_hub
                triage_sk_ctx = skill_hub.prompt_skill_context(
                    db,
                    c["line"],
                    extra_slugs=triage_skills,
                    stage_skill_mode=triage_sm,
                    stage_label=str(triage_cfg.get("label") or "加工处理"),
                )
            except Exception:
                triage_sk_ctx = {}
    def owned():
        with store.tx() as db:
            return bool(db.execute("""UPDATE triage SET after=? WHERE lease=? AND state='running'
                                  AND candidate IN (SELECT id FROM candidates WHERE status='pending' AND version=?)""",
                                   (now()+360,lease,c["version"])).rowcount)
    guide=("将输入识别为最多六个可独立验收的新事项，使用短标题、明确交付物和验收条件。"
           "若材料明确回复下列等待任务，可以填入其 ID；已有候选明确重复时可以填入其 ID。"
           "普通闲聊输出空数组。不确定时保留为新候选。"
           if c["mode"]=="inbox" else "将目标拆成最多六个有独立交付物、可逐项确认的任务。")
    extra_prompt = str(triage_cfg.get("prompt") or "").strip()
    if extra_prompt:
        guide += f"\n附加加工规则：{extra_prompt[:600]}"
    job={"title":"提取待确认的行动项","body":pack({"输入":c["body"],"等待任务":waiting,"其他候选":others}),
         "criteria":guide+'只输出 JSON 对象 {"items":[{"title":"...","body":"...","criteria":"..."}],"waiting_id":"","duplicate_id":""}。',
         "phase":"解析来源","runner":agent,"notes":[],"shared":[],"materials":[],"previous":[]}
    if cfg_agent != "auto" and agent == cfg_agent and isinstance(triage_cfg.get("model_params"), dict) and triage_cfg["model_params"]:
        job["model_params"] = dict(triage_cfg["model_params"])
    if triage_sk_ctx:
        job["project_context"] = triage_sk_ctx
    try:
        output=run_agent(job,owned)["output"].strip()
        if output.startswith("```") and output.endswith("```"):
            output=output.split("\n",1)[1].rsplit("```",1)[0]
        result=json.loads(output)
        items=result["items"]
        if not isinstance(items,list) or len(items)>6:
            raise Problem("事项格式无效")
        with store.tx() as db:
            fresh=one(db,"SELECT * FROM candidates WHERE id=?",(c["id"],))
            x=one(db,"SELECT * FROM triage WHERE candidate=?",(c["id"],))
            if fresh["version"]!=c["version"] or fresh["status"]!="pending" or x["lease"]!=lease:
                return True
            tid=result.get("waiting_id")
            dup=result.get("duplicate_id")
            matched=False
            if tid and tid in {i["id"] for i in waiting}:
                changed=db.execute("""UPDATE tasks SET reason='',status='queued',wake=0,updated=?
                                   WHERE id=? AND line=? AND status='waiting' AND reason=?""",
                                   (now(),tid,c["line"],"source:"+c["source"])).rowcount
                if changed:
                    event(db,tid,"material",c["body"])
                    try:
                        from . import work_tracks
                        work_tracks.auto_sync_entity(db, "task", tid)
                    except Exception:
                        pass
                    matched=True
            if dup and dup in {i["id"] for i in others}:
                matched=bool(db.execute("""UPDATE candidates SET body=substr(body||char(10)||?,1,40000),version=version+1
                                        WHERE id=? AND line=? AND status='pending'""",(c["body"],dup,c["line"])).rowcount) or matched
            if (tid or dup) and not matched and not items:
                items=[{"title":c["title"],"body":c["body"],"criteria":c["criteria"]}]
            for index,item in enumerate(items):
                entry={k:item[k] for k in ("title","body","criteria")}
                entry.update(line=c["line"],goal=c["goal"],agent="auto",reviewer="auto")
                create_candidate(db,entry,c["source"],"derived:"+c["id"]+":"+str(index))
            db.execute("UPDATE candidates SET status='processed',version=version+1 WHERE id=?",(c["id"],))
            db.execute("UPDATE triage SET state='done',after=0 WHERE candidate=?",(c["id"],))
    except Exception:
        with store.tx() as db:
            db.execute("UPDATE triage SET state=?,after=? WHERE candidate=? AND lease=?",
                       ("failed" if c["tries"]>=1 else "ready",now()+60,c["id"],lease))
    return True


def triage_loop(store,stop):
    while not stop.is_set():
        try:
            if not enrich_once(store):
                stop.wait(4)
        except Exception:
            stop.wait(5)
