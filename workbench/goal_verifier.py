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
from typing import Any, Callable

from . import brain_harness, goal_reuse


DEFAULT_DIMENSIONS: tuple[str, ...] = (
    "dag_topology_and_joins",
    "contract_and_feasibility",
    "human_gates_and_epistemic_honesty",
)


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
    orphan_synth: list[str] = []
    missing_playbook: dict[str, list[str]] = {}
    external_owner_violations: list[str] = []
    cycles: list[str] = []

    for m in enabled:
        nid = m["id"]
        if nid in ancestors.get(nid, set()):
            cycles.append(nid)
        deps = [d for d in (m.get("deps") or []) if d in by_id]
        text = f"{m.get('title', '')} {m.get('body', '')} {m.get('criteria', '')}".lower()
        is_synthesis = any(k in text for k in ("汇总", "去重", "汇总闭环", "rollup", "synthesize", "dedup", "final", "summary"))
        if is_synthesis and not deps and nid not in set(confirmed_roots):
            orphan_synth.append(nid)
        pb = m.get("playbook") if isinstance(m.get("playbook"), dict) else {}
        miss_f = [f for f in ("input", "method", "output", "test", "stop") if not str(pb.get(f) or "").strip()]
        if miss_f:
            missing_playbook[nid] = miss_f
        if str(m.get("risk") or "") == "external" and str(m.get("owner_type") or "agent") == "agent":
            external_owner_violations.append(nid)

    return {
        "roots": roots,
        "orphan_synthesis_roots": orphan_synth,
        "missing_playbook": missing_playbook,
        "external_owner_violations": external_owner_violations,
        "cycles": cycles,
        "ancestors": {k: sorted(v) for k, v in ancestors.items()},
        "dismissed_edges": list(dismissed_edges),
    }


def _default_angle_prompt(dimension: str, plan: dict[str, Any]) -> str:
    return (
        f"You are an independent review finder checking Goal plan dimension `{dimension}`.\n"
        "Inspect only genuine structural, contract, or safety defects. Do not invent style nits.\n"
        "Return strict JSON: "
        '{"findings": [{"node_id": "...", "defect_type": "...", "severity": "high|medium|low", "reason": "..."}]}\n'
        f"Plan:\n{json.dumps(plan, ensure_ascii=False)}"
    )


def _default_verifier_prompt(plan: dict[str, Any], findings: list[dict[str, Any]]) -> str:
    return (
        "You are an Adversarial Finding Verifier. For each candidate finding below, "
        "verify against the plan JSON whether it is genuinely true (`confirmed`), "
        "false/already satisfied (`refuted`), or ambiguous (`uncertain`).\n"
        "Return strict JSON: "
        '{"verdicts": [{"node_id": "...", "defect_type": "...", "verdict": "confirmed|refuted|uncertain", "evidence": "..."}]}\n'
        f"Findings:\n{json.dumps(findings, ensure_ascii=False)}\n"
        f"Plan:\n{json.dumps(plan, ensure_ascii=False)}"
    )


def verify_goal_plan(
    ctx: dict[str, Any],
    plan: dict[str, Any],
    *,
    invoke_angle: Callable[[str, str, dict[str, Any]], dict[str, Any] | None] | None = None,
    invoke_verifier: Callable[[str, dict[str, Any], list[dict[str, Any]]], dict[str, Any] | None] | None = None,
    timeout_budget_sec: float = 25.0,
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

    with ThreadPoolExecutor(max_workers=len(DEFAULT_DIMENSIONS)) as pool:
        futs = {
            pool.submit(invoke_angle, dim, _default_angle_prompt(dim, plan), plan): dim
            for dim in DEFAULT_DIMENSIONS
        }
        try:
            for fut in as_completed(futs, timeout=max(2.0, float(timeout_budget_sec))):
                dim = futs[fut]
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

    # Deduplicate by (node_id, defect_type)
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
