"""Tool-grounded Goal PM planning & verification harness (Codex + RevFactory).

Combines Codex-style iterative tool verification (`read_goal_context`,
`validate_plan_draft`, `submit_goal_plan`) with RevFactory multi-angle
adversarial verification (`goal_verifier.verify_goal_plan`) and domain-general
multi-channel / human-gate / cadence decomposition contracts.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any, Callable

from . import brain_harness, goal_verifier, providers


_PLAN_PHASES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Unique phase id e.g. p1, p2"},
            "title": {"type": "string", "description": "Business outcome title for this phase"},
            "short_title": {"type": "string", "description": "Short 2-7 CJK char or 1-3 word phase label"},
        },
        "required": ["id", "title", "short_title"],
    },
}

_PLAN_MILESTONES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "Stable unique node id e.g. M1, M2"},
            "phase_id": {"type": "string", "description": "Must match an id in phases"},
            "title": {"type": "string", "description": "Required concise action title"},
            "short_title": {"type": "string", "description": "Short 2-7 CJK char or 1-3 word node label"},
            "body": {"type": "string"},
            "criteria": {"type": "string"},
            "owner_type": {"type": "string", "enum": ["agent", "me", "external"]},
            "risk": {"type": "string", "enum": ["low", "high", "external"]},
            "deps": {"type": "array", "items": {"type": "string"}},
            "cadence": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["once", "batch", "window"]},
                    "every": {"type": "string"},
                },
                "required": ["mode"],
            },
            "playbook": {
                "type": "object",
                "properties": {
                    "input": {"type": "string"},
                    "method": {"type": "string"},
                    "output": {"type": "string"},
                    "resource": {"type": "string"},
                    "test": {"type": "string"},
                    "stop": {"type": "string"},
                },
                "required": ["input", "method", "output", "test", "stop"],
            },
        },
        "required": ["id", "phase_id", "title", "short_title", "owner_type", "risk", "deps", "playbook"],
    },
}

_PLAN_CRITERIA_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "text": {"type": "string"},
            "kind": {"type": "string", "enum": ["target", "safety"]},
            "definition_basis": {"type": "string", "enum": ["given", "derived", "assumed"]},
            "verifier": {"type": "string"},
            "anti_proxy": {"type": "string"},
        },
        "required": ["id", "text", "definition_basis"],
    },
}

GOAL_TOOL_SPECS: list[brain_harness.ToolSpec] = [
    brain_harness.ToolSpec(
        name="read_goal_context",
        description="Read current goal brief, existing milestones, criteria, boundaries, design notes, and recent feed.",
        parameters={"type": "object", "properties": {}, "required": []},
        mutating=False,
    ),
    brain_harness.ToolSpec(
        name="validate_plan_draft",
        description="Run deterministic DAG, phase ownership, title completeness, human-gate, playbook, and decomposition checks BEFORE submitting.",
        parameters={
            "type": "object",
            "properties": {
                "phases": _PLAN_PHASES_SCHEMA,
                "milestones": _PLAN_MILESTONES_SCHEMA,
                "criteria": _PLAN_CRITERIA_SCHEMA,
            },
            "required": ["phases", "milestones"],
        },
        mutating=False,
    ),
    brain_harness.ToolSpec(
        name="submit_goal_plan",
        description="Submit finalized Goal PM turn output (`replace_plan`, `discuss`, `draft_nudge`, or `progress_brief`). When modifying an existing plan, preserve ALL existing nodes with complete `id`, `phase_id`, `title`, `owner_type`, `risk`, `deps`, and `playbook`.",
        parameters={
            "type": "object",
            "properties": {
                "operation": {"type": "string", "enum": ["discuss", "replace_plan", "draft_nudge", "progress_brief"]},
                "reply": {"type": "string"},
                "title": {"type": "string"},
                "summary": {"type": "string"},
                "due": {"type": "string"},
                "phases": _PLAN_PHASES_SCHEMA,
                "milestones": _PLAN_MILESTONES_SCHEMA,
                "criteria": _PLAN_CRITERIA_SCHEMA,
                "decisions": {"type": "array", "items": {"type": "object"}},
                "preferences": {"type": "array", "items": {"type": "object"}},
                "nudge": {"type": "object"},
                "scale": {"type": "object"},
            },
            "required": ["operation", "reply"],
        },
        mutating=True,
    ),
]


GOAL_HARNESS_SYSTEM_PROMPT = """You are Vixi, Veeco's Principal Goal Architect & Risk-Controlled PM.
Mandatory protocol:
1. Call `read_goal_context` first when planning or modifying non-trivial goals.
2. Required field completeness:
   - ALWAYS provide both `phases` (`id`, `title`, `short_title`) and `milestones`, and ensure EVERY milestone has non-empty `id`, `phase_id` (matching a phase in `phases`), non-empty `title`, `short_title`, `owner_type`, `risk`, `deps`, and complete `playbook` (`input`, `method`, `output`, `test`, `stop`, `resource`).
   - When modifying/repairing an existing plan (`current_goal.milestones` is non-empty), copy forward ALL untouched milestones in full (never drop `title`, `phase_id`, `owner_type`, `risk`, `playbook`, `cadence`, or `deps`).
3. Domain-general decomposition rubric:
   - Adapt complexity to the goal's real structure (do NOT pad simple linear goals with fake steps, and do NOT collapse distinct workstreams):
   - When a goal spans multiple independent discovery/acquisition/execution channels OR combines external human-only gates (`risk='external'`), recurring `batch`/`window` execution, and a deduplicated rollup: model each distinct channel, each human approval/external execution gate (`owner_type='me'` or `'external'`, `risk='external'`), each recurring batch/window stage (`cadence: {mode: 'batch'|'window', every: 'day'}`), and final rollup/verification as separate nodes (typically 6-12 nodes) with acyclic `deps`.
   - When a goal is a clean single-track task, keep it lean (2-5 `once` nodes).
4. Human & safety boundaries:
   - External outreach, public posting, account logins, payments, and human approvals MUST stay `owner_type='me'` (or `'external'`) with `risk='external'`, NEVER automated `'agent'`.
   - Preserve existing external human gates and existing `test`/`stop` rules unless the user explicitly requested changing them.
   - Surface unverified scale/quota/SLA numbers honestly as `definition_basis='assumed'`.
5. Before `submit_goal_plan` with `operation='replace_plan'`, call `validate_plan_draft` with both `phases` and `milestones`, fix every reported schema/DAG/gate error, and then call `submit_goal_plan`.
6. Keep user-facing `reply` natural-language Markdown (never raw JSON).
"""


def _check_preserved_external_gates(existing: list[dict], proposed: list[dict]) -> list[str]:
    prev_ext = {
        str(m.get("id")): m
        for m in (existing or [])
        if isinstance(m, dict) and m.get("id") and (m.get("owner_type") == "external" or m.get("risk") == "external")
    }
    by_id = {str(m.get("id")): m for m in (proposed or []) if isinstance(m, dict) and m.get("id")}
    violations: list[str] = []
    for eid in prev_ext:
        node = by_id.get(eid)
        if node and str(node.get("owner_type") or "") == "agent":
            violations.append(eid)
    return violations


def _is_underdecomposed_hybrid_dag(milestones: list[dict[str, Any]]) -> bool:
    """Language-agnostic structural check: recurring + external-gated graphs need >= 6 separated nodes."""
    from . import goal_canvas

    has_cadence = any(goal_canvas.node_cadence_mode(m) in ("batch", "window") for m in milestones if isinstance(m, dict))
    has_external = any(
        isinstance(m, dict) and (m.get("owner_type") == "external" or m.get("risk") == "external")
        for m in milestones
    )
    return bool(has_cadence and has_external and len(milestones) < 6)


def _validate_host_plan_contract(phases: list[dict[str, Any]], milestones: list[dict[str, Any]]) -> list[str]:
    """Validate phases/milestones against goals_plans._check_model_plan before accepting submission."""
    from . import goals_plans as gp
    from .store import Problem

    errs: list[str] = []
    for idx, m in enumerate(milestones):
        if not isinstance(m, dict):
            errs.append(f"milestones[{idx}] must be an object")
            continue
        if not str(m.get("id") or "").strip():
            errs.append(f"milestones[{idx}] missing non-empty `id`")
        if not str(m.get("title") or "").strip():
            errs.append(f"milestones[{idx}] (`{m.get('id', '?')}`) missing non-empty `title`")
    if not phases:
        errs.append("`phases` array is required (`id`, `title`, `short_title`) and every milestone must set `phase_id`.")
    if not errs:
        try:
            gp._check_model_plan(milestones, phases)
        except Problem as exc:
            errs.append(str(exc))
    return errs


class GoalHarnessRuntime:
    """Host-enforced tool handler for Goal PM planning and structural validation."""

    def __init__(self, ctx_bundle: dict[str, Any], ctx_payload: dict[str, Any]):
        self.ctx_bundle = ctx_bundle
        self.ctx_payload = ctx_payload
        self.submitted: dict[str, Any] | None = None

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        if name == "read_goal_context":
            return {"ok": True, "goal_context": self.ctx_payload}

        if name == "validate_plan_draft":
            ms = args.get("milestones") if isinstance(args.get("milestones"), list) else []
            phases = args.get("phases") if isinstance(args.get("phases"), list) else []
            det = goal_verifier.deterministic_structure_issues(ms)
            contract_errors = _validate_host_plan_contract(phases, ms)
            existing = ((self.ctx_payload.get("当前专项") or {}).get("milestones")) or []
            gate_downgrades = _check_preserved_external_gates(existing, ms)
            warnings: list[str] = []
            if not existing and _is_underdecomposed_hybrid_dag(ms):
                warnings.append(
                    f"Plan combines recurring batch/window stages with external human gates in only {len(ms)} nodes; separate independent channels, human gates, recurring stages, and final rollup into distinct nodes (>= 6)."
                )
            ok = not (
                contract_errors
                or det["cycles"]
                or det["orphan_synthesis_roots"]
                or det["external_owner_violations"]
                or gate_downgrades
                or warnings
            )
            return {
                "ok": ok,
                "phases_count": len(phases),
                "node_count": len(ms),
                "contract_errors": contract_errors,
                "cycles": det["cycles"],
                "orphan_synthesis_roots": det["orphan_synthesis_roots"],
                "missing_playbook": det["missing_playbook"],
                "external_owner_violations": det["external_owner_violations"],
                "preserved_gate_violations": gate_downgrades,
                "decomposition_warnings": warnings,
            }

        if name == "submit_goal_plan":
            op = str(args.get("operation") or "discuss").strip().lower()
            ms = args.get("milestones") if isinstance(args.get("milestones"), list) else []
            phases = args.get("phases") if isinstance(args.get("phases"), list) else []
            if op == "replace_plan":
                det = goal_verifier.deterministic_structure_issues(ms)
                contract_errors = _validate_host_plan_contract(phases, ms)
                existing = ((self.ctx_payload.get("当前专项") or {}).get("milestones")) or []
                gate_downgrades = _check_preserved_external_gates(existing, ms)
                under_decomp = (not existing and _is_underdecomposed_hybrid_dag(ms))
                if (
                    contract_errors
                    or det["cycles"]
                    or det["orphan_synthesis_roots"]
                    or det["external_owner_violations"]
                    or gate_downgrades
                    or under_decomp
                ):
                    return {
                        "ok": False,
                        "rejected": True,
                        "error": "Fix contract/DAG/decomposition/human-gate errors before submitting.",
                        "contract_errors": contract_errors,
                        "cycles": det["cycles"],
                        "orphan_synthesis_roots": det["orphan_synthesis_roots"],
                        "external_owner_violations": det["external_owner_violations"],
                        "preserved_gate_violations": gate_downgrades,
                        "under_decomposed_hybrid": under_decomp,
                    }
            self.submitted = dict(args)
            return {"ok": True, "accepted": True, "operation": op, "node_count": len(ms)}

        return {"ok": False, "error": f"Unknown tool: {name}"}


def run_parallel_goal_verifier(
    prov: dict[str, Any] | None,
    ctx_bundle: dict[str, Any],
    plan: dict[str, Any],
    *,
    text_invoke: Callable[[str, str], str] | None = None,
) -> dict[str, Any]:
    """Run RevFactory 3-angle parallel finders + adversarial verifier via provider API or CLI text fallback."""
    if not isinstance(prov, dict) and text_invoke is None:
        return goal_verifier.verify_goal_plan(ctx_bundle, plan, invoke_angle=None, invoke_verifier=None, timeout_budget_sec=5.0)
    effort = str((prov or {}).get("effort") or os.environ.get("APLIOT_HARNESS_EFFORT") or "low")

    def _call_json(prompt_txt: str) -> dict[str, Any] | None:
        if isinstance(prov, dict):
            cfg_req = {**prov, "timeout_sec": 16, "_request_deadline": time.monotonic() + 16}
            resp = providers.call_provider_chat(
                cfg_req,
                {
                    "model": prov.get("model") or "",
                    "messages": [{"role": "user", "content": prompt_txt}],
                    "temperature": 0,
                    "_effort": effort,
                    "max_tokens": 1024,
                },
            )
            msg = (resp.get("choices") or [{}])[0].get("message") or {}
            return brain_harness.extract_json_loose(str(msg.get("content") or ""))
        assert text_invoke is not None
        raw = text_invoke("Return strict JSON only.", prompt_txt)
        return brain_harness.extract_json_loose(str(raw or ""))

    def invoke_angle(_dim: str, prompt_txt: str, _plan: dict[str, Any]) -> dict[str, Any] | None:
        return _call_json(prompt_txt)

    def invoke_verifier(prompt_txt: str, _plan: dict[str, Any], _findings: list[dict[str, Any]]) -> dict[str, Any] | None:
        return _call_json(prompt_txt)

    return goal_verifier.verify_goal_plan(
        ctx_bundle,
        plan,
        invoke_angle=invoke_angle,
        invoke_verifier=invoke_verifier,
        timeout_budget_sec=22.0,
    )


def plan_with_harness(
    ctx_bundle: dict[str, Any],
    ctx_payload: dict[str, Any],
    *,
    prov: dict[str, Any] | None,
    text_invoke: Callable[[str, str], str] | None = None,
) -> dict[str, Any] | None:
    """Execute Goal PM planning via NativeToolLoopBackend (native tools or json_actions fallback)."""
    if (os.environ.get("APLIOT_AGENT_MODE") or "").strip().lower() == "local":
        return None
    if (os.environ.get("APLIOT_HARNESS_ENGINE") or "").strip().lower() == "legacy":
        return None
    has_native = brain_harness.provider_supports_native_tools(prov)
    if (not has_native and text_invoke is None) or ctx_bundle.get("media"):
        return None

    rt = GoalHarnessRuntime(ctx_bundle, ctx_payload)
    router = brain_harness.ToolRouter(GOAL_TOOL_SPECS, max_blocked_retries=1)
    if has_native:
        backend = brain_harness.NativeToolLoopBackend(provider_cfg=prov)
    else:
        assert text_invoke is not None

        def _cli_fallback(messages: list[dict[str, Any]], _timeout_sec: int) -> tuple[str, dict[str, Any]]:
            sys_txt, user_txt = brain_harness.format_messages_for_cli(messages)
            raw = str(text_invoke(sys_txt, user_txt) or "")
            if not raw.strip():
                raise RuntimeError("cli_empty")
            return raw, {}

        backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=_cli_fallback)
    budget = brain_harness.TurnBudget(
        max_steps=7,
        deadline_seconds=55.0,
        per_call_timeout=26.0,
        effort=str((prov or {}).get("effort") or os.environ.get("APLIOT_HARNESS_EFFORT") or "low"),
    )
    user_payload = "Goal Context JSON:\n" + json.dumps(ctx_payload, ensure_ascii=False)
    loop_res = backend.run(
        system_prompt=GOAL_HARNESS_SYSTEM_PROMPT,
        user_payload=user_payload,
        ctx_obj={"goal_id": (ctx_bundle.get("goal_detail") or {}).get("id")},
        router=router,
        allowed_tools={"read_goal_context", "validate_plan_draft", "submit_goal_plan"},
        execute_tool=rt.execute,
        budget=budget,
    )
    if rt.submitted is not None:
        parsed = rt.submitted
    elif loop_res.answer:
        cand = brain_harness.extract_json_loose(loop_res.answer)
        if cand and ("operation" in cand or "milestones" in cand):
            parsed = cand
        elif ctx_bundle.get("action") != "draft_plan":
            parsed = {"operation": "discuss", "reply": loop_res.answer}
        else:
            return None
    else:
        return None

    # Populate RevFactory parallel multi-angle verification when editing/reviewing a canvas plan.
    if (
        parsed.get("operation") == "replace_plan"
        and ctx_bundle.get("auto_review")
        and (ctx_bundle.get("goal_detail") or {}).get("canvas")
        and (ctx_bundle.get("goal_detail") or {}).get("status") == "planning"
        and budget.remaining_seconds() > 14
    ):
        cand_plan = {
            "title": parsed.get("title") or (ctx_bundle.get("goal_detail") or {}).get("title") or "",
            "milestones": parsed.get("milestones") or [],
            "criteria": parsed.get("criteria") or (ctx_bundle.get("goal_detail") or {}).get("criteria") or [],
        }
        ctx_bundle["verifier_result"] = run_parallel_goal_verifier(
            prov, ctx_bundle, cand_plan, text_invoke=text_invoke
        )
    return parsed
