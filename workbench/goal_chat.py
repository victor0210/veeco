"""Host-owned plan diagrams and scoped references for Goal conversations."""
from __future__ import annotations

import hashlib
import json
from .store import Problem, pack

SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_chat_parts(
 goal TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
 line TEXT NOT NULL, message TEXT NOT NULL, payload TEXT NOT NULL,
 PRIMARY KEY(goal,line,message)
);
"""


def diagram(gid, line, phases, tasks):
    groups = {p["id"]: {"id":p["id"], "title":p["title"], "tasks":[]}
              for p in phases if p.get("id")}
    first = next(iter(groups), "p1")
    definitions = []
    for t in tasks:
        if not t.get("enabled", True):
            continue
        pid = t.get("phase_id") or first
        group = groups.setdefault(pid, dict(id=pid, title=t.get("phase_title") or pid, tasks=[]))
        group["tasks"].append(dict(id=t["id"], title=t["title"], deps=t.get("deps") or []))
        definitions.append([t.get(k) for k in ("body","criteria","owner_type","owner_member_id",
                                               "progress_plan","risk","flow","playbook")])
    visible = [g for g in groups.values() if g["tasks"]]
    value = json.dumps([gid,line,visible,definitions],sort_keys=True,ensure_ascii=False)
    return dict(groups=visible, version=hashlib.sha256(value.encode()).hexdigest()[:24])


def current(gid,line,spec):
    return diagram(gid,line,json.loads(spec["phases_json"]),json.loads(spec["milestones_json"]))


def reference(chart, data, revision):
    """Resolve titles and membership from this goal only. UI labels are not trusted."""
    kind, key = data.get("focus_kind"), data.get("focus_id")
    version = data.get("focus_version")
    if version is not None and (version!=chart["version"] or data.get("revision")!=revision):
        raise Problem("流程已更新，请从当前方案重新引用",409)
    if kind not in ("group","task") or not isinstance(key,str) or not key:
        raise Problem("请选择有效的环节或任务",409)
    for group in chart["groups"]:
        if kind=="group" and key==group["id"]:
            return dict(kind=kind,id=key,title=group["title"],version=chart["version"]),[t["id"] for t in group["tasks"]]
        if kind=="task":
            for task in group["tasks"]:
                if task["id"]==key:
                    return dict(kind=kind,id=key,title=task["title"],version=chart["version"]),[key]
    raise Problem("当前讨论对象已变化，请重新选择",409)


def attach(db,goal,spec):
    goal["chat_map"]=current(goal["id"],goal["line"],spec)
    by_id={e["id"]:e for e in goal.get("pm_feed",[])}
    for mid,payload in db.execute("SELECT message,payload FROM goal_chat_parts WHERE goal=? AND line=?",
                                  (goal["id"],goal["line"])):
        if mid in by_id:
            entry=by_id[mid]
            data=json.loads(payload)
            if entry["role"]=="user":
                entry["quote"]=dict(data,current=data.get("version")==goal["chat_map"]["version"])
            else:
                entry["diagram"]=data


def save(db,gid,line,feed,parts):
    if not parts:
        return
    db.executemany("INSERT INTO goal_chat_parts(goal,line,message,payload) VALUES (?,?,?,?)",
                   [(gid,line,mid,pack(value)) for mid,value in parts.items()])
    ids=[entry["id"] for entry in feed[-40:]]
    db.execute("DELETE FROM goal_chat_parts WHERE goal=? AND line=? AND message NOT IN ("+
               ",".join("?" for _ in ids)+")",[gid,line,*ids])
