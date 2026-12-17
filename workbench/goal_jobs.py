"""Background Stage-2 Phase Hydration & Stage-3 Async RevFactory Verification for Goal drafts."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import hashlib
import json
import os
from pathlib import Path
import threading
import time
from typing import Any

from . import brain_harness, goal_chat, goal_design_review, goal_harness
from .store import now, pack


_ACTIVE_LOCK = threading.Lock()
_ACTIVE_JOBS: set[tuple[str, str]] = set()


def compute_plan_hash(phases: Any, milestones: Any, criteria: Any) -> str:
    """Stable hash of plan topology + milestones + criteria for background job association."""
    raw = json.dumps(
        {
            "phases": phases or [],
            "milestones": milestones or [],
            "criteria": criteria or [],
        },
        sort_keys=True,
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def record_pending_enrichment(
    db,
    gid: str,
    plan_hash: str,
    *,
    hydrating: bool,
    verifying: bool,
    total_phases: int,
) -> None:
    """Upsert pending background hydration/verification state inside apply_goal_pm_chat_turn tx."""
    stamp = now()
    stage = "hydrate" if hydrating else ("verify_angles" if verifying else "done")
    db.execute(
        """INSERT INTO goal_verifications(goal, plan_hash, status, stage, hydrating, verifying, hydrated_phases, total_phases, report_json, updated)
           VALUES(?, ?, 'pending', ?, ?, ?, 0, ?, '{}', ?)
           ON CONFLICT(goal, plan_hash) DO UPDATE SET
             status='pending',
             stage=excluded.stage,
             hydrating=excluded.hydrating,
             verifying=excluded.verifying,
             hydrated_phases=0,
             total_phases=excluded.total_phases,
             report_json='{}',
             updated=excluded.updated""",
        (gid, plan_hash, stage, int(bool(hydrating)), int(bool(verifying)), int(total_phases or 0), stamp),
    )


def read_enrichment(db, gid: str, plan_hash: str) -> dict[str, Any] | None:
    """Return enrichment state for current plan_hash or latest active job on this goal."""
    row = db.execute(
        "SELECT * FROM goal_verifications WHERE goal=? AND plan_hash=?",
        (gid, plan_hash),
    ).fetchone()
    if row is None:
        row = db.execute(
            "SELECT * FROM goal_verifications WHERE goal=? AND (hydrating=1 OR verifying=1) ORDER BY updated DESC LIMIT 1",
            (gid,),
        ).fetchone()
    if row is None:
        return None
    rep = {}
    try:
        parsed = json.loads(row["report_json"] or "{}")
        if isinstance(parsed, dict):
            rep = parsed
    except Exception:
        rep = {}
    return {
        "plan_hash": str(row["plan_hash"]),
        "status": str(row["status"] or "pending"),
        "stage": str(row["stage"] or ""),
        "hydrating": bool(row["hydrating"]),
        "verifying": bool(row["verifying"]),
        "hydrated_phases": int(row["hydrated_phases"] or 0),
        "total_phases": int(row["total_phases"] or 0),
        "report": rep,
        "updated": int(row["updated"] or 0),
    }


def _invoke_hydration_llm(
    prov: dict[str, Any] | None,
    cli_spec: dict[str, Any] | None,
    store_root: str | None,
    model_params: dict[str, Any] | None,
    prompt_txt: str,
    deadline: float,
) -> dict[str, Any]:
    """Call provider or CLI light transport safely outside DB transactions."""
    from . import providers, secretary_pulse

    if isinstance(prov, dict) and brain_harness.provider_supports_native_tools(prov):
        rem = max(8.0, min(90.0, deadline - time.monotonic()))
        resp = providers.call_provider_chat(
            {**prov, "timeout_sec": int(rem), "_request_deadline": time.monotonic() + rem},
            {
                "model": prov.get("model") or "",
                "messages": [{"role": "user", "content": prompt_txt}],
                "temperature": 0.1,
                "max_tokens": 4096,
            },
        )
        msg = (resp.get("choices") or [{}])[0].get("message") or {}
        return brain_harness.extract_json_loose(str(msg.get("content") or ""))
    if cli_spec and store_root:
        res = secretary_pulse._light_transport(
            Path(store_root),
            cli_spec,
            min(deadline, time.monotonic() + 90.0),
            prompt_txt,
            "Return strict JSON only.",
            "",
            prompt_txt,
            (),
            model_params=model_params,
            max_tokens=4096,
        )
        raw = res[0] if res and res[0] else ""
        return brain_harness.extract_json_loose(str(raw or ""))
    return {}


def hydrate_phase_playbooks(
    phase: dict[str, Any],
    nodes: list[dict[str, Any]],
    *,
    goal_title: str,
    prov: dict[str, Any] | None,
    cli_spec: dict[str, Any] | None,
    store_root: str | None,
    model_params: dict[str, Any] | None,
    deadline: float,
) -> dict[str, dict[str, str]]:
    """Fill concise 6-field playbooks for one phase's skeleton nodes."""
    compact_nodes = [
        {
            "id": n.get("id"),
            "title": n.get("title"),
            "owner_type": n.get("owner_type"),
            "risk": n.get("risk"),
            "deps": n.get("deps") or [],
            "body": str(n.get("body") or "")[:180],
            "criteria": str(n.get("criteria") or "")[:140],
        }
        for n in nodes
    ]
    prompt = (
        f"Goal: {goal_title}\n"
        f"Phase: {phase.get('title') or phase.get('id')}\n"
        "For each node below, write concise actionable 6-field `playbook` strings "
        "(`input`, `method`, `output`, `resource`, `test`, `stop`; each <= 80 chars, "
        "specific tool/entry/check, never repeat node body verbatim).\n"
        'Output STRICT JSON only: {"playbooks": {"M1": {"input":"...","method":"...","output":"...","resource":"...","test":"...","stop":"..."}}}\n'
        f"Nodes:\n{json.dumps(compact_nodes, ensure_ascii=False)}"
    )
    parsed = _invoke_hydration_llm(prov, cli_spec, store_root, model_params, prompt, deadline)
    books = parsed.get("playbooks") if isinstance(parsed, dict) and isinstance(parsed.get("playbooks"), dict) else {}
    out: dict[str, dict[str, str]] = {}
    for n in nodes:
        nid = str(n.get("id") or "")
        cand = books.get(nid)
        if not isinstance(cand, dict):
            continue
        clean_book: dict[str, str] = {}
        for k in ("input", "method", "output", "resource", "test", "stop"):
            val = str(cand.get(k) or "").strip()[:160]
            if val:
                clean_book[k] = val
        if clean_book:
            out[nid] = clean_book
    return out


def _sync_plan_artifacts_in_tx(
    db,
    gid: str,
    line: str,
    expected_revision: int,
    *,
    updated_ms: list[dict[str, Any]] | None = None,
    review_report: dict[str, Any] | None = None,
    review_reuse: dict[str, Any] | None = None,
) -> tuple[bool, str]:
    """Merge hydrated playbooks and/or completed review into DB WITHOUT bumping goal_specs.revision."""
    from . import goals_plans as gp

    goal_row = db.execute("SELECT * FROM goals WHERE id=?", (gid,)).fetchone()
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not goal_row or not spec_row or spec_row["status"] != "planning":
        return False, ""
    if int(spec_row["revision"] or 0) != int(expected_revision):
        return False, ""

    phases = gp._safe_json_loads(spec_row["phases_json"], [])
    cur_ms = gp._safe_json_loads(spec_row["milestones_json"], [])
    criteria = gp._safe_json_loads(spec_row["criteria_json"], [])
    boundaries = gp._safe_json_loads(spec_row["boundaries_json"], [])
    notes, checkpoint = goal_chat.context(db, gid, line)

    if updated_ms is not None:
        cur_ms = updated_ms
        db.execute("UPDATE goal_specs SET milestones_json=? WHERE goal=?", (pack(cur_ms), gid))

    new_chart = goal_chat.diagram(gid, line, phases, cur_ms)
    fp = goal_design_review.fingerprint(
        spec_row["brief"],
        criteria,
        boundaries,
        cur_ms,
        goal_row["title"],
        spec_row["summary"],
        goal_row["due"],
        notes.get("active"),
    )

    if review_report is not None:
        checkpoint = {
            "reuse": review_reuse if isinstance(review_reuse, dict) else (checkpoint.get("reuse") or {}),
            "latest": {"fingerprint": fp, "report": review_report},
        }
        goal_chat.save_context(db, gid, line, notes, checkpoint)

    # Keep latest goal_chat_parts chart version & design_review aligned so decisions/stage view stay active!
    pm_feed = gp._safe_json_loads(spec_row["pm_feed_json"], [])
    last_vixi = next((e["id"] for e in reversed(pm_feed) if isinstance(e, dict) and e.get("role") == "vixi"), "")
    if last_vixi:
        part_row = db.execute(
            "SELECT payload FROM goal_chat_parts WHERE goal=? AND line=? AND message=?",
            (gid, line, last_vixi),
        ).fetchone()
        if part_row:
            payload = gp._safe_json_loads(part_row["payload"], {})
            if payload.get("groups"):
                payload["groups"] = new_chart["groups"]
            payload["version"] = new_chart["version"]
            if review_report is not None:
                payload["design_review"] = dict(review_report, fingerprint=fp)
            elif isinstance(payload.get("design_review"), dict):
                payload["design_review"]["fingerprint"] = fp
            db.execute(
                "UPDATE goal_chat_parts SET payload=? WHERE goal=? AND line=? AND message=?",
                (pack(payload), gid, line, last_vixi),
            )

    new_hash = compute_plan_hash(phases, cur_ms, criteria)
    return True, new_hash


def schedule_enrichment(
    store,
    gid: str,
    plan_hash: str,
    ctx_snapshot: dict[str, Any],
    job_meta: dict[str, Any],
) -> bool:
    """Spawn detached background enrichment thread for skeleton playbook hydration + RevFactory verification."""
    if (os.environ.get("APLIOT_AGENT_MODE") or "").strip().lower() == "local":
        return False
    prov = ctx_snapshot.get("fast_provider_cfg")
    cli_spec = ctx_snapshot.get("cli_routing_spec")
    if not brain_harness.provider_supports_native_tools(prov) and not cli_spec:
        return False

    key = (str(gid), str(plan_hash))
    with _ACTIVE_LOCK:
        if key in _ACTIVE_JOBS:
            return False
        _ACTIVE_JOBS.add(key)

    def _run() -> None:
        cur_hash = plan_hash
        try:
            from . import goals_plans as gp

            line = str((ctx_snapshot.get("goal_detail") or {}).get("line") or "")
            store_root = ctx_snapshot.get("store_root")
            model_params = ctx_snapshot.get("model_params")
            skeleton_ids = set(job_meta.get("skeleton_node_ids") or ())
            expected_rev = int(job_meta.get("revision") or 0)
            goal_title = str((ctx_snapshot.get("goal_detail") or {}).get("title") or "")
            deadline = time.monotonic() + 240.0

            with store.read() as db:
                spec_r = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
                if not spec_r or spec_r["status"] != "planning":
                    return
                if not expected_rev:
                    expected_rev = int(spec_r["revision"] or 0)
                phases = gp._safe_json_loads(spec_r["phases_json"], [])
                ms = gp._safe_json_loads(spec_r["milestones_json"], [])

            # Stage 2: Phase playbook hydration (only when skeleton nodes need enrichment)
            if skeleton_ids and ms:
                phase_nodes: dict[str, list[dict[str, Any]]] = {}
                for m in ms:
                    if isinstance(m, dict) and str(m.get("id") or "") in skeleton_ids:
                        pid = str(m.get("phase_id") or "")
                        phase_nodes.setdefault(pid, []).append(m)
                phase_map = {str(p.get("id") or ""): p for p in phases if isinstance(p, dict)}
                hydrated_cnt = 0
                tot_phases = len(phase_nodes)

                def _hyd_one(pid: str, batch: list[dict[str, Any]]) -> tuple[str, dict[str, dict[str, str]]]:
                    return pid, hydrate_phase_playbooks(
                        phase_map.get(pid, {"id": pid, "title": pid}),
                        batch,
                        goal_title=goal_title,
                        prov=(prov if brain_harness.provider_supports_native_tools(prov) else None),
                        cli_spec=cli_spec,
                        store_root=str(store_root) if store_root else None,
                        model_params=model_params,
                        deadline=deadline,
                    )

                merged_ms = copy.deepcopy(ms)
                by_nid = {str(m.get("id") or ""): m for m in merged_ms if isinstance(m, dict)}

                if brain_harness.provider_supports_native_tools(prov) and tot_phases > 1:
                    pool = ThreadPoolExecutor(max_workers=min(3, tot_phases))
                    try:
                        futs = [pool.submit(_hyd_one, pid, batch) for pid, batch in phase_nodes.items()]
                        for fut in as_completed(futs, timeout=max(10.0, deadline - time.monotonic())):
                            try:
                                _pid, books = fut.result()
                            except Exception:
                                books = {}
                            for nid, book in books.items():
                                if nid in by_nid:
                                    by_nid[nid]["playbook"] = {**(by_nid[nid].get("playbook") or {}), **book}
                            hydrated_cnt += 1
                            with store.tx() as db:
                                ok, nh = _sync_plan_artifacts_in_tx(db, gid, line, expected_rev, updated_ms=merged_ms)
                                if not ok:
                                    return
                                if nh != cur_hash:
                                    db.execute("DELETE FROM goal_verifications WHERE goal=? AND plan_hash=?", (gid, nh))
                                    db.execute(
                                        "UPDATE goal_verifications SET plan_hash=?, hydrated_phases=?, updated=? WHERE goal=? AND plan_hash=?",
                                        (nh, hydrated_cnt, now(), gid, cur_hash),
                                    )
                                    cur_hash = nh
                                else:
                                    db.execute(
                                        "UPDATE goal_verifications SET hydrated_phases=?, updated=? WHERE goal=? AND plan_hash=?",
                                        (hydrated_cnt, now(), gid, cur_hash),
                                    )
                    finally:
                        pool.shutdown(wait=False, cancel_futures=True)
                else:
                    for pid, batch in phase_nodes.items():
                        if time.monotonic() >= deadline - 15.0:
                            break
                        try:
                            _pid, books = _hyd_one(pid, batch)
                        except Exception:
                            books = {}
                        for nid, book in books.items():
                            if nid in by_nid:
                                by_nid[nid]["playbook"] = {**(by_nid[nid].get("playbook") or {}), **book}
                        hydrated_cnt += 1
                        with store.tx() as db:
                            ok, nh = _sync_plan_artifacts_in_tx(db, gid, line, expected_rev, updated_ms=merged_ms)
                            if not ok:
                                return
                            if nh != cur_hash:
                                db.execute("DELETE FROM goal_verifications WHERE goal=? AND plan_hash=?", (gid, nh))
                                db.execute(
                                    "UPDATE goal_verifications SET plan_hash=?, hydrated_phases=?, updated=? WHERE goal=? AND plan_hash=?",
                                    (nh, hydrated_cnt, now(), gid, cur_hash),
                                )
                                cur_hash = nh
                            else:
                                db.execute(
                                    "UPDATE goal_verifications SET hydrated_phases=?, updated=? WHERE goal=? AND plan_hash=?",
                                    (hydrated_cnt, now(), gid, cur_hash),
                                )

            # Stage 3: Async RevFactory verification
            with store.tx() as db:
                db.execute(
                    "UPDATE goal_verifications SET hydrating=0, stage='verify_angles', updated=? WHERE goal=? AND plan_hash=?",
                    (now(), gid, cur_hash),
                )
            with store.read() as db:
                detail = gp.get_goal_detail(db, gid, store_root=store_root)
            if detail.get("status") != "planning" or int(detail.get("revision") or 0) != expected_rev:
                return

            plan_obj = {
                "title": detail.get("title") or "",
                "summary": detail.get("summary") or "",
                "due": detail.get("due") or "",
                "milestones": detail.get("milestones") or [],
                "criteria": detail.get("criteria") or [],
            }
            ver_ctx = dict(ctx_snapshot, _deadline=time.monotonic() + 180.0, goal_detail=detail)
            use_api = prov if brain_harness.provider_supports_native_tools(prov) else None
            ver_rep = goal_harness.run_parallel_goal_verifier(
                use_api,
                ver_ctx,
                plan_obj,
                text_invoke=(
                    None
                    if use_api
                    else (lambda s, u, dl=None: gp._goal_model_text(dict(ver_ctx, _deadline=dl) if dl else ver_ctx, s, u))
                ),
            )
            ver_ctx["verifier_result"] = ver_rep
            review = goal_design_review.run(ver_ctx, plan_obj, None, gp._invoke_goal_review)
            with store.tx() as db:
                ok, nh = _sync_plan_artifacts_in_tx(
                    db,
                    gid,
                    line,
                    expected_rev,
                    review_report=review.report,
                    review_reuse=review.reuse,
                )
                if ok:
                    if nh != cur_hash:
                        db.execute("DELETE FROM goal_verifications WHERE goal=? AND plan_hash=?", (gid, nh))
                    db.execute(
                        """UPDATE goal_verifications
                           SET plan_hash=?, status='done', stage='done', hydrating=0, verifying=0, report_json=?, updated=?
                           WHERE goal=? AND plan_hash=?""",
                        (nh, pack(review.report), now(), gid, cur_hash),
                    )
        except Exception:
            try:
                with store.tx() as db:
                    db.execute(
                        "UPDATE goal_verifications SET status='failed', hydrating=0, verifying=0, updated=? WHERE goal=? AND plan_hash=?",
                        (now(), gid, cur_hash),
                    )
            except Exception:
                pass
        finally:
            with _ACTIVE_LOCK:
                _ACTIVE_JOBS.discard(key)

    threading.Thread(target=_run, name=f"goal-bg-{gid[:8]}", daemon=True).start()
    return True
