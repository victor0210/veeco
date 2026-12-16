"""Host-owned plan diagrams and scoped references for Goal conversations."""
from __future__ import annotations

import hashlib
import json
from .store import Problem, pack
from . import goal_design_review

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


def label_key(gid,line):
    return "goal_chat_labels:"+line+":"+gid


def save_labels(db,gid,line,chart,labels):
    """Presentation only. Never replace task titles, identity or dependencies."""
    selected={}
    for kind,items in (("phases",chart["groups"]),("tasks",[n for g in chart["groups"] for n in g["tasks"]])):
        mapping=labels.get(kind)
        if not isinstance(mapping,dict):
            continue
        for item in items:
            value=mapping.get(item["id"])
            if not isinstance(value,str):
                continue
            short=" ".join(value.split())
            if 0<len(short)<=24:
                selected[kind+":"+item["id"]]=[item["title"],short]
    if selected:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",(label_key(gid,line),pack(selected)))


def attach(db,goal,spec):
    goal["chat_map"]=current(goal["id"],goal["line"],spec)
    labels=db.execute("SELECT value FROM meta WHERE key=?",(label_key(goal["id"],goal["line"]),)).fetchone()
    if labels:
        goal["chat_labels"]=json.loads(labels[0])
    by_id={e["id"]:e for e in goal.get("pm_feed",[])}
    for mid,payload in db.execute("SELECT message,payload FROM goal_chat_parts WHERE goal=? AND line=?",
                                  (goal["id"],goal["line"])):
        if mid in by_id:
            entry=by_id[mid]
            data=json.loads(payload)
            if entry["role"]=="user":
                entry["quote"]=dict(data,current=data.get("version")==goal["chat_map"]["version"])
            else:
                report = data.pop("design_review", None)
                if (report and spec["status"] == "planning" and data.get("version") == goal["chat_map"]["version"]
                        and report.pop("fingerprint", None) == goal_design_review.fingerprint(
                            goal["brief"], goal["criteria"], goal["boundaries"], goal["milestones"],
                            goal["title"], goal["summary"], goal["due"])):
                    entry["design_review"] = report
                if data.get("groups"):
                    entry["diagram"]={k:v for k,v in data.items() if k not in ("decisions","decision_revision")}
                if (data.get("decisions") and spec["status"]=="planning"
                        and data.get("decision_revision")==spec["revision"]
                        and data.get("version")==goal["chat_map"]["version"]
                        and goal["pm_feed"][-1]["id"]==mid):
                    entry["decisions"]=data["decisions"]


def save(db,gid,line,feed,parts):
    if not parts:
        return
    db.executemany("INSERT INTO goal_chat_parts(goal,line,message,payload) VALUES (?,?,?,?)",
                   [(gid,line,mid,pack(value)) for mid,value in parts.items()])
    ids=[entry["id"] for entry in feed[-40:]]
    db.execute("DELETE FROM goal_chat_parts WHERE goal=? AND line=? AND message NOT IN ("+
               ",".join("?" for _ in ids)+")",[gid,line,*ids])

# Suggestions come from the planner. Only host-validated choices can return as a draft edit.
CHOICE_RULES = """
Each phase and milestone in a plan needs a short_title (2-7 CJK characters or 1-3 words)
for a small diagram. Use the action and distinguishing channel, no numbering or filler.
Never omit the full title. For parallel channel tasks use their distinct channel names.
For draft planning, return a short reply (one or two sentences, ideally under 80 characters
in Chinese) focused on the key recommendation and its reason. The host displays the flow.
Do not repeat stage/task lists, summaries of the goal, or questions in reply. Add an optional
top-level "decisions" array ONLY when real planning choices remain. Usually ask just one concrete question. Group up to three only if independent
answers are necessary now. Do not ask about equivalent implementation details. Each must have 2-4 short options, the
recommended one FIRST, and one short reason:
"decisions":[{"question":"Which audience first?","options":["Existing readers","New readers"],"reason":"Existing readers can give earlier feedback."}].
Offer useful defaults rather than asking the user to design the plan. Do not bundle unrelated
choices or repeat already resolved questions. No credentials, authorization, scheduling,
dispatch, acceptance or sending actions in options. All choices are design preferences.
For action clarify_plan, read the previous reply and the current plan, extract unresolved
decisions only, operation discuss. Never change the plan. For answer_plan, update the draft
with only the selected preferences, preserve gates and dependencies, operation replace_plan.
Preserve all existing task ids, human gates, dependencies, risk flags and assignments on
answer_plan. Return the complete draft with the selected changes. Use the user's language.
For ordinary conversation answer the question normally.
"""


def decisions(raw):
    if not isinstance(raw, list):
        return []
    result=[]
    def text(v,limit):
        if not isinstance(v,str):
            return ""
        value=" ".join(v.split())
        return value if len(value)<=limit else ""
    for item in raw[:3]:
        if not isinstance(item,dict) or not isinstance(item.get("options"),list):
            continue
        title=text(item.get("question"),96)
        options=[]
        for option in item["options"][:4]:
            label=text(option.get("label") if isinstance(option,dict) else option,55)
            if label and label not in options:
                options.append(label)
        if title and len(options)>=2 and all(q["question"]!=title for q in result):
            result.append(dict(question=title,options=options,reason=text(item.get("reason"),100)))
    return result


def choice_text(db,goal,spec,data):
    if (spec["status"]!="planning" or data.get("revision")!=spec["revision"]
            or data.get("attachment_ids") or data.get("focus_id") or not data.get("request_id")):
        raise Problem("方案已更新，请重新核对待确认项",409)
    if data["action"]=="clarify_plan":
        return "提炼待确认项" if data.get("locale")!="en" else "Identify open decisions"
    gid=goal.get("id") or spec["goal"]
    last=json.loads(spec["pm_feed_json"])[-1:] or [{}]
    mid=data.get("message_id")
    if not mid or last[0].get("id")!=mid or last[0].get("role")!="vixi":
        raise Problem("这组选择已过期，请核对最新方案",409)
    row=db.execute("SELECT payload FROM goal_chat_parts WHERE goal=? AND line=? AND message=?",
                   (gid,goal["line"],mid)).fetchone()
    card=json.loads(row[0]) if row else {}
    questions=card.get("decisions") or []
    selected=data.get("selections")
    if (not questions or card.get("decision_revision")!=spec["revision"] or
            card.get("version")!=current(gid,goal["line"],spec)["version"] or
            not isinstance(selected,list) or len(selected)!=len(questions)):
        raise Problem("请重新核对当前方案的选择",409)
    lines=[]
    for q,choice in zip(questions,selected):
        if type(choice) is int and 0<=choice<len(q["options"]):
            answer=q["options"][choice]
        elif isinstance(choice,dict) and isinstance(choice.get("custom"),str):
            answer=" ".join(choice["custom"].split())
            if not answer or len(answer)>120:
                raise Problem("请填写自定义选择（最多 120 字）")
        else:
            raise Problem("选项无效")
        lines.append(q["question"]+" · "+answer)
    return "\n".join(lines)


def draft_response(action,turn):
    # Never pass arbitrary operations, approvals or changes to recurrence through this path.
    if action not in ("clarify_plan","answer_plan"):
        return turn
    allowed={"reply","decisions","_draft_revision"}
    replace=action=="answer_plan" and turn.get("operation")=="replace_plan"
    if replace:
        allowed.update(("phases","milestones","summary","_review"))
    return dict({k:v for k,v in turn.items() if k in allowed},operation="replace_plan" if replace else "discuss")


def check_revision(before,after):
    """A choice is not permission to drop tasks, remove gates, or reassign people."""
    current={m["id"]:m for m in after if m.get("enabled",True)}
    for original in before:
        if not original.get("enabled",True):
            continue
        node=current.get(original["id"])
        if not node or not set(original.get("deps") or []) <= set(node.get("deps") or []):
            raise Problem("新草稿缺少已有任务或前置关系，已保留原方案。请在对话中核对调整。",409)
        rerouted = original.get("owner_type")=="external" and any(
            node.get(field,"")!=original.get(field,"") for field in ("owner_label","owner_capability"))
        if (rerouted or node.get("owner_type")!=original.get("owner_type") or
                node.get("owner_member_id","")!=original.get("owner_member_id","") or
                node.get("owner_feishu_open_id","")!=original.get("owner_feishu_open_id","") or
                original.get("risk") in ("write","external") and node.get("risk")!=original["risk"]):
            raise Problem("执行方或操作边界有变化，已保留原方案。请先核对执行安排。",409)
