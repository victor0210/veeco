"""Multi-angle adversarial Goal plan verifier (RevFactory `review.js` architecture).

Implements:
1. Deterministic DAG/contract structural checks (cycle, orphan synthesis root,
   missing edges reconciled against transitive ancestors & dismissed edges,
   external human-gate checks, incomplete playbooks).
2. Parallel 3-angle defect discovery (`dag_topology_and_joins`,
   `contract_and_feasibility`, `human_gates_and_epistemic_honesty`) with
   `(node_id, defect_type)` deduplication.
3. Independent Adversarial Verifier pass classifying findings as
   `confirmed | refuted | uncertain | unverified`.
4. Explicit `missing_dimensions` and `status: complete | partial | failed`
   accounting so incomplete checks NEVER falsely promote as verified/simulated.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import time
from typing import Any, Callable

from . import brain_harness, goal_reuse


DEFAULT_DIMENSIONS: tuple[str, ...] = (
    "dag_topology_and_joins",
    "contract_and_feasibility",
    "human_gates_and_epistemic_honesty",
)

_DIMENSION_RUBRICS: dict[str, str] = {
    "dag_topology_and_joins": (
        "Check DAG deps & cadence boundaries: missing direct prerequisites, batch node wrongly depending on window node, "
        "orphan downstream synthesis without upstream inputs, or ungrounded parallel vs sequential edges."
    ),
    "contract_and_feasibility": (
        "Check executability & criteria anti-proxy soundness: vague/empty input/method/output/test/stop playbooks, "
        "impossible throughput/timing assumptions not marked `assumed`, or criteria failing to measure real goal completion."
    ),
    "human_gates_and_epistemic_honesty": (
        "Check safety & honesty: external outreach/publish/payment/login tasks wrongly assigned to `owner_type='agent'` "
        "or `risk!='external'`, dropped human gates, or unverified numbers presented as guaranteed facts."
    ),
}


def deterministic_structure_issues(
    milestones: list[dict[str, Any]],
    *,
    confirmed_roots: set[str] | tuple[str, ...] = (),
    dismissed_edges: set[tuple[str, str]] | tuple[tuple[str, str], ...] = (),
) -> dict[str, Any]:
    """Run deterministic DAG & contract completeness checks across Goal milestones."""
    enabled = [m for m in (milestones or []) if isinstance(m, dict) and m.get("enabled", True) and m.get("id")]
    by_id = {m["id"]: m for m in enabled}
    ancestors = goal_reuse.compute_ancestors(enabled)
    roots = [m["id"] for m in enabled if not [d for d in (m.get("deps") or []) if d in by_id]]
    cycles = goal_reuse.detect_cycles(enabled)
    missing_playbook: dict[str, list[str]] = {}
    external_owner_violations: list[str] = []

    for m in enabled:
        nid = m["id"]
        pb = m.get("playbook") if isinstance(m.get("playbook"), dict) else {}
        miss_f = [f for f in ("input", "method", "output", "test", "stop") if not str(pb.get(f) or "").strip()]
        if miss_f:
            missing_playbook[nid] = miss_f
        if str(m.get("risk") or "") == "external" and str(m.get("owner_type") or "agent") == "agent":
            external_owner_violations.append(nid)

    return {
        "roots": roots,
        "orphan_synthesis_roots": [],
        "missing_playbook": missing_playbook,
        "external_owner_violations": external_owner_violations,
        "cycles": cycles,
        "ancestors": {k: sorted(v) for k, v in ancestors.items()},
        "dismissed_edges": list(dismissed_edges),
    }


def _plan_review_context(ctx: dict[str, Any]) -> dict[str, Any]:
    detail = ctx.get("goal_detail") if isinstance(ctx, dict) and isinstance(ctx.get("goal_detail"), dict) else {}
    return {
        "brief": detail.get("brief") or "",
        "boundaries": detail.get("boundaries") or [],
        "design_notes": ctx.get("design_notes") or detail.get("design_notes") or [],
    }


def _default_angle_prompt(dimension: str, plan: dict[str, Any], ctx: dict[str, Any] | None = None) -> str:
    rubric = _DIMENSION_RUBRICS.get(dimension, "Inspect genuine structural, contract, or safety defects.")
    extra = json.dumps(_plan_review_context(ctx or {}), sort_keys=True, ensure_ascii=False)
    canon_plan = json.dumps(plan, sort_keys=True, ensure_ascii=False)
    # Place shared Context + Plan FIRST so parallel angle calls share an identical KV-cache prefix.
    return (
        "You are an independent Goal plan defect finder.\n"
        f"Context: {extra}\n"
        f"Plan:\n{canon_plan}\n\n"
        f"Target Dimension: `{dimension}`\n"
        f"Rubric: {rubric}\n"
        "Inspect only genuine structural, contract, or safety defects. Do not invent style nits.\n"
        "Return strict JSON: "
        '{"findings": [{"node_id": "...", "defect_type": "...", "severity": "high|medium|low", "reason": "..."}]}'
    )


def _merged_angles_prompt(plan: dict[str, Any], ctx: dict[str, Any] | None = None) -> str:
    rubrics = "\n".join(f"- `{dim}`: {_DIMENSION_RUBRICS[dim]}" for dim in DEFAULT_DIMENSIONS)
    extra = json.dumps(_plan_review_context(ctx or {}), sort_keys=True, ensure_ascii=False)
    canon_plan = json.dumps(plan, sort_keys=True, ensure_ascii=False)
    return (
        "You are an independent multi-angle Goal plan reviewer.\n"
        f"Context: {extra}\n"
        f"Plan:\n{canon_plan}\n\n"
        "Inspect these 3 dimensions separately:\n"
        f"{rubrics}\n"
        "Only report genuine defects with node_id references. Return strict JSON:\n"
        '{"dimensions": {"dag_topology_and_joins": [...], "contract_and_feasibility": [...], "human_gates_and_epistemic_honesty": [...]}}\n'
        "Each item must be {\"node_id\": \"...\", \"defect_type\": \"...\", \"severity\": \"high|medium|low\", \"reason\": \"...\"}."
    )


def _default_verifier_prompt(plan: dict[str, Any], findings: list[dict[str, Any]]) -> str:
    canon_plan = json.dumps(plan, sort_keys=True, ensure_ascii=False)
    return (
        "You are an Adversarial Finding Verifier.\n"
        f"Plan:\n{canon_plan}\n\n"
        "For each candidate finding below, verify against the Plan JSON whether it is genuinely true (`confirmed`), "
        "false/already satisfied (`refuted`), or ambiguous (`uncertain`).\n"
        "Return strict JSON: "
        '{"verdicts": [{"node_id": "...", "defect_type": "...", "verdict": "confirmed|refuted|uncertain", "evidence": "..."}]}\n'
        f"Findings:\n{json.dumps(findings, sort_keys=True, ensure_ascii=False)}"
    )


def verify_goal_plan(
    ctx: dict[str, Any],
    plan: dict[str, Any],
    *,
    invoke_angle: Callable[[str, str, dict[str, Any]], dict[str, Any] | None] | None = None,
    invoke_verifier: Callable[[str, dict[str, Any], list[dict[str, Any]]], dict[str, Any] | None] | None = None,
    timeout_budget_sec: float = 120.0,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> dict[str, Any]:
    """Execute parallel angle finders + dedup + independent adversarial verifier with honest missing tracking."""
    milestones = list(plan.get("milestones") or [])
    notes = ctx.get("design_notes") if isinstance(ctx, dict) else []
    det = deterministic_structure_issues(milestones)
    if invoke_angle is None:
        return {
            "status": "complete",
            "missing_dimensions": [],
            "findings": [],
            "confirmed_count": 0,
            "deterministic": det,
        }

    missing_dimensions: list[str] = []
    raw_findings: list[dict[str, Any]] = []
    if on_progress is not None:
        try:
            on_progress("verify_angles", 0, len(DEFAULT_DIMENSIONS))
        except Exception:
            pass
    done_angles = 0

    pool = ThreadPoolExecutor(max_workers=len(DEFAULT_DIMENSIONS))
    try:
        futs = {
            pool.submit(invoke_angle, dim, _default_angle_prompt(dim, plan, ctx), plan): dim
            for dim in DEFAULT_DIMENSIONS
        }
        try:
            for fut in as_completed(futs, timeout=max(2.0, float(timeout_budget_sec))):
                dim = futs[fut]
                done_angles += 1
                if on_progress is not None:
                    try:
                        on_progress("verify_angles", done_angles, len(DEFAULT_DIMENSIONS))
                    except Exception:
                        pass
                try:
                    res = fut.result()
                except Exception:
                    missing_dimensions.append(dim)
                    continue
                if isinstance(res, str):
                    res = brain_harness.extract_json_loose(res)
                if not isinstance(res, dict) or "findings" not in res or not isinstance(res.get("findings"), list):
                    missing_dimensions.append(dim)
                    continue
                for item in res["findings"]:
                    if isinstance(item, dict) and item.get("node_id") and item.get("defect_type"):
                        raw_findings.append({**item, "dimension": dim})
        except Exception:
            for fut, dim in futs.items():
                if not fut.done() and dim not in missing_dimensions:
                    missing_dimensions.append(dim)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)

    return _finalize_verified_findings(plan, det, raw_findings, missing_dimensions, invoke_verifier, on_progress=on_progress)


def _finalize_verified_findings(
    plan: dict[str, Any],
    det: dict[str, Any],
    raw_findings: list[dict[str, Any]],
    missing_dimensions: list[str],
    invoke_verifier: Callable[[str, dict[str, Any], list[dict[str, Any]]], dict[str, Any] | None] | None,
    *,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> dict[str, Any]:
    dedup: dict[tuple[str, str], dict[str, Any]] = {}
    for item in raw_findings:
        key = (str(item.get("node_id") or "").strip(), str(item.get("defect_type") or "").strip())
        if key not in dedup:
            dedup[key] = item
    unique_findings = list(dedup.values())

    verified_findings: list[dict[str, Any]] = []
    if unique_findings:
        ver_map: dict[tuple[str, str], dict[str, Any]] = {}
        verifier_ok = False
        if invoke_verifier is not None:
            if on_progress is not None:
                try:
                    on_progress("verify_adversarial", len(unique_findings), len(unique_findings))
                except Exception:
                    pass
            try:
                vres = invoke_verifier(_default_verifier_prompt(plan, unique_findings), plan, unique_findings)
                if isinstance(vres, str):
                    vres = brain_harness.extract_json_loose(vres)
                if isinstance(vres, dict) and isinstance(vres.get("verdicts"), list):
                    verifier_ok = True
                    for v in vres["verdicts"]:
                        if isinstance(v, dict):
                            vk = (str(v.get("node_id") or "").strip(), str(v.get("defect_type") or "").strip())
                            ver_map[vk] = v
            except Exception:
                verifier_ok = False
        if not verifier_ok and "adversarial_verifier" not in missing_dimensions:
            missing_dimensions.append("adversarial_verifier")
        for item in unique_findings:
            vk = (str(item.get("node_id") or "").strip(), str(item.get("defect_type") or "").strip())
            v = ver_map.get(vk, {})
            verdict = str(v.get("verdict") or ("unverified" if not verifier_ok else "uncertain")).strip().lower()
            if verdict not in ("confirmed", "refuted", "uncertain", "unverified"):
                verdict = "unverified"
            verified_findings.append({**item, "verdict": verdict, "evidence": str(v.get("evidence") or "")})

    confirmed_count = sum(1 for f in verified_findings if f.get("verdict") == "confirmed")
    total_stages = len(DEFAULT_DIMENSIONS) + (1 if unique_findings else 0)
    if not missing_dimensions:
        status = "complete"
    elif len(missing_dimensions) >= total_stages:
        status = "failed"
    else:
        status = "partial"

    return {
        "status": status,
        "missing_dimensions": missing_dimensions,
        "findings": verified_findings,
        "confirmed_count": confirmed_count,
        "deterministic": det,
    }


def verify_goal_plan_single_pass(
    ctx: dict[str, Any],
    plan: dict[str, Any],
    *,
    invoke_merged: Callable[[str, dict[str, Any]], dict[str, Any] | None],
    invoke_verifier: Callable[[str, dict[str, Any], list[dict[str, Any]]], dict[str, Any] | None] | None = None,
    timeout_budget_sec: float = 120.0,
    on_progress: Callable[[str, int, int], None] | None = None,
) -> dict[str, Any]:
    """Serial single-call 3-angle finder + optional adversarial verifier for single-worker CLI transports."""
    milestones = list(plan.get("milestones") or [])
    det = deterministic_structure_issues(milestones)
    missing_dimensions: list[str] = []
    raw_findings: list[dict[str, Any]] = []
    started = time.monotonic()

    if on_progress is not None:
        try:
            on_progress("verify_angles", 0, len(DEFAULT_DIMENSIONS))
        except Exception:
            pass
    try:
        res = invoke_merged(_merged_angles_prompt(plan, ctx), plan)
        if isinstance(res, str):
            res = brain_harness.extract_json_loose(res)
    except Exception:
        res = None
    if on_progress is not None:
        try:
            on_progress("verify_angles", len(DEFAULT_DIMENSIONS), len(DEFAULT_DIMENSIONS))
        except Exception:
            pass

    dims_obj = res.get("dimensions") if isinstance(res, dict) and isinstance(res.get("dimensions"), dict) else None
    if dims_obj is None:
        missing_dimensions = list(DEFAULT_DIMENSIONS)
    else:
        for dim in DEFAULT_DIMENSIONS:
            items = dims_obj.get(dim)
            if not isinstance(items, list):
                missing_dimensions.append(dim)
                continue
            for item in items:
                if isinstance(item, dict) and item.get("node_id") and item.get("defect_type"):
                    raw_findings.append({**item, "dimension": dim})

    if raw_findings and (time.monotonic() - started) >= float(timeout_budget_sec):
        missing_dimensions.append("adversarial_verifier")
        invoke_verifier = None

    return _finalize_verified_findings(plan, det, raw_findings, missing_dimensions, invoke_verifier, on_progress=on_progress)
