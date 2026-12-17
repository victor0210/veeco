"""Execution invariants for opt-in Goal canvases. Reuse the ordinary task queue."""
from __future__ import annotations

import json
import re
from datetime import datetime
from . import goal_progress
from .store import Problem, now, pack, task_action, task_phases


def normalize_cadence(raw, *, strict: bool = False) -> dict:
    """Validate and normalize optional per-node cadence (once | batch | window)."""
    if not raw:
        return {"mode": "once"}
    if not isinstance(raw, dict):
        if strict:
            raise Problem("任务运行节奏格式无效")
        return {"mode": "once"}
    mode = str(raw.get("mode") or "once").strip().lower()
    if mode not in ("once", "batch", "window"):
        if strict:
            raise Problem("仅支持单次、按批或每日窗口节奏")
        return {"mode": "once"}
    if mode == "once":
        return {"mode": "once"}
    if mode == "batch":
        return {"mode": "batch"}
    every = str(raw.get("every") or "day").strip().lower()
    if every != "day":
        if strict:
            raise Problem("定时窗口目前仅支持按天（day）汇总")
        every = "day"
    at_raw = str(raw.get("at") or "18:00").strip()
    m = re.match(r"^(\d{1,2}):(\d{2})$", at_raw)
    if not m or not (0 <= int(m.group(1)) <= 23 and 0 <= int(m.group(2)) <= 59):
        if strict:
            raise Problem("每日窗口截止时间请使用 HH:MM（00:00–23:59）")
        at_raw = "18:00"
    else:
        at_raw = f"{int(m.group(1)):02d}:{int(m.group(2)):02d}"
    return {"mode": "window", "every": "day", "at": at_raw}


def node_cadence_mode(node: dict) -> str:
    return normalize_cadence((node or {}).get("cadence"))["mode"]


def normalize_scale(raw, milestones=()) -> dict:
    """Sanitize optional funnel/capacity scale metadata without assuming unverified metrics."""
    if not isinstance(raw, dict):
        return {}
    try:
        target = float(raw.get("target") or 0)
    except (TypeError, ValueError):
        target = 0.0
    unit = str(raw.get("unit") or "").strip()[:40]
    due = str(raw.get("due") or "").strip()[:20]
    if target <= 0 and not isinstance(raw.get("steps"), list):
        return {}
    node_ids = {str(m.get("id") or "") for m in (milestones or []) if isinstance(m, dict)}
    steps = []
    seen = set()
    for item in (raw.get("steps") or []):
        if not isinstance(item, dict):
            continue
        tid = str(item.get("task_id") or item.get("id") or "").strip()[:32]
        if not tid or tid in seen or (node_ids and tid not in node_ids):
            continue
        seen.add(tid)
        def _pos_float(val):
            try:
                num = float(val)
                return num if num > 0 else None
            except (TypeError, ValueError):
                return None
        cap = _pos_float(item.get("per_day_capacity"))
        bsize = _pos_float(item.get("batch_size"))
        bday = _pos_float(item.get("batches_per_day"))
        try:
            yld = float(item.get("yield")) if item.get("yield") is not None else None
        except (TypeError, ValueError):
            yld = None
        if yld is not None and not (0 < yld <= 1.0):
            yld = None
        basis = str(item.get("basis") or "assumed").strip().lower()
        if basis not in ("given", "derived", "assumed"):
            basis = "assumed"
        step_unit = str(item.get("unit") or "").strip()[:40]
        entry = {"task_id": tid, "basis": basis}
        if cap is not None:
            entry["per_day_capacity"] = cap
        if bsize is not None:
            entry["batch_size"] = bsize
        if bday is not None:
            entry["batches_per_day"] = bday
        if yld is not None:
            entry["yield"] = yld
        elif "yield" in item:
            entry["yield"] = None
        if step_unit:
            entry["unit"] = step_unit
        steps.append(entry)
    out = {"target": int(target) if target.is_integer() else round(target, 2), "unit": unit, "steps": steps}
    if due:
        out["due"] = due
    return out


def compute_scale_summary(scale: dict, milestones=(), *, today_date=None) -> dict:
    """Compute DAG path-to-sink funnel capacity without multiplying parallel sibling branches."""
    if not isinstance(scale, dict) or not scale.get("target") or float(scale.get("target") or 0) <= 0:
        return {"status": "none", "has_target": False, "committable": False}
    target = float(scale["target"])
    unit = str(scale.get("unit") or "").strip()
    steps_raw = scale.get("steps") if isinstance(scale.get("steps"), list) else []
    if not steps_raw:
        return {
            "status": "unassessed", "has_target": True, "target": scale["target"], "unit": unit,
            "days": None, "assumed": True, "committable": False, "bottleneck": None, "steps": [],
        }
    unit_mismatch = any(s.get("unit") and unit and s["unit"] != unit for s in steps_raw)
    if unit_mismatch:
        return {
            "status": "unit_mismatch", "has_target": True, "target": scale["target"], "unit": unit,
            "days": None, "assumed": True, "committable": False, "bottleneck": None, "steps": [],
        }
    nodes = [m for m in (milestones or []) if isinstance(m, dict) and m.get("enabled", True)]
    node_map = {m["id"]: m for m in nodes if m.get("id")}
    step_map = {s["task_id"]: s for s in steps_raw if isinstance(s, dict) and s.get("task_id")}
    succs = {k: [] for k in node_map}
    for m in nodes:
        for d in (m.get("deps") or []):
            if d in succs:
                succs[d].append(m["id"])
    # Topological reverse order for path-to-sink retention (avoids multiplying sibling branches).
    order = []
    seen = set()
    rem = {k: set(m.get("deps") or []) & set(node_map) for k, m in node_map.items()}
    while len(seen) < len(node_map):
        layer = [k for k, ds in rem.items() if k not in seen and ds <= seen]
        if not layer:
            break
        order.extend(layer)
        seen.update(layer)
    path_yield = {}
    for k in reversed(order):
        step = step_map.get(k) or {}
        own = step.get("yield")
        if step and "yield" in step and own is None:
            path_yield[k] = None
            continue
        own_val = float(own) if own is not None else 1.0
        children = [path_yield[c] for c in succs.get(k, []) if c in path_yield]
        if not succs.get(k):
            path_yield[k] = own_val
        elif any(v is None for v in children):
            path_yield[k] = None
        else:
            down = max(children) if children else 1.0
            path_yield[k] = own_val * down

    assessed = []
    any_assumed = False
    unknown_step = None
    bottleneck = None
    for s in steps_raw:
        tid = s["task_id"]
        node = node_map.get(tid, {})
        mode = node_cadence_mode(node)
        cap = s.get("per_day_capacity")
        if cap is None and mode == "batch" and s.get("batch_size") and s.get("batches_per_day"):
            cap = float(s["batch_size"]) * float(s["batches_per_day"])
        py = path_yield.get(tid, s.get("yield", 1.0))
        req = round(target / py, 1) if (py is not None and py > 0) else None
        days = round(req / cap, 1) if (req is not None and cap is not None and cap > 0) else None
        assumed = s.get("basis", "assumed") != "given"
        if assumed:
            any_assumed = True
        info = {
            "task_id": tid,
            "title": str(node.get("title") or tid),
            "per_day_capacity": cap,
            "required_total": req,
            "days": days,
            "basis": s.get("basis", "assumed"),
        }
        assessed.append(info)
        if days is None and unknown_step is None:
            unknown_step = info
        if days is not None and (bottleneck is None or days > bottleneck["days"]):
            bottleneck = info

    max_days = bottleneck["days"] if (bottleneck and not unknown_step) else None
    exceeds_due = False
    due_str = str(scale.get("due") or "").strip()
    if max_days is not None and due_str:
        try:
            due_d = datetime.strptime(due_str[:10], "%Y-%m-%d").date()
            base_d = today_date or datetime.now().date()
            avail = max(0, (due_d - base_d).days)
            if max_days > avail:
                exceeds_due = True
        except ValueError:
            pass
    committable = (max_days is not None) and (not any_assumed) and (not exceeds_due) and (unknown_step is None)
    status = "ok" if committable else ("exceeds_due" if exceeds_due else ("assumed" if max_days is not None else "unassessed"))
    return {
        "status": status,
        "has_target": True,
        "target": scale["target"],
        "unit": unit,
        "days": max_days,
        "assumed": any_assumed or (max_days is None),
        "exceeds_due": exceeds_due,
        "committable": committable,
        "bottleneck": unknown_step or bottleneck,
        "steps": assessed,
    }


MAX_TASKS = 200
MAX_PHASES = 30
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
Optional cadence: {{"mode":"once"}} (default), {{"mode":"batch"}}, or {{"mode":"window","every":"day","at":"HH:MM"}}.
For "once" all listed dependencies must finish/close; "batch" matches batches across batch deps (never depend on a "window" task);
"window" runs daily at cut-off using delivered inputs without waiting. Only name inputs that must be available or linked. A display group, shared object or similar name is not a prerequisite.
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
    modes = {}
    for i, node in enumerate(nodes):
        if not isinstance(node, dict) or not str(node.get("title") or "").strip():
            raise Problem("请为每项任务填写标题")
        key = str(node.get("id") or f"m{i+1}").strip()
        deps = node.get("deps") or []
        if not key or key in graph or len(key) > 32 or not isinstance(deps, list) or len(deps) > 8:
            raise Problem("任务标识重复或前置无效（每项最多 8 个前置）")
        modes[key] = normalize_cadence(node.get("cadence"), strict=True)["mode"]
        graph[key] = {str(d).strip() for d in deps}
        if len(graph[key]) != len(deps):
            raise Problem("同一前置不能重复")
    ready = set()
    while len(ready) < len(graph):
        layer = {key for key, deps in graph.items() if key not in ready and deps <= ready}
        if not layer:
            raise Problem("前置任务缺失或形成循环，请检查交接关系")
        ready.update(layer)
    for key, deps in graph.items():
        if modes[key] == "batch" and any(modes.get(d) == "window" for d in deps):
            raise Problem("按日汇总节点不能作为按批节点的前置，请调整依赖或改用单次结算节点")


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


def locked(node, runs=()):
    return bool(node.get("task_id") or node.get("delegation_id") or node.get("status") != "pending" or bool(runs))


def phase_held(node, spec):
    return node.get("phase_id") in json.loads(spec["canvas_holds_json"])


def ready(node, nodes, spec):
    if node_cadence_mode(node) != "once":
        return False
    done = {m["id"] for m in nodes if m.get("enabled", True) and m["status"] == "done"}
    return (node.get("enabled", True) and not locked(node)
            and not phase_held(node, spec)
            and set(node.get("deps") or []) <= done)


def dispatch_inputs(db, goal, spec, nodes, node, *, run_key="", run_context=""):
    if run_key:
        if (spec["status"] not in ("active", "blocked", "review")
                or not node.get("enabled", True) or phase_held(node, spec)
                or node["owner_type"] != "agent" or node.get("risk") == "external"):
            raise Problem("此任务需要人工处理、被暂停或状态不允许派发", 409)
        return direct_inputs(db, goal, nodes, node, run_key=run_key, run_context=run_context)
    if (spec["status"] not in ("active", "blocked", "review")
            or not ready(node, nodes, spec) or node["owner_type"] != "agent"
            or node.get("risk") == "external"):
        raise Problem("此任务需要人工处理、已启动、被暂停或前置尚未完成", 409)
    return direct_inputs(db, goal, nodes, node)


def direct_inputs(db, goal, nodes, node, *, run_key="", run_context=""):
    sources = []
    parts = []
    for parent in nodes:
        if parent["id"] not in node.get("deps", []):
            continue
        p_mode = node_cadence_mode(parent)
        if run_key and p_mode == "batch" and node_cadence_mode(node) == "batch":
            row = db.execute(
                """SELECT task_id,excerpt,label,status FROM goal_node_runs
                   WHERE goal=? AND node=? AND run_key=? ORDER BY attempt DESC LIMIT 1""",
                (goal["id"], parent["id"], run_key),
            ).fetchone()
            if not row or row["status"] != "done":
                raise Problem(f"上游批次 {run_key} 尚未完成", 409)
            tid = str(row["task_id"] or "")
            excerpt = row["excerpt"] or "已完成，未提供摘要"
            if tid:
                d_row = db.execute(
                    """SELECT substr(d.body,1,850) AS excerpt
                       FROM tasks t JOIN candidates c ON t.id=c.id LEFT JOIN deliveries d ON d.task=t.id
                       WHERE t.id=? AND t.status='done' AND t.line=? AND c.line=? AND c.goal=?""",
                    (tid, goal["line"], goal["line"], goal["id"]),
                ).fetchone()
                if d_row:
                    sources.append(tid)
                    excerpt = d_row["excerpt"] or excerpt
            lbl = row["label"] or run_key
            parts.append(f"【前置批次 {lbl} · {parent['title']}】\n{excerpt}")
            continue
        if p_mode != "once":
            # window or once-after-batch consumer summarizes via run_context / parent excerpt
            parts.append(f"【前置节点 · {parent['title']}】\n{parent.get('excerpt') or '已完成'}")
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
    if run_context:
        parts.append(run_context)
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
        tids = [n["task_id"]] if n.get("task_id") else []
        if node_cadence_mode(n) != "once":
            run_tids = db.execute(
                """SELECT task_id FROM goal_node_runs
                   WHERE goal=? AND node=? AND task_id!='' AND status IN ('pending','running','blocked')""",
                (gid, n["id"]),
            ).fetchall()
            tids.extend(r[0] for r in run_tids if r[0])
        for tid in tids:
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
        for r in n.get("runs") or []:
            rt = tasks.get(r.get("task_id"))
            if rt:
                r["execution"] = rt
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
    fields = {"id", "text", "title", "kind", "verifier", "anti_proxy", "definition_basis"}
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
