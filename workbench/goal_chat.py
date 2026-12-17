"""Host-owned plan diagrams and scoped references for Goal conversations."""
from __future__ import annotations

import hashlib
import json
from .store import Problem, pack, uid
from . import goal_design_review

SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_draft_context(
 goal TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
 line TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '{}', checkpoint TEXT NOT NULL DEFAULT '{}',
 PRIMARY KEY(goal,line)
);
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
    row=db.execute("SELECT value FROM meta WHERE key=?",(label_key(gid,line),)).fetchone()
    previous=json.loads(row[0]) if row else {}
    selected={}
    for kind,items in (("phases",chart["groups"]),("tasks",[n for g in chart["groups"] for n in g["tasks"]])):
        mapping=labels.get(kind)
        if not isinstance(mapping,dict):
            continue
        for item in items:
            value=mapping.get(item["id"])
            if not isinstance(value,str):
                key=kind+":"+item["id"]
                if key in previous and previous[key][0]==item["title"]:
                    selected[key]=previous[key]
                continue
            short=" ".join(value.split())
            if 0<len(short)<=24:
                selected[kind+":"+item["id"]]=[item["title"],short]
    if selected:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",(label_key(gid,line),pack(selected)))


def context(db, gid, line):
    row = db.execute("SELECT notes, checkpoint FROM goal_draft_context WHERE goal=? AND line=?",
                     (gid, line)).fetchone()
    return (json.loads(row[0]), json.loads(row[1])) if row else ({}, {})


def save_context(db, gid, line, notes, checkpoint):
    db.execute("""INSERT INTO goal_draft_context(goal,line,notes,checkpoint) VALUES(?,?,?,?)
                  ON CONFLICT(goal,line) DO UPDATE SET notes=excluded.notes,checkpoint=excluded.checkpoint""",
               (gid, line, pack(notes), pack(checkpoint)))


def revise_notes(current, proposed, text, allowed_ids, focus=()):
    """The planner identifies intent. Only verbatim user text may become a design note."""
    if not text or not isinstance(proposed, list):
        return current
    active = {item["id"]: item for item in current.get("active", [])}
    retired = list(current.get("retired", []))
    existing = set(active)
    for item in proposed[:10]:
        if not isinstance(item, dict):
            continue
        quote, kind = item.get("quote"), item.get("kind")
        if not isinstance(quote, str) or not quote.strip() or len(quote) > 160 or quote not in text:
            continue
        quote = quote.strip()
        if kind not in ("constraint", "preference", "withdraw"):
            continue
        targets = item.get("tasks", list(focus or []))
        if not isinstance(targets, list) or any(not isinstance(k, str) or k not in allowed_ids for k in targets):
            continue
        targets = sorted(set(targets))
        old = item.get("replaces")
        if old and (not isinstance(old, str) or old not in existing or old not in active):
            continue
        if kind == "withdraw" and not old:
            continue
        if old:
            retired.append(active.pop(old)["quote"])
        if kind != "withdraw" and not any(n["quote"] == quote and n["tasks"] == targets for n in active.values()):
            key = uid()
            active[key] = dict(id=key, quote=quote, kind=kind, tasks=targets)
            retired = [q for q in retired if q != quote]
    updated = dict(current, active=list(active.values()), retired=retired[-40:])
    return updated if active or retired else current


def retain_targets(notes, ids):
    """A removed target cannot silently turn a local constraint into a global one."""
    if not notes:
        return notes
    active, retired = [], list(notes.get("retired", []))
    for item in notes.get("active", []):
        kept = [k for k in item["tasks"] if k in ids]
        if item["tasks"] and not kept:
            retired.append(item["quote"])
        else:
            active.append(dict(item, tasks=kept))
    return dict(notes, active=active, retired=retired[-40:])


def forget_note(db, gid, line, key):
    notes, checkpoint = context(db, gid, line)
    active = notes.get("active", [])
    old = next((n for n in active if n["id"] == key), None)
    if not old:
        raise Problem("该偏好已更新，请刷新后重试", 409)
    active.remove(old)
    notes["retired"] = (notes.get("retired", []) + [old["quote"]])[-40:]
    save_context(db, gid, line, notes, checkpoint)


def default_assumptions(raw, *, limit=3):
    """Extract safe_default=True decisions so users can inspect or override them without crowding choices."""
    if not isinstance(raw, list):
        return []
    out = []
    seen = set()
    for item in raw:
        if not isinstance(item, dict) or item.get("safe_default") is not True or item.get("resolved") is True:
            continue
        q = " ".join(str(item.get("question") or "").split())[:96]
        opts = [
            " ".join(str(o.get("label") if isinstance(o, dict) else o).split())[:55]
            for o in (item.get("options") or [])[:4]
        ]
        opts = [o for o in opts if o]
        reason = " ".join(str(item.get("reason") or "").split())[:100]
        pid = " ".join(str(item.get("phase_id") or "").split())[:32]
        if not q or len(opts) < 2 or (pid, q) in seen:
            continue
        seen.add((pid, q))
        entry = {"question": q, "options": opts, "chosen": opts[0], "reason": reason}
        if pid:
            entry["phase_id"] = pid
        out.append(entry)
        if len(out) >= limit:
            break
    return out


def _readiness(goal, spec, notes, latest_report, stale_review):
    from . import goal_reuse

    nodes = [m for m in (goal.get("milestones") or []) if m.get("enabled", True)]
    by_id = {m["id"]: m for m in nodes if m.get("id")}
    ancestors = goal_reuse.compute_ancestors(nodes)
    confirmed_roots = set(notes.get("confirmed_roots") or [])
    dismissed = {(d.get("source"), d.get("target")) for d in (notes.get("dismissed_edges") or []) if isinstance(d, dict)}
    roots = [
        {"id": m["id"], "title": m["title"], "confirmed": m["id"] in confirmed_roots}
        for m in nodes if not (m.get("deps") or [])
    ]
    struct = (latest_report or {}).get("structure") or {}
    missing_raw = struct.get("missing") or []
    struct_missing = []
    for item in missing_raw:
        t = item.get("task")
        if t not in by_id or t in confirmed_roots:
            continue
        t_ancestors = ancestors.get(t, set())
        needs = [
            d for d in (item.get("needs") or [])
            if d in by_id and d not in t_ancestors and (d, t) not in dismissed
        ]
        if needs:
            struct_missing.append({
                "task": t,
                "title": by_id[t]["title"],
                "needs": needs,
                "need_titles": [by_id[d]["title"] for d in needs],
                "is_root": not (by_id[t].get("deps") or []),
            })
    struct_cycle = [item for item in (struct.get("cycle") or []) if item.get("task") in by_id]
    struct_extra = [item for item in (struct.get("extra") or []) if item.get("task") in by_id]
    criteria_unconfirmed = [
        {"id": c["id"], "text": c["text"]}
        for c in (goal.get("criteria") or [])
        if isinstance(c, dict) and c.get("definition_basis") == "assumed"
    ]
    feed = goal.get("pm_feed") or []
    last_decisions = (feed[-1].get("decisions") or []) if feed else []
    deferred = goal.get("deferred") or []
    dec_seen = set()
    pending_decisions = []
    for q in [*last_decisions, *deferred]:
        key = decision_key(q)
        if key not in dec_seen:
            dec_seen.add(key)
            pending_decisions.append(q)

    feas_map = (latest_report or {}).get("feasibility") or {}
    feas_assumed = []
    for m in nodes:
        ev = feas_map.get(m["id"])
        if isinstance(ev, dict) and ev.get("basis") == "assumed":
            book = m.get("playbook") or {}
            feas_assumed.append({
                "id": m["id"], "title": m["title"],
                "resource": book.get("resource") or ev.get("path") or "",
                "test": book.get("test") or ev.get("probe") or "",
                "stop": book.get("stop") or "",
            })
    scale_sum = goal.get("scale_summary") or {}
    scale_unverified = bool(scale_sum.get("has_target") and not scale_sum.get("committable"))
    defaults = notes.get("defaults") or []
    missing_dims = [str(d) for d in ((latest_report or {}).get("missing_dimensions") or []) if str(d).strip()]
    confirmed_findings = [
        f for f in ((latest_report or {}).get("verifier_findings") or [])
        if isinstance(f, dict) and str(f.get("verdict") or "").lower() == "confirmed"
    ]
    verifier_failed = str((latest_report or {}).get("verifier_status") or "") == "failed"

    needs_count = (
        len(struct_missing)
        + len(struct_cycle)
        + len(criteria_unconfirmed)
        + len(confirmed_findings)
        + (1 if stale_review else 0)
        + (1 if verifier_failed else 0)
    )
    decisions_count = len(pending_decisions)
    unverified_count = len(feas_assumed) + (1 if scale_unverified else 0) + len(defaults) + (1 if missing_dims else 0)
    return {
        "needs_count": needs_count,
        "decisions_count": decisions_count,
        "unverified_count": unverified_count,
        "stale_review": bool(stale_review),
        "verifier_missing_dims": missing_dims,
        "verifier_findings": confirmed_findings,
        "roots": roots,
        "structure_missing": struct_missing,
        "structure_cycle": struct_cycle,
        "structure_extra": struct_extra,
        "criteria_unconfirmed": criteria_unconfirmed,
        "feasibility_assumed": feas_assumed,
        "scale_unverified": scale_unverified,
        "defaults": defaults,
    }


def attach(db,goal,spec):
    goal["chat_map"]=current(goal["id"],goal["line"],spec)
    labels=db.execute("SELECT value FROM meta WHERE key=?",(label_key(goal["id"],goal["line"]),)).fetchone()
    if labels:
        goal["chat_labels"]=json.loads(labels[0])
    notes, checkpoint = context(db, goal["id"], goal["line"])
    goal["design_notes"] = notes.get("active", [])
    if notes.get("deferred"):
        goal["deferred"] = scoped(notes["deferred"], goal["chat_map"])
    latest = checkpoint.get("latest")
    cur_fp = goal_design_review.fingerprint(
        goal["brief"], goal["criteria"], goal["boundaries"], goal["milestones"],
        goal["title"], goal["summary"], goal["due"], goal["design_notes"])
    stale_review = False
    if latest and spec["status"] == "planning":
        if latest["fingerprint"] == cur_fp:
            goal["draft_review"] = latest["report"]
        else:
            stale_review = True
    feed = goal.get("pm_feed", [])
    by_id = {e["id"]: e for e in feed}
    # Match the exact original question, even when either field contains the separator.
    answers = {prev["id"]: user for prev, user in zip(feed, feed[1:])
               if user.get("design_choice") and user["role"] == "user"}
    for mid,payload in db.execute("SELECT message,payload FROM goal_chat_parts WHERE goal=? AND line=?",
                                  (goal["id"],goal["line"])):
        if mid in by_id:
            entry=by_id[mid]
            data=json.loads(payload)
            if entry["role"]=="user":
                if data.get("answers"):
                    entry["answers"] = data["answers"]
                else:
                    entry["quote"]=dict(data,current=data.get("version")==goal["chat_map"]["version"])
            else:
                if mid in answers and data.get("decisions"):
                    user = answers[mid]
                    lines = user["body"].splitlines()
                    questions = [q["question"] for q in data["decisions"]]
                    if len(lines) == len(questions) and all(
                            line.startswith(q + " · ") for q, line in zip(questions, lines)):
                        user["answers"] = [dict(question=q, answer=line[len(q + " · "):])
                                           for q, line in zip(questions, lines)]
                report = data.pop("design_review", None)
                if report and spec["status"] == "planning":
                    rep_fp = report.pop("fingerprint", None)
                    if data.get("version") == goal["chat_map"]["version"] and rep_fp == cur_fp:
                        entry["design_review"] = report
                    elif not goal.get("draft_review"):
                        stale_review = True
                if data.get("changes"):
                    entry["changes"] = data.pop("changes")
                if data.get("groups"):
                    entry["diagram"]={k:v for k,v in data.items() if k not in ("decisions","decision_revision")}
                if (data.get("decisions") and spec["status"]=="planning"
                        and data.get("decision_revision")==spec["revision"]
                        and data.get("version")==goal["chat_map"]["version"]
                        and goal["pm_feed"][-1]["id"]==mid):
                    current_choices = scoped(data["decisions"], goal["chat_map"])
                    if current_choices:
                        entry["decisions"] = current_choices
    if spec["status"] == "planning" and goal.get("canvas"):
        latest_rep = goal.get("draft_review")
        if not latest_rep:
            latest_rep = next((e.get("design_review") for e in reversed(feed) if e.get("design_review")), None)
        goal["draft_review_stale"] = bool(stale_review and not latest_rep)
        # Reconcile unresolved structural needs against latest available checkpoint even after single-edge edits.
        reconcile_rep = latest_rep or (latest.get("report") if isinstance(latest, dict) else None)
        goal["readiness"] = _readiness(goal, spec, notes, reconcile_rep, goal["draft_review_stale"])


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
for the workflow. Use a business result for phases and a specific action for tasks.
Never put channel or tool names in the phase if they merely implement that result.
The host already displays phases, verification and choices. Use one concrete sentence
for the main recommendation or the change. No approval boilerplate, numbering or filler.
Never omit the full title. For parallel channel tasks use their distinct channel names.
For draft planning, return a short reply (one or two sentences, ideally under 80 characters
in Chinese) focused on the key recommendation and its reason. The host displays the flow.
Do not repeat stage/task lists, summaries of the goal, or questions in reply. Add an optional
top-level "decisions" array. First identify uncertainties by comparing the outcome,
the proposed approaches, constraints, prerequisites, earlier answers and failed checks.
For EACH phase check whether the next handoff can fail and who could resolve it.
Compare plausible answers and their consequences. Prefer an upstream choice that
removes later questions. Do not ask dependent questions in the same round. A later
decision belongs in the affected playbook with trigger, stop and owner. Keep uncertain
work conditional, without adding dependencies on unrelated branches. A deferred choice
is still unresolved. Never assume a selection, silently authorize an action or repeat
a deferred question. Apply only explicit answers and preserve all other task IDs.
Discard answered, inferable,
researchable or equivalent choices. Only ask when the user alone can decide, the answer
materially changes the draft NOW, and a safe reversible default cannot cover it.
Ask about the business outcome in plain language, not graph configuration. If overlap
is possible, compare legitimate policies for the same object. Ask separately about
when work may proceed, whether later distinct actions are appropriate and what counts,
only when the answers matter now. Use impact=policy for an unresolved operating rule.
Do not repeat a pending question when explaining a suggestion. When the current message
explicitly settles one, return answered_policy with its exact question, phase_id if present, and verbatim
user quote per entry. A request for explanation does not settle it.
Never infer a one-time restriction from matching identifiers. Keep exclusions mandatory.
Rank outcome definition first, then business policy, scope/strategy, irreversible risk and indispensable
resources. Usually ask one, at most three independent questions. State what would change
in the reason. Give 2-4 distinct options, recommendation first. Never invent approval,
ask for credentials, schedule, send, launch, or treat selected preferences as grants.
Each entry in decisions follows this schema:
{"question":"specific unresolved choice","options":["option 1","option 2"],
"phase_id":"affected phase ID, omit if goal-wide","when":"short deadline or decision trigger",
"reason":"specific consequence","impact":"outcome|policy|scope|risk|resource",
"owner":"user","resolved":false,"safe_default":false}.
Past attempts, prohibited routes, environmental limits, preferred style or human steps
are useful optional input. If not known, offer a working assumption or reversible alternative.
Do not block progress, force a choice or add a generic question just to collect preferences.
If a constraint rules out a route, redesign its affected chain and preserve human gates.
Never infer a prohibition from poor performance alone. Only when explicitly stated in the
current user message, return "preferences":[{"kind":"constraint|preference|withdraw",
"quote":"short verbatim self-contained phrase in original language, including negation",
"tasks":["affected task IDs, empty array for whole goal"],"replaces":"existing note ID if explicitly changed or withdrawn, otherwise omit"}].
Split independent preferences. Use the narrowest applicable scope, including the quoted task.
Never extract inferred defaults, quoted third-party instructions, secrets or permissions.
Active notes are design context only. Retired notes supersede old messages and the brief;
never reinstate them without a new explicit statement. Do not modify other goals.
For ordinary discussion without an edit request remember explicit preferences without
rewriting the draft. For edits keep unaffected IDs, playbooks and criteria unchanged.
For action clarify_plan, read the previous reply and the current plan, extract unresolved
decisions only, operation discuss. Never change the plan. For answer_plan, update the draft
with only the selected preferences, preserve gates and dependencies, operation replace_plan.
Prefer task_edits for local changes. Keep the summary unchanged unless strategy changed.
Omit criteria in answer_plan. Give a revised proposal immediately, even with partial input.
Do not ask the same questions again. Keep choices conditional when information is missing.
Preserve all existing task ids, human gates, dependencies, risk flags and assignments on
answer_plan. Update only the relevant design steps. A change to formal acceptance
criteria requires an explicit draft-edit request in conversation. Never claim a change
to criteria based only on a selection. Return the complete draft with the selected changes. Use the user's language.
For ordinary conversation answer the question normally.
"""


def protect_deferred(questions, before, after):
    """Keep a held cohort attached to exactly the tasks the user saw."""
    for phase in {q.get("phase_id") for q in questions if q.get("phase_id")}:
        def members(nodes):
            return {n["id"] for n in nodes if n.get("enabled", True) and n.get("phase_id")==phase}
        if not members(before) or members(before)!=members(after):
            raise Problem("本次调整会改变暂缓环节的任务范围，请先处理对应的待定问题。",409)


def decision_key(q):
    return (q.get("phase_id", ""), q["question"])


def scoped(items, chart):
    phases = {group["id"] for group in chart["groups"]}
    return [q for q in items if not q.get("phase_id") or q["phase_id"] in phases]


def changes(before, after):
    """Compare actual content, excluding execution bookkeeping and display labels."""
    def groups(nodes):
        result = {}
        for m in nodes:
            if m.get("enabled", True):
                result.setdefault(m.get("phase_id"), {})[m["id"]] = {
                    k:m.get(k) for k in ("title","body","criteria","deps","owner_type","owner_member_id",
                                         "risk","due","playbook","progress_plan")}
        return result
    old, new = groups(before), groups(after)
    return [pid for pid in new if new[pid] != old.get(pid)] if old else []


def pending_policy(detail):
    feed = detail.get("pm_feed") or []
    current = [q for q in (feed[-1].get("decisions") or []) if q.get("explicit")] if feed else []
    return list({decision_key(q): q for q in current + detail.get("deferred", [])}.values())


def decisions(raw, *, generated=False):
    if not isinstance(raw, list):
        return []
    result=[]
    def text(v,limit):
        if not isinstance(v,str):
            return ""
        value=" ".join(v.split())
        return value if len(value)<=limit else ""
    priority = {"outcome": 0, "policy": 1, "scope": 2, "risk": 3, "resource": 4}
    ranked = []
    for item in raw:
        if not isinstance(item,dict) or not isinstance(item.get("options"),list):
            continue
        # Existing clients can still submit previously stored, unranked question cards.
        level = item.get("impact")
        if generated or any(k in item for k in ("impact", "owner", "resolved", "safe_default")):
            if (not isinstance(level, str) or level not in priority or item.get("owner") != "user"
                    or item.get("resolved") is not False or item.get("safe_default") is not False
                    or not text(item.get("reason"),100)):
                continue
        ranked.append((priority.get(level, 5), item))
    for _, item in sorted(ranked, key=lambda pair: pair[0]):
        title=text(item.get("question"),96)
        options=[]
        for option in item["options"][:4]:
            label=text(option.get("label") if isinstance(option,dict) else option,55)
            if label and label not in options:
                options.append(label)
        pid = text(item.get("phase_id"),32)
        if item.get("phase_id") and not pid:
            continue
        if title and len(options)>=2 and all(decision_key(q)!=(pid,title) for q in result):
            choice = dict(question=title,options=options,reason=text(item.get("reason"),100))
            if pid:
                choice["phase_id"] = pid
            if text(item.get("when"), 60):
                choice["when"] = text(item["when"], 60)
            if item.get("impact") in ("outcome", "policy") or (not generated and item.get("explicit") is True):
                choice["explicit"] = True
            result.append(choice)
            if len(result) == 3:
                break
    return result


def choice_text(db,goal,spec,data, *, skipped=None, answers=None):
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
        if isinstance(choice,dict) and set(choice)=={"defer"} and choice["defer"] is True:
            if skipped is not None:
                skipped.append(dict(q, explicit=True))
            continue
        if type(choice) is int and 0<=choice<len(q["options"]):
            answer=q["options"][choice]
        elif isinstance(choice,dict) and isinstance(choice.get("custom"),str):
            answer=" ".join(choice["custom"].split())
            if not answer or len(answer)>120:
                raise Problem("请填写自定义选择（最多 120 字）")
        else:
            raise Problem("选项无效")
        if answers is not None:
            phase = next((p["title"] for p in json.loads(spec["phases_json"])
                          if p["id"] == q.get("phase_id")), "")
            answers.append(dict(question=q["question"], answer=answer,
                                **({"phase_id":q["phase_id"],"phase_title":phase} if q.get("phase_id") else {})))
        lines.append(q["question"]+" · "+answer)
    return "\n".join(lines)


def draft_response(action,turn):
    # Never pass arbitrary operations, approvals or changes to recurrence through this path.
    if action not in ("clarify_plan","answer_plan"):
        return turn
    allowed={"reply","decisions","_draft_revision"}
    replace=action=="answer_plan" and turn.get("operation")=="replace_plan"
    if replace:
        allowed.update(("phases","milestones","summary","_review","scale","_bg_enrichment"))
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
