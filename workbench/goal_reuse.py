"""Topological SHA-256 reuse manifest and downstream invalidation engine.

Ports RevFactory `check-reuse.mjs` stage-boundary hashing into Veeco's
multi-task Goal DAG and provides unified, epoch-fenced downstream invalidation
for `once`, `batch`, and `window` nodes (structurally eliminating P1-1..P1-4
and the outbound delegation completion race).
"""
from __future__ import annotations

from collections import deque
import copy
import hashlib
import json
from typing import Any


def detect_cycles(milestones: list[dict[str, Any]]) -> list[str]:
    """Return sorted node IDs that participate in any dependency cycle (including self-loops)."""
    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    state: dict[str, int] = {}
    cycle_nodes: set[str] = set()
    stack: list[str] = []

    def _dfs(nid: str) -> None:
        st = state.get(nid, 0)
        if st == 2:
            return
        if st == 1:
            if nid in stack:
                cycle_nodes.update(stack[stack.index(nid) :])
            else:
                cycle_nodes.add(nid)
            return
        state[nid] = 1
        stack.append(nid)
        for dep in by_id.get(nid, {}).get("deps") or []:
            if dep in by_id:
                _dfs(dep)
        stack.pop()
        state[nid] = 2

    for nid in by_id:
        if state.get(nid, 0) == 0:
            _dfs(nid)
    return sorted(cycle_nodes)


def collect_superseded_task_ids(milestones: list[dict[str, Any]]) -> set[str]:
    """Return all task IDs superseded across milestone epochs."""
    out: set[str] = set()
    for m in milestones or ():
        if not isinstance(m, dict):
            continue
        for tid in m.get("superseded_task_ids") or ():
            clean = str(tid or "").strip()
            if clean:
                out.add(clean)
    return out


def compute_ancestors(milestones: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Compute exact transitive upstream dependency sets keyed by node id (includes self on cycles)."""
    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    ancestors: dict[str, set[str]] = {}
    for nid in by_id:
        acc: set[str] = set()
        q = deque(d for d in (by_id[nid].get("deps") or []) if d in by_id)
        while q:
            dep = q.popleft()
            if dep in acc:
                continue
            acc.add(dep)
            for up in by_id[dep].get("deps") or []:
                if up in by_id and up not in acc:
                    q.append(up)
        ancestors[nid] = acc
    return ancestors


def _ordered_ids(milestones: list[dict[str, Any]]) -> list[str]:
    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    ancestors = compute_ancestors(milestones)
    return sorted(by_id.keys(), key=lambda k: (len(ancestors.get(k, ())), k))


def compute_stage_manifest(
    plan_meta: dict[str, Any],
    milestones: list[dict[str, Any]],
    design_notes: list[Any] | tuple[Any, ...] = (),
    run_epochs: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Compute topological SHA-256 stage signatures matching check-reuse.mjs."""
    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    notes_digest = hashlib.sha256(
        json.dumps(list(design_notes or ()), sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()[:16]
    epochs = run_epochs if isinstance(run_epochs, dict) else {}
    sigs: dict[str, str] = {}
    for nid in _ordered_ids(milestones):
        m = by_id[nid]
        deps = sorted(str(d) for d in (m.get("deps") or []) if d in by_id)
        contract = {
            "id": nid,
            "title": m.get("title") or "",
            "body": m.get("body") or "",
            "criteria": m.get("criteria") or "",
            "playbook": m.get("playbook") or {},
            "owner_type": m.get("owner_type") or "agent",
            "risk": m.get("risk") or "low",
            "cadence": m.get("cadence") or {"mode": "once"},
            "deps": deps,
            "parent_sigs": {d: sigs.get(d, "") for d in deps},
            "notes": notes_digest,
            "goal_due": plan_meta.get("due") or "",
            "epoch": epochs.get(nid, int(m.get("rework_seq") or 0)),
        }
        raw = json.dumps(contract, sort_keys=True, ensure_ascii=False).encode("utf-8")
        sigs[nid] = hashlib.sha256(raw).hexdigest()
    return sigs


def diff_manifest(prev_manifest: dict[str, str], next_manifest: dict[str, str]) -> dict[str, list[str]]:
    """Classify nodes into reusable vs rerun based on topological SHA-256 signatures."""
    reusable: list[str] = []
    rerun: list[str] = []
    for nid, sig in (next_manifest or {}).items():
        if prev_manifest.get(nid) == sig:
            reusable.append(nid)
        else:
            rerun.append(nid)
    return {"reusable": reusable, "rerun": rerun}


def clear_node_execution_bindings(
    m: dict[str, Any],
    *,
    target_status: str = "pending",
    wait_text: str = "",
) -> dict[str, Any]:
    """Archive task_id & delegation_id into prev_*/superseded_* lists and reset bindings."""
    old_tid = str(m.get("task_id") or "").strip()
    if old_tid:
        prev_t = [str(x) for x in (m.get("prev_task_ids") or []) if x]
        if old_tid not in prev_t:
            prev_t.append(old_tid)
        m["prev_task_ids"] = prev_t
        sup_t = [str(x) for x in (m.get("superseded_task_ids") or []) if x]
        if old_tid not in sup_t:
            sup_t.append(old_tid)
        m["superseded_task_ids"] = sup_t[-24:]
    m["task_id"] = ""

    old_did = str(m.get("delegation_id") or "").strip()
    if old_did:
        prev_d = [str(x) for x in (m.get("prev_delegation_ids") or []) if x]
        if old_did not in prev_d:
            prev_d.append(old_did)
        m["prev_delegation_ids"] = prev_d
        sup_d = [str(x) for x in (m.get("superseded_delegation_ids") or []) if x]
        if old_did not in sup_d:
            sup_d.append(old_did)
        m["superseded_delegation_ids"] = sup_d[-24:]
    m["delegation_id"] = ""
    m["delegation_status"] = ""
    m["rework_seq"] = int(m.get("rework_seq") or 0) + 1
    m["status"] = target_status
    m["progress"] = 0
    if wait_text:
        m["wait_text"] = wait_text
    else:
        m["wait_text"] = ""
    return m


def is_stale_task_completion(m: dict[str, Any], tid: str) -> bool:
    """Return True if a task completion belongs to an invalidated or replaced epoch."""
    clean_tid = str(tid or "").strip()
    if not clean_tid:
        return True
    if clean_tid in (m.get("superseded_task_ids") or []):
        return True
    cur_tid = str(m.get("task_id") or "").strip()
    if not cur_tid or cur_tid != clean_tid:
        return True
    return False


def is_stale_delegation_update(m: dict[str, Any], deleg_id: str) -> bool:
    """Return True if a delegation update belongs to a cleared/superseded epoch."""
    clean_did = str(deleg_id or "").strip()
    if not clean_did:
        return True
    if clean_did in (m.get("superseded_delegation_ids") or []):
        return True
    cur_did = str(m.get("delegation_id") or "").strip()
    if cur_did and cur_did != clean_did:
        return True
    if not cur_did and clean_did in (m.get("prev_delegation_ids") or []):
        return True
    return False


def invalidate_downstream(
    db,
    gid: str,
    milestones: list[dict[str, Any]],
    source_node_id: str,
    *,
    run_key: str = "",
    reason: str = "",
    approvals: list[dict[str, Any]] | None = None,
    stamp: int = 0,
    stale_active_windows: bool = True,
) -> dict[str, Any]:
    """Cascade invalidation downstream from `source_node_id` across batch, window, and once nodes."""
    from . import goal_canvas, goal_runs

    ts = int(stamp or goal_runs.now())
    clean_reason = str(reason or "上游变更").strip()[:200]
    latest_by_node, by_key = goal_runs.latest_runs(db, gid)
    reopened: set[str] = {source_node_id}
    cancel_ids: list[str] = []
    rework_once: list[dict[str, Any]] = []
    reset_once: list[dict[str, Any]] = []
    staled_windows: list[str] = []

    children_by_src: dict[str, list[dict[str, Any]]] = {}
    for m in milestones:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        for dep in m.get("deps") or []:
            children_by_src.setdefault(str(dep), []).append(m)

    queue: deque[str] = deque([source_node_id])
    seen = {source_node_id}
    while queue:
        src = queue.popleft()
        for m in children_by_src.get(src, ()):
            mid = str(m.get("id") or "")
            if not mid or mid in seen:
                continue
            seen.add(mid)
            mode = goal_canvas.node_cadence_mode(m)
            if mode == "batch":
                queue.append(mid)
                reopened.add(mid)
                if run_key:
                    down_cur = by_key.get((mid, run_key))
                    if down_cur and down_cur["status"] != "stale":
                        db.execute(
                            "UPDATE goal_node_runs SET status='stale',reason=?,updated=? WHERE goal=? AND node=? AND run_key=? AND attempt=?",
                            (f"上游重做：{clean_reason}"[:240], ts, gid, mid, run_key, down_cur["attempt"]),
                        )
                        tid = str(down_cur.get("task_id") or "")
                        if goal_runs._pause_run_task(db, tid, ts):
                            cancel_ids.append(tid)
                if m.get("status") == "done":
                    m["status"] = "running"
            elif mode == "window":
                queue.append(mid)
                reopened.add(mid)
                for wr in latest_by_node.get(mid, []):
                    is_final = str(wr.get("run_key") or "").endswith("#final")
                    is_active = wr.get("status") in ("pending", "running", "blocked")
                    should_stale = is_final or (stale_active_windows and is_active)
                    if should_stale and wr.get("status") != "stale":
                        db.execute(
                            "UPDATE goal_node_runs SET status='stale',reason=?,updated=? WHERE goal=? AND node=? AND run_key=? AND attempt=?",
                            (f"上游重做：{clean_reason}"[:240], ts, gid, mid, wr["run_key"], wr["attempt"]),
                        )
                        staled_windows.append(f"{mid}:{wr['run_key']}")
                        tid = str(wr.get("task_id") or "")
                        if goal_runs._pause_run_task(db, tid, ts):
                            cancel_ids.append(tid)
                if m.get("status") == "done":
                    m["status"] = "running"
            elif mode == "once":
                nst = str(m.get("status") or "pending").strip().lower()
                if nst in ("running", "waiting", "blocked"):
                    queue.append(mid)
                    reopened.add(mid)
                    old_tid = str(m.get("task_id") or "").strip()
                    if old_tid and goal_runs._pause_run_task(db, old_tid, ts):
                        cancel_ids.append(old_tid)
                    clear_node_execution_bindings(m, target_status="pending", wait_text="上游批次重开，待重新启动")
                    reset_once.append(m)
                    if approvals is not None:
                        for ap in approvals:
                            if ap.get("status") == "pending" and ap.get("node_id") == mid and ap.get("kind") in ("delegate", "verify_delegation"):
                                ap["status"] = "dismissed"
                                ap["updated"] = ts
                elif nst in ("done", "review"):
                    queue.append(mid)
                    rework_once.append(m)

    if approvals is not None and run_key:
        for ap in approvals:
            if (
                ap.get("status") == "pending"
                and ap.get("node_id") in reopened
                and ap.get("run_key") == run_key
                and ap.get("kind") in ("delegate", "verify_delegation")
            ):
                ap["status"] = "dismissed"
                ap["updated"] = ts

    for m in milestones:
        if isinstance(m, dict) and m.get("id") in reopened and m.get("status") == "done":
            m["status"] = "running"

    return {
        "reopened": sorted(reopened),
        "cancel_ids": cancel_ids,
        "rework_once": rework_once,
        "reset_once": reset_once,
        "staled_windows": staled_windows,
    }


def topo_order_nodes(milestones: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stable Kahn topological sort preserving original order on ties; appends cyclic nodes safely."""
    items = [m for m in (milestones or ()) if isinstance(m, dict) and str(m.get("id") or "").strip()]
    idx_by_id = {str(m["id"]).strip(): i for i, m in enumerate(items)}
    indeg: dict[str, int] = {}
    children: dict[str, list[str]] = {nid: [] for nid in idx_by_id}
    for m in items:
        nid = str(m["id"]).strip()
        seen_d: set[str] = set()
        deg = 0
        for dep in m.get("deps") or ():
            dep_id = str(dep or "").strip()
            if dep_id and dep_id != nid and dep_id in idx_by_id and dep_id not in seen_d:
                seen_d.add(dep_id)
                children[dep_id].append(nid)
                deg += 1
        indeg[nid] = deg

    ready = sorted([nid for nid, deg in indeg.items() if deg == 0], key=lambda x: idx_by_id[x])
    ordered: list[dict[str, Any]] = []
    visited: set[str] = set()
    while ready:
        nid = ready.pop(0)
        if nid in visited:
            continue
        visited.add(nid)
        ordered.append(items[idx_by_id[nid]])
        nxt_added = False
        for ch in children.get(nid) or ():
            indeg[ch] -= 1
            if indeg[ch] <= 0 and ch not in visited:
                ready.append(ch)
                nxt_added = True
        if nxt_added:
            ready.sort(key=lambda x: idx_by_id[x])
    for m in items:
        nid = str(m["id"]).strip()
        if nid not in visited:
            ordered.append(m)
    return ordered


def heal_plan_graph(
    phases: list[dict[str, Any]],
    milestones: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """Deterministically normalize labels and heal fixable DAG/cadence edge issues without LLM retries."""
    from . import goal_canvas

    healed_phases = [copy.deepcopy(p) for p in (phases or ()) if isinstance(p, dict) and str(p.get("id") or "").strip()]
    for p in healed_phases:
        pid = str(p["id"]).strip()
        p["id"] = pid
        title = str(p.get("title") or pid).strip()
        p["title"] = title
        if "short_title" in p and not str(p.get("short_title") or "").strip():
            p.pop("short_title", None)

    phase_ids = [p["id"] for p in healed_phases]
    phase_set = set(phase_ids)
    first_phase = phase_ids[0] if phase_ids else "p1"

    healed_ms = [copy.deepcopy(m) for m in (milestones or ()) if isinstance(m, dict)]
    by_id: dict[str, dict[str, Any]] = {}
    for m in healed_ms:
        nid = str(m.get("id") or "").strip()
        if nid:
            m["id"] = nid
            by_id[nid] = m
        title = str(m.get("title") or nid).strip()
        if title:
            m["title"] = title
        if "short_title" in m and not str(m.get("short_title") or "").strip():
            m.pop("short_title", None)
        mpid = str(m.get("phase_id") or "").strip()
        if phase_ids and (not mpid or mpid not in phase_set):
            m["phase_id"] = first_phase

    heal_notes: list[str] = []
    # 1. Strip self-loops and unknown dependency IDs cleanly.
    for m in healed_ms:
        nid = str(m.get("id") or "").strip()
        raw_deps = m.get("deps") if isinstance(m.get("deps"), list) else []
        cleaned_deps: list[str] = []
        seen_d: set[str] = set()
        for dep in raw_deps:
            dep_id = str(dep or "").strip()
            if not dep_id or dep_id == nid or dep_id not in by_id:
                if dep_id == nid and nid:
                    heal_notes.append(f"{nid}: stripped self dependency")
                elif dep_id and dep_id not in by_id:
                    heal_notes.append(f"{nid}: stripped unknown dep {dep_id}")
                continue
            if dep_id not in seen_d:
                seen_d.add(dep_id)
                cleaned_deps.append(dep_id)
        m["deps"] = cleaned_deps

    # 2. Heal `window -> batch` edges deterministically (bypass window with its non-window upstream deps, or downgrade batch->once).
    cadence_of = {nid: goal_canvas.node_cadence_mode(node) for nid, node in by_id.items()}
    for m in healed_ms:
        nid = str(m.get("id") or "").strip()
        if not nid or cadence_of.get(nid) != "batch":
            continue
        deps = list(m.get("deps") or ())
        win_deps = [d for d in deps if cadence_of.get(d) == "window"]
        if not win_deps:
            continue
        non_win = [d for d in deps if cadence_of.get(d) != "window"]
        rewired: list[str] = list(non_win)
        seen_rw = set(rewired)
        for wd in win_deps:
            # BFS backwards across window predecessors to find nearest non-window producers.
            queue = deque(by_id[wd].get("deps") or ())
            visited_w = {wd, nid}
            while queue:
                cand = str(queue.popleft() or "").strip()
                if not cand or cand in visited_w or cand not in by_id:
                    continue
                visited_w.add(cand)
                if cadence_of.get(cand) == "window":
                    for up in by_id[cand].get("deps") or ():
                        if up not in visited_w:
                            queue.append(up)
                elif cand not in seen_rw:
                    seen_rw.add(cand)
                    rewired.append(cand)
        if rewired or not win_deps:
            m["deps"] = rewired
            heal_notes.append(f"{nid}: rewired window->{','.join(win_deps)} batch dep")
        else:
            m["cadence"] = {"mode": "once"}
            cadence_of[nid] = "once"
            heal_notes.append(f"{nid}: batch->once (depended only on root window)")

    return healed_phases, healed_ms, heal_notes
