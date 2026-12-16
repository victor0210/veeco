"""Execution invariants for opt-in Goal canvases. Reuse the ordinary task queue."""
from __future__ import annotations

import json
from . import goal_progress
from .store import Problem, now, pack, task_action, task_phases


MAX_TASKS = 40
PLAN_RULES = goal_progress.RULES + f"""
If the user requests a recurring weekly workflow, include a top-level repeat_plan object
with weekday (Monday=1), time_of_day (HH:MM), instructions for the current weekly window,
and optional until (YYYY-MM-DDTHH:MM), counter (count task id) and limit (cumulative).
Only suggest explicitly requested stop conditions. Explain that activation needs confirmation.
The entire graph repeats. Put one-time setup in questions or boundaries, NOT in recurring
nodes. Do not say that only a subset will run. Each run starts fresh with an independent
counter. Include only actual input instructions, not scheduling commands. Keep acquisition in an
agent task when authorized, and keep manual gates for EACH external action. Never assume
a data source is connected or that recurrence was enabled.

Both canvas and tree consume exactly one Goal > phases > tasks graph.
A phase groups tasks for display, never a scheduling barrier or dependency endpoint.
Every task needs a stable unique id, phase_id and deps listing IDs of only its direct
prerequisite tasks (max 8). Include intra-phase links. No dependency means [].
Separate independently deliverable sources, channels, regions or batches into concrete
tasks, not a list in one task's body. Carry each branch independently through downstream
handoffs. For example A.collect -> A.verify -> A.review and B.collect -> B.verify ->
B.review share only real prerequisites. A.review must not wait for B.verify. Only genuine
joins such as the final aggregate report wait for all relevant branches. Break slow work
into finite deliverable batches. Each handoff names its artifact and acceptance check.
Keep human review and existing safety boundaries. Never automate external sends or payments.
When the user chooses all branches proposed earlier, materialize each branch in the graph,
preserve their names and verify your reply against the returned tasks and deps. Do not
claim a branch exists if it only appears in prose. Max {MAX_TASKS} tasks. If it will not
fit, discuss a smaller first batch; never silently omit branches. Reply in the user's language.
"""


def dependency_ids(ids):
    if not isinstance(ids, list) or len(ids) > 8:
        raise Problem("每项任务最多 8 个前置，请拆分汇总任务")
    clean = [str(i).strip() for i in ids]
    if len(set(clean)) != len(clean) or any(not i or len(i) > 32 for i in clean):
        raise Problem("前置任务标识重复或无效")
    return clean


def require_ready_inputs(nodes, node, spec):
    if spec["status"] not in ("active", "blocked", "review"):
        raise Problem("请先启动或恢复专项", 409)
    done = {n["id"] for n in nodes if n.get("enabled", True) and n.get("status") == "done"}
    if not set(node.get("deps") or []) <= done:
        raise Problem("请先完成这项任务的直接前置", 409)


def check_graph(nodes):
    if not isinstance(nodes, list) or len(nodes) > MAX_TASKS:
        raise Problem(f"单次方案最多 {MAX_TASKS} 项任务，请先拆出一批")
    graph = {}
    for i, node in enumerate(nodes):
        if not isinstance(node, dict) or not str(node.get("title") or "").strip():
            raise Problem("请为每项任务填写标题")
        key = str(node.get("id") or f"m{i+1}").strip()
        deps = node.get("deps") or []
        if not key or key in graph or len(key) > 32 or not isinstance(deps, list) or len(deps) > 8:
            raise Problem("任务标识重复或前置无效（每项最多 8 个前置）")
        graph[key] = {str(d).strip() for d in deps}
        if len(graph[key]) != len(deps):
            raise Problem("同一前置不能重复")
    ready = set()
    while len(ready) < len(graph):
        layer = {key for key, deps in graph.items() if key not in ready and deps <= ready}
        if not layer:
            raise Problem("前置任务缺失或形成循环，请检查交接关系")
        ready.update(layer)


def prepare(nodes, existing=()):
    """Only SQLite can supply task identities, execution status and prior evidence."""
    prior = {m["id"]: m for m in existing}
    result = []
    for node in nodes:
        old = prior.pop(node["id"], None)
        if old and locked(old):
            result.append(old)
            continue
        m = dict(node, task_id="", delegation_id="", delegation_status="", status="pending",
                 excerpt="", wait_text="", enabled=True)
        m.pop("progress", None)
        if old and "progress_plan" not in m and old.get("progress_plan"):
            m["progress_plan"] = old["progress_plan"]
        if not m.get("phase_id"):
            m["phase_id"] = m["id"]
            m["phase_title"] = m["title"][:80]
        if m.get("risk") == "external" or m["owner_type"] == "external":
            m.update(owner_type="me", owner_label="我", owner_tone="warn",
                     owner_member_id="", owner_capability="", owner_feishu_open_id="")
        result.append(m)
    result.extend(m for m in prior.values() if locked(m))
    check_graph(result)
    return result


def locked(node):
    return bool(node.get("task_id") or node.get("delegation_id") or node.get("status") != "pending")


def ready(node, nodes, spec):
    done = {m["id"] for m in nodes if m.get("enabled", True) and m["status"] == "done"}
    return (node.get("enabled", True) and not locked(node)
            and node.get("phase_id") not in json.loads(spec["canvas_holds_json"])
            and set(node.get("deps") or []) <= done)


def dispatch_inputs(db, goal, spec, nodes, node):
    if (spec["status"] not in ("active", "blocked", "review")
            or not ready(node, nodes, spec) or node["owner_type"] != "agent"
            or node.get("risk") == "external"):
        raise Problem("此任务需要人工处理、已启动、被暂停或前置尚未完成", 409)
    return direct_inputs(db, goal, nodes, node)


def direct_inputs(db, goal, nodes, node):
    sources = []
    parts = []
    for parent in nodes:
        if parent["id"] not in node.get("deps", []):
            continue
        tid = parent.get("task_id")
        excerpt = parent.get("excerpt") or "已完成，未提供摘要"
        if tid:
            row = db.execute(
                """SELECT substr(d.body,1,850) AS excerpt
                   FROM tasks t JOIN candidates c ON t.id=c.id LEFT JOIN deliveries d ON d.task=t.id
                   WHERE t.id=? AND t.status='done' AND t.line=? AND c.line=? AND c.goal=?""",
                (tid, goal["line"], goal["line"], goal["id"])).fetchone()
            if not row:
                raise Problem("上游任务未完成或不属于当前专项", 409)
            sources.append(tid)
            excerpt = row["excerpt"] or parent.get("excerpt") or "无交付摘要"
        parts.append(f"【前置交付 · {parent['title']}】\n{excerpt}")
    return sources, "\n\n".join(parts)


def hold_phase(db, gid, spec, nodes, phase, hold):
    """Resume only work paused by this exact hold. Never resume other pauses."""
    if spec["status"] not in ("active", "blocked"):
        raise Problem("请先恢复专项，或等待专项启动", 409)
    branch = [m for m in nodes if phase and m.get("phase_id") == phase]
    if not branch:
        raise Problem("事项不存在", 404)
    holds = json.loads(spec["canvas_holds_json"])
    if (phase in holds) == hold:
        return []
    stopped = []
    prior = holds.pop(phase, {})
    saved = {}
    for n in branch:
        tid = n.get("task_id")
        if not tid:
            continue
        row = db.execute("""SELECT t.status,t.revision FROM tasks t JOIN candidates c ON t.id=c.id
                            JOIN goals g ON g.id=c.goal WHERE c.goal=? AND t.line=g.line
                            AND c.line=g.line AND t.id=?""", (gid, tid)).fetchone()
        if not row:
            raise Problem("事项与任务归属不一致", 409)
        if hold and row["status"] in ("queued", "running", "remote"):
            task_action(db, tid, "pause", {"revision": row["revision"]})
            saved[tid] = db.execute("SELECT revision FROM tasks WHERE id=?", (tid,)).fetchone()[0]
            stopped.append(tid)
        elif not hold and row["status"] == "paused" and prior.get(tid) == row["revision"]:
            task_action(db, tid, "resume", {"revision": row["revision"]})
    if hold:
        holds[phase] = saved
    db.execute("UPDATE goal_specs SET canvas_holds_json=?, revision=revision+1,updated=? WHERE goal=?",
               (pack(holds), now(), gid))
    return stopped


def attach_status(db, goal):
    """Both legacy and canvas goals use the actual task and checklist."""
    from . import task_todolist
    rows = db.execute("""SELECT t.id,t.status,t.reason,t.updated,t.revision,t.stage,c.flow,c.agent
                        FROM tasks t JOIN candidates c ON c.id=t.id
                        WHERE c.goal=? AND c.line=? AND t.line=?""",
                      (goal["id"], goal["line"], goal["line"])).fetchall()
    tasks = {row["id"]: dict(row) for row in rows}
    for n in goal.get("nodes", []):
        t = tasks.get(n.get("task_id"))
        if not t:
            continue
        phases = task_phases(db, t["id"], t["flow"])
        stage = int(t["stage"] or 0)
        t["phase"] = phases[stage] if 0 <= stage < len(phases) and t["status"] != "done" else ""
        t["total"] = len(phases)
        if t["status"] != "done":
            todo = task_todolist.get_todolist(db, t["id"])
            if todo:
                t["todolist"] = {"version": todo["version"], "updated_at": todo["updated_at"],
                                 "items": [{k: step[k] for k in ("title", "status", "stage")} for step in todo["items"]]}
        n["execution"] = t


def unverified(items):
    """A proposed criterion must not import a verdict or evidence."""
    if not isinstance(items, list):
        return items
    fields = {"id", "text", "title", "kind", "verifier", "anti_proxy"}
    return [{k: v for k, v in item.items() if k in fields} if isinstance(item, dict) else item
            for item in items]


def change_link(nodes, phases, data):
    """A draft-only edit. Insertion atomically replaces one task dependency with two."""
    from .store import uid, field
    mode = data.get("operation")
    if mode not in ("add", "remove", "insert", "create"):
        raise Problem("未知连线操作")
    if any(locked(n) or not n.get("enabled", True) for n in nodes) or data.get("task_id"):
        raise Problem("只能改动尚未启动的草稿", 409)
    lookup = {m["id"]:m for m in nodes}
    source, target = str(data.get("source") or ""), str(data.get("target") or "")
    if mode != "create" or source:
        if source not in lookup or source == target:
            raise Problem("请选择不同的有效前置任务")
    if mode != "create":
        if target not in lookup:
            raise Problem("未找到下游任务", 404)
        deps = lookup[target]["deps"]
        if mode == "add":
            if source in deps:
                raise Problem("这两个任务已有交接")
            deps.append(source)
        else:
            if source not in deps:
                raise Problem("原连线已变更", 409)
            deps.remove(source)
    phase = ""
    if mode in ("insert","create"):
        title = field(data, "title", 80)
        phase = "p_" + uid()[:12]
        task_id = "m_" + uid()[:12]
        phases.append({"id":phase, "title":title, "date_range":""})
        nodes.append({"id":task_id, "phase_id":phase, "phase_title":title, "title":title,
                      "body":str(data.get("body") or title).strip()[:2000],
                      "criteria":"完成交付要求并保留可核验依据", "flow":"auto",
                      "owner_type":"agent", "owner_label":"本地 Agent", "owner_tone":"",
                      "status":"pending", "enabled":True, "risk":"low", "task_id":"",
                      "progress_plan":goal_progress.normalize(data.get("progress_plan"), strict=True),
                      "deps":[source] if source else []})
        if mode == "insert":
            deps.append(task_id)
    check_graph(nodes)
    return phase
