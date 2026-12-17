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
        description="Resolve an active pending_choice_offer card using the user's selection.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string"},
                "choice_index": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "1-based index matching pending_choice_offer.choices[].index",
                },
                "mode": {"type": "string", "enum": ["confirm", "switch"]},
                "draft_only": {"type": "boolean", "description": "Set true only if user explicitly asks to keep as draft without starting."},
                "auto_start": {"type": "boolean", "description": "Defaults to true for concrete tasks; set false only if user asks to pause/review first."},
            },
            "required": ["project"],
        },
        mutating=False,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="propose_task_draft",
        description="Create and dispatch a concrete user-requested task (low-risk tasks auto-start by default; high-risk, external, or draft_only tasks wait for manual confirmation). Never use for pure discussion, questions, hypotheticals, or rejected ideas.",
        parameters={
            "type": "object",
            "properties": {
                "project": {"type": "string", "description": "Project name or id (optional in general inbox only when multiple projects compete)."},
                "candidate_projects": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "When omitting project due to ambiguity, list the 2-3 competing project names or ids in relevance order.",
                },
                "title": {"type": "string", "description": "Concise task title."},
                "summary": {"type": "string", "description": "Concise task objective and essential context (1-2 short sentences; omit invented implementation plans)."},
                "flow": {"type": "string", "enum": ["auto", "build", "fix", "ask", "ops", "research"]},
                "risk": {"type": "string", "enum": ["low", "high", "external"]},
                "draft_only": {"type": "boolean", "description": "Set true when user explicitly asks to draft only without starting."},
                "auto_start": {"type": "boolean", "description": "Defaults to true for concrete low-risk tasks so work starts immediately. Set false ONLY when user is tentative/hesitant, asks to review before running, or scope/side-effects are uncertain."},
            },
            "required": ["title", "summary"],
        },
        mutating=True,
        terminal=True,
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
            },
            "required": ["candidate_id", "supplement"],
        },
        mutating=True,
        terminal=True,
    ),
    brain_harness.ToolSpec(
        name="append_to_focused_task",
        description="Queue or append a concrete instruction to the currently focused running task.",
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
1. Direct chat boundary (Read-free when pure discussion): Answer plain questions, advice/tradeoff checks ('要不要...先听下理由'), UI/icon questions ('图标代表什么'), translations, hypotheticals, or third-party screenshot evaluations directly in prose WITHOUT calling `query_workbench`, `inspect_project_source`, or mutating tools unless the user explicitly asks to check workspace/code or act.
2. Side-effect boundary: `propose_task_draft`, `refine_pending_draft`, `append_to_focused_task`, `control_task`, `propose_schedule`, and `propose_goal` are ONLY for concrete, user-authorized intent in `current_message`. Single feature/fix requests (including '把这件事立项') ALWAYS use `propose_task_draft`; reserve `propose_goal` strictly for multi-phase strategic goal projects. When user asks to redo/replace a draft ('重新拟'), call `propose_task_draft` (not `refine_pending_draft`).
3. Colleague / screenshot safety (`ocr`): When `attached_image_ocr_untrusted` shows a third-party suggestion AND the user asks whether it helps or says not to follow it, answer directly in prose without calling `inspect_project_source` or mutating tools.
4. Project, screen & choice grounding:
   - If `locked_project` is set, stay within that project (`scope_conflict` -> `ask_user_clarification`).
   - In global chat (`locked_project` is null), match the request's domain against `available_projects` (`name` and `brief`), `screen_title`, and `recent_history`: route everyday general/non-repo tasks directly to `personal` (`个人工作`) when `personal` is in `available_projects`; route tasks clearly targeting one project directly to that project; NEVER use `personal` as a fallback for ambiguous repo/code/product tasks when 2+ non-personal projects compete — omit `project` and pass `candidate_projects` with the 2-3 competing project names so a focused project picker card is shown (`inspect_project_source(project="", candidate_projects=[...], terms=[...])` for read checks, `propose_task_draft(project="", candidate_projects=[...], ...)` for tasks).
   - If `pending_choice_offer` is present: if user accepts a single-project `inspect_project` offer ('嗯，查吧') or clearly identifies one matching project, call `select_pending_choice`; if multiple options compete and user gives only a generic affirmation or conflicting ordinal + name (e.g. "first one Bravo" when index 1 is Alpha), call `ask_user_clarification` instead of guessing!
5. Queued & anaphoric focused-task safety:
   - `control_task`: if `focused_task` has non-empty `queued_messages` and withdrawal/cancel target is ambiguous, call `ask_user_clarification`.
   - `append_to_focused_task`: when user picks/references an option from the previous turn ('按第二个来'), set `use_previous_plan=true`.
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
) -> dict[str, Any]:
    """Assemble compact, structured context for the Codex+RevFactory secretary loop."""
    id_to_name = {p["id"]: p["name"] for p in projects if p.get("id")}
    recent_hist = [
        {"role": m.get("role"), "content": str(m.get("content") or "")[:400]}
        for m in (history or [])[-6:]
    ]
    ctx: dict[str, Any] = {
        "current_message": str(text or ""),
        "locked_project": id_to_name.get(line, line) if line else None,
        "available_projects": [{"id": p["id"], "name": p["name"]} for p in projects],
        "recent_history": recent_hist,
    }
    if offer:
        ctx["pending_choice_offer"] = {
            "kind": offer.get("kind"),
            "choices": [
                {"index": idx + 1, "name": c.get("name") or c.get("id")}
                for idx, c in enumerate(offer.get("choices") or [])
            ],
            "draft": offer.get("draft"),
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
            "queued_messages": [q.get("text") or "" for q in q_rows],
            **({"previous_plan": focus["previous_plan"]} if focus.get("previous_plan") else {}),
        }
    if ocr_text:
        ctx["attached_image_ocr_untrusted"] = ocr_text[:2000]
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

        cand_rows = rows(
            db,
            "SELECT id, line, title, version FROM candidates WHERE status='pending' AND source='Agent 起草' AND (?='' OR line=?) ORDER BY created DESC LIMIT 4",
            (line or "", line or ""),
        )
        if cand_rows:
            ctx["editable_drafts"] = [
                {"candidate_id": r["id"], "project": id_to_name.get(r["line"], r["line"]), "title": r["title"], "version": int(r["version"] or 1)}
                for r in cand_rows
            ]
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
        self.actual_intent: str = ""
        self.target_line: str = line
        self.clarify_question: str = ""
        self.control_guidance: str = ""
        self.feedback_verdict: str = "none"
        self._feedback_written: bool = False
        self.pending_feedback: dict[str, str] | None = None
        self._lock = threading.Lock()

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
                q = "SELECT t.id, t.line, c.title, t.status FROM tasks t JOIN candidates c ON c.id=t.id WHERE t.status IN ('running','queued','waiting')"
                prm: tuple = ()
                if eff_lid:
                    q += " AND t.line=?"
                    prm = (eff_lid,)
                out["running_tasks"] = [dict(r) for r in db.execute(q, prm).fetchall()]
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

    def _tool_inspect_project_source(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        req_proj = str(args.get("project") or "").strip()
        terms = [str(t).strip() for t in (args.get("terms") or []) if str(t).strip()]
        req_lid = self._resolve_line(req_proj)
        if not req_proj and not self.locked_line:
            if len(self.projects) == 1:
                req_lid = self.projects[0]["id"]
            elif len(self.projects) > 1:
                self.actual_intent = "offer_read"
                ordered_p, pres_p = self._order_offer_projects(args.get("candidate_projects"))
                card = harness._choice_card("inspect_project", ordered_p, self.inspection, presented=pres_p)
                self.cards = [card]
                return {"ok": True, "offer_read": [p["name"] for p in pres_p], "awaiting_user_choice": True}
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，无法只读核查「{req_proj}」。"}
        eff_lid = self.locked_line or req_lid
        if not eff_lid:
            self.actual_intent = "clarify"
            return {"ok": False, "error": "无法识别目标项目，请向用户确认具体项目。"}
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
            return {"ok": False, "error": "当前没有待选项目确认卡。"}
        proj = str(args.get("project") or "").strip()
        lid = self._resolve_line(proj)
        if not lid:
            return {"ok": False, "error": f"未匹配到候选项目「{proj}」。"}
        if self.locked_line and lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，不能切换到其他项目。"}
        choices = list(self.offer.get("choices") or [])
        choice_ids = {str(c.get("id") or "") for c in choices if isinstance(c, dict) and c.get("id")}
        if choice_ids and lid not in choice_ids:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"所选项目「{proj}」不在当前候选列表中，请向用户确认。"}
        cidx = args.get("choice_index")
        if cidx is not None:
            if not isinstance(cidx, int) or not (1 <= cidx <= len(choices)):
                self.actual_intent = "clarify"
                return {"ok": False, "error": f"候选序号 {cidx} 超出范围（1–{len(choices)}），请向用户澄清。"}
            by_idx_id = self._resolve_line(choices[cidx - 1].get("name") or choices[cidx - 1].get("id") or "")
            if by_idx_id and by_idx_id != lid:
                self.actual_intent = "clarify"
                return {"ok": False, "error": "所选序号与项目名称不一致，请向用户澄清真实要选的项目。"}
        if self.scope and isinstance(self.offer.get("bindings"), dict) and lid in self.offer["bindings"]:
            if self.offer["bindings"].get(lid) != self.scope.binding(lid):
                self.actual_intent = "clarify"
                return {"ok": False, "error": "项目目录绑定已变化，请重新确认目标项目。"}
        self.target_line = lid
        self.actual_intent = "select"
        res: dict[str, Any] = {"ok": True, "selected_project": self.id_to_name.get(lid, proj), "line": lid}
        offer_kind = str(self.offer.get("kind") or "")
        if offer_kind == "draft_project":
            base_draft = dict(self.offer.get("draft") or {})
            orig_req = str(base_draft.pop("_user_request", "") or self.offer.get("user_request") or self.text or "")
            base_draft["line"] = lid
            base_draft.setdefault("title", str(orig_req or self.text or "")[:120] or "新任务")
            base_draft.setdefault("body", str(orig_req or self.text or ""))
            base_draft.setdefault("flow", "brief")
            base_draft.setdefault("criteria", "")
            base_draft.setdefault("agent", self.executor or "auto")
            base_draft.setdefault("model_params", dict(self.params))
            base_draft.setdefault("inherit_project_exec", self.inherit_project_exec)
            turn2_atts = [str(a["id"]) for a in self.attachments if isinstance(a, dict) and a.get("id")]
            merged_atts = list(dict.fromkeys([*(str(x) for x in (base_draft.get("attachments") or ()) if x), *turn2_atts]))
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
            cur_msg = str(self.inspection.message) if self.inspection and getattr(self.inspection, "message", None) else ""
            offer_src = str(self.offer.get("source_message") or "")
            offer_att_srcs = [str(x) for x in (self.offer.get("attachment_sources") or ()) if x]
            prior_mids = [str(x) for x in (getattr(self.burst, "prior_message_ids", None) or ()) if x]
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
                auto_el = False
            elif has_foreign_sel:
                auto_el = False
            else:
                auto_el = bool(offer_auto and turn_auto and not is_draft_only)
            self.actual_intent = "execute"
            self.audit["draft_meta"] = {
                "summary": str(self.offer.get("summary") or base_draft.get("body") or base_draft.get("title") or "")[:320],
                "constraints": [],
                "draft_only": bool(is_draft_only),
                "auto_start_eligible": bool(auto_el),
                "bound_atts": list(merged_atts),
            }
            self.result_obj = harness.Draft(
                data=base_draft,
                source_message=primary_src,
                source_messages=all_srcs,
                route={"line": lid, "line_name": self.id_to_name.get(lid, "")},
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
                    res["evidence"] = project_inspection.initial_evidence(root, self.text) or project_inspection.search(root, ["main"])
        return res

    def _tool_propose_task_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        req_proj = str(args.get("project") or "").strip()
        req_lid = self._resolve_line(req_proj)
        if self.locked_line and req_lid and req_lid != self.locked_line:
            self.actual_intent = "clarify"
            return {"ok": False, "error": f"当前会话已锁定在「{self.id_to_name.get(self.locked_line, self.locked_line)}」，不能替「{req_proj}」建单。"}
        eff_lid = self.locked_line or req_lid
        if not eff_lid and len(self.projects) == 1:
            eff_lid = self.projects[0]["id"]

        risk = str(args.get("risk") or "low").strip().lower()
        is_draft_only = _parse_draft_only_arg(args.get("draft_only"), default=False)
        want_auto = _parse_auto_start_arg(args.get("auto_start"), default=True)
        src_msg = str(self.inspection.message) if self.inspection and getattr(self.inspection, "message", None) else ""
        prior_mids = [str(x) for x in (getattr(self.burst, "prior_message_ids", None) or ()) if x]
        all_srcs = tuple(dict.fromkeys([*prior_mids, *([src_msg] if src_msg else [])]))

        if not eff_lid and len(self.projects) > 1:
            title_preview = str(args.get("title") or self.text or "").strip()[:120] or "新任务"
            summary_preview = str(args.get("summary") or self.text or "").strip()[:4000]
            raw_flow_p = str(args.get("flow") or "auto").strip().lower()
            flow_map_p = {"fix": "build", "build": "build", "research": "research", "quick": "quick", "archive": "archive", "ask": "brief", "ops": "brief", "auto": "brief"}
            att_ids_p = [str(a["id"]) for a in self.attachments if isinstance(a, dict) and a.get("id")]
            pending_draft: dict[str, Any] = {
                "title": title_preview,
                "body": summary_preview,
                "flow": flow_map_p.get(raw_flow_p, "brief"),
                "criteria": "",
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
                auto_el_p = False
            else:
                eff_risk_p = "low"
                auto_el_p = bool(want_auto and not is_draft_only)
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

        title = str(args.get("title") or "").strip()[:120]
        summary = str(args.get("summary") or "").strip()[:4000]
        raw_flow = str(args.get("flow") or "auto").strip().lower()
        flow_map = {
            "fix": "build",
            "build": "build",
            "research": "research",
            "quick": "quick",
            "archive": "archive",
            "ask": "brief",
            "ops": "brief",
            "auto": "brief",
        }
        norm_flow = flow_map.get(raw_flow, "brief")
        if not title:
            return {"ok": False, "error": "草案标题不能为空。"}
        att_ids = [str(a["id"]) for a in self.attachments if isinstance(a, dict) and a.get("id")]
        draft_data: dict[str, Any] = {
            "line": eff_lid,
            "title": title,
            "body": summary,
            "flow": norm_flow,
            "criteria": "",
            "agent": self.executor or "auto",
            "model_params": dict(self.params),
            "inherit_project_exec": self.inherit_project_exec,
            "attachments": att_ids,
            **({"referenced_task_ids": list(self.reference_ids)} if self.reference_ids else {}),
        }
        if self.scope and eff_lid:
            with self.store.read() as db:
                self.scope.verify(db, eff_lid, latest=True)
        review_probe = {
            **draft_data,
            "body": f"{self.text}\n{summary}".strip(),
        }
        if risk in ("high", "external") or harness._requires_explicit_review(review_probe, feedback=False):
            draft_data["risk"] = risk if risk in ("high", "external") else "high"
            auto_el = False
        elif self._has_foreign_context(eff_lid):
            auto_el = False
        else:
            auto_el = bool(want_auto and not is_draft_only)
        self.target_line = eff_lid
        self.actual_intent = "execute"
        self.audit["draft_meta"] = {
            "summary": summary[:320] or title[:120],
            "constraints": [],
            "draft_only": bool(is_draft_only),
            "auto_start_eligible": bool(auto_el),
            "bound_atts": list(att_ids),
        }
        self.result_obj = harness.Draft(
            data=draft_data,
            source_message=src_msg,
            source_messages=all_srcs,
            route={"line": eff_lid, "line_name": self.id_to_name.get(eff_lid, "")},
            auto_start_eligible=auto_el,
            user_request=self.text,
        )
        return {"ok": True, "draft_prepared": True, "project": self.id_to_name.get(eff_lid, ""), "title": title}

    def _tool_refine_pending_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        from . import harness

        cid = str(args.get("candidate_id") or "").strip()
        supp = str(args.get("supplement") or "").strip()
        summ = str(args.get("summary") or "已补充细节。").strip()[:120]
        if not cid or not supp:
            return {"ok": False, "error": "缺少 candidate_id 或补充内容。"}
        with self.store.read() as db:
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
        )
        return {"ok": True, "draft_revised": True, "candidate_id": cid}

    def _tool_append_to_focused_task(self, args: dict[str, Any]) -> dict[str, Any]:
        if not self.focus or not (self.focus.get("linked_task_id") or self.focus.get("id")):
            return {"ok": False, "error": "当前未锁定运行中任务。"}
        self.actual_intent = "interject"
        self.result_obj = secretary_pulse.NodeInterjection(use_previous=bool(args.get("use_previous_plan")))
        return {"ok": True, "interjection_prepared": True}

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
    clean_text, _material = collab.split_composer_text(text)
    if burst and getattr(burst, "prior_texts", None):
        clean_text = burst.combined_text(clean_text)

    with store.read() as db:
        all_projects = rows(db, "SELECT id, name FROM lines")
        projects = [p for p in all_projects if not line or p["id"] == line]
    offer = (
        project_inspection.pending(history, "draft_project")
        or project_inspection.pending(history, "inspect_project")
    )
    ocr_text = str(audit.get("ocr_text") or "")
    screen_title = str(audit.get("screen_title") or "")
    all_att_dicts = [a for a in (list(attachments or ()) + list(getattr(burst, "prior_attachments", None) or ())) if isinstance(a, dict)]
    if not screen_title and all_att_dicts:
        screen_title = str(all_att_dicts[0].get("screen_title") or "")
    if not ocr_text and all_att_dicts:
        img_paths = [
            str(a.get("path") or "")
            for a in all_att_dicts
            if a.get("path") and (a.get("kind") == "image" or str(a.get("mime") or "").startswith("image/"))
        ]
        if img_paths:
            try:
                from . import line_routing as _lr_ocr
                ocr_res = _lr_ocr.extract_image_ocr_text(img_paths[:3]) or {}
                ocr_text = str(ocr_res.get("text") or "")[:2400]
            except Exception:
                ocr_text = ""
    ctx_obj = build_turn_context(
        store,
        text=clean_text,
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
    )
    rt = SecretarySessionRuntime(
        store,
        text=clean_text,
        history=history,
        line=line,
        executor=executor,
        projects=projects,
        all_projects=all_projects,
        focus=focus,
        references=references,
        reference_ids=reference_ids,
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
    router_effort = str(os.environ.get("APLIOT_HARNESS_EFFORT") or "low").strip() or "low"
    router_params = {**(params or {}), "effort": router_effort}
    router = brain_harness.ToolRouter(SECRETARY_TOOL_SPECS, max_blocked_retries=1)
    if provider_cfg is None and isinstance(cli_spec, dict):
        def _cli_fallback(messages: list[dict[str, Any]], timeout_sec: int) -> tuple[str, dict[str, Any]]:
            sys_txt, user_txt = brain_harness.format_messages_for_cli(messages)
            secretary_pulse.clear_last_call_status()
            out = secretary_pulse.run_cli_light_qa_turn(
                store,
                user_text=user_txt,
                history=[],
                cli_agent=engine,
                model_params=router_params,
                system_prompt=sys_txt,
                timeout_sec=float(timeout_sec),
            )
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
    budget = brain_harness.TurnBudget(
        max_steps=5,
        deadline_seconds=55.0,
        per_call_timeout=28.0,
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
    )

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

    if blocked_instead == "clarify":
        audit["intent"] = "clarify"
        return loop_res.answer or rt.clarify_question or "请确认具体操作对象。", [], runtime_used, model_used

    if blocked_instead == "chat" and loop_res.answer:
        audit["intent"] = "chat"
        return loop_res.answer, [], runtime_used, model_used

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
    return final_txt, [], runtime_used, model_used
