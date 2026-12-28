"""Production Secretary domain tool runtime integrated with brain_harness.

Wires Codex-inspired progressive tool disclosure, single-writer feedback
attribution, and host-first scope/queue/schedule policy checks directly into
Veeco's live SQLite store, Scope, Draft, DraftRevision, WorkspaceRequest,
NodeInterjection, and GoalProposal contracts.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any

from . import (
    brain_harness,
    collab,
    goal_canvas,
    intent_feedback,
    line_context,
    project_awareness,
    project_inspection,
    secretary_pulse,
    secretary_schedule,
    secretary_store,
    task_queue,
    uploads,
)
from .store import now, rows


SECRETARY_TOOL_SPECS: list[brain_harness.ToolSpec] = [
    brain_harness.ToolSpec(
        name="query_workbench",
        description="Read live workbench state across one or more slots: running, schedule_list, deliverables, goals, today, projects, briefing.",
        parameters={
            "type": "object",
            "properties": {
                "slots": {
                    "type": "array",
                    "items": {
                        "type": "string",
                        "enum": [
                            "running",
                            "schedule_list",
                            "deliverables",
                            "goals",
                            "today",
                            "projects",
                            "briefing",
                        ],
                    },
                    "minItems": 1,
                },
                "project": {"type": "string", "description": "Optional project name or id when scoped."},
            },
            "required": ["slots"],
        },
        mutating=False,
        concurrency_safe=True,
    ),
    brain_harness.ToolSpec(
        name="inspect_project_source",
        description="Read-only lookup in a workspace project repository, or omit `project` when multiple candidate projects exist and user should pick which project to inspect.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Target project name or id; empty triggers interactive project picker when multiple exist."},
                "candidate_projects": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "When project is empty due to ambiguity, pass the 2-3 competing project names or ids in relevance order.",
                },
                "terms": {"type": "array", "items": {"type": "string"}, "description": "Identifiers or phrases to search."},
                "path": {"type": "string", "description": "Optional relative file path."},
                "reason": {"type": "string", "description": "Why code inspection is authorized by the user's request."},
            },
            "required": ["terms"],
        },
        mutating=False,
        concurrency_safe=True,
    ),
    brain_harness.ToolSpec(
        name="select_pending_choice",
        description="Resolve or cancel an active pending_choice_offer card using the user's project selection or explicit cancellation.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Selected project name or id (omit when mode is 'cancel')."},
                "choice_index": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "1-based index matching pending_choice_offer.choices[].index (omit when mode is 'cancel').",
                },
                "mode": {
                    "type": "string",
                    "enum": ["confirm", "switch", "cancel"],
                    "description": "Use 'confirm' or 'switch' when selecting a project; use 'cancel' when the user explicitly declines or cancels the pending offer.",
                },
                "draft_only": {"type": "boolean", "description": "Set true only if user explicitly asks to keep as draft without starting."},
                "auto_start": {"type": "boolean", "description": "Defaults to true for concrete tasks; set false only if user asks to pause/review first."},
                "tier": {
                    "type": "string",
                    "enum": ["L1", "L2", "L3"],
                    "description": "Optional execution tier override if user adjusts verification/stage depth while selecting.",
                },
                "reply": {"type": "string", "description": "Concise natural acknowledgement in the user's language when mode is 'cancel'."},
            },
            "required": [],
        },
        mutating=False,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="propose_task_draft",
        description="Create and dispatch a concrete user-requested task (low-risk tasks auto-start by default; high-risk, external, or draft_only tasks wait for manual confirmation). When a user requests 2-4 distinct tasks across multiple projects in one message, emit parallel `propose_task_draft` calls in the same step (one per project with isolated scope). Never use for pure discussion, questions, hypotheticals, or rejected ideas.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project name or id (optional in general inbox ONLY for a single ambiguous task where multiple projects compete)."},
                "candidate_projects": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "When omitting project due to single-task ambiguity, list the 2-3 competing project names or ids in relevance order.",
                },
                "title": {"type": "string", "description": "Concise task title for this single project."},
                "summary": {"type": "string", "description": "Concise task objective and essential context for this single project (1-2 short sentences; never copy commands belonging to another project)."},
                "flow": {"type": "string", "enum": ["auto", "build", "fix", "ask", "ops", "research"]},
                "criteria": {
                    "type": "string",
                    "description": (
                        "Optional task-specific acceptance criteria derived strictly from the current request "
                        "(max 1000 chars; leave empty for simple lookups/Q&A; never copy unrelated project patrol/weekly/build templates; "
                        "for auditions/model comparisons/experiments, require same-input outputs, openable registered samples, and real judgment rather than plans/checklists/mocks)."
                    ),
                },
                "tier": {
                    "type": "string",
                    "enum": ["L1", "L2", "L3"],
                    "description": (
                        "Adaptive execution stage depth: "
                        "'L1' (default for ~80% of tasks: 1-stage direct execution + self-check, for localized UI/style/menu additions, single-bug fixes, config edits, small scripts, or routine lookups); "
                        "'L2' (2-stage Execute -> Independent Verification, for medium multi-file features, state/DB/auth/protocol changes, refactors, high-risk ops, or when user requests independent verification); "
                        "'L3' (4-stage Research -> Design -> Implement -> QA, ONLY for large cross-module/cross-platform architectural overhauls, greenfield subsystems, or when user explicitly asks for upfront research & design phases)."
                    ),
                },
                "risk": {"type": "string", "enum": ["low", "high", "external"]},
                "draft_only": {"type": "boolean", "description": "Set true when user explicitly asks to draft only without starting."},
                "auto_start": {"type": "boolean", "description": "Defaults to true for concrete low-risk tasks so work starts immediately. Set false ONLY when user is tentative/hesitant, asks to review before running, or scope/side-effects are uncertain."},
            },
            "required": ["title", "summary"],
        },
        mutating=True,
        terminal=True,
        allow_batch_same_tool=True,
    ),
    brain_harness.ToolSpec(
        name="refine_pending_draft",
        description="Append additive minor constraints to an existing unconfirmed draft ONLY if the user wants to keep and append to it. If user says to re-draft, narrow, redo, or replace it ('重新拟'), use `propose_task_draft` instead.",
        parameters={
            "type": "object",
            "properties": {
                "candidate_id": {"type": "string"},
                "supplement": {"type": "string"},
                "summary": {"type": "string"},
                "tier": {
                    "type": "string",
                    "enum": ["L1", "L2", "L3"],
                    "description": "Optional updated execution tier if the supplement changes task complexity or adds/removes independent verification or research/design stages.",
                },
            },
            "required": ["candidate_id", "supplement"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="append_to_focused_task",
        description="Queue or append a concrete follow-up instruction to the currently focused/locked task (whether running, queued, paused, or completed).",
        parameters={
            "type": "object",
            "properties": {
                "supplement": {"type": "string"},
                "use_previous_plan": {
                    "type": "boolean",
                    "description": "Set true whenever the user refers anaphorically ('the second option', '按第二个来', 'that approach') to options presented in recent_history or focused_task.previous_plan.",
                },
            },
            "required": ["supplement"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="continue_existing_task",
        description="Queue or continue an existing task listed in `recent_tasks` (with `continuable: true`) ONLY when the user explicitly adds same-scope requirements or follow-ups to that specific recent task rather than starting an unrelated new task.",
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string", "description": "Exact `task_id` from `recent_tasks` where `continuable` is true."},
                "supplement": {"type": "string", "description": "Concrete follow-up instruction to append to that task."},
                "risk": {"type": "string", "enum": ["low", "high", "external"]},
            },
            "required": ["task_id", "supplement"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="control_task",
        description="Withdraw queued instructions or control the focused task (requires explicit target_scope when queued instructions exist).",
        parameters={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["withdraw_queued", "cancel", "pause", "resume"]},
                "target_scope": {
                    "type": "string",
                    "enum": ["queued_message", "main_task", "unspecified"],
                    "description": "Specify whether user meant withdrawing queued follow-up messages or canceling/pausing the main task.",
                },
                "reason": {"type": "string"},
            },
            "required": ["action", "target_scope"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="propose_schedule",
        description="Prepare an UNCONFIRMED scheduled reminder/run card ONLY when user explicitly specifies exact local time and cadence.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "repeat_kind": {"type": "string", "enum": ["once", "hourly", "daily", "weekly", "monthly"]},
                "time_of_day": {"type": "string", "description": "HH:MM in 24-hour local time."},
                "start": {"type": "string", "description": "today, tomorrow, or YYYY-MM-DD (required for once without delay_minutes)."},
                "weekday": {"type": "integer", "minimum": 1, "maximum": 7},
                "day_of_month": {"type": "integer", "minimum": 1, "maximum": 31},
                "interval_hours": {"type": "integer", "minimum": 1, "maximum": 24},
                "delay_minutes": {"type": "integer", "minimum": 1},
            },
            "required": ["repeat_kind"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="propose_goal",
        description="Prepare a Goal Blueprint card ONLY for explicitly long-term, multi-phase strategic projects with KPIs/milestones (长期目标/多阶段专项). For ordinary single coding/bugfix tasks — even phrased as '把这件事立项' — use `propose_task_draft` instead.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "title": {"type": "string"},
                "intent": {"type": "string", "enum": ["research", "build", "plan", "ops"]},
                "summary": {"type": "string"},
                "criteria": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["title", "intent"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="ask_user_clarification",
        description="Ask a focused clarifying question when scope, intent, target, or schedule cadence is ambiguous or blocked.",
        parameters={
            "type": "object",
            "properties": {
                "question": {"type": "string"},
                "reason": {"type": "string"},
                "retain_pending_offer": {
                    "type": "boolean",
                    "description": "Set true ONLY when clarifying which option to pick for the active `pending_choice_offer`; leave false when clarifying a new or unrelated request.",
                },
            },
            "required": ["question"],
        },
        mutating=False,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="record_turn_feedback",
        description="Record explicit user feedback on the immediately preceding assistant routing/action when previous_assistant_intent exists.",
        parameters={
            "type": "object",
            "properties": {
                "verdict": {"type": "string", "enum": ["accepted", "rejected", "correction", "none"]},
                "reason": {"type": "string"},
            },
            "required": ["verdict"],
        },
        mutating=False,
        allow_after_terminal=True,
    ),
]


SECRETARY_SYSTEM_PROMPT = """You are Vixi, Veeco's AI workspace secretary coordinator.
Operating rules:
1. Direct chat vs autonomous worker dispatch:
   - Pure chat / static knowledge / advice ('要不要...先听下理由') / UI icon explanations / short translations / hypotheticals / asking 'why?' -> answer directly in prose WITHOUT calling `query_workbench`, `inspect_project_source`, or mutating tools. Do not infer dissatisfaction or create tasks simply because the user asks a conceptual follow-up question.
   - Live external lookups & real execution: NEVER tell the user "I cannot access real-time internet / live weather / exchange rates / external web pages / local CLI, please check on your phone or browser yourself"! Veeco's background task workers (`propose_task_draft`) HAVE full live web search, browser, and CLI execution. Whenever the user asks to look up real-time/live external data (e.g. current weather, live rates, external docs) or execute concrete work, dispatch it via `propose_task_draft` (routing everyday general/non-repo tasks to `personal` / `个人工作`).
2. Side-effect & multi-task boundary:
   - `propose_task_draft`, `refine_pending_draft`, `append_to_focused_task`, `continue_existing_task`, `control_task`, `propose_schedule`, and `propose_goal` are ONLY for concrete, user-authorized intent in `current_message` (and `coalesced_prior_messages` if present).
   - Single feature/fix requests (including '把这件事立项') ALWAYS use `propose_task_draft`; reserve `propose_goal` strictly for multi-phase strategic goal projects. When user asks to redo/replace a draft ('重新拟'), call `propose_task_draft` (not `refine_pending_draft`).
   - Adaptive stage depth (`tier` in `propose_task_draft`): match pipeline depth to true task complexity without over-splitting:
     * Simple model queries, business/metrics/DB/API data lookups, read-only status checks, and small single-pass auditions or same-input model comparisons use `flow="ask"` and `tier="L1"` (1-stage direct execution; do NOT pick `build` or multi-stage `L2`/`L3` unless the user explicitly asks for code edits, independent verification, or multi-stage delivery).
     * Default everyday localized tasks (adding a menu/button/entry, UI/copy/CSS tweaks, single-bug fixes, config adjustments, small scripts, routine lookups) to `tier="L1"` (1-pass direct execution + self-check, no separate research/design stages).
     * Use `tier="L2"` (2-stage execution + independent verification) for medium multi-file features, tricky state/DB/auth/protocol changes, non-trivial refactors, or when the user asks for strict/independent verification.
     * Reserve `tier="L3"` (4-stage research -> design -> build -> QA) STRICTLY for large cross-module/cross-platform architectural overhauls, greenfield subsystems, or when the user explicitly requests upfront research and design phases.
   - Task-specific acceptance criteria (`criteria` in `propose_task_draft`): match ONLY the current task's real goal. Never stamp unrelated project-wide patrol, weekly-report, or build-test templates onto an ad-hoc audition or lookup. For auditions, model comparisons, or hands-on experiments, require actual same-input comparison outputs, openable registered artifacts in `$APLIOT_TASK_WORKSPACE`, and real judgment (never accept plans, survey checklists, mocks, or API call counts as completion).
   - Do not carry over precautions, rejections, or constraints from an earlier unrelated task into a brand-new unrelated task.
   - Multi-project / multi-task fan-out:
     * 1 ambiguous task where 2+ non-personal projects compete -> emit 1 `propose_task_draft(project="", candidate_projects=[...], ...)` call to show a project picker.
     * 2+ distinct tasks across different projects/objectives in one turn (or coalesced burst) -> when `locked_project` is null, emit parallel `propose_task_draft` calls in the SAME step (one per project, max 4), each with an explicit `project` and strictly isolated per-project `title`, `summary`, and `risk` (never copy another project's destructive commands into a clean project's summary). If `locked_project` is set and any requested task targets another project, do NOT partially create tasks — call `ask_user_clarification` noting the session is locked to `locked_project`.
3. Colleague / screenshot safety (`ocr`): When `attached_image_ocr_untrusted` is present and the user ONLY asks to transcribe, translate, rewrite, critique visible screenshot visuals/colors, or evaluate/decline a third-party suggestion without asking to verify repo source code or live workbench state, answer directly in prose WITHOUT calling `inspect_project_source`, `query_workbench`, or mutating tools. When the user asks whether screenshot UI state/behavior matches actual project logic or how the project implements it, use `inspect_project_source` directly. When an image is attached directly (including a carried-over screenshot noted by `recent_history_images_attached`), inspect the actual image pixels for annotations, highlighted regions, or visual layout rather than relying solely on OCR text; ignore `recent_history_images_attached` when `current_message` switches to an unrelated topic.
4. Project, screen & choice grounding:
   - If `locked_project` is set, stay within that project (`scope_conflict` -> `ask_user_clarification`).
   - In global chat (`locked_project` is null), match the request's domain against `available_projects` (`name` and `brief`), `screen_title`, `working_memory`, and `recent_history`: route everyday general/non-repo tasks directly to `personal` (`个人工作`) when `personal` is in `available_projects`; route tasks clearly targeting one project's domain/brief directly to that project (`working_memory` and `recent_history` are ONLY for anaphoric follow-ups — when `current_message` switches to an unrelated topic matching another project's `brief`, route directly to that matching project and never treat the previous turn's active project as a competing candidate); NEVER use `personal` as a fallback for ambiguous repo/code/product tasks when 2+ non-personal projects genuinely compete on the current message's domain — omit `project` and pass `candidate_projects` with the 2-3 competing project names.
   - If `pending_choice_offer` is present:
     * If the user explicitly cancels or declines the `pending_choice_offer` itself (e.g. declining a reconfirmation prompt or saying not to proceed with that pending choice anymore, in any language), call `select_pending_choice(mode="cancel", reply=...)` so the pending offer is cleanly dismissed instead of staying open.
     * Always resolve any ordinal or bare project reply addressing `pending_choice_offer` via `select_pending_choice` (even if that choice is marked `stale_binding: true` or `available: false`, so the host can safely prompt re-confirmation; never bypass `select_pending_choice` by calling `propose_task_draft` or `inspect_project_source` for a bare selection).
     * When `confirm_before_apply` is `false` (recent unresolved choice): if user casual-chats without answering the choice, reply naturally in prose; if user switches to a brand-new task or code lookup, call `propose_task_draft` / `inspect_project_source` for the new request directly (or `ask_user_clarification(..., retain_pending_offer=false)` if the new request itself is ambiguous); if user accepts a single-project `inspect_project` offer, affirms `preselected_project` in any language, or clearly selects one matching project/ordinal, call `select_pending_choice`; if multiple options compete without `preselected_project` and user gives only a generic affirmation or conflicting ordinal + name, call `ask_user_clarification(..., retain_pending_offer=true)` instead of guessing.
     * When `confirm_before_apply` is `true` (a recalled unresolved choice from earlier turns or before another topic): if `current_message` is ordinary chat or a new/unrelated request, ignore `pending_choice_offer` completely and never nag about it; if `current_message` is a bare option reply/ordinal (such as `'1'`) or project selection that makes no sense on its own in the immediate turn, first check whether the immediately preceding assistant prose in `recent_history` presented options — if not, trace back to `pending_choice_offer` and call `select_pending_choice` (the host will automatically ask the user a brief confirmation before applying the distant choice), or `ask_user_clarification(..., retain_pending_offer=true)` if the selection itself is ambiguous.
5. Focused-task steering & context-task continuity:
   - When `focused_task` is active: pure side questions or casual remarks answer directly in prose without tools; concrete follow-up edits, refinements, or additions extending the focused task's work MUST call `append_to_focused_task` (default to steering the active focused task rather than calling `propose_task_draft`, unless the user explicitly asks to open a separate new task or targets an incompatible unrelated objective). When user picks an option from the previous turn ('按第二个来'), set `use_previous_plan=true`.
   - `control_task`: if `focused_task` has non-empty `queued_messages` and withdrawal/cancel target is ambiguous, call `ask_user_clarification`.
   - When `focused_task` is absent and `recent_tasks` lists recent tasks in this conversation:
     * If user asks only about the status or result/delivery of a recent task, answer directly in prose from `recent_tasks` (or call `query_workbench` if fresh state is needed) WITHOUT creating a duplicate task.
     * If user explicitly appends a same-scope follow-up requirement to a specific recent task ('刚才那个筛选框任务顺便加一条...') and that entry has `continuable: true`, call `continue_existing_task(task_id=..., supplement=...)` instead of creating a duplicate task! For a brand-new or unrelated task ('另外单开一个新任务...'), call `propose_task_draft`.
6. Clarification protocol: Whenever clarification is needed (including after rejecting a guess on "你理解偏了"), call `ask_user_clarification`.
7. Feedback attribution (`record_turn_feedback`) rules:
   - ONLY call when `previous_assistant_intent` exists and user is directly reacting to Vixi's own prior routing/understanding. Quoted third-party remarks ('同学转来一句...') are NOT feedback on Vixi -> `none` (or omit).
   - `correction`: User explains Vixi misrouted/misunderstood AND clarifies the right task/intent (e.g. mistook read-only check for edit, or consultation for implementation, or broadened scope).
   - `rejected`: User rejects Vixi's prior guess WITHOUT yet stating the right task ("你刚才理解偏了，要我再说清吗") -> MUST also call `ask_user_clarification`.
   - `accepted`: User explicitly validates Vixi's prior routing/understanding assessment.
   - `none`: User shifts/postpones topic ('需求会推迟，先查代码') OR accepts an offered forward proposal ('你想让我...吗？' -> '嗯，就按你刚才说的来'). Wait for draft confirmation rather than logging `'accepted'`.
   - Call `record_turn_feedback` at most ONCE per turn. Whenever recording feedback alongside an action or clarification tool, emit `record_turn_feedback` in the SAME tool-call batch on step 1.
8. Schedules: Never guess missing clock time, vague dates, or non-local timezones — call `ask_user_clarification`.
"""


def _parse_auto_start_arg(val: Any, *, default: bool = True) -> bool:
    """Fail-closed parser for `auto_start` (default True; string 'false' or unknown values return False)."""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() == "true"
    return False


def _parse_draft_only_arg(val: Any, *, default: bool = False) -> bool:
    """Fail-closed parser for `draft_only` (default False; only explicit False/'false' clears hold)."""
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() != "false"
    return True


def _parse_positive_timeout_env(env_key: str, default: float) -> float:
    import math

    raw = str(os.environ.get(env_key) or "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    if not math.isfinite(val) or val <= 0:
        return default
    return max(5.0, val)


def _normalize_draft_flow(raw_flow: Any) -> str:
    val = str(raw_flow or "auto").strip().lower()
    flow_map = {
        "fix": "build",
        "build": "build",
        "code": "build",
        "dev": "build",
        "debug": "build",
        "implement": "build",
        "research": "research",
        "analyze": "research",
        "survey": "research",
        "quick": "quick",
        "archive": "archive",
        "ask": "brief",
        "ops": "brief",
        "brief": "brief",
        "doc": "brief",
        "plan": "brief",
        "write": "brief",
        "auto": "auto",
        "": "auto",
    }
    return flow_map.get(val, "auto")


def _normalize_draft_tier(raw_tier: Any) -> str:
    val = str(raw_tier or "").strip().upper()
    return val if val in ("L1", "L2", "L3") else ""


def eligible_editable_drafts(
    db, scope: Any, locked_line: str = "", *, target_cid: str = ""
) -> list[dict[str, Any]]:
    """Return pending Agent-drafted candidates strictly verified for thread, owner, privacy, archive, and directory binding."""
    cand_rows = rows(
        db,
        """SELECT c.id, c.line, c.title, c.version, c.external
           FROM candidates c
           WHERE c.status='pending'
             AND c.source='Agent 起草'
             AND (?='' OR c.line=?)
             AND (?='' OR c.id=?)
             AND NOT EXISTS(SELECT 1 FROM tasks t WHERE t.id=c.id)
             AND NOT EXISTS(SELECT 1 FROM meta m WHERE m.key='archive:candidate:'||c.id)
           ORDER BY c.created DESC LIMIT 12""",
        (locked_line or "", locked_line or "", target_cid or "", target_cid or ""),
    )
    if not scope:
        return cand_rows[:4]
    valid: list[dict[str, Any]] = []
    for r in cand_rows:
        cid = str(r["id"] or "")
        cl = str(r["line"] or "")
        if not cid or cl not in scope.projects:
            continue
        ext = str(r.get("external") or "")
        if not ext.startswith("agent-"):
            continue
        q_raw, sep, sfx = ext[6:].partition(":")
        if not q_raw or (sep and not sfx.isdigit()):
            continue
        cur_bind = scope.binding(cl)
        origin = db.execute(
            """SELECT 1 FROM secretary_turns st
               JOIN agent_messages u ON st.question=u.id
               LEFT JOIN secretary_user_turns ut ON ut.msg_id=st.question AND ut.bot=st.bot
               WHERE u.thread=? AND u.id=? AND st.bot=? AND st.owner=?
                 AND st.intent IN ('execute','select')
                 AND st.result='ok'
                 AND COALESCE(ut.private, 0)=0
                 AND COALESCE(ut.user_authored, 1)=1
                 AND ((st.line=? AND st.binding=?)
                      OR (st.line='' AND EXISTS(
                          SELECT 1 FROM meta m WHERE m.key=? AND m.value=?)))
               LIMIT 1""",
            (
                scope.thread,
                q_raw,
                scope.bot,
                scope.owner,
                cl,
                cur_bind,
                "draft_binding:" + cid,
                cur_bind,
            ),
        ).fetchone()
        if origin:
            valid.append(r)
            if len(valid) >= 4:
                break
    return valid


def is_candidate_editable(db, scope: Any, cid: str, locked_line: str = "") -> bool:
    clean_cid = str(cid or "").strip()
    if not clean_cid:
        return False
    return any(
        str(r["id"]) == clean_cid
        for r in eligible_editable_drafts(db, scope, locked_line, target_cid=clean_cid)
    )


def recall_pending_choice_offer(
    store,
    history: list[dict] | None,
    *,
    scope: Any,
    line: str = "",
    projects: list[dict] | None = None,
    max_turns: int = 10,
) -> dict[str, Any] | None:
    """Recall the most recent unresolved project-choice offer within up to `max_turns` scoped turns."""
    from . import context_engine

    hist = list(history or ())
    if len(hist) < 2:
        return None
    pairs: list[tuple[dict, dict]] = []
    idx = len(hist)
    while idx >= 2 and len(pairs) < max_turns:
        u_m, a_m = hist[idx - 2], hist[idx - 1]
        if isinstance(u_m, dict) and isinstance(a_m, dict) and u_m.get("role") == "user" and a_m.get("role") == "assistant":
            pairs.append((u_m, a_m))
            idx -= 2
        else:
            idx -= 1
    if not pairs:
        return None
    pairs.reverse()  # oldest .. newest

    now_ts = now()
    avail_ids = {str(p["id"]) for p in (projects or ()) if isinstance(p, dict) and p.get("id")}

    for p_idx in range(len(pairs) - 1, -1, -1):
        u_m, a_m = pairs[p_idx]
        uid_m = str(u_m.get("id") or "")
        card = next(
            (
                c
                for c in (a_m.get("cards") or ())
                if isinstance(c, dict)
                and c.get("kind") in ("draft_project", "inspect_project")
                and (not uid_m or c.get("source_message") == uid_m)
                and c.get("choices")
            ),
            None,
        )
        if not card:
            continue

        orig_src_id = str(card.get("origin") or card.get("source_message") or "").strip()
        if not orig_src_id:
            return None

        root_idx: int | None = None
        for r_i, (ru, ra) in enumerate(pairs):
            rc = next(
                (
                    x
                    for x in (ra.get("cards") or ())
                    if isinstance(x, dict)
                    and x.get("kind") == card.get("kind")
                    and "origin" not in x
                    and str(x.get("source_message") or "") == orig_src_id
                ),
                None,
            )
            if rc is not None:
                root_idx = r_i
                break

        last_a_created = int(pairs[-1][1].get("created") or 0)
        is_fresh_reconfirm_tip = bool(
            p_idx == len(pairs) - 1
            and card.get("reconfirm_prompted")
            and (last_a_created <= 0 or 0 <= now_ts - last_a_created <= project_inspection.MAX_AGE)
        )
        if root_idx is None and not is_fresh_reconfirm_tip:
            return None

        with store.read() as db:
            res_meta = db.execute(
                "SELECT 1 FROM meta WHERE key=? LIMIT 1",
                ("offer_resolved:" + orig_src_id,),
            ).fetchone()
            if res_meta:
                return None
            res_cand = db.execute(
                "SELECT 1 FROM candidates WHERE external=? OR external LIKE ? LIMIT 1",
                ("agent-" + orig_src_id, "agent-" + orig_src_id + ":%"),
            ).fetchone()
            if res_cand:
                return None

            if root_idx is not None:
                root_reply = pairs[root_idx][1]
                root_created = int(root_reply.get("created") or 0)
                root_reply_id = str(root_reply.get("id") or "")
            else:
                root_created = int(card.get("origin_created") or 0)
                root_reply_id = ""
                if not root_created:
                    am_r = db.execute("SELECT created FROM agent_messages WHERE id=?", (orig_src_id,)).fetchone()
                    if am_r:
                        root_created = int(am_r[0] or 0)

            root_age = (now_ts - root_created) if root_created > 0 else 0
            if root_created > 0 and not (0 <= root_age <= context_engine.VISIBLE_THREAD_WINDOW_SEC):
                return None

            b_map = card.get("bindings") if isinstance(card.get("bindings"), dict) else {}

            def _choice_live(ch_item: dict) -> bool:
                cid_ch = str(ch_item.get("id") or "")
                if not cid_ch or (avail_ids and cid_ch not in avail_ids):
                    return False
                if scope and cid_ch in b_map and b_map.get(cid_ch) != scope.binding(cid_ch):
                    return False
                return True

            raw_choices = [ch for ch in (card.get("choices") or ()) if isinstance(ch, dict)]
            eff_card = {k: v for k, v in card.items() if not str(k).startswith("_")}
            if line:
                narrowed = [ch for ch in raw_choices if str(ch.get("id") or "") == line and _choice_live(ch)]
                if not narrowed:
                    return None
                eff_card["choices"] = narrowed
                if "presented" in eff_card:
                    eff_card["presented"] = narrowed
            else:
                if not any(_choice_live(ch) for ch in raw_choices):
                    return None

            turns_ago = (len(pairs) - 1 - root_idx) if root_idx is not None else max_turns
            crossed_other_topic = False
            scan_from = (root_idx + 1) if root_idx is not None else 0
            for _, sub_a in pairs[scan_from:]:
                for sc_c in (sub_a.get("cards") or ()):
                    if isinstance(sc_c, dict) and sc_c.get("kind") not in ("draft_project", "inspect_project"):
                        crossed_other_topic = True
                        break
                if crossed_other_topic:
                    break

            th_id = str(getattr(scope, "thread", "") or "") if scope else ""
            if not crossed_other_topic and th_id and root_reply_id:
                sub_turns = db.execute(
                    """SELECT st.intent, am.cards
                       FROM secretary_turns st
                       JOIN agent_messages am ON am.id=st.reply
                       WHERE am.thread=?
                         AND am.rowid > COALESCE((SELECT rowid FROM agent_messages WHERE id=?), 0)""",
                    (th_id, root_reply_id),
                ).fetchall()
                for st_int, am_cards_raw in sub_turns:
                    int_s = str(st_int or "")
                    if int_s in ("execute", "goal", "followup", "interject", "inspect", "control", "select"):
                        crossed_other_topic = True
                        break
                    if int_s == "clarify":
                        try:
                            am_cs = json.loads(am_cards_raw or "[]")
                        except Exception:
                            am_cs = []
                        carries_same = any(
                            isinstance(xc, dict)
                            and xc.get("kind") in ("draft_project", "inspect_project")
                            and str(xc.get("origin") or xc.get("source_message") or "") == orig_src_id
                            for xc in (am_cs if isinstance(am_cs, list) else ())
                        )
                        if not carries_same:
                            crossed_other_topic = True
                            break

        last_reconfirm = next(
            (
                lc
                for lc in (pairs[-1][1].get("cards") or ())
                if isinstance(lc, dict)
                and lc.get("reconfirm_prompted")
                and str(lc.get("origin") or lc.get("source_message") or "") == orig_src_id
            ),
            None,
        )
        reconfirmed_fresh = bool(
            last_reconfirm is not None
            and (last_a_created <= 0 or 0 <= now_ts - last_a_created <= project_inspection.MAX_AGE)
        )
        if reconfirmed_fresh:
            confirm_before_apply = False
        else:
            confirm_before_apply = bool(
                turns_ago >= 3 or crossed_other_topic or root_age > project_inspection.MAX_AGE
            )
            eff_card.pop("preselected_project", None)
            eff_card.pop("reconfirm_prompted", None)

        if root_created > 0:
            eff_card["origin_created"] = root_created
        eff_card["_turns_ago"] = turns_ago
        eff_card["_crossed_other_topic"] = crossed_other_topic
        eff_card["_confirm_before_apply"] = confirm_before_apply
        return eff_card
    return None


def _collect_history_images(
    db,
    history: list[dict] | None,
    *,
    line: str,
    store_root,
    scope: Any = None,
    exclude_msg_ids: set[str] | None = None,
    resolve_latest: bool = True,
    max_user_turns: int = 2,
    max_age_sec: int = 900,
    max_images: int = 4,
) -> tuple[list[str], int, dict[str, int]]:
    """Find image counts for recent user turns and resolve latest recent-turn images if needed."""
    try:
        hist_list = [m for m in (history or []) if isinstance(m, dict)]
        if not hist_list:
            return [], 0, {}
        recent_user_ids = [
            str(m["id"])
            for m in hist_list[-6:]
            if m.get("role") == "user" and m.get("id")
        ]
        candidate_user_ids: list[str] = list(recent_user_ids)
        if resolve_latest:
            seen_u = 0
            for m in reversed(hist_list):
                if m.get("role") != "user":
                    continue
                mid = str(m.get("id") or "")
                if exclude_msg_ids and mid in exclude_msg_ids:
                    continue
                seen_u += 1
                if seen_u > max_user_turns:
                    break
                if mid and mid not in candidate_user_ids:
                    candidate_user_ids.append(mid)
        if not candidate_user_ids:
            return [], 0, {}
        msg_att_map = uploads.message_attachments_map(db, "agent_msg_attachments", candidate_user_ids)
        hist_image_counts: dict[str, int] = {}
        for mid in recent_user_ids:
            cnt = sum(
                1
                for a in (msg_att_map.get(mid) or ())
                if isinstance(a, dict)
                and (a.get("kind") == "image" or str(a.get("mime") or "").startswith("image/"))
            )
            if cnt > 0:
                hist_image_counts[mid] = cnt

        if not resolve_latest:
            return [], 0, hist_image_counts

        scope_projects = getattr(scope, "projects", None) if scope is not None else None
        now_ts = time.time()
        user_seen = 0
        for m in reversed(hist_list):
            if m.get("role") != "user":
                continue
            mid = str(m.get("id") or "")
            if exclude_msg_ids and mid in exclude_msg_ids:
                continue
            user_seen += 1
            if user_seen > max_user_turns:
                break
            created_raw = m.get("created")
            try:
                created_ts = float(created_raw) if created_raw is not None and created_raw != "" else 0.0
            except (TypeError, ValueError):
                created_ts = 0.0
            if created_ts > 1_000_000_000 and (now_ts - created_ts) > max_age_sec:
                break
            items = msg_att_map.get(mid) or []
            img_ids = [
                str(a["id"])
                for a in items
                if isinstance(a, dict)
                and a.get("id")
                and (a.get("kind") == "image" or str(a.get("mime") or "").startswith("image/"))
            ]
            if not img_ids:
                continue
            _, resolved = uploads.resolve_chat_attachments(db, line or "", img_ids, store_root)
            paths: list[str] = []
            for it in resolved:
                if not isinstance(it, dict):
                    continue
                src_line = str(it.get("source_line") or "").strip()
                if scope_projects is not None and src_line and src_line != "personal" and src_line not in scope_projects:
                    continue
                p = str(it.get("path") or "")
                if p and p not in paths and os.path.isfile(p) and os.path.getsize(p) > 0:
                    paths.append(p)
                    if len(paths) >= max_images:
                        break
            if paths:
                return paths, user_seen, hist_image_counts
        return [], 0, hist_image_counts
    except Exception:
        return [], 0, {}


def build_turn_context(
    store,
    *,
    text: str,
    history: list[dict] | None,
    line: str,
    focus: dict | None,
    references: list[dict] | None,
    attachments: list[dict] | None,
    offer: dict | None,
    projects: list[dict],
    scope: Any,
    ocr_text: str = "",
    screen_title: str = "",
    burst: Any = None,
    reference_ids: list[Any] | None = None,
    has_material: bool = False,
    user_authored: bool = True,
    audit: dict[str, Any] | None = None,
    continuations_out: dict[str, Any] | None = None,
    history_image_counts: dict[str, int] | None = None,
    history_images_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble compact, structured context for the Codex+RevFactory secretary loop."""
    from . import bot_hub, context_engine, task_recall

    id_to_name = {p["id"]: p["name"] for p in projects if p.get("id")}
    by_id = {p["id"]: p for p in projects if p.get("id")}
    prior_texts = [str(x)[:300] for x in (getattr(burst, "prior_texts", None) or ()) if str(x or "").strip()]
    recent_hist: list[dict[str, Any]] = []
    raw_card_ids: list[str] = []
    for m in (history or [])[-6:]:
        for c_it in (m.get("cards") or ()):
            if isinstance(c_it, dict) and c_it.get("kind") in ("task", "bot_task", "candidate") and c_it.get("id"):
                raw_card_ids.append(str(c_it["id"]))

    card_lookup: dict[str, dict[str, Any]] = {}
    if raw_card_ids:
        ph_c = ",".join("?" for _ in set(raw_card_ids))
        with store.read() as db:
            for crow in rows(
                db,
                f"""SELECT c.id, c.line, c.title, c.external, c.status AS cand_status, t.status AS task_status,
                           (SELECT m.value FROM meta m WHERE m.key='draft_binding:'||c.id) AS draft_bind,
                           EXISTS(SELECT 1 FROM meta m WHERE m.key IN ('archive:task:'||c.id,'archive:candidate:'||c.id)) AS archived,
                           (SELECT substr(d.body, 1, 200) FROM deliveries d WHERE d.task=c.id ORDER BY d.rowid DESC LIMIT 1) AS deliv
                    FROM candidates c LEFT JOIN tasks t ON t.id=c.id AND t.line=c.line
                    WHERE c.id IN ({ph_c})""",
                tuple(set(raw_card_ids)),
            ):
                cid_lu = str(crow["id"])
                cl = str(crow.get("line") or "")
                if cl not in by_id or crow.get("archived"):
                    continue
                if scope:
                    if cl not in scope.projects:
                        continue
                    if cl != "personal":
                        cur_b = scope.binding(cl)
                        dbind = crow.get("draft_bind")
                        if dbind is not None:
                            if str(dbind) != cur_b:
                                continue
                        else:
                            ext_lu = str(crow.get("external") or "")
                            st_b = None
                            if ext_lu.startswith("agent-"):
                                q_lu = ext_lu[6:].partition(":")[0]
                                st_b = db.execute(
                                    "SELECT line, binding FROM secretary_turns WHERE question=? ORDER BY rowid DESC LIMIT 1",
                                    (q_lu,),
                                ).fetchone()
                            if st_b and st_b["line"] == cl:
                                if str(st_b["binding"] or "") != cur_b:
                                    continue
                            else:
                                _, r_path_lu, l_gen_lu = scope.projects[cl]
                                if not (bool(cur_b) and int(l_gen_lu or 0) <= (1 if str(r_path_lu or "").strip() else 0)):
                                    continue
                card_lookup[cid_lu] = crow

    for m in (history or [])[-6:]:
        h_entry: dict[str, Any] = {
            "role": m.get("role"),
            "content": context_engine.format_history_turn_head_tail(str(m.get("content") or "")),
        }
        if m.get("role") == "user" and history_image_counts:
            mid_h = str(m.get("id") or "")
            cnt_h = int(history_image_counts.get(mid_h) or 0)
            if cnt_h > 0:
                h_entry["image_count"] = cnt_h
        if m.get("role") == "assistant" and m.get("cards"):
            c_tags = []
            for c_it in (m.get("cards") or ())[:4]:
                if not isinstance(c_it, dict):
                    continue
                cid_h = str(c_it.get("id") or "")
                crow_h = card_lookup.get(cid_h)
                if crow_h:
                    tag_h: dict[str, Any] = {
                        "kind": "task" if crow_h.get("task_status") else "candidate",
                        "id": cid_h,
                        "project": id_to_name.get(crow_h["line"], crow_h["line"]),
                        "title": context_engine.redact_sensitive_text(str(crow_h.get("title") or ""))[:100],
                        "status": str(crow_h.get("task_status") or crow_h.get("cand_status") or ""),
                    }
                    if crow_h.get("deliv") and not context_engine.contains_sensitive_secret(str(crow_h["deliv"])):
                        tag_h["delivery"] = context_engine.redact_sensitive_text(str(crow_h["deliv"]))[:140]
                    c_tags.append(tag_h)
            if c_tags:
                h_entry["cards"] = c_tags
        recent_hist.append(h_entry)

    ctx: dict[str, Any] = {
        "current_message": str(text or ""),
        **({"coalesced_prior_messages": prior_texts} if prior_texts else {}),
        "locked_project": id_to_name.get(line, line) if line else None,
        "available_projects": [{"id": p["id"], "name": p["name"]} for p in projects],
        "recent_history": recent_hist,
    }
    if offer:
        orig_q = ""
        try:
            orig_msg = project_inspection.offer_origin(history or [], offer)
            orig_q = str((orig_msg or {}).get("content") or "")[:300]
        except Exception:
            orig_q = str(offer.get("user_request") or "")[:300]
        if not orig_q:
            orig_q = str(offer.get("user_request") or "")[:300]
        avail_set = {str(p.get("id") or "") for p in projects if isinstance(p, dict) and p.get("id")}
        off_bmap = offer.get("bindings") if isinstance(offer.get("bindings"), dict) else {}
        choice_views: list[dict[str, Any]] = []
        for idx, c in enumerate(offer.get("choices") or []):
            if not isinstance(c, dict):
                continue
            cid_v = str(c.get("id") or "")
            is_avail_v = bool(cid_v and (not avail_set or cid_v in avail_set))
            is_stale_v = bool(scope and cid_v and cid_v in off_bmap and off_bmap.get(cid_v) != scope.binding(cid_v))
            choice_views.append(
                {
                    "index": idx + 1,
                    "name": c.get("name") or c.get("id"),
                    **({"available": False} if not is_avail_v else {}),
                    **({"stale_binding": True} if is_stale_v else {}),
                }
            )
        raw_off_draft = offer.get("draft")
        clean_off_draft = (
            {k: v for k, v in raw_off_draft.items() if not str(k).startswith("_")}
            if isinstance(raw_off_draft, dict)
            else raw_off_draft
        )
        ctx["pending_choice_offer"] = {
            "kind": offer.get("kind"),
            "choices": choice_views,
            "draft": clean_off_draft,
            **({"lookup": offer.get("lookup")} if offer.get("lookup") else {}),
            **({"original_request": orig_q} if orig_q else {}),
            "turns_ago": int(offer.get("_turns_ago") or 0),
            "crossed_other_topic": bool(offer.get("_crossed_other_topic")),
            "confirm_before_apply": bool(offer.get("_confirm_before_apply")),
            **({"preselected_project": offer["preselected_project"]} if offer.get("preselected_project") else {}),
        }
    if focus and (focus.get("linked_task_id") or focus.get("id")):
        tid = focus.get("linked_task_id") or focus.get("id")
        with store.read() as db:
            t_row = db.execute(
                "SELECT t.id, t.line, c.title, t.status FROM tasks t LEFT JOIN candidates c ON c.id=t.id WHERE t.id=?",
                (tid,),
            ).fetchone()
            q_rows = task_queue.list_queue(db, tid) if tid else []
        ctx["focused_task"] = {
            "task_id": tid,
            "project": id_to_name.get((t_row["line"] if t_row else "") or focus.get("line", ""), ""),
            "title": (t_row["title"] if t_row else "") or focus.get("title") or "",
            "status": (t_row["status"] if t_row else "") or "running",
            "locked_to_task": bool(focus.get("focus_kind") == "task"),
            "queued_messages": [q.get("text") or "" for q in q_rows],
            **({"previous_plan": focus["previous_plan"]} if focus.get("previous_plan") else {}),
        }
    if ocr_text:
        ctx["attached_image_ocr_untrusted"] = ocr_text[:2000]
    if history_images_meta:
        ctx["recent_history_images_attached"] = history_images_meta
    if screen_title:
        ctx["screen_title"] = screen_title[:200]
    ref_items_ctx = [
        {
            "id": str(r.get("id") or r.get("task_id") or ""),
            "project": id_to_name.get(str(r.get("line") or ""), str(r.get("line") or "")),
            "title": str(r.get("title") or "")[:120],
        }
        for r in (references or [])
        if isinstance(r, dict) and (r.get("id") or r.get("task_id"))
    ]
    if ref_items_ctx:
        ctx["referenced_tasks"] = ref_items_ctx
    att_src_lines = [
        str(a.get("source_line") or "").strip()
        for a in (attachments or [])
        if isinstance(a, dict) and str(a.get("source_line") or "").strip() not in ("", "personal")
    ]
    ref_src_lines = [
        str(r.get("line") or "").strip()
        for r in (references or [])
        if isinstance(r, dict) and str(r.get("line") or "").strip() != ""
    ]
    all_ctx_lines = list(dict.fromkeys([*att_src_lines, *ref_src_lines]))
    if line:
        has_foreign = any(sl != line for sl in all_ctx_lines)
        if has_foreign:
            ctx["cross_line_reference"] = True
    elif all_ctx_lines:
        ctx["context_source_lines"] = all_ctx_lines
        if len(all_ctx_lines) > 1:
            ctx["cross_line_reference"] = True

    with store.read() as db:
        from . import project_awareness

        line_briefs = project_awareness.briefs(db)
        avail_projs: list[dict[str, Any]] = []
        for p in projects:
            pid = str(p.get("id") or "")
            entry: dict[str, Any] = {"id": pid, "name": p.get("name")}
            brief_txt = line_briefs.get(pid) or (
                "通用个人事务与非特定代码仓的日常查询/任务" if pid == "personal" else ""
            )
            if brief_txt:
                entry["brief"] = brief_txt
            avail_projs.append(entry)
        ctx["available_projects"] = avail_projs

        if history and history[-1].get("id"):
            last_id = history[-1]["id"]
            st_row = db.execute(
                "SELECT intent, line FROM secretary_turns WHERE reply=? ORDER BY rowid DESC LIMIT 1",
                (last_id,),
            ).fetchone()
            app_row = db.execute(
                "SELECT reply, feedback FROM secretary_applications WHERE reply=? ORDER BY rowid DESC LIMIT 1",
                (last_id,),
            ).fetchone()
            if st_row:
                ctx["previous_assistant_intent"] = st_row["intent"]
            elif app_row:
                ctx["previous_assistant_intent"] = "prior"
            if app_row and app_row["feedback"] == "":
                ctx["previous_application_reply"] = app_row["reply"]

        cand_rows = eligible_editable_drafts(db, scope, line or "")
        if cand_rows:
            ctx["editable_drafts"] = [
                {"candidate_id": r["id"], "project": id_to_name.get(r["line"], r["line"]), "title": r["title"], "version": int(r["version"] or 1)}
                for r in cand_rows
            ]

        now_ts = now()
        unshared_ids = {
            str(r["id"])
            for r in rows(db, "SELECT id FROM lines WHERE id<>'personal' AND COALESCE(share, 0)=0")
            if r.get("id")
        }
        if audit is not None and unshared_ids and not audit.get("hydrated_unshared"):
            if any(str(cr.get("line") or "") in unshared_ids for cr in card_lookup.values()):
                audit["hydrated_unshared"] = True

        thread_id_wm = str(getattr(scope, "thread", "") or "") if scope else ""
        if thread_id_wm:
            try:
                raw_ws, working_view, topic_sums = context_engine.build_prompt_working_memory_view(
                    db,
                    thread_id_wm,
                    scope=scope,
                    locked_line=line or "",
                    by_id=by_id,
                    now_ts=now_ts,
                )
                if working_view:
                    if offer is None:
                        # Prevent 2-hop expired project-choice offers from lingering in working_memory
                        raw_offs = raw_ws.get("open_offers") or {}
                        expired_choice_ids = {
                            str(oid)
                            for oid, o_obj in raw_offs.items()
                            if isinstance(o_obj, dict) and o_obj.get("kind") in ("draft_project", "inspect_project")
                        }
                        if expired_choice_ids:
                            for wm_key in ("待决提议", "待用户确认选项"):
                                if isinstance(working_view.get(wm_key), list):
                                    filtered_wm = [
                                        it for it in working_view[wm_key]
                                        if not (isinstance(it, dict) and str(it.get("offer_id") or "") in expired_choice_ids)
                                    ]
                                    if filtered_wm:
                                        working_view = {**working_view, wm_key: filtered_wm}
                                    else:
                                        working_view = {k: v for k, v in working_view.items() if k != wm_key}
                    if working_view:
                        ctx["working_memory"] = working_view
                if topic_sums:
                    ctx["topic_summaries"] = topic_sums
                if audit is not None and unshared_ids and not audit.get("hydrated_unshared"):
                    if any(
                        isinstance(tp_u, dict) and str(tp_u.get("line_id") or "") in unshared_ids
                        for tp_u in (raw_ws.get("topics") or {}).values()
                    ):
                        audit["hydrated_unshared"] = True
                    else:
                        unshared_names = {by_id[uid_s]["name"] for uid_s in unshared_ids if uid_s in by_id}
                        if unshared_names and any(
                            isinstance(sm_u, dict) and str(sm_u.get("项目") or "") in unshared_names
                            for sm_u in (topic_sums or ())
                        ):
                            audit["hydrated_unshared"] = True
            except Exception:
                pass

        if scope and not focus:
            try:
                eff_q = "\n".join([*prior_texts, str(text or "")]).strip()
                recalled_map, cont_map = task_recall.recall(db, scope, history or [], eff_q, store.root)
                has_any_atts = bool(attachments or getattr(burst, "prior_attachments", None))
                auto_low_on = bool(bot_hub.get_config(db).get("auto_start_low_risk", True))
                can_auto_continue = bool(
                    not has_any_atts
                    and not references
                    and not reference_ids
                    and not has_material
                    and not (audit or {}).get("restricted")
                    and user_authored
                    and getattr(scope, "bot", "") not in ("", "legacy", "matter")
                    and auto_low_on
                )
                if recalled_map:
                    if audit is not None and unshared_ids:
                        audit["hydrated_unshared"] = True
                    recent_t_list: list[dict[str, Any]] = []
                    for r_tid, r_item in recalled_map.items():
                        is_cont = bool(can_auto_continue and r_tid in cont_map)
                        if is_cont and continuations_out is not None:
                            continuations_out[r_tid] = cont_map[r_tid]
                        t_entry: dict[str, Any] = {
                            "task_id": r_tid,
                            "project": r_item.get("项目", ""),
                            "title": r_item.get("标题", ""),
                            "status": r_item.get("状态", ""),
                            "continuable": is_cont,
                        }
                        if r_item.get("上轮交付（非实时）"):
                            t_entry["latest_delivery"] = r_item["上轮交付（非实时）"]
                        recent_t_list.append(t_entry)
                    if recent_t_list:
                        ctx["recent_tasks"] = recent_t_list
            except Exception:
                pass
    return ctx


def scoped_tool_names(ctx_obj: dict[str, Any]) -> set[str]:
    """Codex progressive tool disclosure grounded in authenticated server context."""
    allowed = {
        "query_workbench",
        "inspect_project_source",
        "propose_task_draft",
        "propose_schedule",
        "propose_goal",
        "ask_user_clarification",
    }
    if ctx_obj.get("pending_choice_offer"):
        allowed.add("select_pending_choice")
    if ctx_obj.get("focused_task"):
        allowed.add("append_to_focused_task")
        allowed.add("control_task")
    if not ctx_obj.get("focused_task") and any(
        isinstance(t, dict) and t.get("continuable") for t in (ctx_obj.get("recent_tasks") or ())
    ):
        allowed.add("continue_existing_task")
    if ctx_obj.get("editable_drafts") and not ctx_obj.get("focused_task"):
        allowed.add("refine_pending_draft")
    if ctx_obj.get("previous_assistant_intent") or ctx_obj.get("previous_application_reply"):
        allowed.add("record_turn_feedback")
    return allowed


class SecretarySessionRuntime:
    """Host-enforced domain tool handler translating tool calls into Veeco objects."""

    def __init__(
        self,
        store,
        *,
        text: str,
        history: list[dict],
        line: str,
        executor: str,
        projects: list[dict],
        all_projects: list[dict],
        focus: dict | None,
        references: list[dict] | None,
        attachments: list[dict] | None,
        offer: dict | None,
        inspection: Any,
        audit: dict[str, Any],
        ctx_obj: dict[str, Any],
        reference_ids: list[str] | None = None,
        continuations: dict[str, Any] | None = None,
        params: dict | None = None,
        inherit_project_exec: bool = False,
        burst: Any = None,
        runtime_label: str = "provider-direct",
        model_label: str = "",
    ):
        self.store = store
        self.text = text
        self.history = history
        self.locked_line = line
        self.executor = executor
        self.params = dict(params or {})
        self.inherit_project_exec = bool(inherit_project_exec)
        self.burst = burst
        self.projects = projects
        self.all_projects = all_projects
        self.focus = focus
        self.references = list(references or [])
        def _norm_ref_id(item: Any) -> str:
            if isinstance(item, dict):
                return str(item.get("id") or item.get("task_id") or item.get("taskId") or "").strip()
            return str(item or "").strip()

        raw_ref_ids = [rid for rid in (_norm_ref_id(x) for x in (reference_ids or ())) if rid]
        ctx_ref_ids = [rid for rid in (_norm_ref_id(r) for r in self.references) if rid]
        self.reference_ids = list(dict.fromkeys([*raw_ref_ids, *ctx_ref_ids]))
        prior_atts = list(getattr(burst, "prior_attachments", None) or ())
        self.attachments = list(attachments or []) + prior_atts
        self.offer = offer
        self.inspection = inspection
        self.scope = inspection.scope if inspection else None
        self.audit = audit
        self.ctx_obj = ctx_obj
        self.runtime_label = runtime_label
        self.model_label = model_label

        self.name_to_id: dict[str, str] = {}
        self.id_to_name: dict[str, str] = {}
        for p in all_projects:
            pid = str(p.get("id") or "")
            pname = str(p.get("name") or "")
            if pid:
                self.id_to_name[pid] = pname
                self.name_to_id[pid.lower()] = pid
            if pname:
                self.name_to_id[pname.lower()] = pid

        self.queried_slots: list[str] = []
        self.workspace_req: secretary_pulse.WorkspaceRequest | None = None
        self.cards: list[dict[str, Any]] = []
        self.result_obj: Any = None
        self.draft_records: list[dict[str, Any]] = []
        self.continuations: dict[str, Any] = dict(continuations or {})
        self.actual_intent: str = ""
        self.target_line: str = line
        self.clarify_question: str = ""
        self.retain_offer_on_clarify: bool = False
        self.choice_validation_failed: bool = False
        self.offer_cancelled: bool = False
        self.control_guidance: str = ""
        self.feedback_verdict: str = "none"
        self._feedback_written: bool = False
        self.pending_feedback: dict[str, str] | None = None
        self._lock = threading.Lock()

    def rollback_step_drafts(self) -> None:
        self.draft_records.clear()
        self.cards = [c for c in self.cards if not (isinstance(c, dict) and c.get("kind") == "draft_project")]
        if isinstance(self.result_obj, tuple) or type(self.result_obj).__name__ in ("Draft", "DraftBatch"):
            self.result_obj = None
        if self.actual_intent in ("execute", "offer_draft"):
            self.actual_intent = "clarify" if self.clarify_question else ""
            self.target_line = self.locked_line

    def finalize_drafts(self) -> None:
        from . import context_engine, harness

        if not self.draft_records or self.choice_validation_failed or self.offer_cancelled:
            return
        has_secret = context_engine.contains_sensitive_secret(self.text)
        raw_has_risk = harness._requires_explicit_review({"title": "", "body": self.text, "criteria": ""}, feedback=False)
        clauses = [cl.strip() for cl in re.split(r"[，,；;。！？!?\n]+", self.text) if cl and cl.strip()]
        risky_clauses = [
            cl for cl in clauses if harness._requires_explicit_review({"title": "", "body": cl, "criteria": ""}, feedback=False)
        ]
        own_high_count = sum(1 for rec in self.draft_records if rec["own_high_risk"])
        is_multi = len(self.draft_records) > 1

        final_drafts: list[Any] = []
        distinct_lines: list[str] = []
        for rec in self.draft_records:
            d_data = dict(rec["draft_data"])
            d_line = str(d_data.get("line") or "")
            d_name = str(self.id_to_name.get(d_line, "") or "")
            own_hi = bool(rec["own_high_risk"])
            foreign_hi = bool(rec["has_foreign"])
            want_auto = bool(rec["want_auto"])
            is_do = bool(rec["is_draft_only"])

            force_veto = False
            if has_secret or own_hi:
                force_veto = True
            elif not is_multi:
                if raw_has_risk:
                    force_veto = True
            else:
                # Multi-draft batch: fail closed if raw text has risk not accounted for by high-risk draft(s),
                # or if this draft's target project is mentioned inside any risky clause without owning high-risk.
                needed_hi = max(1, len(risky_clauses)) if (raw_has_risk or risky_clauses) else 0
                if needed_hi > 0 and own_high_count < needed_hi:
                    force_veto = True
                elif risky_clauses:
                    for rcl in risky_clauses:
                        rcl_low = rcl.lower()
                        if (d_line and d_line.lower() in rcl_low) or (d_name and d_name.lower() in rcl_low):
                            force_veto = True
                            break

            d_data["_auto_flow_inferred"] = True
            raw_flow_rec = str(d_data.pop("_raw_flow", "") or "").strip().lower()
            eff_tier = _normalize_draft_tier(d_data.pop("_suggested_tier", ""))
            if raw_flow_rec == "ask" and not force_veto and not eff_tier:
                eff_tier = "L1"
            if force_veto:
                if d_data.get("risk") not in ("high", "external"):
                    d_data["risk"] = "high"
                if eff_tier not in ("L2", "L3"):
                    eff_tier = "L2"
                auto_el = False
            elif foreign_hi:
                auto_el = False
            else:
                auto_el = bool(want_auto and not is_do)

            eff_req = str(d_data.get("title") or "") if is_multi else self.text
            route_meta: dict[str, Any] = {"line": d_line, "line_name": d_name}
            if eff_tier in ("L1", "L2", "L3") or raw_flow_rec == "ask":
                route_meta.update(
                    {
                        "semantic_used": True,
                        "suggested_flow": "ask" if raw_flow_rec == "ask" else str(d_data.get("flow") or ""),
                        "suggested_tier": eff_tier or "L1",
                        "router_model": self.model_label,
                    }
                )
            final_drafts.append(
                harness.Draft(
                    data=d_data,
                    source_message=rec["src_msg"],
                    source_messages=rec["all_srcs"],
                    route=route_meta,
                    auto_start_eligible=auto_el,
                    user_request=eff_req,
                )
            )
            if d_line and d_line not in distinct_lines:
                distinct_lines.append(d_line)

        self.actual_intent = "execute"
        if len(final_drafts) == 1:
            d0 = final_drafts[0]
            self.target_line = str(d0.data.get("line") or "")
            self.audit["draft_meta"] = {
                "summary": str(d0.data.get("body") or d0.data.get("title") or "")[:320],
                "constraints": [],
                "draft_only": bool(self.draft_records[0]["is_draft_only"]),
                "auto_start_eligible": bool(d0.auto_start_eligible),
                "bound_atts": list(d0.data.get("attachments") or ()),
            }
            self.result_obj = d0
        else:
            self.target_line = distinct_lines[0] if len(distinct_lines) == 1 else ""
            self.result_obj = harness.DraftBatch(tuple(final_drafts))

    def _resolve_line(self, proj: str) -> str:
        clean = str(proj or "").strip().lower()
        if not clean:
            return ""
        exact = self.name_to_id.get(clean, "")
        if exact:
            return exact
        stripped = clean.strip("「」『』\"'`()[] ")
        if stripped and stripped in self.name_to_id:
            return self.name_to_id[stripped]
        for cand in (stripped, clean):
            if len(cand) < 2:
                continue
            matches = [
                str(p["id"])
                for p in self.projects
                if p.get("id")
                and (
                    cand in str(p.get("name") or "").strip().lower()
                    or str(p.get("name") or "").strip().lower() in cand
                )
            ]
            if len(matches) == 1:
                return matches[0]
        return ""

    def _context_source_buckets(self) -> tuple[list[str], list[str], list[str]]:
        att_lines = list(
            dict.fromkeys(
                str(a.get("source_line") or "").strip()
                for a in self.attachments
                if isinstance(a, dict) and str(a.get("source_line") or "").strip() not in ("", "personal")
            )
        )
        ref_lines = list(
            dict.fromkeys(
                str(r.get("line") or "").strip()
                for r in self.references
                if isinstance(r, dict) and str(r.get("line") or "").strip() != ""
            )
        )
        focus_lines: list[str] = []
        if isinstance(self.focus, dict):
            fl = str(self.focus.get("line") or "").strip()
            if fl not in ("", "personal"):
                focus_lines.append(fl)
        return att_lines, ref_lines, focus_lines

    def _has_foreign_context(
        self,
        target_lid: str,
        *,
        extra_att_lines: list[str] | tuple[str, ...] = (),
        extra_ref_lines: list[str] | tuple[str, ...] = (),
        extra_focus_lines: list[str] | tuple[str, ...] = (),
    ) -> bool:
        cur_att, cur_ref, cur_foc = self._context_source_buckets()
        return bool(
            any(sl not in ("", "personal", target_lid) for sl in (*cur_att, *extra_att_lines))
            or any(rl not in ("", target_lid) for rl in (*cur_ref, *extra_ref_lines))
            or any(fl not in ("", "personal", target_lid) for fl in (*cur_foc, *extra_focus_lines))
        )

    def _order_offer_projects(self, candidate_names: list[Any] | None) -> tuple[list[dict], list[dict]]:
        from . import project_awareness

        by_id = {str(p["id"]): p for p in self.projects if isinstance(p, dict) and p.get("id")}
        orig_order = [str(p["id"]) for p in self.projects if isinstance(p, dict) and p.get("id")]
        explicit_ids: list[str] = []
        for raw_c in (candidate_names or ()):
            cid_p = self._resolve_line(str(raw_c or ""))
            if cid_p in by_id and cid_p not in explicit_ids:
                explicit_ids.append(cid_p)

        catalog_ids: list[str] = []
        if len(explicit_ids) < 2 and self.text:
            try:
                from . import line_routing as _lr_ord

                with self.store.read() as db:
                    cat = project_awareness.catalog(db, self.projects, self.text)
                    bmap = project_awareness.briefs(db)
                q_low = self.text[:1200].lower()
                q_terms = {
                    t
                    for t in _lr_ord.extract_terms(q_low)
                    if 2 <= len(t) <= 48 and t in q_low and not t.isnumeric()
                }
                q_terms.update(w for w in re.findall(r"[a-z0-9][a-z0-9_-]{1,31}", q_low) if not w.isnumeric())
                hit_scores: dict[str, int] = {}
                for pid in orig_order:
                    if pid == "personal" or pid not in by_id or pid in explicit_ids:
                        continue
                    pts = set(cat.hits.get(pid) or ())
                    b_low = str(bmap.get(pid) or "").lower()
                    if b_low and q_terms:
                        for t in q_terms:
                            is_cjk = any("\u3400" <= ch <= "\u9fff" for ch in t)
                            if (t in b_low) if is_cjk else _lr_ord._match_token_in_text(t, b_low):
                                pts.add(t)
                    if pts:
                        hit_scores[pid] = len(pts)
                catalog_ids = sorted(
                    hit_scores,
                    key=lambda pid: (-hit_scores[pid], 0 if pid in cat.strong else 1, orig_order.index(pid)),
                )
            except Exception:
                catalog_ids = []

        ordered_ids: list[str] = []
        for pid in (*explicit_ids, *catalog_ids):
            if pid in by_id and pid not in ordered_ids:
                ordered_ids.append(pid)
        for pid in orig_order:
            if pid != "personal" and pid not in ordered_ids:
                ordered_ids.append(pid)
        if "personal" in by_id and "personal" not in ordered_ids:
            ordered_ids.append("personal")

        ordered_choices = [by_id[pid] for pid in ordered_ids]
        if 2 <= len(explicit_ids) <= 3:
            n_pres = len(explicit_ids)
        elif not explicit_ids and 2 <= len(catalog_ids) <= 3:
            n_pres = len(catalog_ids)
        else:
            non_pers_cnt = sum(1 for p in ordered_choices if p.get("id") != "personal")
            n_pres = min(3, non_pers_cnt if non_pers_cnt >= 2 else len(ordered_choices))
        presented = ordered_choices[: max(1, n_pres)] if ordered_choices else []
        return ordered_choices, presented

    def execute(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        fn = getattr(self, f"_tool_{name}", None)
        if fn is None:
            return {"ok": False, "error": f"Unknown tool: {name}"}
        return fn(args)

    def _tool_query_workbench(self, args: dict[str, Any]) -> dict[str, Any]:
        slots = [str(s).strip() for s in (args.get("slots") or []) if str(s).strip()]
        req_proj = str(args.get("project") or "").strip()
        req_lid = self._resolve_line(req_proj)
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，不能跨线查询。"}
        eff_lid = self.locked_line or req_lid
        with self._lock:
            if eff_lid:
                self.target_line = eff_lid
            for s in slots:
                if s not in self.queried_slots:
                    self.queried_slots.append(s)
            self.actual_intent = "workspace"
            slots_snap = list(self.queried_slots)

        with self.store.read() as db:
            out: dict[str, Any] = {"slots": slots_snap, "project": self.id_to_name.get(eff_lid, "all")}
            if "running" in slots or "briefing" in slots or "today" in slots:
                q = "SELECT t.id, t.line, c.title, t.status, c.agent FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.status IN ('running','queued','waiting','remote')"
                prm: tuple = ()
                if eff_lid:
                    q += " AND t.line=?"
                    prm = (eff_lid,)
                out["running_tasks"] = [dict(r) for r in db.execute(q, prm).fetchall()]
                try:
                    from . import grok as _grok_mod

                    visible_lids = {str(p["id"]) for p in self.projects if isinstance(p, dict) and p.get("id")}
                    raw_grok = _grok_mod.routines()
                    scoped_grok = [
                        lid_g
                        for lid_g in raw_grok
                        if lid_g in visible_lids and (not eff_lid or lid_g == eff_lid)
                    ]
                    out["connectors"] = {
                        "grokbot": {
                            "enabled": bool(scoped_grok),
                            "configured_projects": [self.id_to_name.get(lid_g, lid_g) for lid_g in scoped_grok],
                        }
                    }
                except Exception:
                    pass
            if "schedule_list" in slots:
                q = "SELECT id, title, line, status, repeat_kind, time_of_day FROM schedules"
                prm = ()
                if eff_lid:
                    q += " WHERE line=?"
                    prm = (eff_lid,)
                out["schedules"] = [dict(r) for r in db.execute(q, prm).fetchall()]
            if "deliverables" in slots:
                q_d = "SELECT d.task, c.title, d.body FROM deliveries d JOIN candidates c ON c.id=d.task"
                prm_d: tuple = ()
                if eff_lid:
                    q_d += " WHERE c.line=?"
                    prm_d = (eff_lid,)
                q_d += " ORDER BY d.created DESC LIMIT 20"
                out["deliverables"] = [dict(r) for r in db.execute(q_d, prm_d).fetchall()]
            if "goals" in slots:
                q = "SELECT g.id, g.title, COALESCE(s.status,'active') AS status, g.line FROM goals g LEFT JOIN goal_specs s ON s.goal=g.id"
                prm = ()
                if eff_lid:
                    q += " WHERE g.line=?"
                    prm = (eff_lid,)
                out["goals"] = [dict(r) for r in db.execute(q, prm).fetchall()]
            if "projects" in slots:
                out["projects"] = [{"id": p["id"], "name": p["name"]} for p in self.projects]
        return {"ok": True, "workbench": out}

    def _reject_pending_choice(self, msg: str, *, retain_offer: bool = True, terminal_exit: bool = False) -> dict[str, Any]:
        self.rollback_step_drafts()
        self.choice_validation_failed = True
        self.target_line = self.locked_line
        self.actual_intent = "clarify"
        self.retain_offer_on_clarify = bool(retain_offer and self.offer)
        self.clarify_question = msg
        if terminal_exit:
            return {
                "ok": True,
                "accepted": True,
                "clarify_required": True,
                "reply": msg,
            }
        return {"ok": False, "error": msg}

    def _is_bare_stale_offer_selection(self, eff_lid: str) -> bool:
        if not self.offer or not eff_lid or not self.scope:
            return False
        b_map = self.offer.get("bindings")
        if not isinstance(b_map, dict) or eff_lid not in b_map:
            return False
        if b_map.get(eff_lid) == self.scope.binding(eff_lid):
            return False
        clean_t = str(self.text or "").strip().strip("。！!？?.,， ")
        if not clean_t:
            return True
        circled = "①②③④⑤⑥⑦⑧⑨⑩"
        if clean_t.isdigit() or (len(clean_t) == 1 and clean_t in circled):
            return True
        proj_name = str(self.id_to_name.get(eff_lid, "") or "")
        if self._resolve_line(clean_t) == eff_lid and len(clean_t) <= max(len(eff_lid), len(proj_name)) + 2:
            return True
        return False

    def _tool_inspect_project_source(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        if self.choice_validation_failed or self.offer_cancelled:
            return {"ok": False, "error": self.clarify_question or "本轮待选项目确认已结束，请等待用户回复。"}
        req_proj = str(args.get("project") or "").strip()
        terms = [str(t).strip() for t in (args.get("terms") or []) if str(t).strip()]
        req_lid = self._resolve_line(req_proj)
        if not req_proj and not self.locked_line:
            if len(self.projects) == 1:
                req_lid = self.projects[0]["id"]
            elif len(self.projects) > 1:
                self.actual_intent = "offer_read"
                ordered_p, pres_p = self._order_offer_projects(args.get("candidate_projects"))
                lookup_spec: dict[str, Any] = {"terms": terms[:6]}
                if str(args.get("path") or "").strip():
                    lookup_spec["path"] = str(args.get("path") or "").strip()[:400]
                card = harness._choice_card(
                    "inspect_project",
                    ordered_p,
                    self.inspection,
                    presented=pres_p,
                    user_request=self.text,
                    lookup=lookup_spec,
                )
                self.cards = [card]
                return {"ok": True, "offer_read": [p["name"] for p in pres_p], "awaiting_user_choice": True}
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，无法只读核查「{req_proj}」。"}
        eff_lid = self.locked_line or req_lid
        if not eff_lid:
            self.actual_intent = "clarify"
            return {"ok": False, "error": "无法识别目标项目，请向用户确认具体项目。"}
        if self._is_bare_stale_offer_selection(eff_lid):
            p_lbl = self.id_to_name.get(eff_lid, eff_lid)
            msg = f"「{p_lbl}」的项目目录绑定已变化，未使用上次的选择；请换选其他候选项目，或重新说明要在新目录查阅的内容。"
            self._reject_pending_choice(msg, retain_offer=True)
            return {"ok": False, "error": msg}
        with self._lock:
            self.target_line = eff_lid
            if not self.actual_intent:
                self.actual_intent = "inspect"
            else:
                self.actual_intent = "inspect"
        if self.scope:
            with self.store.read() as db:
                self.scope.verify(db, eff_lid, latest=False)
                self.inspection.remember(db, {"id": eff_lid})
                _, root, _ = line_context._resolve_line_root(db, eff_lid)
        else:
            root = None
        if not root:
            return {"ok": True, "project": self.id_to_name.get(eff_lid, eff_lid), "hits": [], "note": "该项目暂未绑定本地代码目录"}
        ev = project_inspection.search(root, terms or ["main"], relative=str(args.get("path") or ""))
        return {"ok": True, "project": self.id_to_name.get(eff_lid, eff_lid), "evidence": ev}

    def _tool_select_pending_choice(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        if not self.offer:
            return self._reject_pending_choice("当前没有待选项目确认卡。", retain_offer=False)
        mode_arg = str(args.get("mode") or "").strip().lower()
        if mode_arg == "cancel":
            self.rollback_step_drafts()
            self.offer_cancelled = True
            self.retain_offer_on_clarify = False
            self.cards = []
            self.target_line = self.locked_line
            self.actual_intent = "chat"
            offer_src_c = str(self.offer.get("origin") or self.offer.get("source_message") or "")
            if offer_src_c:
                self.audit["consumed_offer_origin"] = offer_src_c
            self.audit["offer_cancelled"] = True
            cancel_reply = str(args.get("reply") or "").strip() or "好的，之前的待定项目选择已取消，有其他安排随时告诉我。"
            self.clarify_question = cancel_reply
            return {
                "ok": True,
                "accepted": True,
                "cancelled": True,
                "reply": cancel_reply,
            }

        choices = [c for c in (self.offer.get("choices") or ()) if isinstance(c, dict)]
        cidx = args.get("choice_index")
        proj = str(args.get("project") or "").strip()
        if not proj and type(cidx) is int and 1 <= cidx <= len(choices):
            proj = str(choices[cidx - 1].get("name") or choices[cidx - 1].get("id") or "").strip()
        if not proj:
            return self._reject_pending_choice("请明确指定要选择的候选项目。", retain_offer=True)
        lid = self._resolve_line(proj)
        if not lid:
            return self._reject_pending_choice(f"未匹配到候选项目「{proj}」，请重新确认目标项目。", retain_offer=True)
        if self.locked_line and lid != self.locked_line:
            return self._reject_pending_choice(
                f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，不能切换到其他项目。",
                retain_offer=True,
            )
        choice_ids = {str(c.get("id") or "") for c in choices if c.get("id")}
        if choice_ids and lid not in choice_ids:
            return self._reject_pending_choice(f"所选项目「{proj}」不在当前候选列表中，请重新确认目标项目。", retain_offer=True)
        if cidx is not None:
            if type(cidx) is not int or not (1 <= cidx <= len(choices)):
                return self._reject_pending_choice(f"候选序号 {cidx} 超出范围（1–{len(choices)}），请重新确认目标项目。", retain_offer=True)
            by_idx_id = self._resolve_line(choices[cidx - 1].get("name") or choices[cidx - 1].get("id") or "")
            if by_idx_id and by_idx_id != lid:
                return self._reject_pending_choice("所选序号与项目名称不一致，请确认真实要选的项目。", retain_offer=True)
        if self.scope and isinstance(self.offer.get("bindings"), dict) and lid in self.offer["bindings"]:
            if self.offer["bindings"].get(lid) != self.scope.binding(lid):
                p_lbl = self.id_to_name.get(lid, proj)
                return self._reject_pending_choice(
                    f"「{p_lbl}」的项目目录绑定已变化，未使用上次的选择；请换选其他候选项目，或重新说明要在新目录处理的内容。",
                    retain_offer=True,
                    terminal_exit=True,
                )

        self.choice_validation_failed = False
        self.retain_offer_on_clarify = False
        chosen_name = self.id_to_name.get(lid, proj)
        offer_kind = str(self.offer.get("kind") or "")
        cur_msg = str(self.inspection.message) if self.inspection and getattr(self.inspection, "message", None) else ""
        offer_src = str(self.offer.get("origin") or self.offer.get("source_message") or "")
        raw_prior_mids = getattr(self.burst, "prior_msg_ids", None) or getattr(self.burst, "prior_message_ids", None) or ()
        prior_mids = [str(x) for x in raw_prior_mids if x]
        turn2_atts = [str(a["id"]) for a in self.attachments if isinstance(a, dict) and a.get("id")]

        # Host-enforced distant / crossed-topic reconfirmation gate (zero disk read, 1-call terminal exit)
        if bool(self.offer.get("_confirm_before_apply")):
            self.target_line = self.locked_line
            self.actual_intent = "clarify"
            clean_off = {k: v for k, v in self.offer.items() if not str(k).startswith("_")}
            if offer_kind == "draft_project":
                rc_draft = dict(clean_off.get("draft") or {})
                rc_atts = list(dict.fromkeys([*(str(x) for x in (rc_draft.get("attachments") or ()) if x), *turn2_atts]))
                if rc_atts:
                    rc_draft["attachments"] = rc_atts
                rc_refs = [
                    x.strip()
                    for x in dict.fromkeys(
                        [
                            *(
                                str(x.get("id") or x.get("task_id") or "") if isinstance(x, dict) else str(x)
                                for x in (rc_draft.get("referenced_task_ids") or ())
                                if x
                            ),
                            *self.reference_ids,
                        ]
                    )
                    if x and x.strip()
                ]
                if rc_refs:
                    rc_draft["referenced_task_ids"] = rc_refs
                rc_draft["_auto_flow_inferred"] = True
                ov_rc_tier = _normalize_draft_tier(args.get("tier"))
                if ov_rc_tier:
                    rc_draft["_suggested_tier"] = ov_rc_tier
                clean_off["draft"] = rc_draft
                rc_att_srcs = list(
                    dict.fromkeys(
                        [
                            *(str(x) for x in (clean_off.get("attachment_sources") or ()) if x),
                            *prior_mids,
                            *([cur_msg] if (cur_msg and turn2_atts) else []),
                        ]
                    )
                )
                if rc_att_srcs:
                    clean_off["attachment_sources"] = rc_att_srcs
                cur_att_l, cur_ref_l, cur_foc_l = self._context_source_buckets()
                clean_off["context_att_lines"] = list(dict.fromkeys([*(str(x) for x in (clean_off.get("context_att_lines") or ()) if x), *cur_att_l]))
                clean_off["context_ref_lines"] = list(dict.fromkeys([*(str(x) for x in (clean_off.get("context_ref_lines") or ()) if x), *cur_ref_l]))
                clean_off["context_focus_lines"] = list(dict.fromkeys([*(str(x) for x in (clean_off.get("context_focus_lines") or ()) if x), *cur_foc_l]))
                if args.get("draft_only") is not None:
                    clean_off["draft_only"] = _parse_draft_only_arg(args.get("draft_only"), default=bool(clean_off.get("draft_only")))
                if args.get("auto_start") is not None:
                    clean_off["auto_start"] = _parse_auto_start_arg(args.get("auto_start"), default=bool(clean_off.get("auto_start", True)))
                title_p = str(rc_draft.get("title") or clean_off.get("user_request") or "之前的待定任务").strip()[:80]
                confirm_q = f"往前翻了一下记录跟您确认：您是指把之前的「{title_p}」放到「{chosen_name}」执行吗？确认无误回一声我就马上启动。"
            else:
                orig_q_p = ""
                try:
                    orig_q_p = str((project_inspection.offer_origin(self.history or [], self.offer) or {}).get("content") or "")
                except Exception:
                    orig_q_p = ""
                req_p = str(clean_off.get("user_request") or orig_q_p or "之前的代码查阅请求").strip()[:80]
                confirm_q = f"往前翻了一下记录跟您确认：您是指在「{chosen_name}」里查阅之前问的「{req_p}」吗？确认后我马上帮您查。"
            reconfirm_card = {
                **clean_off,
                **({"origin": offer_src} if offer_src else {}),
                "source_message": cur_msg,
                "reconfirm_prompted": True,
                "preselected_project": chosen_name,
            }
            self.cards = [reconfirm_card]
            self.clarify_question = confirm_q
            return {
                "ok": True,
                "accepted": True,
                "awaiting_reconfirmation": True,
                "selected_project": chosen_name,
                "reply": confirm_q,
            }

        self.target_line = lid
        self.actual_intent = "select"
        if offer_src:
            self.audit["consumed_offer_origin"] = offer_src
        res: dict[str, Any] = {"ok": True, "selected_project": chosen_name, "line": lid}
        if offer_kind == "draft_project":
            base_draft = dict(self.offer.get("draft") or {})
            orig_req = str(base_draft.pop("_user_request", "") or self.offer.get("user_request") or self.text or "")
            raw_flow_sel = str(base_draft.pop("_raw_flow", "") or "").strip().lower()
            eff_sel_tier = _normalize_draft_tier(args.get("tier")) or _normalize_draft_tier(base_draft.pop("_suggested_tier", ""))
            base_draft["line"] = lid
            base_draft.setdefault("title", str(orig_req or self.text or "")[:120] or "新任务")
            base_draft.setdefault("body", str(orig_req or self.text or ""))
            base_draft.setdefault("flow", "auto")
            base_draft["_auto_flow_inferred"] = True
            if not str(base_draft.get("criteria") or "").strip():
                base_draft["criteria"] = ""
            base_draft.setdefault("agent", self.executor or "auto")
            base_draft.setdefault("model_params", dict(self.params))
            base_draft.setdefault("inherit_project_exec", self.inherit_project_exec)
            raw_merged_atts = list(dict.fromkeys([*(str(x) for x in (base_draft.get("attachments") or ()) if x), *turn2_atts]))
            if raw_merged_atts:
                with self.store.read() as db:
                    merged_atts = []
                    for aid_m in raw_merged_atts:
                        up_r = db.execute("SELECT value FROM meta WHERE key=?", ("upload:" + aid_m,)).fetchone()
                        if up_r:
                            try:
                                up_ln = str(json.loads(up_r[0]).get("line") or "")
                            except Exception:
                                up_ln = "invalid"
                            if up_ln not in ("", "personal", lid):
                                continue
                        merged_atts.append(aid_m)
            else:
                merged_atts = []
            base_draft["attachments"] = merged_atts
            merged_refs = list(
                dict.fromkeys(
                    [
                        *(
                            str(x.get("id") or x.get("task_id") or "") if isinstance(x, dict) else str(x)
                            for x in (base_draft.get("referenced_task_ids") or ())
                            if x
                        ),
                        *self.reference_ids,
                    ]
                )
            )
            merged_refs = [x.strip() for x in merged_refs if x and x.strip()]
            if merged_refs:
                base_draft["referenced_task_ids"] = merged_refs
            if self.scope:
                with self.store.read() as db:
                    self.scope.verify(db, lid, latest=True)
                    self.inspection.remember(db, {"id": lid})
            offer_att_srcs = [str(x) for x in (self.offer.get("attachment_sources") or ()) if x]
            all_srcs = tuple(
                dict.fromkeys(
                    [
                        *([offer_src] if offer_src else []),
                        *offer_att_srcs,
                        *prior_mids,
                        *([cur_msg] if cur_msg else []),
                    ]
                )
            )
            primary_src = offer_src or cur_msg
            is_draft_only = _parse_draft_only_arg(args.get("draft_only"), default=bool(self.offer.get("draft_only")))
            offer_auto = (self.offer.get("auto_start", True) is not False) and not bool(self.offer.get("draft_only"))
            turn_auto = _parse_auto_start_arg(args.get("auto_start"), default=True)
            risk_sel = str(base_draft.get("risk") or self.offer.get("risk") or "low").strip().lower()
            review_probe = {
                **base_draft,
                "body": "\n".join(x for x in (orig_req, self.text, str(base_draft.get("body") or "")) if x),
            }
            has_foreign_sel = self._has_foreign_context(
                lid,
                extra_att_lines=[str(x) for x in (self.offer.get("context_att_lines") or ()) if x],
                extra_ref_lines=[str(x) for x in (self.offer.get("context_ref_lines") or ()) if x],
                extra_focus_lines=[str(x) for x in (self.offer.get("context_focus_lines") or ()) if x],
            )
            if risk_sel in ("high", "external") or harness._requires_explicit_review(review_probe, feedback=False):
                base_draft["risk"] = risk_sel if risk_sel in ("high", "external") else "high"
                if eff_sel_tier not in ("L2", "L3"):
                    eff_sel_tier = "L2"
                auto_el = False
            elif has_foreign_sel:
                auto_el = False
            else:
                if raw_flow_sel == "ask" and not eff_sel_tier:
                    eff_sel_tier = "L1"
                auto_el = bool(offer_auto and turn_auto and not is_draft_only)
            self.actual_intent = "execute"
            self.audit["draft_meta"] = {
                "summary": str(self.offer.get("summary") or base_draft.get("body") or base_draft.get("title") or "")[:320],
                "constraints": [],
                "draft_only": bool(is_draft_only),
                "auto_start_eligible": bool(auto_el),
                "bound_atts": list(merged_atts),
            }
            sel_route_meta: dict[str, Any] = {"line": lid, "line_name": chosen_name}
            if eff_sel_tier in ("L1", "L2", "L3") or raw_flow_sel == "ask":
                sel_route_meta.update(
                    {
                        "semantic_used": True,
                        "suggested_flow": "ask" if raw_flow_sel == "ask" else str(base_draft.get("flow") or ""),
                        "suggested_tier": eff_sel_tier or "L1",
                        "router_model": self.model_label,
                    }
                )
            self.result_obj = harness.Draft(
                data=base_draft,
                source_message=primary_src,
                source_messages=all_srcs,
                route=sel_route_meta,
                auto_start_eligible=auto_el,
                user_request=orig_req,
            )
            res["draft_prepared"] = True
            res["accepted"] = True
        else:
            res["accepted"] = False
            if offer_kind == "inspect_project":
                if self.scope:
                    with self.store.read() as db:
                        self.scope.verify(db, lid, latest=False)
                        self.inspection.remember(db, {"id": lid})
                        _, root, _ = line_context._resolve_line_root(db, lid)
                else:
                    root = None
                if root:
                    saved_lu = self.offer.get("lookup") if isinstance(self.offer.get("lookup"), dict) else {}
                    lu_terms = [str(t).strip() for t in (saved_lu.get("terms") or ()) if str(t).strip()]
                    lu_path = str(saved_lu.get("path") or "")
                    if lu_terms or lu_path:
                        res["evidence"] = project_inspection.search(root, lu_terms or ["main"], relative=lu_path)
                    else:
                        try:
                            orig_q_ins = str((project_inspection.offer_origin(self.history or [], self.offer) or {}).get("content") or "")
                        except Exception:
                            orig_q_ins = ""
                        probe_q = str(self.offer.get("user_request") or orig_q_ins or self.text)
                        res["evidence"] = project_inspection.initial_evidence(root, probe_q) or project_inspection.search(root, ["main"])
        return res

    def _tool_propose_task_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        if self.choice_validation_failed or self.offer_cancelled:
            return {"ok": False, "error": self.clarify_question or "本轮待选项目确认已结束，请等待用户回复。"}
        req_proj = str(args.get("project") or "").strip()
        req_lid = self._resolve_line(req_proj)
        if req_proj and not req_lid:
            self.actual_intent = "clarify"
            self.clarify_question = f"未找到名为「{req_proj}」的项目，请确认目标项目名称。"
            self.rollback_step_drafts()
            return {"ok": False, "error": self.clarify_question}
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            self.clarify_question = f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，不能跨项目替「{req_proj}」建单；请问是只处理当前项目，还是切换到全局对话？"
            self.rollback_step_drafts()
            return {"ok": False, "error": self.clarify_question}
        eff_lid = self.locked_line or req_lid
        if not eff_lid and len(self.projects) == 1:
            eff_lid = self.projects[0]["id"]
        if eff_lid and self._is_bare_stale_offer_selection(eff_lid):
            p_lbl = self.id_to_name.get(eff_lid, eff_lid)
            return self._reject_pending_choice(
                f"「{p_lbl}」的项目目录绑定已变化，未使用上次的选择；请换选其他候选项目，或重新说明要在新目录处理的内容。",
                retain_offer=True,
                terminal_exit=True,
            )

        risk = str(args.get("risk") or "low").strip().lower()
        is_draft_only = _parse_draft_only_arg(args.get("draft_only"), default=False)
        want_auto = _parse_auto_start_arg(args.get("auto_start"), default=True)
        src_msg = str(self.inspection.message) if self.inspection and getattr(self.inspection, "message", None) else ""
        raw_prior_p = getattr(self.burst, "prior_msg_ids", None) or getattr(self.burst, "prior_message_ids", None) or ()
        prior_mids = [str(x) for x in raw_prior_p if x]
        all_srcs = tuple(dict.fromkeys([*prior_mids, *([src_msg] if src_msg else [])]))

        if not eff_lid and len(self.projects) > 1:
            if self.draft_records or any(isinstance(c, dict) and c.get("kind") == "draft_project" for c in self.cards):
                self.actual_intent = "clarify"
                self.clarify_question = "多任务拆解中有任务尚未确定归属项目，请先确认各项任务分别放到哪个项目。"
                self.rollback_step_drafts()
                return {"ok": False, "error": self.clarify_question}
            title_preview = str(args.get("title") or self.text or "").strip()[:120] or "新任务"
            summary_preview = str(args.get("summary") or self.text or "").strip()[:4000]
            raw_flow_p = str(args.get("flow") or "auto").strip().lower()
            raw_criteria_p = str(args.get("criteria") or "").strip()[:1000]
            norm_flow_p = _normalize_draft_flow(raw_flow_p)
            eff_tier_p = _normalize_draft_tier(args.get("tier"))
            if raw_flow_p == "ask" and not eff_tier_p:
                eff_tier_p = "L1"
            att_ids_p = [str(a["id"]) for a in self.attachments if isinstance(a, dict) and a.get("id")]
            pending_draft: dict[str, Any] = {
                "title": title_preview,
                "body": summary_preview,
                "flow": norm_flow_p,
                "_raw_flow": raw_flow_p,
                "_auto_flow_inferred": True,
                "criteria": raw_criteria_p,
                "agent": self.executor or "auto",
                "model_params": dict(self.params),
                "inherit_project_exec": self.inherit_project_exec,
                "attachments": att_ids_p,
                **({"referenced_task_ids": list(self.reference_ids)} if self.reference_ids else {}),
            }
            review_probe_p = {
                **pending_draft,
                "body": f"{self.text}\n{summary_preview}".strip(),
            }
            if risk in ("high", "external") or harness._requires_explicit_review(review_probe_p, feedback=False):
                eff_risk_p = risk if risk in ("high", "external") else "high"
                pending_draft["risk"] = eff_risk_p
                if eff_tier_p not in ("L2", "L3"):
                    eff_tier_p = "L2"
                auto_el_p = False
            else:
                eff_risk_p = "low"
                auto_el_p = bool(want_auto and not is_draft_only)
            if eff_tier_p:
                pending_draft["_suggested_tier"] = eff_tier_p
            cur_att_l, cur_ref_l, cur_foc_l = self._context_source_buckets()
            ordered_p, pres_p = self._order_offer_projects(args.get("candidate_projects"))
            card = harness._choice_card(
                "draft_project",
                ordered_p,
                self.inspection,
                presented=pres_p,
                draft=pending_draft,
                draft_only=is_draft_only,
                auto_start=auto_el_p,
                risk=eff_risk_p,
                user_request=self.text,
                attachment_sources=list(all_srcs),
                context_att_lines=cur_att_l,
                context_ref_lines=cur_ref_l,
                context_focus_lines=cur_foc_l,
                summary=summary_preview[:320],
            )
            self.cards = [card]
            self.actual_intent = "offer_draft"
            proj_names = [p["name"] for p in pres_p if p.get("name")]
            ask_reply = harness._ask_draft(card)
            return {
                "ok": True,
                "awaiting_project_choice": True,
                "available_projects": proj_names,
                "reply": ask_reply,
            }

        if any(isinstance(c, dict) and c.get("kind") == "draft_project" for c in self.cards):
            self.actual_intent = "clarify"
            self.clarify_question = "多任务拆解中有任务尚未确定归属项目，请先确认各项任务分别放到哪个项目。"
            self.rollback_step_drafts()
            return {"ok": False, "error": self.clarify_question}

        title = str(args.get("title") or "").strip()[:120]
        summary = str(args.get("summary") or "").strip()[:4000]
        raw_flow_arg = str(args.get("flow") or "auto").strip().lower()
        raw_criteria_arg = str(args.get("criteria") or "").strip()[:1000]
        norm_flow = _normalize_draft_flow(raw_flow_arg)
        req_tier = _normalize_draft_tier(args.get("tier"))
        if raw_flow_arg == "ask" and not req_tier:
            req_tier = "L1"
        if not title:
            self.rollback_step_drafts()
            return {"ok": False, "error": "草案标题不能为空。"}
        att_ids = [
            str(a["id"])
            for a in self.attachments
            if isinstance(a, dict)
            and a.get("id")
            and str(a.get("source_line") or a.get("line") or "") in ("", "personal", eff_lid)
        ]
        draft_data: dict[str, Any] = {
            "line": eff_lid,
            "title": title,
            "body": summary,
            "flow": norm_flow,
            "_raw_flow": raw_flow_arg,
            "_auto_flow_inferred": True,
            **({"_suggested_tier": req_tier} if req_tier else {}),
            "criteria": raw_criteria_arg,
            "agent": self.executor or "auto",
            "model_params": dict(self.params),
            "inherit_project_exec": self.inherit_project_exec,
            "attachments": att_ids,
            **({"referenced_task_ids": list(self.reference_ids)} if self.reference_ids else {}),
        }
        if self.scope and eff_lid:
            with self.store.read() as db:
                self.scope.verify(db, eff_lid, latest=True)
        own_high_risk = bool(
            risk in ("high", "external") or harness._requires_explicit_review(draft_data, feedback=False)
        )
        if risk in ("high", "external"):
            draft_data["risk"] = risk
        elif own_high_risk:
            draft_data["risk"] = "high"
        self.draft_records.append(
            {
                "draft_data": draft_data,
                "src_msg": src_msg,
                "all_srcs": all_srcs,
                "own_high_risk": own_high_risk,
                "has_foreign": self._has_foreign_context(eff_lid),
                "want_auto": want_auto,
                "is_draft_only": is_draft_only,
            }
        )
        self.finalize_drafts()
        return {"ok": True, "draft_prepared": True, "project": self.id_to_name.get(eff_lid, ""), "title": title}

    def _tool_refine_pending_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        cid = str(args.get("candidate_id") or "").strip()
        supp = str(args.get("supplement") or "").strip()
        summ = str(args.get("summary") or "已补充细节。").strip()[:120]
        if not cid or not supp:
            return {"ok": False, "error": "缺少 candidate_id 或补充内容。"}
        with self.store.read() as db:
            if not is_candidate_editable(db, self.scope, cid, self.locked_line or ""):
                return {"ok": False, "error": "对应草案不属于当前会话、已归档或项目目录已变更，请重新起草新任务。"}
            row = db.execute("SELECT id, line, version, status FROM candidates WHERE id=?", (cid,)).fetchone()
        if not row or row["status"] != "pending":
            return {"ok": False, "error": "对应草案已变更或不存在。"}
        if self.locked_line and row["line"] != self.locked_line:
            return {"ok": False, "error": "草案不属于当前项目线。"}
        self.target_line = row["line"]
        self.actual_intent = "execute"
        self.result_obj = harness.DraftRevision(
            cid=cid,
            line=row["line"],
            version=int(row["version"] or 1),
            supplement=supp,
            summary=summ,
            tier=_normalize_draft_tier(args.get("tier")),
        )
        return {"ok": True, "draft_revised": True, "candidate_id": cid}

    def _tool_append_to_focused_task(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.focus or not (self.focus.get("linked_task_id") or self.focus.get("id")):
            return {"ok": False, "error": "当前未锁定运行中任务。"}
        self.actual_intent = "interject"
        self.result_obj = secretary_pulse.NodeInterjection(use_previous=bool(args.get("use_previous_plan")))
        return {"ok": True, "interjection_prepared": True}

    def _tool_continue_existing_task(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        tid = str(args.get("task_id") or "").strip()
        supp = str(args.get("supplement") or "").strip()
        risk = str(args.get("risk") or "low").strip().lower()
        if not tid or not supp:
            return {"ok": False, "error": "缺少 task_id 或补充要求。"}
        cont = self.continuations.get(tid)
        if cont is None:
            return {"ok": False, "error": "目标任务当前不支持直接追加续办，请改用 propose_task_draft 起草新任务。"}
        if self.locked_line and cont.line != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": "目标任务不属于当前锁定项目线。"}
        if risk in ("high", "external") or harness._requires_explicit_review(
            {"title": "", "body": f"{self.text}\n{supp}", "criteria": ""},
            feedback=False,
        ):
            return {
                "ok": False,
                "error": "该追加内容涉及高风险或外部变更，不能直接自动塞入原任务队列；请调用 propose_task_draft 生成待人工确认的草案卡。",
            }
        self.target_line = cont.line
        self.actual_intent = "followup"
        self.result_obj = cont
        return {"ok": True, "continuation_prepared": True, "task_id": tid}

    def _tool_control_task(self, args: dict[str, Any]) -> dict[str, Any]:
        focused = self.ctx_obj.get("focused_task") or {}
        if not focused:
            return {"ok": False, "error": "当前没有可操作的前台任务。"}
        action = str(args.get("action") or "").strip()
        target_scope = str(args.get("target_scope") or "unspecified").strip()
        queued = focused.get("queued_messages") or []
        # Deterministic HostPolicy guard (T050): refuse blind task control when queue ambiguity exists.
        if queued and target_scope == "unspecified":
            self.actual_intent = "clarify"
            self.clarify_question = "当前既有已排队的补充指令，任务也仍在运行中；你希望撤回哪一项（排队补充指令 / 停止主任务）？"
            return {
                "ok": False,
                "blocked_by_host_policy": True,
                "clarify_required": True,
                "error": self.clarify_question,
            }
        self.actual_intent = "control"
        self.control_guidance = "任务状态尚未改变。请在任务详情里选择要执行的操作。"
        tid = str(focused.get("task_id") or "")
        if tid:
            self.cards = [{
                "kind": "task",
                "id": tid,
                "title": str(focused.get("title") or "")[:120],
                "passive": True,
            }]
        self.audit["trace_detail"] = {**(self.audit.get("trace_detail") or {}), "task_control": {"action": action, "target_scope": target_scope}}
        return {
            "ok": True,
            "task_id": tid,
            "action": action,
            "target_scope": target_scope,
            "host_executed": False,
            "guidance_only": True,
            "message": self.control_guidance,
            "reply": self.control_guidance,
        }

    def _tool_propose_schedule(self, args: dict[str, Any]) -> dict[str, Any]:
        req_proj = str(args.get("project") or "").strip()
        req_lid = self._resolve_line(req_proj)
        eff_lid = self.locked_line or req_lid
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": "定时任务项目与当前锁定会话冲突，请先确认项目。"}
        sched = {k: v for k, v in args.items() if k in ("repeat_kind", "time_of_day", "start", "weekday", "day_of_month", "interval_hours", "delay_minutes") and v is not None}
        validated = secretary_schedule.spec({"intent": "workspace", "slots": ["schedule_proposal"], "request": self.text, "schedule": sched})
        if validated is None:
            self.actual_intent = "clarify"
            return {"ok": False, "error": "定时时间或重复周期不完整（禁止默猜时间），请先向用户确认具体本地时间和周期。"}
        self.target_line = eff_lid
        self.actual_intent = "workspace"
        self.result_obj = secretary_pulse.WorkspaceRequest(("schedule_proposal",), line=eff_lid, schedule=validated)
        return {"ok": True, "schedule_proposal": validated}

    def _tool_propose_goal(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        req_proj = str(args.get("project") or "").strip()
        req_lid = self._resolve_line(req_proj)
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，不能替「{req_proj}」发起目标规划。"}
        eff_lid = self.locked_line or req_lid
        title = str(args.get("title") or "").strip()[:120]
        intent_g = str(args.get("intent") or "plan").strip()
        if not title:
            return {"ok": False, "error": "目标标题不能为空。"}
        self.target_line = eff_lid
        self.actual_intent = "goal"
        self.result_obj = harness.GoalProposal(
            line=eff_lid,
            line_name=self.id_to_name.get(eff_lid, ""),
            title=title,
            intent=intent_g,
            summary=str(args.get("summary") or "").strip()[:500],
            criteria=[str(c).strip() for c in (args.get("criteria") or []) if str(c).strip()][:5] or None,
        )
        return {"ok": True, "goal_proposal": True, "title": title}

    def _tool_ask_user_clarification(self, args: dict[str, Any]) -> dict[str, Any]:
        q = str(args.get("question") or "").strip()
        if not q:
            return {"ok": False, "error": "澄清问题不能为空。"}
        self.actual_intent = "clarify"
        self.clarify_question = q
        self.retain_offer_on_clarify = _parse_auto_start_arg(args.get("retain_pending_offer"), default=False)
        return {"ok": True, "clarify_question": q, "reply": q}

    def _tool_record_turn_feedback(self, args: dict[str, Any]) -> dict[str, Any]:
        verdict = str(args.get("verdict") or "none").strip().lower()
        if verdict not in ("accepted", "rejected", "correction", "none"):
            verdict = "none"
        if self._feedback_written:
            return {"ok": True, "verdict": self.feedback_verdict, "dedup": True}
        self._feedback_written = True
        self.feedback_verdict = verdict
        self.audit["feedback_verdict"] = verdict
        prev_reply = str(self.ctx_obj.get("previous_application_reply") or "").strip()
        reason = str(args.get("reason") or "用户纠正了上轮理解")[:180]
        self.pending_feedback = {"verdict": verdict, "reason": reason, "prev_reply": prev_reply}
        return {"ok": True, "verdict": verdict, "staged": True}

    def commit_pending_feedback(self) -> None:
        """Persist turn feedback atomically post-loop only if not timed out, private, or superseded."""
        pf = self.pending_feedback
        if not pf or self.audit.get("private") or self.audit.get("reference_only"):
            return
        verdict = pf.get("verdict") or "none"
        prev_reply = pf.get("prev_reply") or ""
        reason = pf.get("reason") or "用户纠正了上轮理解"
        bot_id = str(getattr(self.scope, "bot", "") or "master")
        eff_line = self.target_line or ""
        if verdict not in ("correction", "accepted", "rejected"):
            return
        if verdict in ("accepted", "rejected") and not prev_reply:
            return
        with self.store.tx() as db:
            if self.scope and not self.scope.is_latest(db):
                return
            if verdict == "correction":
                self.audit["learning"] = True
                lesson = secretary_store.record_habit_revision(
                    db,
                    habit_id="",
                    target_kind="intent",
                    bot_id=bot_id,
                    line=eff_line,
                    op="correct",
                    source_origin="auto_learned",
                    reason="用户纠正上轮理解",
                    lesson_text=reason,
                    prevent_pattern="intent:correction",
                )
                intent_feedback.start(db, lesson["id"], eff_line, "other")
            elif verdict in ("accepted", "rejected") and prev_reply:
                intent_feedback.assess(db, prev_reply, bot_id, eff_line, verdict)


def run_secretary_harness_turn(
    store,
    *,
    text: str,
    history: list[dict],
    line: str,
    engine: str,
    params: dict | None,
    attachments: list[dict] | None,
    executor: str,
    focus: dict | None,
    references: list[dict] | None,
    reference_ids: list[str] | None,
    inherit_project_exec: bool,
    inspection: Any,
    user_authored: bool,
    audit: dict[str, Any],
    workspace_action: str,
    burst: Any,
    provider_cfg: dict[str, Any] | None = None,
    cli_spec: dict[str, Any] | None = None,
) -> tuple[Any, list[dict], str, str] | None:
    """Run one production Secretary turn through the unified Codex+RevFactory kernel."""
    prov = provider_cfg if isinstance(provider_cfg, dict) else {}
    cli_meta = {"runtime": "", "model": str((cli_spec or {}).get("model") or "")}
    scope = inspection.scope if inspection else None
    cur_clean_text, _material = collab.split_composer_text(text)
    if _material:
        audit["reference_only"] = True
    eff_clean_text = (
        burst.combined_text(cur_clean_text)
        if (burst and getattr(burst, "prior_texts", None))
        else cur_clean_text
    )

    all_att_dicts = [a for a in (list(attachments or ()) + list(getattr(burst, "prior_attachments", None) or ())) if isinstance(a, dict)]
    ocr_img_paths = [
        str(a.get("path") or "")
        for a in all_att_dicts
        if a.get("path") and (a.get("kind") == "image" or str(a.get("mime") or "").startswith("image/"))
    ]
    current_img_paths = list(
        dict.fromkeys(p for p in ocr_img_paths if os.path.isfile(p) and os.path.getsize(p) > 0)
    )
    burst_prior_ids = {
        str(x).strip()
        for x in (getattr(burst, "prior_msg_ids", None) or getattr(burst, "prior_message_ids", None) or ())
        if str(x or "").strip()
    }

    with store.read() as db:
        from . import bot_hub as _bh_cfg
        bot_settings = _bh_cfg.get_config(db)
        all_projects = rows(db, "SELECT id, name FROM lines")
        projects = [p for p in all_projects if not line or p["id"] == line]
        history_img_paths, hist_turns_ago, hist_image_counts = _collect_history_images(
            db,
            history,
            line=line or "",
            store_root=getattr(store, "root", None),
            scope=scope,
            exclude_msg_ids=burst_prior_ids or None,
            resolve_latest=(not current_img_paths),
        )
    offer = recall_pending_choice_offer(
        store,
        history,
        scope=scope,
        line=line or "",
        projects=projects,
        max_turns=10,
    )
    ocr_text = str(audit.get("ocr_text") or "")
    screen_title = str(audit.get("screen_title") or "")
    if not screen_title and all_att_dicts:
        screen_title = str(all_att_dicts[0].get("screen_title") or "")
    if not ocr_text and ocr_img_paths:
        try:
            from . import line_routing as _lr_ocr
            ocr_res = _lr_ocr.extract_image_ocr_text(ocr_img_paths) or {}
            ocr_text = str(ocr_res.get("text") or "")[:2400]
        except Exception:
            ocr_text = ""

    router_effort = str(os.environ.get("APLIOT_HARNESS_EFFORT") or "low").strip() or "low"
    router_params = {**(params or {}), "effort": router_effort}
    eff_cli_id = str((cli_spec or {}).get("cli_id") or engine or "").strip().lower()
    eff_cli_model = str((params or {}).get("model") or (cli_spec or {}).get("model") or "").strip().lower()
    use_fast_text = bool(
        bot_settings.get("fast_text", True)
        and eff_cli_id == "antigravity"
        and (not eff_cli_model or eff_cli_model.startswith("gemini-"))
    )
    if provider_cfg is None and isinstance(cli_spec, dict):
        engine_supports_vision = bool(
            cli_spec.get("supports_vision")
            if "supports_vision" in cli_spec
            else eff_cli_id in ("antigravity", "codex", "claude")
        )
    elif provider_cfg is not None:
        from . import providers as _prov_vis
        engine_supports_vision = bool(_prov_vis.provider_supports_vision(provider_cfg))
    else:
        engine_supports_vision = False

    turn_img_paths = current_img_paths or history_img_paths
    using_history_images_only = bool(not current_img_paths and history_img_paths)
    vision_img_paths = turn_img_paths if engine_supports_vision else []

    if not ocr_text and using_history_images_only and not engine_supports_vision:
        try:
            from . import line_routing as _lr_ocr
            ocr_res = _lr_ocr.extract_image_ocr_text(history_img_paths) or {}
            ocr_text = str(ocr_res.get("text") or "")[:2400]
        except Exception:
            ocr_text = ""

    user_image_urls: list[str] = []
    if provider_cfg is not None and vision_img_paths:
        from pathlib import Path as _VisPath
        from . import line_routing as _lr_vis

        cache_dir: _VisPath | None = None
        if getattr(store, "root", None):
            cand_cache = _VisPath(store.root) / ".veeco_router_cwd"
            try:
                cand_cache.mkdir(mode=0o700, parents=True, exist_ok=True)
                cache_dir = cand_cache
            except OSError:
                cache_dir = None
        vis_deadline = time.monotonic() + 15.0
        for ip in vision_img_paths:
            try:
                enc_url = _lr_vis._encode_image_for_vision(ip, cache_dir=cache_dir, deadline=vis_deadline)
            except Exception:
                enc_url = None
            if enc_url:
                user_image_urls.append(enc_url)

    has_attached_vision = bool(user_image_urls if provider_cfg is not None else vision_img_paths)
    if has_attached_vision or current_img_paths:
        audit["has_image"] = True

    history_images_meta: dict[str, Any] | None = None
    if using_history_images_only and has_attached_vision:
        vis_count = len(user_image_urls if provider_cfg is not None else vision_img_paths)
        history_images_meta = {
            "turns_ago": hist_turns_ago,
            "count": vis_count,
            "note": (
                "Visual reference carried from the most recent user message with images; "
                "inspect directly if the current message refers to it, and ignore if switching to an unrelated topic."
            ),
        }

    continuations_map: dict[str, Any] = {}
    ctx_obj = build_turn_context(
        store,
        text=cur_clean_text,
        history=history,
        line=line,
        focus=focus,
        references=references,
        attachments=attachments,
        offer=offer,
        projects=projects,
        scope=scope,
        ocr_text=ocr_text,
        screen_title=screen_title,
        burst=burst,
        reference_ids=reference_ids,
        has_material=bool(_material),
        user_authored=user_authored,
        audit=audit,
        continuations_out=continuations_map,
        history_image_counts=hist_image_counts,
        history_images_meta=history_images_meta,
    )
    rt = SecretarySessionRuntime(
        store,
        text=eff_clean_text,
        history=history,
        line=line,
        executor=executor,
        projects=projects,
        all_projects=all_projects,
        focus=focus,
        references=references,
        reference_ids=reference_ids,
        continuations=continuations_map,
        attachments=attachments,
        offer=offer,
        inspection=inspection,
        audit=audit,
        ctx_obj=ctx_obj,
        params=params,
        inherit_project_exec=inherit_project_exec,
        burst=burst,
        model_label=str(prov.get("model") or cli_meta["model"] or ""),
    )
    router = brain_harness.ToolRouter(SECRETARY_TOOL_SPECS, max_blocked_retries=1)
    if provider_cfg is None and isinstance(cli_spec, dict):
        img_state = {"sent": False}

        def _cli_fallback(messages: list[dict[str, Any]], timeout_sec: int) -> tuple[str, dict[str, Any]]:
            sys_txt, user_txt = brain_harness.format_messages_for_cli(messages)
            attach_imgs: list[str] = []
            if (
                vision_img_paths
                and not img_state["sent"]
                and len(messages) == 2
                and messages[1].get("role") == "user"
                and str(messages[1].get("content") or "").startswith("Context JSON:")
            ):
                attach_imgs = list(vision_img_paths)
                img_state["sent"] = True
            call_kwargs: dict[str, Any] = {
                "user_text": user_txt,
                "history": [],
                "cli_agent": engine,
                "model_params": router_params,
                "system_prompt": sys_txt,
                "timeout_sec": float(timeout_sec),
            }
            if attach_imgs:
                call_kwargs["image_paths"] = attach_imgs
            if use_fast_text:
                call_kwargs["fast_text"] = True
            secretary_pulse.clear_last_call_status()
            out = secretary_pulse.run_cli_light_qa_turn(store, **call_kwargs)
            if not out and attach_imgs and using_history_images_only:
                if secretary_pulse.consume_last_call_status() == "timeout":
                    raise TimeoutError("cli timed out")
                retry_kwargs = {k: v for k, v in call_kwargs.items() if k != "image_paths"}
                secretary_pulse.clear_last_call_status()
                out = secretary_pulse.run_cli_light_qa_turn(store, **retry_kwargs)
            if not out:
                if secretary_pulse.consume_last_call_status() == "timeout":
                    raise TimeoutError("cli timed out")
                raise RuntimeError("cli_empty")
            cli_meta["runtime"] = str(out[1] or "")
            if out[2]:
                cli_meta["model"] = str(out[2])
            return str(out[0] or ""), {}

        backend = brain_harness.NativeToolLoopBackend(provider_cfg=None, fallback_invoke=_cli_fallback)
    else:
        router_prov = (
            {**{k: v for k, v in provider_cfg.items() if k != "thinking_budget"}, "effort": router_effort}
            if isinstance(provider_cfg, dict)
            else provider_cfg
        )
        backend = brain_harness.NativeToolLoopBackend(provider_cfg=router_prov)
    deadline_sec = _parse_positive_timeout_env("APLIOT_HARNESS_DEADLINE_SEC", 180.0)
    call_to_sec = _parse_positive_timeout_env("APLIOT_HARNESS_CALL_TIMEOUT_SEC", 90.0)
    budget = brain_harness.TurnBudget(
        max_steps=5,
        deadline_seconds=deadline_sec,
        per_call_timeout=call_to_sec,
        effort=router_effort,
    )
    dsh_cfg = audit.get("_dsh_config")
    dsh_env = os.environ.get("APLIOT_HARNESS_DSH")
    dsh_on = True if dsh_env is None else dsh_env.strip().lower() not in ("0", "false", "no", "off")
    if dsh_cfg is None and dsh_on:
        from . import dsh_guards

        spill_opt_in = (os.environ.get("APLIOT_HARNESS_SPILL") or "").strip().lower() in ("1", "true", "yes", "on")
        dsh_cfg = dsh_guards.build_secretary_dsh_config(
            enable_spill_tool=spill_opt_in,
            session_id=str(getattr(store, "root", "default")),
        )
    loop_res = backend.run(
        system_prompt=SECRETARY_SYSTEM_PROMPT,
        user_payload="Context JSON:\n" + json.dumps(ctx_obj, ensure_ascii=False, indent=2),
        ctx_obj=ctx_obj,
        router=router,
        allowed_tools=scoped_tool_names(ctx_obj),
        execute_tool=rt.execute,
        budget=budget,
        dsh_config=dsh_cfg,
        on_batch_rollback=lambda _t: rt.rollback_step_drafts(),
        **({"user_image_urls": user_image_urls} if user_image_urls else {}),
    )
    rt.finalize_drafts()

    audit["calls"] = loop_res.budget.calls
    audit["elapsed_ms"] = int(max(0.0, time.monotonic() - loop_res.budget.started_at) * 1000)
    audit["harness_engine"] = "hybrid_v2"
    audit["line"] = rt.target_line
    audit["trace_detail"] = {
        **(audit.get("trace_detail") or {}),
        "transport": loop_res.transport,
        "tool_events": loop_res.tool_events,
        "tokens": {
            "input": loop_res.budget.input_tokens,
            "output": loop_res.budget.output_tokens,
            "total": loop_res.budget.total_tokens,
            "cached": loop_res.budget.cached_tokens,
        },
        "parse_errors": loop_res.budget.parse_errors,
        **({"dsh_telemetry": loop_res.dsh_telemetry} if loop_res.dsh_telemetry else {}),
    }
    runtime_used = (cli_meta["runtime"] if provider_cfg is None else "provider-direct") or "provider-direct"
    model_used = loop_res.model or (cli_meta["model"] if provider_cfg is None else "") or str(prov.get("model") or "")
    if loop_res.timed_out:
        audit["result"] = "timeout"
        return "所选模型响应超时，本次未执行任何改动；请稍后重试。", [], runtime_used, model_used
    if loop_res.error and not loop_res.tool_events and not loop_res.answer:
        audit["result"] = "error"
        return None

    rt.commit_pending_feedback()

    # Preserve exact model tool-call order for queried_slots even under parallel read batching
    ordered_slots: list[str] = []
    for ev in loop_res.tool_events:
        if ev.get("tool") == "query_workbench" and not ev.get("blocked"):
            res_ev = ev.get("result") or {}
            if res_ev.get("ok"):
                for s in ((ev.get("args") or {}).get("slots") or ()):
                    sc = str(s).strip()
                    if sc and sc not in ordered_slots:
                        ordered_slots.append(sc)
    if ordered_slots:
        rt.queried_slots = ordered_slots

    if rt.result_obj is not None:
        audit["intent"] = rt.actual_intent or "execute"
        if isinstance(rt.result_obj, secretary_pulse.WorkspaceRequest) and rt.queried_slots:
            audit["workspace_slot"] = "+".join(rt.queried_slots)
        return rt.result_obj, rt.cards, runtime_used, model_used

    blocked_instead = ""
    for ev in reversed(loop_res.tool_events):
        if ev.get("blocked") and isinstance(ev.get("result"), dict):
            inst = str(ev["result"].get("instead") or "").strip().lower()
            if inst in ("clarify", "chat"):
                blocked_instead = inst
                break

    def _retained_offer_cards(*, allow_distant: bool = False) -> list[dict]:
        if (
            offer
            and inspection
            and getattr(inspection, "message", "")
            and (allow_distant or ("origin" not in offer and int(offer.get("_turns_ago") or 0) == 0))
            and not all_att_dicts
            and not references
            and not reference_ids
            and not _material
        ):
            clean_off = {k: v for k, v in offer.items() if not str(k).startswith("_")}
            orig_id = str(clean_off.get("origin") or clean_off.get("source_message") or "")
            eff_off = clean_off
            if line:
                narrowed = [p for p in (clean_off.get("choices") or ()) if isinstance(p, dict) and p.get("id") == line]
                if not narrowed:
                    return []
                eff_off = {
                    **clean_off,
                    "choices": narrowed,
                    **({"presented": narrowed} if "presented" in clean_off else {}),
                }
            return [
                {
                    **eff_off,
                    "origin": orig_id,
                    "source_message": inspection.message,
                    **({"reconfirm_prompted": True} if allow_distant else {}),
                }
            ]
        return []

    if blocked_instead == "clarify":
        audit["intent"] = "clarify"
        return loop_res.answer or rt.clarify_question or "请确认具体操作对象。", _retained_offer_cards(), runtime_used, model_used

    if blocked_instead == "chat" and loop_res.answer:
        audit["intent"] = "chat"
        return loop_res.answer, _retained_offer_cards(), runtime_used, model_used

    if rt.actual_intent == "control" and rt.control_guidance:
        audit["intent"] = "control"
        return rt.control_guidance, rt.cards, runtime_used, model_used

    if rt.cards:
        audit["intent"] = rt.actual_intent or "offer_read"
        reply = loop_res.answer or rt.clarify_question or "请确认目标项目："
        return reply, rt.cards, runtime_used, model_used

    if rt.actual_intent == "workspace" and rt.queried_slots:
        audit["intent"] = "workspace"
        audit["workspace_slot"] = "+".join(rt.queried_slots)
        if not loop_res.answer:
            return secretary_pulse.WorkspaceRequest(tuple(rt.queried_slots), line=rt.target_line), [], runtime_used, model_used
        return loop_res.answer, [], runtime_used, model_used

    audit["intent"] = rt.actual_intent or "chat"
    final_txt = loop_res.answer or rt.clarify_question or "已处理。"
    should_retain = not rt.offer_cancelled and (
        audit["intent"] == "chat" or (audit["intent"] == "clarify" and rt.retain_offer_on_clarify)
    )
    carried = _retained_offer_cards(allow_distant=bool(audit["intent"] == "clarify" and rt.retain_offer_on_clarify)) if should_retain else []
    return final_txt, carried, runtime_used, model_used
