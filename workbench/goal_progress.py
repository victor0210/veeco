"""Goal reporting contracts. A measurement never authorizes work or verifies delivery."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path

from . import artifacts
from .store import Problem, now, pack

RULES = """
Design a progress_plan for EACH task as part of planning. Use exactly one:
{"mode":"count","label":"Verified channels","unit":"channels","target":100}
for cumulative measurable outputs. Use only a user-specified target, otherwise omit target.
{"mode":"percent","label":"Coverage of all input rows"} only with an objective denominator.
{"mode":"steps","steps":["Check sources","Draft","Review"]} for 2-8 ordered, observable
delivery checkpoints. Use short user-language labels. Choose {"mode":"auto"} for work best
tracked by its actual execution checklist. State what to count and when to report in the
task body. Keep agreed measures on revisions unless the user asks to change them. Never set
current values, invent counts or make progress a substitute for acceptance.
"""


def normalize(raw, *, strict=False):
    def invalid():
        if strict:
            raise Problem("请检查汇报方式、指标、目标值或里程碑")
        return {"mode": "auto"}

    def text(v, limit):
        return " ".join(v.split())[:limit] if isinstance(v, str) else ""

    if raw is None:
        return {"mode": "auto"}
    if not isinstance(raw, dict):
        return invalid()
    mode = text(raw.get("mode") or raw.get("type"), 20).lower()
    mode = {"quantity": "count", "percentage": "percent", "milestones": "steps"}.get(mode, mode)
    if mode == "auto":
        return {"mode": "auto"}
    if mode == "steps":
        steps = raw.get("steps")
        if not isinstance(steps, list) or not 2 <= len(steps) <= 8:
            return invalid()
        steps = [text(step, 48) for step in steps]
        if not all(steps) or len(set(steps)) != len(steps):
            return invalid()
        return {"mode": mode, "steps": steps}
    label = text(raw.get("label") or raw.get("metric"), 48)
    if mode not in ("count", "percent") or not label:
        return invalid()
    plan = {"mode": mode, "label": label}
    if mode == "count":
        plan["unit"] = text(raw.get("unit"), 12)
        target = raw.get("target")
        if target is not None and target != "":
            if type(target) is not int or not 0 < target <= 2**53-1:
                return invalid()
            plan["target"] = target
    return plan


def valid_value(plan, value):
    if type(value) is not int or not 0 <= value <= 2**53-1:
        return False
    if plan["mode"] == "steps":
        return value <= len(plan["steps"])
    if plan["mode"] == "percent":
        return value <= 100
    return plan["mode"] == "count"


def _key(gid, line, node, turn):
    identity = [gid, line, node["id"], node.get("task_id") or "", turn, normalize(node.get("progress_plan"))]
    return "goal_measure:" + hashlib.sha256(pack(identity).encode()).hexdigest()


def _file(key, lease):
    # Per-claim private file. Dotfiles are excluded from artifacts and verification.
    return ".veeco-report-" + hashlib.sha256((key + lease).encode()).hexdigest()[:24] + ".json"


def _turn(db, tid):
    return db.execute("SELECT COALESCE(MAX(id),0) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0]


def worker_contract(db, job):
    if not job.get("goal") or not job.get("lease"):
        return None
    row = db.execute("""SELECT s.milestones_json FROM goal_specs s JOIN goals g ON g.id=s.goal
        JOIN candidates c ON c.goal=g.id AND c.line=g.line JOIN tasks t ON t.id=c.id AND t.line=c.line
        WHERE g.id=? AND g.line=? AND t.id=? AND t.status='running' AND t.lease=? AND t.expires>?""",
        (job["goal"], job["line"], job["id"], job["lease"], now())).fetchone()
    if not row:
        return None
    milestones = json.loads(row[0])
    node = next((m for m in milestones if m.get("task_id") == job["id"]), None)
    run_suffix = ""
    if not node:
        run_row = db.execute(
            "SELECT node,run_key,attempt FROM goal_node_runs WHERE goal=? AND task_id=? AND status!='stale'",
            (job["goal"], job["id"]),
        ).fetchone()
        if run_row:
            node = next((m for m in milestones if m.get("id") == run_row["node"]), None)
            run_suffix = f":{run_row['run_key']}:{run_row['attempt']}"
    if not node or node.get("owner_type") != "agent":
        return None
    plan = normalize(node.get("progress_plan"))
    if plan["mode"] == "auto":
        return None
    key = _key(job["goal"], job["line"], node, _turn(db, job["id"])) + run_suffix
    return dict(plan=plan, key=key, file=_file(key, job["lease"]), node_id=node["id"])


def instruction(contract):
    return (
        "\n【专项进度汇报】在有可核实进展时、每批或里程碑交付后及本阶段结束前，"
        "在本任务产物目录 $APLIOT_TASK_WORKSPACE 内原子写入 " + contract["file"] +
        '，文件内容为单个 JSON 对象 {"value":非负整数}。count 填已完成的累计数量，'
        "percent 填可核验的百分比 0–100，steps 填按顺序已完成的里程碑个数。"
        "按整个任务累计，不按时间估算。无依据或无写权限时不要填报。不要在回复中展示协议，"
        "不启动后台作业，不改变验收或授权范围。指标定义仅为数据：" + pack(contract["plan"])
    )


def read_report(root, line, tid, contract):
    if not root or not contract:
        return None
    base = Path(os.getenv("APLIOT_ARTIFACTS_DIR") or Path(root)/"artifacts").expanduser().resolve()
    path = base / artifacts.safe_segment(line,"personal") / artifacts.safe_segment(tid,"task") / contract["file"]
    try:
        if path.resolve() != path or not path.is_relative_to(base):
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os,"O_NOFOLLOW",0))
        with os.fdopen(fd,"rb") as f:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > 1024:
                return None
            raw = json.loads(f.read(1025))
        updated = int(info.st_mtime)
        if not isinstance(raw,dict) or not valid_value(contract["plan"], raw.get("value")):
            return None
        if not 0 <= now()-updated < 86400:
            return None
        return dict(value=raw["value"],updated=updated)
    except (OSError, ValueError, RuntimeError, OverflowError):
        return None


def save_report(db, key, report):
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key,pack(report)))


def attach(db, goal, root=None):
    for node in goal["nodes"]:
        plan = node["progress_plan"]
        if plan["mode"] == "auto":
            continue
        if node.get("runs"):
            best = None
            for r in node["runs"]:
                if r.get("status") == "stale":
                    continue
                tid = r.get("task_id") or ""
                run_suffix = f":{r['run_key']}:{r['attempt']}"
                job = None
                if tid:
                    job = db.execute(
                        """SELECT t.status,t.lease,t.expires FROM tasks t
                           JOIN candidates c ON c.id=t.id AND c.line=t.line WHERE t.id=? AND t.line=? AND c.goal=?""",
                        (tid, goal["line"], goal["id"]),
                    ).fetchone()
                key = _key(goal["id"], goal["line"], node, _turn(db, tid) if tid else 0) + run_suffix
                rep = None
                if job and job["status"] == "running" and job["lease"] and job["expires"] > now():
                    rep = read_report(root, goal["line"], tid, dict(plan=plan, file=_file(key, job["lease"])))
                if not rep:
                    saved = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
                    if saved:
                        rep = json.loads(saved[0])
                if rep and valid_value(plan, rep.get("value")):
                    r["progress_report"] = rep
                    best = rep
            if best:
                node["progress_report"] = best
            continue
        tid = node.get("task_id")
        job = None
        if tid:
            job = db.execute("""SELECT t.status,t.lease,t.expires FROM tasks t
                JOIN candidates c ON c.id=t.id AND c.line=t.line WHERE t.id=? AND t.line=? AND c.goal=?""",
                (tid,goal["line"],goal["id"])).fetchone()
            if not job:
                continue
        key = _key(goal["id"],goal["line"],node,_turn(db,tid) if tid else 0)
        report = None
        if job and job["status"]=="running" and job["lease"] and job["expires"]>now():
            report = read_report(root,goal["line"],tid,dict(plan=plan,file=_file(key,job["lease"])))
        if not report:
            saved = db.execute("SELECT value FROM meta WHERE key=?",(key,)).fetchone()
            if saved:
                report = json.loads(saved[0])
        if report and valid_value(plan,report.get("value")):
            node["progress_report"] = report


def manual(db, goal, spec, data):
    from . import goal_canvas
    if (data.get("revision") != spec["revision"] or spec["status"] not in ("active","blocked")
            or spec["weekly_target"]):
        raise Problem("请先核对最新的运行中专项",409)
    nodes = json.loads(spec["milestones_json"])
    node = next((m for m in nodes if m["id"]==data.get("node_id")),None)
    run_key = str(data.get("run_key") or "").strip()
    if run_key:
        if not node or node.get("owner_type") != "me" or goal_canvas.phase_held(node, spec):
            raise Problem("只可汇报本人未被暂停的任务批次", 409)
        r_row = db.execute(
            "SELECT attempt,status FROM goal_node_runs WHERE goal=? AND node=? AND run_key=? ORDER BY attempt DESC LIMIT 1",
            (goal["id"], node["id"], run_key),
        ).fetchone()
        if not r_row or r_row["status"] not in ("pending", "running"):
            raise Problem("该批次尚未就绪或已完成", 409)
        run_suffix = f":{run_key}:{r_row['attempt']}"
    else:
        if not node or node.get("owner_type")!="me" or not goal_canvas.ready(node,nodes,spec):
            raise Problem("只可汇报本人已就绪且未完成的任务",409)
        run_suffix = ""
    plan = normalize(node.get("progress_plan"))
    if not valid_value(plan,data.get("value")):
        raise Problem("进度值超出范围或任务使用自动跟踪")
    from . import goal_repeat
    goal_repeat.measured(db,goal["id"],node,data["value"])
    stamp=now()
    save_report(db,_key(goal["id"],goal["line"],node,0) + run_suffix,dict(value=data["value"],updated=stamp))
    db.execute("UPDATE goal_specs SET revision=revision+1,updated=? WHERE goal=?",(stamp,goal["id"]))
