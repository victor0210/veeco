"""Per-node batch/window execution runs and salted cross-batch identity ledger."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime

from . import goal_canvas
from .store import Problem, event, now, rows

SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_node_runs(
 goal TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
 line TEXT NOT NULL,
 node TEXT NOT NULL,
 run_key TEXT NOT NULL,
 attempt INTEGER NOT NULL,
 task_id TEXT NOT NULL DEFAULT '',
 delegation_id TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL,
 amount INTEGER,
 label TEXT NOT NULL DEFAULT '',
 excerpt TEXT NOT NULL DEFAULT '',
 reason TEXT NOT NULL DEFAULT '',
 created INTEGER NOT NULL,
 updated INTEGER NOT NULL,
 PRIMARY KEY(goal,node,run_key,attempt)
);
CREATE INDEX IF NOT EXISTS goal_node_runs_status ON goal_node_runs(goal,node,status);
CREATE UNIQUE INDEX IF NOT EXISTS goal_node_runs_task ON goal_node_runs(task_id) WHERE task_id!='';

CREATE TABLE IF NOT EXISTS goal_identity_index(
 goal TEXT NOT NULL REFERENCES goals(id) ON DELETE CASCADE,
 line TEXT NOT NULL,
 key_hash TEXT NOT NULL,
 first_node TEXT NOT NULL,
 first_run TEXT NOT NULL,
 status TEXT NOT NULL,
 created INTEGER NOT NULL,
 PRIMARY KEY(goal,key_hash)
);
"""

MAX_CONCURRENT_RUNS = 5
MAX_RUNS_PER_GOAL = 2000
MAX_IDENTITY_ROWS = 1_000_000


def _salt_key(gid: str) -> str:
    return f"goal_id_salt:{gid}"


def ensure_salt(db, gid: str) -> str:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_salt_key(gid),)).fetchone()
    if row and row[0]:
        return str(row[0])
    salt = secrets.token_hex(16)
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (_salt_key(gid), salt))
    return salt


def get_salt(db, gid: str) -> str:
    row = db.execute("SELECT value FROM meta WHERE key=?", (_salt_key(gid),)).fetchone()
    return str(row[0]) if row and row[0] else ""


def delete_salt(db, gid: str) -> None:
    db.execute("DELETE FROM meta WHERE key=?", (_salt_key(gid),))


def hash_identity(salt: str, kind: str, value: str) -> str:
    norm = value.casefold().strip() if kind == "c" else value.strip()
    return hashlib.sha256(f"{salt}:{kind}:{norm}".encode("utf-8")).hexdigest()


def ledger_stats(db, gid: str, line: str) -> tuple[int, int, int]:
    row = db.execute(
        """SELECT COUNT(*), COALESCE(MAX(rowid), 0),
                  COALESCE(SUM(CASE WHEN status='excluded' THEN 1 ELSE 0 END), 0)
           FROM goal_identity_index WHERE goal=? AND line=?""",
        (gid, line),
    ).fetchone()
    return (int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)) if row else (0, 0, 0)


def has_newer_ledger(db, gid: str, line: str, seq: int, *, exclude_run_key: str = "", excl_count: int | None = None) -> bool:
    hit = db.execute(
        """SELECT 1 FROM goal_identity_index
           WHERE goal=? AND line=? AND rowid>? AND (?='' OR first_run!=?) LIMIT 1""",
        (gid, line, int(seq or 0), exclude_run_key, exclude_run_key),
    ).fetchone()
    if hit:
        return True
    if excl_count is not None:
        _, _, cur_excl = ledger_stats(db, gid, line)
        if cur_excl != int(excl_count):
            return True
    return False


def check_ledger(db, gid: str, line: str, hashes: list[str], *, current_run_key: str = "") -> dict[str, dict]:
    if not hashes:
        return {}
    found: dict[str, dict] = {}
    unique_hashes = list(dict.fromkeys(h for h in hashes if h))
    for i in range(0, len(unique_hashes), 400):
        chunk = unique_hashes[i:i + 400]
        marks = ",".join("?" for _ in chunk)
        for row in rows(
            db,
            f"""SELECT key_hash,first_node,first_run,status FROM goal_identity_index
                WHERE goal=? AND line=? AND key_hash IN ({marks})""",
            (gid, line, *chunk),
        ):
            if current_run_key and row["first_run"] == current_run_key:
                continue
            found[row["key_hash"]] = {
                "first_node": row["first_node"],
                "first_run": row["first_run"],
                "status": row["status"],
            }
    return found


def commit_ledger(
    db,
    gid: str,
    line: str,
    node_id: str,
    run_key: str,
    entries: list[tuple[str, str]],
    *,
    stamp: int | None = None,
) -> dict[str, int]:
    """Persist salted identity hashes into goal_identity_index without exceeding 1M rows."""
    if not entries:
        return {"inserted": 0, "updated": 0}
    dedup: dict[str, str] = {}
    for kh, st in entries:
        if not kh:
            continue
        if dedup.get(kh) != "excluded":
            dedup[kh] = "excluded" if st == "excluded" else "contacted"
    existing_count, _, _ = ledger_stats(db, gid, line)
    already = check_ledger(db, gid, line, list(dedup.keys()))
    new_unique = sum(1 for kh in dedup if kh not in already)
    if existing_count + new_unique > MAX_IDENTITY_ROWS:
        raise Problem(f"跨批去重台账已达 {MAX_IDENTITY_ROWS} 条上限，请拆出新专项或归档旧批", 409)
    ts = stamp or now()
    db.executemany(
        """INSERT INTO goal_identity_index(goal,line,key_hash,first_node,first_run,status,created)
           VALUES(?,?,?,?,?,?,?)
           ON CONFLICT(goal,key_hash) DO UPDATE SET
             status=CASE WHEN excluded.status='excluded' THEN 'excluded' ELSE goal_identity_index.status END""",
        [(gid, line, kh, node_id, run_key, st, ts) for kh, st in dedup.items()],
    )
    return {"inserted": new_unique, "total": existing_count + new_unique}


def all_runs(db, gid: str) -> list[dict]:
    return rows(
        db,
        """SELECT * FROM goal_node_runs WHERE goal=?
           ORDER BY node ASC, created ASC, run_key ASC, attempt ASC""",
        (gid,),
    )


def latest_runs(db, gid: str) -> tuple[dict[str, list[dict]], dict[tuple[str, str], dict]]:
    by_key: dict[tuple[str, str], dict] = {}
    for r in all_runs(db, gid):
        by_key[(r["node"], r["run_key"])] = r
    by_node: dict[str, list[dict]] = {}
    for r in by_key.values():
        by_node.setdefault(r["node"], []).append(r)
    return by_node, by_key


def batch_summaries_for_goals(db, gids: list[str]) -> dict[str, dict[str, dict]]:
    """Single-query summary across multiple goals to avoid N+1 in list_enriched_goals."""
    clean_ids = [g for g in gids if g]
    if not clean_ids:
        return {}
    marks = ",".join("?" for _ in clean_ids)
    latest_by_goal_key: dict[tuple[str, str, str], dict] = {}
    for r in rows(
        db,
        f"""SELECT goal,node,run_key,attempt,status,amount FROM goal_node_runs
            WHERE goal IN ({marks}) ORDER BY created ASC, attempt ASC""",
        tuple(clean_ids),
    ):
        latest_by_goal_key[(r["goal"], r["node"], r["run_key"])] = r
    out: dict[str, dict[str, dict]] = {}
    for (gid, nid, _rk), r in latest_by_goal_key.items():
        node_sum = out.setdefault(gid, {}).setdefault(
            nid, {"total": 0, "done": 0, "running": 0, "pending": 0, "blocked": 0, "stale": 0, "amount": 0}
        )
        node_sum["total"] += 1
        st = r["status"]
        if st in node_sum:
            node_sum[st] += 1
        if st == "done" and isinstance(r.get("amount"), int):
            node_sum["amount"] += r["amount"]
    return out


def excluded_task_ids(db, gid: str) -> set[str]:
    return {
        str(r[0])
        for r in db.execute("SELECT task_id FROM goal_node_runs WHERE goal=? AND task_id!=''", (gid,)).fetchall()
        if r[0]
    }


def excluded_task_ids_for_goals(db, gids: list[str]) -> dict[str, set[str]]:
    clean_ids = [g for g in gids if g]
    if not clean_ids:
        return {}
    marks = ",".join("?" for _ in clean_ids)
    out: dict[str, set[str]] = {}
    for gid, tid in db.execute(
        f"SELECT goal, task_id FROM goal_node_runs WHERE goal IN ({marks}) AND task_id!=''",
        tuple(clean_ids),
    ).fetchall():
        if tid:
            out.setdefault(str(gid), set()).add(str(tid))
    return out


def superseded_task_ids(db, gid: str) -> set[str]:
    """Return task_ids from goal_node_runs that are stale or replaced by a higher attempt."""
    max_attempts: dict[tuple[str, str], int] = {}
    all_items = all_runs(db, gid)
    for r in all_items:
        k = (r["node"], r["run_key"])
        max_attempts[k] = max(max_attempts.get(k, 0), int(r["attempt"]))
    out: set[str] = set()
    for r in all_items:
        tid = str(r.get("task_id") or "").strip()
        if not tid:
            continue
        if r["status"] == "stale" or int(r["attempt"]) < max_attempts.get((r["node"], r["run_key"]), 0):
            out.add(tid)
    return out


def node_has_runs(db, gid: str, node_id: str) -> bool:
    return bool(db.execute("SELECT 1 FROM goal_node_runs WHERE goal=? AND node=? LIMIT 1", (gid, node_id)).fetchone())


def lookup_by_task(db, tid: str) -> dict | None:
    row = db.execute("SELECT * FROM goal_node_runs WHERE task_id=?", (tid,)).fetchone()
    if not row:
        return None
    d = dict(row)
    max_row = db.execute(
        "SELECT MAX(attempt) FROM goal_node_runs WHERE goal=? AND node=? AND run_key=?",
        (d["goal"], d["node"], d["run_key"]),
    ).fetchone()
    d["is_current"] = bool(max_row and int(max_row[0] or 0) == int(d["attempt"]))
    return d


def lookup_by_delegation(db, deleg_id: str) -> dict | None:
    if not deleg_id:
        return None
    row = db.execute(
        "SELECT * FROM goal_node_runs WHERE delegation_id=? ORDER BY attempt DESC LIMIT 1",
        (deleg_id,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    max_row = db.execute(
        "SELECT MAX(attempt) FROM goal_node_runs WHERE goal=? AND node=? AND run_key=?",
        (d["goal"], d["node"], d["run_key"]),
    ).fetchone()
    d["is_current"] = bool(max_row and int(max_row[0] or 0) == int(d["attempt"]))
    return d


def _valid_done_keys(runs_list: list[dict]) -> set[str]:
    return {r["run_key"] for r in runs_list if r["status"] == "done"}


def ready_batch_keys(node: dict, nodes_by_id: dict[str, dict], latest_by_node: dict[str, list[dict]]) -> list[str]:
    """Intersection of valid done run_keys across all batch predecessors (once predecessors must be done)."""
    if goal_canvas.node_cadence_mode(node) != "batch":
        return []
    deps = [d for d in (node.get("deps") or []) if d in nodes_by_id]
    once_deps = [d for d in deps if goal_canvas.node_cadence_mode(nodes_by_id[d]) == "once"]
    if any(nodes_by_id[d].get("status") != "done" for d in once_deps):
        return []
    batch_deps = [d for d in deps if goal_canvas.node_cadence_mode(nodes_by_id[d]) == "batch"]
    if not batch_deps:
        return []
    inter = None
    for d in batch_deps:
        keys = _valid_done_keys(latest_by_node.get(d, []))
        inter = keys if inter is None else (inter & keys)
    if not inter:
        return []
    existing = {r["run_key"]: r for r in latest_by_node.get(node["id"], [])}
    return sorted(k for k in inter if k not in existing or existing[k]["status"] == "stale")


def should_close_node(node: dict, nodes_by_id: dict[str, dict], latest_by_node: dict[str, list[dict]]) -> bool:
    mode = goal_canvas.node_cadence_mode(node)
    if mode == "once":
        return False
    deps = [d for d in (node.get("deps") or []) if d in nodes_by_id]
    if any(nodes_by_id[d].get("status") != "done" for d in deps):
        return False
    runs_list = latest_by_node.get(node["id"], [])
    active_or_pending = any(r["status"] in ("pending", "running", "blocked", "stale") for r in runs_list)
    if active_or_pending:
        return False
    if mode == "batch":
        batch_deps = [d for d in deps if goal_canvas.node_cadence_mode(nodes_by_id[d]) == "batch"]
        if not batch_deps:
            return bool(node.get("source_closed"))
        inter = None
        for d in batch_deps:
            keys = _valid_done_keys(latest_by_node.get(d, []))
            inter = keys if inter is None else (inter & keys)
        done_here = {r["run_key"] for r in runs_list if r["status"] in ("done", "skipped")}
        return bool(inter is not None and inter <= done_here)
    # window mode: closes only once a closing window run (marked '#final') has completed after all deps closed.
    return any(r["run_key"].endswith("#final") and r["status"] in ("done", "skipped") for r in runs_list)


def aggregate_node_status(node: dict, latest_runs_list: list[dict], *, closed: bool = False) -> str:
    mode = goal_canvas.node_cadence_mode(node)
    if mode == "once":
        return str(node.get("status") or "pending")
    if closed or node.get("status") == "done":
        return "done"
    if not latest_runs_list:
        return "pending"
    has_running = any(r["status"] == "running" for r in latest_runs_list)
    has_blocked = any(r["status"] == "blocked" for r in latest_runs_list)
    if has_blocked and not has_running:
        return "blocked"
    return "running"


def _check_caps(db, gid: str, node_id: str) -> None:
    total = db.execute("SELECT COUNT(*) FROM goal_node_runs WHERE goal=?", (gid,)).fetchone()[0]
    if int(total or 0) >= MAX_RUNS_PER_GOAL:
        raise Problem(f"单专项运行批次已达 {MAX_RUNS_PER_GOAL} 条上限，请先归档后再拆分新专项", 409)
    latest_by_node, _ = latest_runs(db, gid)
    active = sum(1 for r in latest_by_node.get(node_id, []) if r["status"] in ("pending", "running"))
    if active >= MAX_CONCURRENT_RUNS:
        raise Problem(f"同一节点最多并发 {MAX_CONCURRENT_RUNS} 个活跃批次，请等待前序批次完成", 409)


def create_batch_run(
    db,
    gid: str,
    line: str,
    node_id: str,
    *,
    run_key: str = "",
    label: str = "",
    amount: int | None = None,
    status: str = "pending",
    reason: str = "",
) -> dict:
    _check_caps(db, gid, node_id)
    _, by_key = latest_runs(db, gid)
    if not run_key:
        existing_b = [
            int(rk[1:]) for (nid, rk) in by_key
            if nid == node_id and rk.startswith("b") and rk[1:].isdigit()
        ]
        next_idx = (max(existing_b) + 1) if existing_b else 1
        run_key = f"b{next_idx}"
    prev = by_key.get((node_id, run_key))
    if prev and prev["status"] != "stale":
        return prev
    attempt = (int(prev["attempt"]) + 1) if prev else 1
    stamp = now()
    clean_lbl = str(label or run_key).strip()[:60]
    clean_amt = int(amount) if amount is not None and str(amount).strip() != "" else None
    db.execute(
        """INSERT INTO goal_node_runs
           (goal,line,node,run_key,attempt,task_id,delegation_id,status,amount,label,excerpt,reason,created,updated)
           VALUES(?,?,?,?,?,'','',?,?,?,?,?,?,?)""",
        (gid, line, node_id, run_key, attempt, status, clean_amt, clean_lbl, "", reason[:240], stamp, stamp),
    )
    return dict(
        goal=gid, line=line, node=node_id, run_key=run_key, attempt=attempt,
        task_id="", delegation_id="", status=status, amount=clean_amt,
        label=clean_lbl, excerpt="", reason=reason[:240], created=stamp, updated=stamp,
    )


def create_window_run(db, gid: str, line: str, node_id: str, run_key: str, *, label: str = "") -> dict | None:
    total = db.execute("SELECT COUNT(*) FROM goal_node_runs WHERE goal=?", (gid,)).fetchone()[0]
    if int(total or 0) >= MAX_RUNS_PER_GOAL:
        return None
    _, by_key = latest_runs(db, gid)
    prev = by_key.get((node_id, run_key))
    if prev and prev["status"] != "stale":
        return None
    attempt = (int(prev["attempt"]) + 1) if prev else 1
    stamp = now()
    lbl = (label or ("收尾汇总" if run_key.endswith("#final") else f"每日窗口 {run_key}"))[:60]
    db.execute(
        """INSERT INTO goal_node_runs
           (goal,line,node,run_key,attempt,task_id,delegation_id,status,amount,label,excerpt,reason,created,updated)
           VALUES(?,?,?,?,?,'','','pending',NULL,?,'','',?,?)""",
        (gid, line, node_id, run_key, attempt, lbl, stamp, stamp),
    )
    return dict(
        goal=gid, line=line, node=node_id, run_key=run_key, attempt=attempt,
        task_id="", delegation_id="", status="pending", amount=None,
        label=lbl, excerpt="", reason="", created=stamp, updated=stamp,
    )


def _pause_run_task(db, tid: str, stamp: int) -> bool:
    if not tid:
        return False
    row = db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row or row["status"] == "done":
        return False
    db.execute(
        "UPDATE tasks SET status='paused',reason='批次已冲回/作废',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
        (stamp, tid),
    )
    event(db, tid, "pause", "所属专项批次已冲回或作废")
    return True


def redo_run(db, gid: str, line: str, node_id: str, run_key: str, reason: str, milestones: list[dict]) -> dict:
    """Redo run_key at node_id: create attempt+1, mark downstream batch runs stale, return cancel_ids & once rework targets."""
    clean_reason = str(reason or "").strip()[:240]
    if not clean_reason:
        raise Problem("重做冲回请填写原因")
    latest_by_node, by_key = latest_runs(db, gid)
    cur = by_key.get((node_id, run_key))
    if not cur:
        raise Problem("未找到要重做的批次记录", 404)
    total = db.execute("SELECT COUNT(*) FROM goal_node_runs WHERE goal=?", (gid,)).fetchone()[0]
    if int(total or 0) >= MAX_RUNS_PER_GOAL:
        raise Problem(f"单专项运行批次已达 {MAX_RUNS_PER_GOAL} 条上限", 409)
    stamp = now()
    cancel_ids: list[str] = []
    if _pause_run_task(db, cur.get("task_id") or "", stamp):
        cancel_ids.append(cur["task_id"])

    next_attempt = int(cur["attempt"]) + 1
    db.execute(
        """INSERT INTO goal_node_runs
           (goal,line,node,run_key,attempt,task_id,delegation_id,status,amount,label,excerpt,reason,created,updated)
           VALUES(?,?,?,?,?,'','','pending',?,?,?,?,?,?)""",
        (gid, line, node_id, run_key, next_attempt, cur.get("amount"), cur.get("label") or run_key, "", clean_reason, stamp, stamp),
    )

    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    reopened = {node_id}
    queue = [node_id]
    seen = {node_id}
    rework_once: list[dict] = []
    while queue:
        src = queue.pop(0)
        for m in milestones:
            mid = m.get("id")
            if not mid or mid in seen or src not in (m.get("deps") or []):
                continue
            seen.add(mid)
            mode = goal_canvas.node_cadence_mode(m)
            if mode == "batch":
                queue.append(mid)
                reopened.add(mid)
                down_cur = by_key.get((mid, run_key))
                if down_cur and down_cur["status"] != "stale":
                    db.execute(
                        "UPDATE goal_node_runs SET status='stale',reason=?,updated=? WHERE goal=? AND node=? AND run_key=? AND attempt=?",
                        (f"上游重做：{clean_reason}"[:240], stamp, gid, mid, run_key, down_cur["attempt"]),
                    )
                    if _pause_run_task(db, down_cur.get("task_id") or "", stamp):
                        cancel_ids.append(down_cur["task_id"])
            elif mode == "window":
                queue.append(mid)
                reopened.add(mid)
                for wr in latest_by_node.get(mid, []):
                    if wr["run_key"].endswith("#final") and wr["status"] != "stale":
                        db.execute(
                            "UPDATE goal_node_runs SET status='stale',reason=?,updated=? WHERE goal=? AND node=? AND run_key=? AND attempt=?",
                            (f"上游重做：{clean_reason}"[:240], stamp, gid, mid, wr["run_key"], wr["attempt"]),
                        )
                        if _pause_run_task(db, wr.get("task_id") or "", stamp):
                            cancel_ids.append(wr["task_id"])
            elif mode == "once":
                if m.get("status") == "done":
                    rework_once.append(m)
    for m in milestones:
        if m.get("id") in reopened and m.get("status") == "done":
            m["status"] = "running"
    return {"attempt": next_attempt, "cancel_ids": cancel_ids, "rework_once": rework_once, "reopened": sorted(reopened)}


def window_snapshot_context(db, gid: str, node: dict, milestones: list[dict]) -> str:
    """Summarize delivered upstream runs and pending/missing batches for a window run without waiting."""
    latest_by_node, _ = latest_runs(db, gid)
    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    parts = ["【本窗口截账读取（不等待未到件）】"]
    for dep_id in (node.get("deps") or []):
        parent = by_id.get(dep_id)
        if not parent:
            continue
        p_runs = latest_by_node.get(dep_id, [])
        done_runs = [r for r in p_runs if r["status"] == "done"]
        open_runs = [r for r in p_runs if r["status"] in ("pending", "running", "blocked", "stale")]
        done_lbls = [f"{r['label'] or r['run_key']}" + (f"({r['amount']})" if r.get("amount") is not None else "") for r in done_runs]
        open_lbls = [f"{r['label'] or r['run_key']}[{r['status']}]" for r in open_runs]
        p_state = "已关闭" if parent.get("status") == "done" else "推进中"
        parts.append(
            f"- {parent['title']}（{p_state}）：已到 {len(done_runs)} 批（{', '.join(done_lbls) or '暂无'}）；"
            f"未完成/待补 {len(open_runs)} 批（{', '.join(open_lbls) or '无'}）"
        )
    return "\n".join(parts)


def tick_windows(db, stamp: int | None = None) -> int:
    """Trigger due daily window runs and closing window runs across active canvas goals (per-node SAVEPOINT)."""
    from . import goals_plans as gp
    ts = int(stamp or now())
    local_dt = datetime.fromtimestamp(ts)
    day_key = local_dt.strftime("%Y-%m-%d")
    triggered = 0
    goal_specs = rows(
        db,
        """SELECT g.id,g.line,s.status,s.milestones_json,s.canvas_holds_json,s.autonomy,s.updated,s.created
           FROM goals g JOIN goal_specs s ON s.goal=g.id
           WHERE s.canvas=1 AND s.weekly_target=0 AND s.status IN ('active','blocked')""",
    )
    for row in goal_specs:
        gid = row["id"]
        milestones = gp._safe_json_loads(row["milestones_json"], [])
        if not any(goal_canvas.node_cadence_mode(m) == "window" for m in milestones if m.get("enabled", True)):
            continue
        nodes_by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
        act_row = db.execute("SELECT value FROM meta WHERE key=?", (f"goal_activated:{gid}",)).fetchone()
        activated_ts = int(act_row[0]) if act_row and str(act_row[0]).isdigit() else int(row["created"] or 0)
        for m in milestones:
            if not m.get("enabled", True) or goal_canvas.node_cadence_mode(m) != "window" or m.get("status") == "done":
                continue
            if goal_canvas.phase_held(m, row):
                continue
            nid = m["id"]
            cad = goal_canvas.normalize_cadence(m.get("cadence"))
            hh, mm = (int(x) for x in cad["at"].split(":"))
            today_at_ts = int(local_dt.replace(hour=hh, minute=mm, second=0, microsecond=0).timestamp())
            deps = [d for d in (m.get("deps") or []) if d in nodes_by_id]
            once_deps_ready = all(
                nodes_by_id[d].get("status") == "done"
                for d in deps
                if goal_canvas.node_cadence_mode(nodes_by_id[d]) == "once"
            )
            if not once_deps_ready:
                continue
            all_deps_closed = all(nodes_by_id[d].get("status") == "done" for d in deps)
            sp_name = "sp_win_" + re.sub(r"[^a-zA-Z0-9_]", "_", f"{gid[:8]}_{nid[:8]}")
            db.execute(f"SAVEPOINT {sp_name}")
            try:
                latest_by_node, _ = latest_runs(db, gid)
                node_runs = latest_by_node.get(nid, [])
                has_active = any(r["status"] in ("pending", "running", "blocked") for r in node_runs)
                if not has_active:
                    if all_deps_closed:
                        final_key = f"{day_key}#final"
                        if not any(r["run_key"].endswith("#final") and r["status"] != "stale" for r in node_runs):
                            created = create_window_run(db, gid, row["line"], nid, final_key)
                            if created:
                                triggered += 1
                                gp._activate_created_run(db, gid, m, created)
                    elif ts >= today_at_ts and today_at_ts >= activated_ts:
                        created = create_window_run(db, gid, row["line"], nid, day_key)
                        if created:
                            triggered += 1
                            gp._activate_created_run(db, gid, m, created)
                db.execute(f"RELEASE SAVEPOINT {sp_name}")
            except Exception:
                db.execute(f"ROLLBACK TO SAVEPOINT {sp_name}")
                db.execute(f"RELEASE SAVEPOINT {sp_name}")
    return triggered
