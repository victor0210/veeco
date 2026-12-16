"""Weekly Goal runs. The approved template is immutable until explicitly replaced."""
from __future__ import annotations

from datetime import datetime, timedelta
import json

from . import goal_canvas, goal_progress, schedules
from .store import Problem, now, pack, rows

SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_repeats(
 root TEXT PRIMARY KEY REFERENCES goals(id) ON DELETE CASCADE,
 rule TEXT NOT NULL, template TEXT NOT NULL, status TEXT NOT NULL,
 next_at INTEGER NOT NULL, error TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS goal_runs(
 root TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
 slot TEXT NOT NULL, child TEXT UNIQUE, scheduled INTEGER NOT NULL, amount INTEGER, note TEXT NOT NULL DEFAULT '',
 PRIMARY KEY(root,slot)
);
CREATE INDEX IF NOT EXISTS goal_repeats_due ON goal_repeats(status,next_at);
"""


def _generation(db, resource):
    row = db.execute("SELECT generation FROM secretary_bindings WHERE resource=?", (resource,)).fetchone()
    return row[0] if row else 0


def _template(db, goal, spec):
    from . import bot_group
    nodes = [n for n in json.loads(spec["milestones_json"]) if n.get("enabled",True)]
    if not nodes or any(n.get("is_replan") for n in nodes):
        raise Problem("请先核对一份可重复的任务方案")
    if any(goal_canvas.node_cadence_mode(n) != "once" for n in nodes):
        raise Problem("单节点按批/按日运行时请勿同时启用整图周期")
    goal_canvas.check_graph(nodes)
    allowed = ("id","title","body","criteria","flow","risk","phase_id","phase_title","owner_type",
               "owner_label","owner_tone","owner_member_id","owner_capability","owner_feishu_open_id",
               "deps","progress_plan","playbook")
    clean = [{k:n[k] for k in allowed if k in n} for n in nodes]
    for node in clean:
        if node.get("risk")=="external" and node.get("owner_type")=="agent":
            if spec["status"]=="planning":
                raise Problem(f"「{node['title']}」涉及外部操作，请先将执行方改为本人确认")
            node.update(owner_type="me",owner_label="我",owner_tone="warn")
    criteria = json.loads(spec["criteria_json"])
    fresh = goal_canvas.unverified(criteria)
    if not spec["canvas"]:
        # Preserve the approved scope of legacy plans, never the previous verdict.
        for item, original in zip(fresh, criteria):
            if isinstance(original, dict):
                item.update({k: original[k] for k in ("required", "checked") if k in original})
    owner = bot_group.collect_bot_source_ownership(db)["effective_goal_owners"].get(goal["id"],"master")
    return dict(line=goal["line"],owner_bot_id=owner,scope=spec["scope"],canvas=bool(spec["canvas"]),
                title=goal["title"],brief=spec["brief"],autonomy=spec["autonomy"],
                criteria=fresh,
                phases=[dict(id=p["id"],title=p["title"]) for p in json.loads(spec["phases_json"])],
                boundaries=json.loads(spec["boundaries_json"]),milestones=clean,
                questions=json.loads(spec["questions_json"]),
                budget=dict(json.loads(spec["budget_json"]),replan_rounds_used=0),
                binding=[_generation(db,"line:"+goal["line"]),_generation(db,"bot:"+owner)])


def _rule(data, template, stamp):
    if data.get("confirmed") is not True:
        raise Problem("请明确确认每周运行的时间、任务范围和停止条件")
    weekday = data.get("weekday")
    if type(weekday) is not int or not 1<=weekday<=7:
        raise Problem("请选择星期")
    zone = str(data.get("timezone") or "").strip()
    if not zone:
        raise Problem("缺少时区")
    tz = schedules._resolve_tz(zone)
    hhmm = str(data.get("time_of_day") or "")
    if not hhmm:
        raise Problem("请选择运行时间")
    rule=dict(repeat_kind="weekly",weekday=weekday,time_of_day=hhmm,timezone=zone,
              instructions=str(data.get("instructions") or "").strip()[:600])
    first=schedules.compute_next_run(rule,stamp)
    if data.get("until"):
        try:
            stop=datetime.strptime(data["until"],"%Y-%m-%dT%H:%M").replace(tzinfo=tz)
        except (ValueError,TypeError):
            raise Problem("请检查停止时间") from None
        if stop.timestamp()<=first:
            raise Problem("停止时间应晚于下次触发时间")
        rule.update(until=data["until"],deadline=int(stop.timestamp()))
    if data.get("counter") or data.get("limit") is not None:
        node=next((n for n in template["milestones"] if n["id"]==data.get("counter")),None)
        plan=goal_progress.normalize(node and node.get("progress_plan"))
        limit=data.get("limit")
        if (not node or plan["mode"]!="count" or node.get("owner_type")=="external"
                or type(limit) is not int or not 0<limit<=2**53-1):
            raise Problem("请指定可上报的数量指标和正整数上限")
        rule.update(counter=node["id"],plan=plan,limit=limit)
    return rule,first


def detail(db, gid):
    row=db.execute("SELECT * FROM goal_repeats WHERE root=?", (gid,)).fetchone()
    if not row:
        run=db.execute("SELECT root,slot FROM goal_runs WHERE child=?", (gid,)).fetchone()
        return dict(run) if run else None
    rule=json.loads(row["rule"])
    stat=db.execute("SELECT count(*),SUM(amount),COUNT(amount) FROM goal_runs WHERE root=?", (gid,)).fetchone()
    runs=rows(db,"""SELECT r.child,r.slot,r.scheduled,r.amount,s.status FROM goal_runs r
                    LEFT JOIN goal_specs s ON s.goal=r.child WHERE r.root=?
                    ORDER BY r.scheduled DESC LIMIT 12""",(gid,))
    return dict(rule=rule,status=row["status"],next_at=row["next_at"],reason=row["reason"],
                error=row["error"],total=stat[0],amount=stat[1] or 0,reported=stat[2],runs=runs)


def _stop(db, gid, reason):
    db.execute("UPDATE goal_repeats SET status='stopped',next_at=0,reason=?,error='' WHERE root=? AND status!='stopped'",
               (reason,gid))


def configure(db, goal, spec, data):
    gid=goal["id"]
    if (spec["weekly_target"] or spec["status"]=="archived" or data.get("revision")!=spec["revision"]
            or db.execute("SELECT 1 FROM goal_runs WHERE child=? AND root<>?",(gid,gid)).fetchone()):
        raise Problem("请在最新的主专项中设置重复运行",409)
    stamp=now()
    current=db.execute("SELECT * FROM goal_repeats WHERE root=?", (gid,)).fetchone()
    op=data.get("operation")
    if op=="enable":
        template=_template(db,goal,spec)
        rule,first=_rule(data,template,stamp)
        hint=db.execute("SELECT value FROM meta WHERE key=?",("goal_repeat_hint:"+gid,)).fetchone()
        prior=json.loads(current["rule"]) if current else json.loads(hint[0]) if hint else {}
        if prior.get("limit") and not rule.get("limit") and data.get("clear_limit") is not True:
            raise Problem("原累计上限仍有效，请重新选择指标或明确取消上限")
        if prior.get("until") and not rule.get("until") and data.get("clear_until") is not True:
            raise Problem("请核对原停止时间，或明确取消截止条件")
        if current:
            previous=prior
            empty_draft=spec["status"]=="planning" and not db.execute(
                "SELECT 1 FROM goal_runs WHERE root=? AND (slot!='initial' OR amount IS NOT NULL)",(gid,)
            ).fetchone()
            if not empty_draft and previous.get('counter') and any(rule.get(k)!=previous.get(k) for k in ("counter","plan")):
                raise Problem("历史轮次不能混用不同统计指标，请保留原指标")
            if current["status"]=="stopped" and current["reason"] in ("limit","deadline"):
                raise Problem("这组周期已达到停止条件，请新建专项")
        waiting=spec["status"]=="planning"
        db.execute("""INSERT INTO goal_repeats(root,rule,template,status,next_at) VALUES(?,?,?,?,?)
                   ON CONFLICT(root) DO UPDATE SET rule=excluded.rule,template=excluded.template,
                   status=excluded.status,next_at=excluded.next_at,reason='',error=''""",
                   (gid,pack(rule),pack(template),"armed" if waiting else "active",0 if waiting else first))
        db.execute("INSERT OR IGNORE INTO goal_runs(root,slot,child,scheduled) VALUES(?,?,?,?)",
                   (gid,"initial",gid,stamp))
    elif op=="stop" and current and current["status"]!="stopped":
        _stop(db,gid,"manual")
    elif op=="pause" and current and current["status"]=="active":
        db.execute("UPDATE goal_repeats SET status='paused',next_at=0 WHERE root=?", (gid,))
    elif op=="resume" and current and current["status"]=="paused":
        rule=json.loads(current["rule"])
        db.execute("UPDATE goal_repeats SET status='active',next_at=?,error='' WHERE root=?",
                   (schedules.compute_next_run(rule,stamp),gid))
    else:
        raise Problem("周期状态已变化，请刷新",409)
    db.execute("UPDATE goal_specs SET revision=revision+1,updated=? WHERE goal=?",(stamp,gid))
    _sync_counter(db,gid)
    check_stop(db,gid,stamp)


def activate(db, goal, spec):
    row=db.execute("SELECT * FROM goal_repeats WHERE root=? AND status='armed'",(goal["id"],)).fetchone()
    if not row:
        return
    if _template(db,goal,spec)!=json.loads(row["template"]):
        raise Problem("方案已更新，请重新核对每周运行，或停止周期后再启动",409)
    rule=json.loads(row["rule"])
    stamp=now()
    db.execute("UPDATE goal_repeats SET status='active', next_at=? WHERE root=?",
               (schedules.compute_next_run(rule,stamp),goal["id"]))
    check_stop(db,goal["id"],stamp)


def check_stop(db,gid,stamp):
    row=db.execute("SELECT * FROM goal_repeats WHERE root=?", (gid,)).fetchone()
    if not row or row["status"]=="stopped":
        return True
    rule=json.loads(row["rule"])
    if rule.get("deadline") and stamp>=rule["deadline"]:
        _stop(db,gid,"deadline")
        return True
    if rule.get("counter"):
        total=db.execute("SELECT coalesce(sum(amount),0) FROM goal_runs WHERE root=?", (gid,)).fetchone()[0]
        if total>=rule["limit"]:
            _stop(db,gid,"limit")
            return True
    return False


def measured(db,gid,node,value):
    link=db.execute("""SELECT r.root,r.rule FROM goal_repeats r JOIN goal_runs j ON j.root=r.root
                       WHERE j.child=?""",(gid,)).fetchone()
    if not link:
        return
    rule=json.loads(link["rule"])
    if rule.get("counter")==node["id"] and goal_progress.normalize(node.get("progress_plan"))==rule["plan"]:
        db.execute("UPDATE goal_runs SET amount=? WHERE child=? AND amount IS NOT ?", (value,gid,value))
        check_stop(db,link["root"],now())


def _sync_counter(db,gid,root=None):
    # One cumulative reading per run. Re-reading a file cannot count it twice.
    row=db.execute("SELECT rule FROM goal_repeats WHERE root=?", (gid,)).fetchone()
    if not row:
        return
    rule=json.loads(row[0])
    if not rule.get("counter"):
        return
    runs=rows(db,"""SELECT j.child,g.line,s.milestones_json FROM goal_runs j
        JOIN goals g ON g.id=j.child JOIN goal_specs s ON s.goal=j.child
        WHERE j.root=? AND (s.status IN ('active','blocked','review') OR (j.child=j.root AND j.amount IS NULL))""",(gid,))
    for run in runs:
        node=next((n for n in json.loads(run["milestones_json"]) if n["id"]==rule["counter"]),None)
        if not node or goal_progress.normalize(node.get("progress_plan"))!=rule["plan"]:
            continue
        node.pop("progress_report",None)
        goal_progress.attach(db,dict(id=run["child"],line=run["line"],nodes=[node]),root)
        if node.get("progress_report"):
            measured(db,run["child"],node,node["progress_report"]["value"])


def _fire(db, row, stamp):
    from . import goals_plans as gp
    gid=row["root"]
    if check_stop(db,gid,stamp):
        return False
    goal=db.execute("SELECT g.*,s.status FROM goals g JOIN goal_specs s ON g.id=s.goal WHERE g.id=?",(gid,)).fetchone()
    if not goal or goal["status"]=="archived":
        _stop(db,gid,"archived")
        return False
    if goal["status"] in ("paused","planning"):
        return False
    template=json.loads(row["template"])
    if (goal["line"]!=template["line"] or template["binding"]!=[
            _generation(db,"line:"+goal["line"]),_generation(db,"bot:"+template["owner_bot_id"])]):
        raise Problem("工作线或 Bot 绑定已变化，请重新确认周期")
    rule=json.loads(row["rule"])
    zone=schedules._resolve_tz(rule["timezone"])
    today=datetime.fromtimestamp(stamp,zone)
    date=today.date()-timedelta(days=(today.isoweekday()-rule["weekday"])%7)
    hour,minute=schedules._parse_hhmm(rule["time_of_day"])
    slot=datetime.combine(date,datetime.min.time(),zone).replace(hour=hour,minute=minute)
    if slot.timestamp()>stamp:
        slot-=timedelta(days=7)
    key=slot.date().isoformat()
    future=schedules.compute_next_run(rule,stamp)
    db.execute("UPDATE goal_repeats SET next_at=?,error='' WHERE root=?",(future,gid))
    if int(slot.timestamp())<row["next_at"] or (rule.get("deadline") and slot.timestamp()>=rule["deadline"]):
        return False
    if not db.execute("INSERT OR IGNORE INTO goal_runs(root,slot,scheduled) VALUES(?,?,?)",
                      (gid,key,int(slot.timestamp()))).rowcount:
        return False
    window=(slot-timedelta(days=7)).isoformat(timespec="minutes")+" — "+slot.isoformat(timespec="minutes")
    note=f"本轮统计窗口 {window}，按本轮最新授权数据处理，跨轮去重。{rule['instructions']}"
    child=gp.launch_goal(db,dict(template,title=template["title"][:155]+" · "+key,
        mode="planning",start_date=key,brief=note+"\n"+template["brief"]))["goal"]
    db.execute("UPDATE goal_runs SET child=?,note=? WHERE root=? AND slot=?",(child["id"],note,gid,key))
    gp.goal_action(db,dict(action="finalize",id=child["id"],revision=child["revision"]))
    return True


def tick(db,stamp,root=None):
    count=0
    for row in rows(db,"SELECT * FROM goal_repeats WHERE status IN ('active','paused','armed')"):
        db.execute("SAVEPOINT goal_slot")
        try:
            if row["status"]=="active":
                _sync_counter(db,row["root"],root)
            if not check_stop(db,row["root"],stamp) and row["status"]=="active" and row["next_at"]<=stamp:
                count+=int(_fire(db,row,stamp))
        except Exception as exc:
            db.execute("ROLLBACK TO goal_slot")
            msg=str(exc)[:200] if isinstance(exc,Problem) else "周期创建失败，请检查方案"
            db.execute("UPDATE goal_repeats SET status='paused',error=? WHERE root=?",(msg,row["root"]))
        finally:
            db.execute("RELEASE goal_slot")
    return count
