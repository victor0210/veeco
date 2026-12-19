"""Unified, engine-agnostic task session continuity manager for Veeco's scheduler.

Owned centrally by Veeco's scheduler (`store.py` + `agents.py`) and persisted in SQLite `meta`
under `task_session:<tid>` (additive-only, zero schema changes, restart-safe).

Design goals:
1. Eliminate meaningless new sessions across ALL engines/models (Antigravity ACP, Codex
   app-server, Claude CLI, Native Streaming Agent `model:*`, Direct Model, DeepSeek, etc.).
2. Separate `exec` vs `review` lanes so execution resumes seamlessly across mid-stage Q&A,
   preflight auto-decisions, unfinished-followup self-reviews, mid-exec supplements, browser
   takeovers, review reworks, and multi-round follow-ups (`continue_task`) — without ever
   compromising independent review objectivity.
3. Track strict context fingerprints (`runner`, `work_dir`, `exec_mode`, `plan_readonly`),
   context-window headroom, and event/attachment watermarks so resumed turns send compact
   delta prompts instead of re-dumping full history or re-reading old attachments, while
   preserving automatic transparent fallback to a full-prompt fresh session if any engine
   evicts or loses a handle.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .store import now, pack, rows

TASK_SESSION_META_PREFIX = "task_session:"
MAX_STORED_MESSAGES = 44
MAX_STORED_MESSAGE_CHARS = 140_000
MAX_TOOL_MSG_CHARS = 2000
MAX_SINGLE_MSG_CHARS = 12_000
DEFAULT_CONTEXT_HEADROOM_RATIO = 0.85

# Runners whose runtime holds state natively via an external session/thread handle.
NATIVE_HANDLE_RUNNERS = frozenset({"antigravity", "codex", "claude"})


def _session_key(tid: str) -> str:
    return TASK_SESSION_META_PREFIX + str(tid or "").strip()


def _normalize_work_dir(work_dir: str | Path | None) -> str:
    raw = str(work_dir or "").strip()
    if not raw:
        return ""
    try:
        return str(Path(raw).expanduser().resolve())
    except OSError:
        return raw


def _context_headroom_ratio() -> float:
    raw = (os.getenv("APLIOT_SESSION_CONTEXT_RATIO") or "").strip()
    if not raw:
        return DEFAULT_CONTEXT_HEADROOM_RATIO
    try:
        v = float(raw)
        if 0.4 <= v <= 0.98:
            return v
    except ValueError:
        pass
    return DEFAULT_CONTEXT_HEADROOM_RATIO


def is_session_reuse_enabled() -> bool:
    raw = (os.getenv("APLIOT_TASK_SESSION_REUSE") or "1").strip().lower()
    return raw not in ("0", "false", "off", "no")


def load_task_sessions(db, tid: str) -> dict[str, Any]:
    clean = str(tid or "").strip()
    if not clean:
        return {"lanes": {}}
    row = db.execute("SELECT value FROM meta WHERE key=?", (_session_key(clean),)).fetchone()
    if not row or not row["value"]:
        return {"lanes": {}}
    try:
        parsed = json.loads(row["value"])
    except (ValueError, TypeError):
        return {"lanes": {}}
    if not isinstance(parsed, dict):
        return {"lanes": {}}
    lanes = parsed.get("lanes")
    if not isinstance(lanes, dict):
        lanes = {}
    return {"lanes": {str(k): dict(v) for k, v in lanes.items() if isinstance(v, dict)}}


def _save_task_sessions(db, tid: str, data: dict[str, Any]) -> None:
    clean = str(tid or "").strip()
    if not clean:
        return
    lanes = data.get("lanes") if isinstance(data, dict) else None
    if not isinstance(lanes, dict) or not lanes:
        db.execute("DELETE FROM meta WHERE key=?", (_session_key(clean),))
        return
    db.execute(
        "INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
        (_session_key(clean), pack({"lanes": lanes})),
    )


def clear_task_sessions(db, tid: str, *, lane: str = "") -> None:
    """Clear persisted session bindings (and evict actual engine handles from memory)."""
    clean = str(tid or "").strip()
    if not clean:
        return
    existing = load_task_sessions(db, clean)
    lanes_map = existing.get("lanes") if isinstance(existing.get("lanes"), dict) else {}
    evict_bindings: list[dict[str, Any]] = []
    if lane:
        if lane in lanes_map:
            if isinstance(lanes_map.get(lane), dict):
                evict_bindings.append(lanes_map[lane])
            lanes_map.pop(lane, None)
            _save_task_sessions(db, clean, {"lanes": lanes_map})
    else:
        for b in lanes_map.values():
            if isinstance(b, dict):
                evict_bindings.append(b)
        db.execute("DELETE FROM meta WHERE key=?", (_session_key(clean),))
        try:
            from . import claude_client
            claude_client.clear_task_session(clean)
        except Exception:
            pass
    for b in evict_bindings:
        sid = str(b.get("session_id") or "").strip()
        rname = str(b.get("runner") or "").strip()
        if not sid:
            continue
        if rname == "codex":
            try:
                from . import codex_client
                codex_client.clear_task_thread(sid)
            except Exception:
                pass
        elif rname == "antigravity":
            try:
                from . import acp_client
                acp_client.clear_open_session(sid)
            except Exception:
                pass
        elif rname == "claude":
            try:
                from . import claude_client
                claude_client.clear_task_session(clean)
            except Exception:
                pass


def compact_messages_snapshot(messages: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Trim and bound a stateless LLM message transcript so SQLite storage stays compact."""
    if not isinstance(messages, list) or not messages:
        return []
    cleaned: list[dict[str, Any]] = []
    for raw in messages[-MAX_STORED_MESSAGES:]:
        if not isinstance(raw, dict):
            continue
        role = str(raw.get("role") or "").strip().lower()
        if role not in ("user", "assistant", "tool"):
            continue
        item: dict[str, Any] = {"role": role}
        content = raw.get("content")
        if isinstance(content, str):
            limit = MAX_TOOL_MSG_CHARS if role == "tool" else MAX_SINGLE_MSG_CHARS
            if len(content) > limit:
                content = content[:limit] + "\n…（会话历史已裁剪）"
            item["content"] = content
        elif content is None:
            item["content"] = ""
        else:
            s_c = pack(content)
            limit = MAX_TOOL_MSG_CHARS if role == "tool" else MAX_SINGLE_MSG_CHARS
            item["content"] = s_c[:limit]
        if role == "assistant" and isinstance(raw.get("tool_calls"), list) and raw["tool_calls"]:
            item["tool_calls"] = raw["tool_calls"][:16]
        if role == "tool" and raw.get("tool_call_id"):
            item["tool_call_id"] = str(raw["tool_call_id"])[:80]
        cleaned.append(item)

    # Enforce total byte/char budget from oldest messages onward (always keeping at least the last 4)
    total = sum(len(str(m.get("content") or "")) for m in cleaned)
    while len(cleaned) > 4 and total > MAX_STORED_MESSAGE_CHARS:
        dropped = cleaned.pop(0)
        total -= len(str(dropped.get("content") or ""))
    # Ensure we never start a snapshot with an orphaned tool result message
    while cleaned and cleaned[0].get("role") == "tool":
        cleaned.pop(0)
    return cleaned


def _detect_resume_reason(
    db,
    tid: str,
    *,
    lane: str = "exec",
    since_event_id: int,
    current_round: int,
    last_round: int,
    current_stage: int,
    last_stage: int,
) -> str:
    if since_event_id > 0:
        recent = rows(
            db,
            "SELECT kind, body FROM events WHERE task=? AND id>? ORDER BY id DESC LIMIT 20",
            (tid, int(since_event_id)),
        )
    else:
        recent = []
    kinds = [str(r.get("kind") or "") for r in recent]
    if "agent_answer" in kinds:
        return "question_answer"
    has_active_steer = False
    if "material" in kinds:
        try:
            from . import task_queue
            steer_fb = task_queue.get_steer_feedback(db, tid)
            has_active_steer = bool(
                isinstance(steer_fb, dict)
                and str(steer_fb.get("state") or "") in ("restarting", "injected", "appended")
            )
        except Exception:
            has_active_steer = False
    if has_active_steer:
        return "mid_exec"
    if lane == "review":
        if "rejected" in kinds or current_round > last_round:
            return "review_recheck"
        return "review_recheck"
    if "rejected" in kinds:
        return "review_rework"
    if "preflight_decision" in kinds:
        for r in recent:
            if r.get("kind") == "preflight_decision":
                try:
                    parsed = json.loads(r.get("body") or "{}")
                    if isinstance(parsed, dict) and parsed.get("kind") == "track_auto_review":
                        return "auto_review"
                except (ValueError, TypeError):
                    pass
        return "preflight_auto"
    if "takeover" in kinds:
        return "takeover_resume"
    if current_round > last_round:
        return "followup_round"
    for r in recent:
        if r.get("kind") == "material":
            b = str(r.get("body") or "")
            if b.startswith(("研发中段追加要求", "运行中追加指令")):
                return "mid_exec"
    if current_stage != last_stage:
        return "stage_continue"
    return "resume"


def resolve_session_plan(
    db,
    tid: str,
    *,
    runner: str,
    flow: str,
    is_review: bool,
    exec_mode: str,
    plan_readonly: bool,
    work_dir: str = "",
    current_round: int = 1,
    current_stage: int = 0,
    current_phase: str = "",
    current_att_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Decide at scheduler claim-time whether this turn should reuse an existing task session.

    Returns a session plan dict attached to `job["session_plan"]`:
      - lane: "review" | "exec"
      - can_resume: bool (True if a valid matching session binding exists)
      - session_id: native engine handle (ACP sessionId / Codex threadId / Claude session_id)
      - messages_snapshot: persisted message list for stateless HTTP engines
      - resume_reason: why we are resuming ("question_answer", "followup_round", "review_rework", ...)
      - delta_materials: only material events created after `last_event_id`
      - delta_att_ids: only attachment IDs not previously delivered into this session
      - claim_event_id: current max event id watermark to record on turn completion
    """
    clean_tid = str(tid or "").strip()
    clean_runner = str(runner or "").strip()
    clean_mode = str(exec_mode or "full").strip().lower()
    norm_wd = _normalize_work_dir(work_dir)
    lane = "review" if is_review else "exec"
    cur_att_list = [str(x or "").strip() for x in (current_att_ids or []) if str(x or "").strip()]

    max_ev_row = db.execute("SELECT COALESCE(MAX(id), 0) AS mid FROM events WHERE task=?", (clean_tid,)).fetchone()
    claim_event_id = int(max_ev_row["mid"] or 0) if max_ev_row else 0

    base_plan: dict[str, Any] = {
        "lane": lane,
        "can_resume": False,
        "reason_not_resumed": "",
        "session_id": "",
        "messages_snapshot": [],
        "resume_reason": "fresh",
        "turn_count": 0,
        "last_event_id": 0,
        "claim_event_id": claim_event_id,
        "last_round": 0,
        "last_stage": -1,
        "last_phase": "",
        "sent_att_ids": [],
        "delta_materials": [],
        "delta_att_ids": list(cur_att_list),
        "runner": clean_runner,
        "work_dir": norm_wd,
        "exec_mode": clean_mode,
        "plan_readonly": bool(plan_readonly),
    }

    if not is_session_reuse_enabled():
        base_plan["reason_not_resumed"] = "disabled"
        return base_plan
    if not clean_tid or not clean_runner or clean_runner == "local" or flow == "archive":
        base_plan["reason_not_resumed"] = "ineligible_runner_or_flow"
        return base_plan

    data = load_task_sessions(db, clean_tid)
    binding = data["lanes"].get(lane)
    if not isinstance(binding, dict):
        base_plan["reason_not_resumed"] = "no_prior_session"
        return base_plan

    sid = str(binding.get("session_id") or "").strip()
    msgs = binding.get("messages") if isinstance(binding.get("messages"), list) else []
    if not sid and not msgs:
        base_plan["reason_not_resumed"] = "empty_session_handle"
        return base_plan

    if str(binding.get("runner") or "").strip() != clean_runner:
        base_plan["reason_not_resumed"] = "runner_changed"
        return base_plan
    if str(binding.get("exec_mode") or "").strip().lower() != clean_mode:
        base_plan["reason_not_resumed"] = "exec_mode_changed"
        return base_plan
    if bool(binding.get("plan_readonly")) != bool(plan_readonly):
        base_plan["reason_not_resumed"] = "plan_mode_changed"
        return base_plan

    bound_wd = _normalize_work_dir(binding.get("work_dir"))
    if bound_wd and norm_wd and bound_wd != norm_wd:
        base_plan["reason_not_resumed"] = "work_dir_changed"
        return base_plan

    last_eid = int(binding.get("last_event_id") or 0)
    # Check if user manually compacted session after the binding's watermark
    compact_row = db.execute(
        "SELECT MAX(id) AS cid FROM events WHERE task=? AND kind='compact'",
        (clean_tid,),
    ).fetchone()
    compact_eid = int(compact_row["cid"] or 0) if compact_row and compact_row["cid"] else 0
    if compact_eid > last_eid:
        base_plan["reason_not_resumed"] = "compacted"
        return base_plan

    # Context window headroom guard: start fresh when context occupancy exceeds threshold
    last_ctx_tok = int(binding.get("last_context_tokens") or 0)
    last_ctx_win = int(binding.get("last_context_window") or 0)
    if last_ctx_win > 0 and last_ctx_tok > 0 and (last_ctx_tok / last_ctx_win) >= _context_headroom_ratio():
        from . import semantic_compaction
        pre_sum = semantic_compaction.consume_precompact(db, clean_tid, lane)
        if not pre_sum and msgs:
            pre_sum = semantic_compaction.build_deterministic_summary(messages=msgs)
        base_plan["reason_not_resumed"] = "context_near_limit"
        if pre_sum:
            base_plan["precompact_summary"] = pre_sum
        return base_plan

    last_round = int(binding.get("last_round") or 1)
    last_stage = int(binding.get("last_stage") if binding.get("last_stage") is not None else -1)
    last_phase = str(binding.get("last_phase") or "")
    sent_atts = [str(x or "").strip() for x in (binding.get("sent_att_ids") or []) if str(x or "").strip()]
    sent_set = set(sent_atts)

    # Gather strictly incremental material events created after last_eid
    delta_mat_rows = rows(
        db,
        "SELECT body FROM events WHERE task=? AND kind='material' AND id>? ORDER BY id ASC LIMIT 20",
        (clean_tid, last_eid),
    )
    delta_materials = [{"body": str(r["body"])} for r in delta_mat_rows if str(r.get("body") or "").strip()]
    delta_att_ids = [aid for aid in cur_att_list if aid not in sent_set]

    resume_reason = _detect_resume_reason(
        db,
        clean_tid,
        lane=lane,
        since_event_id=last_eid,
        current_round=current_round,
        last_round=last_round,
        current_stage=current_stage,
        last_stage=last_stage,
    )

    return {
        "lane": lane,
        "can_resume": True,
        "reason_not_resumed": "",
        "session_id": sid,
        "messages_snapshot": msgs,
        "resume_reason": resume_reason,
        "turn_count": int(binding.get("turn_count") or 1),
        "last_event_id": last_eid,
        "claim_event_id": claim_event_id,
        "last_round": last_round,
        "last_stage": last_stage,
        "last_phase": last_phase,
        "sent_att_ids": sent_atts,
        "delta_materials": delta_materials,
        "delta_att_ids": delta_att_ids,
        "runner": clean_runner,
        "work_dir": norm_wd or bound_wd,
        "exec_mode": clean_mode,
        "plan_readonly": bool(plan_readonly),
    }


def record_session_turn(
    db,
    tid: str,
    *,
    lane: str,
    runner: str,
    exec_mode: str,
    plan_readonly: bool,
    work_dir: str = "",
    session_id: str = "",
    model: str = "",
    round_no: int = 1,
    stage: int = 0,
    phase: str = "",
    watermark_event_id: int = 0,
    sent_att_ids: list[str] | None = None,
    usage: dict[str, Any] | None = None,
    messages_snapshot: list[dict[str, Any]] | None = None,
    resumed: bool = False,
) -> dict[str, Any] | None:
    """Persist or update the task's session binding after a turn succeeds (including Q&A pause)."""
    clean_tid = str(tid or "").strip()
    clean_runner = str(runner or "").strip()
    clean_sid = str(session_id or "").strip()
    clean_msgs = compact_messages_snapshot(messages_snapshot)
    if not clean_tid or not clean_runner or (not clean_sid and not clean_msgs):
        return None
    if not is_session_reuse_enabled():
        return None

    clean_lane = "review" if lane == "review" else "exec"
    data = load_task_sessions(db, clean_tid)
    prev = data["lanes"].get(clean_lane) if isinstance(data["lanes"].get(clean_lane), dict) else {}

    # Preserve already-sent attachments when continuing the same session
    prev_atts = prev.get("sent_att_ids") if (resumed and isinstance(prev.get("sent_att_ids"), list)) else []
    merged_atts: list[str] = []
    seen_a: set[str] = set()
    for a in list(prev_atts) + list(sent_att_ids or []):
        sa = str(a or "").strip()
        if sa and sa not in seen_a:
            seen_a.add(sa)
            merged_atts.append(sa)

    eff_watermark = int(watermark_event_id or 0)
    if eff_watermark <= 0:
        max_ev_row = db.execute("SELECT COALESCE(MAX(id), 0) AS mid FROM events WHERE task=?", (clean_tid,)).fetchone()
        eff_watermark = int(max_ev_row["mid"] or 0) if max_ev_row else 0

    ctx_tok = 0
    ctx_win = 0
    if isinstance(usage, dict):
        ctx_tok = max(0, int(usage.get("context_tokens") or 0))
        ctx_win = max(0, int(usage.get("context_window") or 0))

    stamp = now()
    prev_turns = int(prev.get("turn_count") or 0) if resumed else 0
    entry: dict[str, Any] = {
        "session_id": clean_sid,
        "runner": clean_runner,
        "work_dir": _normalize_work_dir(work_dir),
        "exec_mode": str(exec_mode or "full").strip().lower(),
        "plan_readonly": bool(plan_readonly),
        "model": str(model or "").strip(),
        "last_event_id": eff_watermark,
        "last_round": max(1, int(round_no or 1)),
        "last_stage": int(stage or 0),
        "last_phase": str(phase or "")[:60],
        "sent_att_ids": merged_atts[-48:],
        "turn_count": prev_turns + 1,
        "last_context_tokens": ctx_tok,
        "last_context_window": ctx_win,
        "created_at": int(prev.get("created_at") or stamp) if resumed else stamp,
        "updated_at": stamp,
    }
    if clean_msgs:
        entry["messages"] = clean_msgs

    data["lanes"][clean_lane] = entry
    _save_task_sessions(db, clean_tid, data)
    # Pre-generate 5-section deterministic compaction checkpoint once context occupancy crosses 70%.
    if ctx_win > 0 and ctx_tok > 0 and clean_msgs:
        ratio = ctx_tok / float(ctx_win)
        from . import semantic_compaction
        if ratio >= semantic_compaction.PRECOMPACT_TRIGGER_RATIO:
            try:
                summary = semantic_compaction.build_deterministic_summary(messages=clean_msgs)
                semantic_compaction.save_precompact(db, clean_tid, clean_lane, summary, msg_count=len(clean_msgs))
            except Exception:
                pass
    return entry
