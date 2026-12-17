"""Tool-grounded Goal PM planning & verification harness (Codex + RevFactory).

Combines low-hop terminal tool submission (`submit_goal_plan`, `patch_plan_nodes`)
with host DAG/gate validation (`goals_plans._check_model_plan`, `_check_preserved_gates`),
RevFactory adversarial verification (`goal_verifier`), and full multi-CLI parity.
"""
from __future__ import annotations

import copy
import json
import os
import time
from typing import Any, Callable

from . import brain_harness, goal_chat_progress, goal_reuse, goal_verifier, providers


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
            "owner_member_id": {"type": "string"},
            "owner_capability": {"type": "string"},
            "owner_label": {"type": "string"},
            "risk": {"type": "string", "enum": ["low", "high", "external"]},
            "flow": {"type": "string"},
            "due": {"type": "string"},
            "due_offset_days": {"type": "integer"},
            "progress_plan": {"type": "object"},
            "deps": {"type": "array", "items": {"type": "string"}},
            "cadence": {
                "type": "object",
                "description": "Required cadence: 'once' for one-off steps, 'batch' for repeatable batch work, 'window' for daily/periodic cutoff steps.",
                "properties": {
                    "mode": {"type": "string", "enum": ["once", "batch", "window"]},
                    "every": {"type": "string"},
                    "at": {"type": "string", "description": "Daily HH:MM cut-off for window nodes"},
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
                "required": ["input", "method", "output", "resource", "test", "stop"],
            },
        },
        "required": ["id", "phase_id", "title", "short_title", "owner_type", "risk", "deps", "cadence", "playbook"],
    },
}

_PLAN_CRITERIA_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "text": {"type": "string"},
            "kind": {"type": "string", "enum": ["target", "safety", "human"]},
            "definition_basis": {"type": "string", "enum": ["given", "derived", "assumed"]},
            "verifier": {"type": "string"},
            "anti_proxy": {"type": "string"},
            "required": {"type": "boolean"},
            "status": {"type": "string"},
        },
        "required": ["id", "text", "definition_basis"],
    },
}

_PLAN_SKELETON_MILESTONES_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            **_PLAN_MILESTONES_SCHEMA["items"]["properties"],
        },
        "required": ["id", "phase_id", "title", "short_title", "owner_type", "risk", "deps"],
    },
}

_DECISIONS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "question": {"type": "string"},
            "options": {"type": "array", "items": {"type": "string"}},
            "reason": {"type": "string", "description": "Concise <=100 char explanation"},
            "impact": {"type": "string", "enum": ["outcome", "policy", "scope", "risk", "resource"]},
            "owner": {"type": "string", "enum": ["user"]},
            "resolved": {"type": "boolean"},
            "safe_default": {"type": "boolean"},
            "when": {"type": "string"},
            "phase_id": {"type": "string"},
        },
        "required": ["question", "options", "reason", "impact", "owner", "resolved", "safe_default"],
    },
}

GOAL_TOOL_SPECS: list[brain_harness.ToolSpec] = [
    brain_harness.ToolSpec(
        name="submit_goal_plan",
        description=(
            "Finalize and submit the Goal PM turn output (`discuss`, `replace_plan`, `draft_nudge`, or `progress_brief`). "
            "Host validates phases/milestones/gates immediately and finishes on acceptance."
        ),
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
                "decisions": _DECISIONS_SCHEMA,
                "preferences": {"type": "array", "items": {"type": "object"}},
                "answered_policy": {"type": "array", "items": {"type": "object"}},
                "repeat_plan": {"type": "object"},
                "surfaces": {"type": "array", "items": {"type": "object"}},
                "nudge": {"type": "object"},
                "scale": {"type": "object"},
            },
            "required": ["operation", "reply"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="patch_plan_nodes",
        description=(
            "Incrementally patch an existing Goal plan (`task_edits`, `add_milestones`, `remove_milestone_ids`, "
            "`add_phases`) without re-emitting untouched nodes. Ideal for large 20-200 node plans."
        ),
        parameters={
            "type": "object",
            "properties": {
                "reply": {"type": "string"},
                "title": {"type": "string"},
                "summary": {"type": "string"},
                "due": {"type": "string"},
                "add_phases": _PLAN_PHASES_SCHEMA,
                "task_edits": {
                    "type": "array",
                    "description": "Node patches; each item MUST specify existing node `id` and only changed fields.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string", "description": "Existing milestone id to patch, e.g. M6"},
                            "title": {"type": "string"},
                            "short_title": {"type": "string"},
                            "body": {"type": "string"},
                            "criteria": {"type": "string"},
                            "owner_type": {"type": "string", "enum": ["agent", "me", "external"]},
                            "risk": {"type": "string", "enum": ["low", "high", "external"]},
                            "deps": {"type": "array", "items": {"type": "string"}},
                            "cadence": _PLAN_MILESTONES_SCHEMA["items"]["properties"]["cadence"],
                            "playbook": {
                                "type": "object",
                                "description": (
                                    "Only changed playbook fields (`input`, `method`, `output`, `resource`). "
                                    "Omit `test` and `stop` unless explicitly authorized by the user."
                                ),
                                "properties": {
                                    "input": {"type": "string"},
                                    "method": {"type": "string"},
                                    "output": {"type": "string"},
                                    "resource": {"type": "string"},
                                    "test": {"type": "string"},
                                    "stop": {"type": "string"},
                                },
                            },
                            "allow_test_stop_edit": {
                                "type": "boolean",
                                "description": "Set true ONLY when user explicitly requested changing `test` or `stop` rules.",
                            },
                        },
                        "required": ["id"],
                    },
                },
                "add_milestones": _PLAN_MILESTONES_SCHEMA,
                "remove_milestone_ids": {"type": "array", "items": {"type": "string"}},
                "allow_test_stop_edit": {
                    "type": "boolean",
                    "description": "Set true ONLY when user explicitly requested changing existing `test` or `stop` rules.",
                },
                "criteria": _PLAN_CRITERIA_SCHEMA,
                "decisions": _DECISIONS_SCHEMA,
                "preferences": {"type": "array", "items": {"type": "object"}},
                "answered_policy": {"type": "array", "items": {"type": "object"}},
                "surfaces": {"type": "array", "items": {"type": "object"}},
                "scale": {"type": "object"},
            },
            "required": ["reply"],
        },
        mutating=True,
        terminal=True,
    ),
]

SKELETON_TOOL_SPECS: list[brain_harness.ToolSpec] = [
    brain_harness.ToolSpec(
        name="submit_goal_plan",
        description=GOAL_TOOL_SPECS[0].description,
        parameters={
            "type": "object",
            "properties": {
                **GOAL_TOOL_SPECS[0].parameters["properties"],
                "milestones": _PLAN_SKELETON_MILESTONES_SCHEMA,
            },
            "required": ["operation", "reply"],
        },
        mutating=True,
        terminal=True,
    ),
    GOAL_TOOL_SPECS[1],
]


GOAL_HARNESS_SYSTEM_PROMPT = """You are Vixi, a practical project partner helping the user turn a goal into a clear, actionable plan.
All relevant goal context (`当前专项`, `当前动作`, `用户消息`, `近期讨论`, `尚未决定的业务规则`) is ALREADY provided in the user prompt JSON. Do NOT ask to read context again.
Reply directly by calling `submit_goal_plan` or `patch_plan_nodes` in ONE step whenever possible:

1. Operation selection (`当前动作` + `当前专项.milestones`):
   - `discuss`: Use ONLY when `当前动作` is `"chat"` (or empty) AND `当前专项.milestones` is empty (or user is purely asking an open question without requesting a plan repair/change). NEVER return `discuss` when `当前专项.milestones` is non-empty and the user asks to repair, check handoffs, or adjust nodes. Put concise strategy advice in `reply` (Markdown) and 1-3 concrete choice cards in `decisions` (each MUST set `question`, `options` 2-4 items, `reason` <=100 chars, `impact` in `outcome|policy|scope|risk|resource`, `owner='user'`, `resolved=false`, `safe_default=false`, plus optional `when`). Leave `milestones` omitted or `[]`.
   - `replace_plan`: Use when `当前动作` is `"draft_plan"`, OR user asks in chat to create/replace the plan. ALWAYS provide complete `phases`, `milestones`, AND non-empty `criteria` (at least 1 concrete measurable criterion; mark unverified targets, rates, quotas, or capacities honestly with `definition_basis='assumed'`, never claim guaranteed delivery). Preserve `kind='human'` criteria and ALL untouched existing node ids, gates, and owners.
   - Incremental edits (`patch_plan_nodes`): When `当前动作` is `"answer_plan"` OR when `当前专项.milestones` already has nodes and specific nodes/phases/contracts change (especially >= 10 nodes), ALWAYS prefer `patch_plan_nodes` (`task_edits`, `add_milestones`, `add_phases`) instead of repeating untouched nodes. In `task_edits`, keep existing `playbook.test` and `playbook.stop` unchanged unless the user explicitly requested changing them (`allow_test_stop_edit=true`).
   - Producer-consumer handoff rule: Whenever a downstream node's `playbook.input` requires a field or identifier (such as `batch_id`, receipt, or tracking key) that its direct upstream producer's `playbook.output` lacks, repair the **upstream producer node(s)** (`playbook.output` / `playbook.method`) at the source via `patch_plan_nodes` while preserving node count, owners, `test`, and `stop`.
   - `progress_brief` / `draft_nudge`: Use when user asks for progress summary/weekly status or drafting a reminder to an external collaborator (never auto-send).
2. Plan completeness, DAG hygiene & copy restraint:
   - Every milestone needs unique `id`, valid `phase_id`, `title`, `short_title`, `owner_type` (`agent`|`me`|`external`), `risk` (`low`|`high`|`external`), `deps` (max 8; `batch` nodes NEVER depend on `window` nodes), and explicit `cadence` (`{mode: 'once'}` for one-off steps, `{mode: 'batch'}` for repeatable batch steps, `{mode: 'window', every: 'day', at: 'HH:MM'}` for fixed cutoff rollups).
   - Include concise `playbook` (`input`, `method`, `output`, `test`, `stop`, `resource` <= 80 chars each; omit repeating `body` inside `method`), EXCEPT when `fast_skeleton` mode is active (`playbook` may be omitted on initial draft so skeleton returns fast and background hydration fills details).
   - Adapt node count & cadence to the real workflow:
     * Simple linear one-shot tasks: keep lean at 2–5 `once` nodes.
     * Multi-channel + external-gate + recurring/batch goals: NEVER collapse two distinct channels or external outreach actions into one generic node; separate EACH distinct channel's prep/validation, EACH human review & irreversible external execution step (`owner_type='me'` or `'external'`, `risk='external'`, naming the concrete action such as sending emails or posting comments in `title`/`body`), EACH recurring `batch` (`cadence: {mode: 'batch'}`) or daily `window` (`cadence: {mode: 'window', every: 'day', at: 'HH:MM'}`) stage, and final deduplicated tally into distinct milestones (typically 6–12 nodes; up to 200 nodes).
   - Irreversible external outreach (sending emails, posting public comments, publishing), logins, payments, and human approvals MUST stay `owner_type='me'` or `'external'` with `risk='external'`, NEVER `'agent'`. NEVER drop or downgrade existing human/external gates, criteria (`kind='human'`), or `test`/`stop` rules unless explicitly instructed.
   - On `answer_plan`: apply ONLY the user's chosen options (`本轮确认的设计选择`) via `patch_plan_nodes` (`task_edits` / `add_milestones` / `summary` / `reply`). NEVER emit or modify `criteria`, NEVER pass `remove_milestone_ids`, NEVER remove existing `deps` or change existing `me`/`external` owners, and leave `decisions` empty `[]` unless a brand-new blocking ambiguity exists (never re-ask answered questions).
3. User-facing copy hygiene (CRITICAL — plain, spoken, human language):
   - Write ALL user-facing fields (`reply`, `phases[].title/short_title`, `milestones[].title/short_title`, `criteria[].text`, `decisions[].question/options/reason/when`, `playbook.*`) in natural, everyday spoken wording matching the user's language.
   - NEVER use stiff corporate/consulting/engineering jargon (avoid words like `口径`, `门禁`, `净新增`, `建档`, `抓手`, `闭环`, `放量门槛`, `拓扑`, `对抗复核`). Say `"怎么算达标"` instead of `"按哪种口径计数"`, `"人工确认"` instead of `"人工门禁"`, `"测试后放大"` instead of `"放量门槛"`.
   - NEVER include internal node IDs such as `(M1)` or `(M15)` in `reply`, `decisions[].question/reason/when`, or `criteria[].text`.
   - Keep `decisions[].options` short, direct, and self-explanatory without repetitive label prefixes (e.g., `"找到 10 万个可联系的客户"` rather than `"可触达口径：10 万个净新增..."`).
   - `reply`: Write 1–2 calm sentences in the user's language (Markdown, never raw JSON). NEVER apologize for or mention internal schema/validation fixes!
   - `criteria[].text`: Keep each criterion scannable (<= 45 CJK chars headline with concrete metric/target; never write multi-sentence prose walls).
"""


def _check_preserved_external_gates(existing: list[dict], proposed: list[dict]) -> list[str]:
    """Validate preserved human/external gates and owner boundaries using goals_plans._check_preserved_gates."""
    from . import goals_plans as gp
    from .store import Problem

    prev_norm = []
    for m in existing or ():
        if isinstance(m, dict) and m.get("id"):
            prev_norm.append(
                {
                    **m,
                    "id": str(m.get("id") or ""),
                    "status": str(m.get("status") or "pending"),
                    "owner_type": str(m.get("owner_type") or "agent"),
                    "risk": str(m.get("risk") or "low"),
                    "deps": list(m.get("deps") or []),
                }
            )
    rev_norm = []
    for m in proposed or ():
        if isinstance(m, dict) and m.get("id"):
            rev_norm.append(
                {
                    **m,
                    "id": str(m.get("id") or ""),
                    "status": str(m.get("status") or "pending"),
                    "owner_type": str(m.get("owner_type") or "agent"),
                    "risk": str(m.get("risk") or "low"),
                    "deps": list(m.get("deps") or []),
                }
            )
    try:
        gp._check_preserved_gates(prev_norm, rev_norm)
    except Problem as exc:
        prev_ext = [
            m["id"]
            for m in prev_norm
            if m.get("enabled", True) and (m.get("owner_type") in ("me", "external") or m.get("risk") == "external")
        ]
        by_id = {m["id"]: m for m in rev_norm}
        broken = [
            eid
            for eid in prev_ext
            if eid not in by_id
            or by_id[eid].get("owner_type") != next((x["owner_type"] for x in prev_norm if x["id"] == eid), "")
            or (next((x["risk"] for x in prev_norm if x["id"] == eid), "") == "external" and by_id[eid].get("risk") != "external")
        ]
        return broken or [str(exc)]
    return []


def _is_underdecomposed_hybrid_dag(milestones: list[dict[str, Any]], *, scale: Any = None) -> bool:
    """Informational check for recurring + external-gated graphs with < 6 nodes."""
    from . import goal_canvas

    has_cadence = any(goal_canvas.node_cadence_mode(m) in ("batch", "window") for m in milestones if isinstance(m, dict))
    if not has_cadence and isinstance(scale, dict):
        try:
            has_cadence = float(scale.get("target") or 0) > 0
        except (TypeError, ValueError):
            has_cadence = False
    has_external = any(
        isinstance(m, dict) and (m.get("owner_type") in ("me", "external") or m.get("risk") == "external")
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


def _compile_plan_patch(
    existing_phases: list[dict[str, Any]],
    existing_ms: list[dict[str, Any]],
    args: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compile a surgical `patch_plan_nodes` delta into full normalized phases & milestones."""
    phases = [copy.deepcopy(p) for p in (existing_phases or ()) if isinstance(p, dict) and p.get("id")]
    phase_idx = {str(p["id"]): i for i, p in enumerate(phases)}
    for p in args.get("add_phases") or ():
        if not isinstance(p, dict) or not p.get("id"):
            continue
        pid = str(p["id"])
        if pid in phase_idx:
            phases[phase_idx[pid]].update(copy.deepcopy(p))
        else:
            phase_idx[pid] = len(phases)
            phases.append(copy.deepcopy(p))

    remove_ids = {str(x).strip() for x in (args.get("remove_milestone_ids") or ()) if str(x).strip()}
    milestones = [
        copy.deepcopy(m)
        for m in (existing_ms or ())
        if isinstance(m, dict) and str(m.get("id") or "") not in remove_ids
    ]
    ms_idx = {str(m.get("id") or ""): i for i, m in enumerate(milestones) if m.get("id")}

    top_allow_ts = bool(args.get("allow_test_stop_edit"))
    for edit in args.get("task_edits") or ():
        if not isinstance(edit, dict):
            continue
        eid = str(edit.get("id") or "").strip()
        if eid not in ms_idx:
            continue
        cur = milestones[ms_idx[eid]]
        allow_ts = bool(edit.get("allow_test_stop_edit") or top_allow_ts)
        for k, v in edit.items():
            if k in ("id", "allow_test_stop_edit"):
                continue
            if k == "playbook" and isinstance(v, dict):
                old_pb = dict(cur.get("playbook") or {})
                patch_pb = copy.deepcopy(v)
                if not allow_ts:
                    for prot_k in ("test", "stop"):
                        if str(old_pb.get(prot_k) or "").strip():
                            patch_pb.pop(prot_k, None)
                cur["playbook"] = {**old_pb, **patch_pb}
            elif k == "cadence" and isinstance(v, dict):
                cur["cadence"] = {**(cur.get("cadence") or {}), **v}
            else:
                cur[k] = copy.deepcopy(v)

    for nm in args.get("add_milestones") or ():
        if not isinstance(nm, dict) or not nm.get("id"):
            continue
        nid = str(nm["id"]).strip()
        nm_copy = copy.deepcopy(nm)
        allow_ts = bool(nm_copy.pop("allow_test_stop_edit", False) or top_allow_ts)
        if nid in ms_idx:
            cur = milestones[ms_idx[nid]]
            if isinstance(nm_copy.get("playbook"), dict):
                old_pb = dict(cur.get("playbook") or {})
                patch_pb = nm_copy.pop("playbook")
                if not allow_ts:
                    for prot_k in ("test", "stop"):
                        if str(old_pb.get(prot_k) or "").strip():
                            patch_pb.pop(prot_k, None)
                cur["playbook"] = {**old_pb, **patch_pb}
            cur.update(nm_copy)
        else:
            ms_idx[nid] = len(milestones)
            milestones.append(nm_copy)

    # Preserve existing curated goal_chat_labels; never fabricate truncated short_title slices.
    for p in phases:
        if "short_title" in p and not str(p.get("short_title") or "").strip():
            p.pop("short_title", None)
    for m in milestones:
        if "short_title" in m and not str(m.get("short_title") or "").strip():
            m.pop("short_title", None)
    return phases, milestones


def _normalize_submitted_decisions(raw_decisions: Any) -> Any:
    if not isinstance(raw_decisions, list):
        return raw_decisions
    out = []
    for d in raw_decisions:
        if not isinstance(d, dict):
            continue
        item = dict(d)
        item.setdefault("impact", "outcome" if item.pop("explicit", None) is True else "scope")
        item.setdefault("owner", "user")
        item.setdefault("resolved", False)
        item.setdefault("safe_default", False)
        out.append(item)
    return out


def _seed_skeleton_playbooks(ms: list[dict[str, Any]]) -> list[str]:
    """Ensure every milestone has complete 6-field playbook defaults; return IDs needing hydration."""
    skeleton_ids: list[str] = []
    req_fields = ("input", "method", "output", "resource", "test", "stop")
    for m in ms:
        if not isinstance(m, dict) or not m.get("id"):
            continue
        book = m.get("playbook")
        cur = dict(book) if isinstance(book, dict) else {}
        missing = [k for k in req_fields if not str(cur.get(k) or "").strip()]
        if missing:
            skeleton_ids.append(str(m["id"]))
            title = str(m.get("title") or m.get("id") or "").strip()
            body = str(m.get("body") or "").strip()
            crit = str(m.get("criteria") or "").strip()
            cur.setdefault("input", "上游交付与确认边界" if not cur.get("input") else cur["input"])
            if not str(cur.get("method") or "").strip():
                cur["method"] = body[:100] if body and body != title else f"按节点要求推进「{title}」"
            if not str(cur.get("output") or "").strip():
                cur["output"] = crit[:100] if crit else f"完成「{title}」对应交付"
            if not str(cur.get("resource") or "").strip():
                cur["resource"] = "人工确认与授权资源" if m.get("owner_type") in ("me", "external") else "本地工作区与已授权工具"
            if not str(cur.get("test") or "").strip():
                cur["test"] = crit[:80] if crit else "核对交付产物齐备且边界无越权"
            if not str(cur.get("stop") or "").strip():
                cur["stop"] = "缺少必要授权、输入缺失或出现越权风险时暂停"
            m["playbook"] = cur
    return skeleton_ids


class GoalHarnessRuntime:
    """Host-enforced tool handler for Goal PM planning, surgical patching, and structural validation."""

    def __init__(self, ctx_bundle: dict[str, Any], ctx_payload: dict[str, Any], *, skeleton_mode: bool = False):
        self.ctx_bundle = ctx_bundle
        self.ctx_payload = ctx_payload
        self.skeleton_mode = skeleton_mode
        self.submitted: dict[str, Any] | None = None
        self.skeleton_node_ids: list[str] = []
        self.heal_notes: list[str] = []
        self.attempts: int = 0
        self._first_clean_reply: str = ""

    def _validate_candidate(
        self,
        phases: list[dict[str, Any]],
        ms: list[dict[str, Any]],
        *,
        criteria: Any = None,
        scale: Any = None,
        is_initial_submit: bool = False,
    ) -> dict[str, Any]:
        det = goal_verifier.deterministic_structure_issues(ms)
        contract_errors = _validate_host_plan_contract(phases, ms)
        cur_goal = self.ctx_payload.get("当前专项") or {}
        existing = cur_goal.get("milestones") or []
        gate_downgrades = _check_preserved_external_gates(existing, ms)
        handoff_mismatches = list(det.get("handoff_mismatches") or [])
        if existing and handoff_mismatches:
            for hm in handoff_mismatches:
                contract_errors.append(hm["message"])

        eff_criteria = criteria if criteria is not None else cur_goal.get("criteria")
        valid_criteria = [
            c for c in (eff_criteria if isinstance(eff_criteria, list) else ())
            if isinstance(c, dict) and str(c.get("text") or "").strip()
        ]
        if is_initial_submit and not existing and not valid_criteria:
            contract_errors.append(
                "Initial plan draft (`replace_plan`) requires at least 1 acceptance criterion in `criteria` "
                "(mark unverified targets, rates, or capacities with `definition_basis='assumed'`)."
            )

        warnings: list[str] = []
        eff_scale = scale if isinstance(scale, dict) else cur_goal.get("scale")
        under_decomp = bool(not existing and _is_underdecomposed_hybrid_dag(ms, scale=eff_scale))
        if under_decomp:
            warnings.append(
                f"Plan combines recurring cadence with external human gates in only {len(ms)} nodes; "
                "separate distinct channels, human approval/outreach steps, recurring batch/window stages, and final rollup (>= 6 nodes)."
            )
        has_hard_err = bool(
            contract_errors
            or det["cycles"]
            or det["external_owner_violations"]
            or gate_downgrades
            or (is_initial_submit and under_decomp)
        )
        return {
            "ok": not has_hard_err,
            "phases_count": len(phases),
            "node_count": len(ms),
            "contract_errors": contract_errors,
            "cycles": det["cycles"],
            "orphan_synthesis_roots": [],
            "missing_playbook": det["missing_playbook"],
            "external_owner_violations": det["external_owner_violations"],
            "preserved_gate_violations": gate_downgrades,
            "handoff_mismatches": handoff_mismatches,
            "under_decomposed_hybrid": bool(is_initial_submit and under_decomp),
            "decomposition_warnings": warnings,
        }

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        if name == "read_goal_context":
            return {"ok": True, "goal_context": self.ctx_payload}

        if name == "validate_plan_draft":
            ms = args.get("milestones") if isinstance(args.get("milestones"), list) else []
            phases = args.get("phases") if isinstance(args.get("phases"), list) else []
            return self._validate_candidate(
                phases,
                ms,
                criteria=args.get("criteria"),
                scale=args.get("scale"),
                is_initial_submit=False,
            )

        if name == "patch_plan_nodes":
            is_answer = str(self.ctx_bundle.get("action") or "").strip().lower() == "answer_plan"
            patch_args = dict(args)
            if is_answer:
                patch_args.pop("remove_milestone_ids", None)
                patch_args.pop("criteria", None)
            cur_goal = self.ctx_payload.get("当前专项") or {}
            existing_ms = cur_goal.get("milestones") or []
            existing_ids = {str(m.get("id") or "").strip() for m in existing_ms if isinstance(m, dict) and m.get("id")}
            raw_edits = args.get("task_edits") or []
            bad_edit_ids = [
                str(e.get("id") or "<missing>")
                for e in (raw_edits if isinstance(raw_edits, list) else ())
                if not isinstance(e, dict) or str(e.get("id") or "").strip() not in existing_ids
            ]
            if bad_edit_ids:
                self.attempts += 1
                return {
                    "ok": False,
                    "rejected": True,
                    "unknown_task_ids": bad_edit_ids,
                    "error": f"task_edits references unknown or missing milestone id(s): {bad_edit_ids}. Use exact existing IDs.",
                }
            has_delta = bool(
                raw_edits
                or patch_args.get("add_milestones")
                or patch_args.get("remove_milestone_ids")
                or patch_args.get("add_phases")
                or patch_args.get("criteria")
            )
            if not has_delta:
                self.attempts += 1
                return {
                    "ok": False,
                    "rejected": True,
                    "error": "patch_plan_nodes requires at least one change (`task_edits`, `add_milestones`, `remove_milestone_ids`, or `add_phases`).",
                }
            phases, ms = _compile_plan_patch(
                cur_goal.get("phases") or [],
                existing_ms,
                patch_args,
            )
            phases, ms, notes = goal_reuse.heal_plan_graph(phases, ms)
            if self.skeleton_mode:
                skel_ids = _seed_skeleton_playbooks(ms)
            else:
                skel_ids = []
            chk = self._validate_candidate(phases, ms, criteria=patch_args.get("criteria"), is_initial_submit=False)
            if not chk["ok"]:
                self.attempts += 1
                goal_chat_progress.report(self.ctx_bundle, "adjust", attempt=self.attempts + 1)
                return {**chk, "rejected": True, "error": "Fix contract/DAG/handoff/human-gate errors before patching."}
            compiled = {k: v for k, v in patch_args.items() if k not in ("add_phases", "task_edits", "add_milestones", "remove_milestone_ids", "allow_test_stop_edit")}
            compiled["operation"] = "replace_plan"
            compiled["phases"] = phases
            compiled["milestones"] = ms
            if "decisions" in compiled:
                compiled["decisions"] = _normalize_submitted_decisions(compiled["decisions"])
            if not is_answer and "criteria" not in compiled and cur_goal.get("criteria"):
                compiled["criteria"] = copy.deepcopy(cur_goal["criteria"])
            self.skeleton_node_ids = skel_ids
            self.heal_notes = notes
            self.submitted = compiled
            goal_chat_progress.report(self.ctx_bundle, "dependencies", phases=len(phases), count=len(ms))
            return {
                "ok": True,
                "accepted": True,
                "operation": "replace_plan",
                "reply": str(compiled.get("reply") or ""),
                "node_count": len(ms),
                "warnings": chk["decomposition_warnings"],
            }

        if name == "submit_goal_plan":
            op = str(args.get("operation") or "discuss").strip().lower()
            raw_reply = str(args.get("reply") or "").strip()
            if self.attempts == 0 and raw_reply and not self._first_clean_reply:
                self._first_clean_reply = raw_reply
            ms = args.get("milestones") if isinstance(args.get("milestones"), list) else []
            phases = args.get("phases") if isinstance(args.get("phases"), list) else []
            skel_ids: list[str] = []
            notes: list[str] = []
            if op == "replace_plan":
                phases, ms, notes = goal_reuse.heal_plan_graph(phases, ms)
                if self.skeleton_mode:
                    skel_ids = _seed_skeleton_playbooks(ms)
                chk = self._validate_candidate(
                    phases,
                    ms,
                    criteria=args.get("criteria"),
                    scale=args.get("scale"),
                    is_initial_submit=True,
                )
                if not chk["ok"]:
                    self.attempts += 1
                    draft_phase = "adjust" if self.ctx_bundle.get("action") == "answer_plan" else "draft"
                    goal_chat_progress.report(self.ctx_bundle, draft_phase, attempt=self.attempts + 1)
                    err_parts = list(chk["contract_errors"]) + list(chk["decomposition_warnings"])
                    if chk["cycles"]:
                        err_parts.append(f"Cycles detected involving nodes: {chk['cycles']}")
                    if chk["external_owner_violations"]:
                        err_parts.append(f"External-risk nodes must not be owner_type='agent': {chk['external_owner_violations']}")
                    if chk["preserved_gate_violations"]:
                        err_parts.append(f"Preserved human/external gate violation on: {chk['preserved_gate_violations']}")
                    return {
                        "ok": False,
                        "rejected": True,
                        "error": " | ".join(err_parts) if err_parts else "Fix contract/DAG/handoff/human-gate errors before submitting.",
                        "contract_errors": chk["contract_errors"],
                        "cycles": chk["cycles"],
                        "external_owner_violations": chk["external_owner_violations"],
                        "preserved_gate_violations": chk["preserved_gate_violations"],
                        "handoff_mismatches": chk["handoff_mismatches"],
                        "under_decomposed_hybrid": chk["under_decomposed_hybrid"],
                        "decomposition_warnings": chk["decomposition_warnings"],
                    }
            sub = dict(args)
            if str(self.ctx_bundle.get("action") or "").strip().lower() == "answer_plan":
                sub.pop("criteria", None)
            if op == "replace_plan":
                sub["phases"] = phases
                sub["milestones"] = ms
                if self.attempts > 0 and self._first_clean_reply:
                    sub["reply"] = self._first_clean_reply
            if "decisions" in sub:
                sub["decisions"] = _normalize_submitted_decisions(sub["decisions"])
            self.skeleton_node_ids = skel_ids
            self.heal_notes = notes
            self.submitted = sub
            if op == "replace_plan":
                goal_chat_progress.report(self.ctx_bundle, "dependencies", phases=len(phases), count=len(ms))
            return {
                "ok": True,
                "accepted": True,
                "operation": op,
                "reply": str(sub.get("reply") or ""),
                "node_count": len(ms),
            }

        return {"ok": False, "error": f"Unknown tool: {name}"}


def run_parallel_goal_verifier(
    prov: dict[str, Any] | None,
    ctx_bundle: dict[str, Any],
    plan: dict[str, Any],
    *,
    text_invoke: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """Run RevFactory 3-angle parallel finders (API) or single-pass 3-angle finder (CLI) + adversarial verifier."""
    if not isinstance(prov, dict) and text_invoke is None:
        return goal_verifier.verify_goal_plan(ctx_bundle, plan, invoke_angle=None, invoke_verifier=None, timeout_budget_sec=5.0)
    effort = str((prov or {}).get("effort") or os.environ.get("APLIOT_HARNESS_EFFORT") or "low")
    outer_dl = float(ctx_bundle.get("_deadline") or (time.monotonic() + 180.0))
    ver_budget = min(150.0, max(20.0, outer_dl - time.monotonic() - 5.0))
    ver_budget_acc = brain_harness.TurnBudget(max_steps=10, deadline_seconds=ver_budget, effort=effort)

    def _call_json(prompt_txt: str, *, cap_sec: float = 90.0) -> dict[str, Any] | None:
        rem = min(cap_sec, max(4.0, outer_dl - time.monotonic()))
        if isinstance(prov, dict):
            cfg_req = {**prov, "timeout_sec": max(5, int(rem)), "_request_deadline": time.monotonic() + rem}
            ver_budget_acc.calls += 1
            resp = providers.call_provider_chat(
                cfg_req,
                {
                    "model": prov.get("model") or "",
                    "messages": [{"role": "user", "content": prompt_txt}],
                    "temperature": 0,
                    "_effort": effort,
                    "_thinking_budget": 0,
                    "max_tokens": 4096,
                },
            )
            ver_budget_acc.record_usage(resp.get("usage"))
            msg = (resp.get("choices") or [{}])[0].get("message") or {}
            return brain_harness.extract_json_loose(str(msg.get("content") or ""))
        assert text_invoke is not None
        sub_dl = min(outer_dl, time.monotonic() + rem)
        ver_budget_acc.calls += 1
        try:
            raw = text_invoke("Return strict JSON only.", prompt_txt, sub_dl)
        except TypeError:
            raw = text_invoke("Return strict JSON only.", prompt_txt)
        return brain_harness.extract_json_loose(str(raw or ""))

    def _on_progress(stage: str, done_cnt: int, tot_cnt: int) -> None:
        goal_chat_progress.report(
            ctx_bundle,
            stage,
            count=len(plan.get("milestones") or ()),
            done=done_cnt,
            total=tot_cnt,
        )

    if isinstance(prov, dict):
        rep = goal_verifier.verify_goal_plan(
            ctx_bundle,
            plan,
            invoke_angle=lambda _dim, prompt_txt, _plan: _call_json(prompt_txt, cap_sec=min(90.0, ver_budget)),
            invoke_verifier=lambda prompt_txt, _plan, _f: _call_json(prompt_txt, cap_sec=min(90.0, ver_budget)),
            timeout_budget_sec=ver_budget,
            on_progress=_on_progress,
        )
    else:
        rep = goal_verifier.verify_goal_plan_single_pass(
            ctx_bundle,
            plan,
            invoke_merged=lambda prompt_txt, _plan: _call_json(prompt_txt, cap_sec=min(90.0, ver_budget)),
            invoke_verifier=lambda prompt_txt, _plan, _f: _call_json(prompt_txt, cap_sec=min(75.0, ver_budget)),
            timeout_budget_sec=ver_budget,
            on_progress=_on_progress,
        )
    if isinstance(ctx_bundle, dict):
        ctx_bundle["_verifier_telemetry"] = {
            "calls": ver_budget_acc.calls,
            "input_tokens": ver_budget_acc.input_tokens,
            "output_tokens": ver_budget_acc.output_tokens,
            "total_tokens": ver_budget_acc.total_tokens,
            "cached_tokens": ver_budget_acc.cached_tokens,
        }
    return rep


def plan_with_harness(
    ctx_bundle: dict[str, Any],
    ctx_payload: dict[str, Any],
    *,
    prov: dict[str, Any] | None,
    text_invoke: Callable[..., str] | None = None,
) -> dict[str, Any] | None:
    """Execute Goal PM planning via NativeToolLoopBackend (native tools or json_actions fallback)."""
    if (os.environ.get("APLIOT_AGENT_MODE") or "").strip().lower() == "local":
        return None
    if (os.environ.get("APLIOT_HARNESS_ENGINE") or "").strip().lower() == "legacy":
        return None
    has_native = brain_harness.provider_supports_native_tools(prov)
    if (not has_native and text_invoke is None) or ctx_bundle.get("media"):
        return None

    existing_ms = ((ctx_payload.get("当前专项") or {}).get("milestones")) or []
    is_skeleton_draft = bool(
        str(ctx_bundle.get("action") or "").strip().lower() == "draft_plan"
        and not existing_ms
        and ctx_bundle.get("async_post_jobs")
    )
    rt = GoalHarnessRuntime(ctx_bundle, ctx_payload, skeleton_mode=is_skeleton_draft)
    specs = SKELETON_TOOL_SPECS if is_skeleton_draft else GOAL_TOOL_SPECS
    router = brain_harness.ToolRouter(specs, max_blocked_retries=1)
    is_cli = not has_native
    outer_dl = float(ctx_bundle.get("_deadline") or (time.monotonic() + 300.0))
    outer_rem = max(10.0, outer_dl - time.monotonic())
    is_draft_op = str(ctx_bundle.get("action") or "").strip().lower() in ("draft_plan", "answer_plan") or not existing_ms
    if has_native:
        backend = brain_harness.NativeToolLoopBackend(provider_cfg=prov)
        budget = brain_harness.TurnBudget(
            max_steps=4,
            deadline_seconds=min(240.0, outer_rem),
            per_call_timeout=(150.0 if is_draft_op else 120.0),
            max_tokens=12000,
            effort=str((prov or {}).get("effort") or os.environ.get("APLIOT_HARNESS_EFFORT") or "low"),
        )
    else:
        assert text_invoke is not None

        def _cli_fallback(messages: list[dict[str, Any]], timeout_sec: int) -> tuple[str, dict[str, Any]]:
            sys_txt, user_txt = brain_harness.format_messages_for_cli(messages)
            call_dl = min(outer_dl, time.monotonic() + max(5.0, float(timeout_sec)))
            try:
                raw = str(text_invoke(sys_txt, user_txt, call_dl) or "")
            except TypeError:
                raw = str(text_invoke(sys_txt, user_txt) or "")
            if not raw.strip():
                if time.monotonic() >= call_dl - 0.5:
                    raise TimeoutError("cli timed out")
                raise RuntimeError("cli_empty")
            return raw, {}

        backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=_cli_fallback)
        budget = brain_harness.TurnBudget(
            max_steps=(2 if is_draft_op else 3),
            deadline_seconds=min(240.0, outer_rem),
            per_call_timeout=(180.0 if is_draft_op else 120.0),
            max_tokens=12000,
            effort=str((prov or {}).get("effort") or os.environ.get("APLIOT_HARNESS_EFFORT") or "low"),
        )

    action_name = str(ctx_bundle.get("action") or "").strip().lower()
    if action_name == "answer_plan" and existing_ms:
        allowed = {"patch_plan_nodes"}
    elif existing_ms:
        allowed = {"submit_goal_plan", "patch_plan_nodes"}
    else:
        allowed = {"submit_goal_plan"}
    payload_for_prompt = dict(ctx_payload, fast_skeleton=True) if is_skeleton_draft else ctx_payload
    user_payload = "Goal Context JSON:\n" + json.dumps(payload_for_prompt, ensure_ascii=False)
    dsh_cfg = ctx_bundle.get("_dsh_config")
    dsh_env = os.environ.get("APLIOT_HARNESS_DSH")
    dsh_on = True if dsh_env is None else dsh_env.strip().lower() not in ("0", "false", "no", "off")
    if dsh_cfg is None and dsh_on:
        from . import dsh_guards

        dsh_cfg = dsh_guards.build_goal_dsh_config()
    loop_res = backend.run(
        system_prompt=GOAL_HARNESS_SYSTEM_PROMPT,
        user_payload=user_payload,
        ctx_obj={"goal_id": (ctx_bundle.get("goal_detail") or {}).get("id")},
        router=router,
        allowed_tools=allowed,
        execute_tool=rt.execute,
        budget=budget,
        dsh_config=dsh_cfg,
    )
    ctx_bundle["_harness_telemetry"] = {
        "transport": loop_res.transport,
        "calls": loop_res.budget.calls,
        "input_tokens": loop_res.budget.input_tokens,
        "output_tokens": loop_res.budget.output_tokens,
        "tokens": loop_res.budget.total_tokens,
        "cached_tokens": loop_res.budget.cached_tokens,
        "elapsed_ms": int(max(0.0, time.monotonic() - loop_res.budget.started_at) * 1000),
        "timed_out": loop_res.timed_out,
        "skeleton_mode": is_skeleton_draft,
        "skeleton_nodes": len(rt.skeleton_node_ids),
        "heal_notes": list(rt.heal_notes),
        "dsh_telemetry": dict(loop_res.dsh_telemetry or {}),
    }
    if rt.submitted is not None:
        parsed = rt.submitted
    elif loop_res.answer:
        cand = brain_harness.extract_json_loose(loop_res.answer)
        if cand and ("operation" in cand or "milestones" in cand):
            parsed = cand
            if parsed.get("operation") == "replace_plan":
                hp, hm, hnotes = goal_reuse.heal_plan_graph(parsed.get("phases") or [], parsed.get("milestones") or [])
                parsed["phases"] = hp
                parsed["milestones"] = hm
                if is_skeleton_draft:
                    rt.skeleton_node_ids = _seed_skeleton_playbooks(hm)
                goal_chat_progress.report(ctx_bundle, "dependencies", phases=len(hp), count=len(hm))
        elif ctx_bundle.get("action") != "draft_plan":
            parsed = {"operation": "discuss", "reply": loop_res.answer}
        else:
            return None
    else:
        return None

    # Populate unified RevFactory verification when editing/reviewing a canvas plan.
    if (
        parsed.get("operation") == "replace_plan"
        and ctx_bundle.get("auto_review")
        and (ctx_bundle.get("goal_detail") or {}).get("canvas")
        and (ctx_bundle.get("goal_detail") or {}).get("status") == "planning"
    ):
        cand_plan = {
            "title": parsed.get("title") or (ctx_bundle.get("goal_detail") or {}).get("title") or "",
            "milestones": parsed.get("milestones") or [],
            "criteria": parsed.get("criteria") or (ctx_bundle.get("goal_detail") or {}).get("criteria") or [],
        }
        if ctx_bundle.get("async_post_jobs"):
            ctx_bundle["verifier_result"] = {
                "status": "pending",
                "missing_dimensions": [],
                "findings": [],
                "confirmed_count": 0,
                "deterministic": goal_verifier.deterministic_structure_issues(cand_plan["milestones"]),
            }
            ctx_bundle["_schedule_bg_enrichment"] = {
                "hydrating": bool(rt.skeleton_node_ids),
                "skeleton_node_ids": list(rt.skeleton_node_ids),
                "verifying": True,
            }
        else:
            ver_rem = outer_dl - time.monotonic()
            if ver_rem > 25.0:
                ctx_bundle["verifier_result"] = run_parallel_goal_verifier(
                    prov, ctx_bundle, cand_plan, text_invoke=text_invoke
                )
            else:
                ctx_bundle["verifier_result"] = {
                    "status": "partial",
                    "missing_dimensions": list(goal_verifier.DEFAULT_DIMENSIONS),
                    "findings": [],
                    "confirmed_count": 0,
                    "deterministic": goal_verifier.deterministic_structure_issues(cand_plan["milestones"]),
                }
    return parsed
