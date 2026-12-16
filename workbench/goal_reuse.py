"""Topological SHA-256 reuse manifest and downstream invalidation engine.

Ports RevFactory `check-reuse.mjs` stage-boundary hashing into Veeco's
multi-task Goal DAG and provides unified, epoch-fenced downstream invalidation
for `once`, `batch`, and `window` nodes (structurally eliminating P1-1..P1-4
and the outbound delegation completion race).
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


def compute_ancestors(milestones: list[dict[str, Any]]) -> dict[str, set[str]]:
    """Compute cycle-safe transitive upstream ancestor sets keyed by node id."""
    by_id = {m["id"]: m for m in milestones if isinstance(m, dict) and m.get("id")}
    ancestors: dict[str, set[str]] = {}

    def _visit(nid: str, trail: set[str]) -> set[str]:
        if nid in ancestors:
            return ancestors[nid]
        if nid in trail:
            return set()
        node = by_id.get(nid)
        if not node:
            ancestors[nid] = set()
            return ancestors[nid]
        next_trail = trail | {nid}
        acc: set[str] = set()
        for dep in node.get("deps") or []:
            if dep in by_id and dep not in next_trail:
                acc.add(dep)
                acc.update(_visit(dep, next_trail))
        ancestors[nid] = acc
        return acc

    for nid in by_id:
        _visit(nid, set())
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

    queue = [source_node_id]
    seen = {source_node_id}
    while queue:
        src = queue.pop(0)
        for m in milestones:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("id") or "")
            if not mid or mid in seen or src not in (m.get("deps") or []):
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
                    if (is_final or is_active) and wr.get("status") != "stale":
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
