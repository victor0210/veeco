"""Lossless cross-engine handoff packet & context window meter (org-line isolated)."""
from __future__ import annotations

import json
import math

from . import artifacts, providers
from .store import rows

# Default context windows for well-known model families when neither user config
# nor runtime telemetry reports an explicit context window size.
_MODEL_CONTEXT_WINDOWS: tuple[tuple[str, int], ...] = (
    ("gemini-4", 1_000_000),
    ("gemini-3", 1_000_000),
    ("gemini-2.5", 1_000_000),
    ("gemini-2.0", 1_000_000),
    ("gemini-1.5", 1_000_000),
    ("gemini", 1_000_000),
    ("gpt-4.1", 1_000_000),
    ("gpt-6", 400_000),
    ("gpt-5", 400_000),
    ("o4-mini", 200_000),
    ("o3", 200_000),
    ("o1", 200_000),
    ("gpt-4o", 128_000),
    ("claude-opus-4", 200_000),
    ("claude-sonnet-4", 200_000),
    ("claude-haiku", 200_000),
    ("claude-3", 200_000),
    ("claude", 200_000),
    ("deepseek", 128_000),
    ("grok-4", 256_000),
    ("grok-3", 131_072),
    ("grok", 131_072),
    ("qwen-long", 1_000_000),
    ("qwen-turbo", 1_000_000),
    ("qwen", 128_000),
)


def _model_default_context_window(model: str) -> int:
    m = str(model or "").strip().lower()
    if not m:
        return 0
    for prefix, limit in _MODEL_CONTEXT_WINDOWS:
        if prefix in m:
            return limit
    return 0


def _resolve_model_for_engine(db, agent: str, model_params: dict | None = None, *, observed_model: str = "") -> str:
    params = model_params if isinstance(model_params, dict) else {}
    m = str(params.get("model") or "").strip()
    if m:
        return m
    obs = str(observed_model or "").strip()
    if obs:
        return obs
    aid = str(agent or "").strip()
    if aid in ("codex", "claude", "antigravity", "gemini") or aid.startswith("cli:"):
        return str(providers.cli_agent_params(aid, db=db).get("model") or "").strip()
    if aid.startswith("model:"):
        pid = aid.split(":", 1)[1].split(":", 1)[0]
        ent = providers.resolve_active_provider(db, None, pid) or {}
        if not ent:
            ent = (providers._load_config(db).get("providers") or {}).get(pid) or {}
        return str(ent.get("model") or "").strip()
    return ""


def _engine_context_limit(
    db,
    agent: str,
    model_params: dict | None = None,
    *,
    observed_model: str = "",
    reported_window: int = 0,
) -> int:
    params = model_params if isinstance(model_params, dict) else {}
    cw_toks = providers.context_window_to_tokens(params.get("context_window"))
    if cw_toks > 0:
        return cw_toks
    rep_w = max(0, int(reported_window or 0))
    if rep_w >= 4096:
        return rep_w
    aid = str(agent or "").strip()
    if aid in ("codex", "claude", "antigravity", "gemini") or aid.startswith("cli:"):
        cli_cw = providers.cli_agent_params(aid, db=db).get("context_window") or ""
        cli_toks = providers.context_window_to_tokens(cli_cw)
        if cli_toks > 0:
            return cli_toks
    elif aid.startswith("model:"):
        pid = aid.split(":", 1)[1].split(":", 1)[0]
        ent = providers.resolve_active_provider(db, None, pid) or {}
        if not ent:
            ent = (providers._load_config(db).get("providers") or {}).get(pid) or {}
        p_toks = providers.context_window_to_tokens(ent.get("context_window"))
        if p_toks > 0:
            return p_toks
    eff_model = _resolve_model_for_engine(db, aid, params, observed_model=observed_model)
    model_toks = _model_default_context_window(eff_model)
    if model_toks > 0:
        return model_toks
    if aid in ("antigravity", "gemini"):
        return 1_000_000
    if aid in ("codex", "claude") or aid.startswith("cli:"):
        return 200_000
    return 128_000


def _approx_tokens(text: str) -> int:
    s = str(text or "")
    if not s:
        return 0
    # CJK-aware mixed estimate: CJK/full-width chars ~0.68 tok/char, ASCII/Latin ~0.26 tok/char
    cjk_chars = sum(1 for ch in s if ord(ch) >= 0x2E80)
    other_chars = len(s) - cjk_chars
    return max(1, math.ceil(cjk_chars * 0.68 + other_chars * 0.26))


def _approx_tokens_from_char_count(char_count: int) -> int:
    n = max(0, int(char_count or 0))
    if n <= 0:
        return 0
    # Empirical mixed Chinese + JSON/code prompt density (~2.15 chars/token)
    return max(1, math.ceil(n / 2.15))


def build_handoff_context(
    db,
    tid: str,
    *,
    target_agent: str,
    turns: list[dict] | None = None,
    store_root=None,
    prior_qa: dict | None = None,
) -> dict | None:
    """Build an org-line-isolated structured handoff snapshot when switching engines."""
    prev_steps = rows(
        db,
        "SELECT stage, agent, output, created FROM steps WHERE task=? ORDER BY stage DESC LIMIT 3",
        (tid,),
    )
    prev_engine = ""
    if prev_steps:
        prev_engine = str(prev_steps[0].get("agent") or "").strip()
    elif isinstance(prior_qa, dict) and str(prior_qa.get("asked_by") or "").strip():
        prev_engine = str(prior_qa.get("asked_by") or "").strip()
    elif turns:
        for tr in reversed(turns):
            if tr.get("role") == "assistant" and tr.get("agent"):
                prev_engine = str(tr["agent"]).strip()
                break

    target_clean = str(target_agent or "").strip()
    if not prev_engine or not target_clean or prev_engine == target_clean:
        return None

    card_row = db.execute("SELECT value FROM meta WHERE key=?", ("collab:card:" + tid,)).fetchone()
    collab_summary = ""
    touched_files: list[str] = []
    if card_row and card_row["value"]:
        try:
            import json
            cobj = json.loads(card_row["value"])
            if isinstance(cobj, dict):
                collab_summary = str(cobj.get("latest_finding") or cobj.get("intent") or "")[:600]
                touched_files = [str(f) for f in (cobj.get("touched_files") or [])[:12]]
        except (ValueError, TypeError):
            pass

    step_highlights = [
        {
            "stage": int(s["stage"]) + 1,
            "engine": str(s["agent"] or ""),
            "excerpt": str(s["output"] or "").strip()[:500],
        }
        for s in reversed(prev_steps)
        if str(s.get("output") or "").strip()
    ]
    if isinstance(prior_qa, dict) and (prior_qa.get("detail_body") or prior_qa.get("context")):
        qa_excerpt = str(prior_qa.get("detail_body") or prior_qa.get("context") or "").strip()[:2400]
        if qa_excerpt:
            step_highlights.append({
                "stage": int(prior_qa.get("stage") or 0) + 1,
                "engine": str(prior_qa.get("asked_by") or prev_engine),
                "excerpt": qa_excerpt,
                "kind": "pre_question_progress",
            })
    art_names: list[str] = []
    if store_root is not None:
        try:
            arts = artifacts.list_task_artifacts(db, store_root, tid, include_abs=False)
            art_names = [str(a.get("name") or a.get("rel_path") or "") for a in arts[:12] if a.get("name") or a.get("rel_path")]
        except Exception:
            art_names = []

    return {
        "from_engine": prev_engine,
        "to_engine": target_clean,
        "summary": collab_summary,
        "step_highlights": step_highlights,
        "touched_files": touched_files,
        "artifacts": art_names,
    }


def _load_task_trace_stages(db, tid: str) -> list[dict]:
    row = db.execute("SELECT value FROM meta WHERE key=?", ("task_trace:" + str(tid or ""),)).fetchone()
    if not row or not row["value"]:
        return []
    try:
        parsed = json.loads(row["value"])
        if isinstance(parsed, dict) and isinstance(parsed.get("stages"), list):
            return [s for s in parsed["stages"] if isinstance(s, dict)]
    except (ValueError, TypeError):
        pass
    return []


def estimate_context_meter(
    db,
    tid: str,
    *,
    candidate_row: dict | None = None,
    turns: list[dict] | None = None,
    agent: str | None = None,
    model_params: dict | None = None,
) -> dict:
    c = candidate_row
    if c is None:
        c = db.execute("SELECT line, title, body, agent FROM candidates WHERE id=?", (tid,)).fetchone()
        c = dict(c) if c else {}
    cur_agent = str(agent or c.get("agent") or "auto")

    turn_list = list(turns or [])
    prev_engine = ""
    for tr in turn_list:
        if tr.get("role") == "assistant" and tr.get("agent"):
            prev_engine = str(tr["agent"])
    step_rows: list[dict] = []
    if not turn_list:
        step_rows = rows(db, "SELECT agent, output FROM steps WHERE task=? ORDER BY stage", (tid,))
        for sr in step_rows:
            if sr.get("agent"):
                prev_engine = str(sr["agent"])

    # Latest compact checkpoint (if user clicked "压缩")
    compact_row = db.execute(
        "SELECT MAX(created) AS ts FROM events WHERE task=? AND kind='compact'",
        (tid,),
    ).fetchone()
    compact_ts = int(compact_row["ts"] or 0) if compact_row and compact_row["ts"] else 0

    # Read actual usage records for this task (backward-compatible with pre-column DBs)
    usage_rows: list[dict] = []
    try:
        u_cols = {r[1] for r in db.execute("PRAGMA table_info(usage_records)").fetchall()}
        has_ctx_cols = "context_tokens" in u_cols and "context_window" in u_cols
        sel_cols = (
            "engine, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
            "estimated_cost, created, context_tokens, context_window"
            if has_ctx_cols
            else "engine, model, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, "
                 "estimated_cost, created, 0 AS context_tokens, 0 AS context_window"
        )
        usage_rows = rows(
            db,
            f"SELECT {sel_cols} FROM usage_records WHERE task=? ORDER BY created DESC, rowid DESC",
            (tid,),
        )
    except Exception:
        usage_rows = []

    task_in_tok = 0
    task_out_tok = 0
    task_cr_tok = 0
    task_cw_tok = 0
    task_cost = 0.0
    for ur in usage_rows:
        task_in_tok += int(ur.get("input_tokens") or 0)
        task_out_tok += int(ur.get("output_tokens") or 0)
        task_cr_tok += int(ur.get("cache_read_tokens") or 0)
        task_cw_tok += int(ur.get("cache_write_tokens") or 0)
        task_cost += float(ur.get("estimated_cost") or 0.0)
    task_total_tokens = task_in_tok + task_out_tok + task_cr_tok + task_cw_tok

    if not prev_engine and usage_rows:
        prev_engine = str(usage_rows[0].get("engine") or "")
    switched = bool(prev_engine and cur_agent not in ("", "auto") and prev_engine != cur_agent)

    # Pick most relevant latest usage row for current engine (or latest overall when agent is auto)
    latest_rec: dict | None = None
    if usage_rows:
        if cur_agent in ("", "auto"):
            latest_rec = usage_rows[0]
        else:
            for ur in usage_rows:
                if str(ur.get("engine") or "") == cur_agent:
                    latest_rec = ur
                    break
            if latest_rec is None and not switched:
                latest_rec = usage_rows[0]

    observed_model = str((latest_rec or {}).get("model") or "")
    reported_window = 0
    for ur in usage_rows:
        if cur_agent not in ("", "auto") and str(ur.get("engine") or "") != cur_agent:
            continue
        cw_v = int(ur.get("context_window") or 0)
        if cw_v >= 4096:
            reported_window = cw_v
            break

    eff_engine_for_limit = cur_agent if cur_agent not in ("", "auto") else (prev_engine or cur_agent)
    eff_model = _resolve_model_for_engine(db, eff_engine_for_limit, model_params, observed_model=observed_model)
    max_tokens = _engine_context_limit(
        db,
        eff_engine_for_limit,
        model_params=model_params,
        observed_model=observed_model,
        reported_window=reported_window,
    )

    last_turn_tokens = 0
    if latest_rec is not None:
        last_turn_tokens = (
            int(latest_rec.get("input_tokens") or 0)
            + int(latest_rec.get("output_tokens") or 0)
            + int(latest_rec.get("cache_read_tokens") or 0)
            + int(latest_rec.get("cache_write_tokens") or 0)
        )

    rec_valid = bool(
        latest_rec is not None
        and not switched
        and (compact_ts == 0 or int(latest_rec.get("created") or 0) > compact_ts)
    )

    used_tokens = 0
    source = "estimated"

    # Layer 1: Exact single-request context occupancy reported by runtime (ACP usage_update, Codex last, Claude assistant, Native last step)
    if rec_valid and latest_rec is not None:
        rec_ctx = int(latest_rec.get("context_tokens") or 0)
        rec_in = int(latest_rec.get("input_tokens") or 0)
        rec_out = int(latest_rec.get("output_tokens") or 0)
        rec_cr = int(latest_rec.get("cache_read_tokens") or 0)
        rec_cw = int(latest_rec.get("cache_write_tokens") or 0)
        if rec_ctx > 0:
            used_tokens = rec_ctx
            source = "actual"
        elif rec_cr == 0 and rec_cw == 0 and (rec_in + rec_out) > 0:
            # Single-call historical row: input + output is exact context occupancy
            used_tokens = rec_in + rec_out
            source = "actual"

    # Layer 2: Calibrated fallback estimate (deduplicated visible turns + task_trace prompt_chars + single-call engine overhead)
    if used_tokens <= 0:
        trace_stages = _load_task_trace_stages(db, tid)
        done_stages = [s for s in trace_stages if int(s.get("prompt_chars") or 0) > 0]
        latest_stage = done_stages[-1] if done_stages else None

        # Deduplicated visible text tokens (never triple-count title + body + turns[0])
        visible_parts: list[str] = []
        title_s = str(c.get("title") or "").strip()
        body_s = str(c.get("body") or "").strip()
        if turn_list:
            relevant_turns = (
                [tr for tr in turn_list if int(tr.get("at") or 0) >= compact_ts]
                if compact_ts > 0
                else turn_list
            )
            if not relevant_turns:
                relevant_turns = turn_list[-2:]
            first_txt = str((relevant_turns[0] or {}).get("text") or "").strip()
            if title_s and title_s not in first_txt:
                visible_parts.append(title_s)
            for tr in relevant_turns:
                txt = str(tr.get("text") or "").strip()
                if txt:
                    visible_parts.append(txt)
        else:
            if title_s and title_s != body_s:
                visible_parts.append(title_s)
            if body_s:
                visible_parts.append(body_s)
            for sr in step_rows:
                out_s = str(sr.get("output") or "").strip()
                if out_s:
                    visible_parts.append(out_s)

        visible_tokens = _approx_tokens("\n".join(visible_parts))

        # Include actual Veeco prompt_chars from task_trace when available and not invalidated by compact
        prompt_est_tokens = 0
        if latest_stage is not None and not switched:
            stage_ts_sec = int(latest_stage.get("finished_ms") or latest_stage.get("started_ms") or 0) // 1000
            if compact_ts == 0 or stage_ts_sec >= compact_ts:
                p_chars = int(latest_stage.get("prompt_chars") or 0)
                o_chars = int(latest_stage.get("output_chars") or 0)
                prompt_est_tokens = _approx_tokens_from_char_count(p_chars + o_chars)

        # Calibrate engine static overhead (system prompt + tools/skills) from any single-call baseline on this task
        base_overhead = 0
        if rec_valid and done_stages:
            for ur in usage_rows:
                if cur_agent not in ("", "auto") and str(ur.get("engine") or "") != cur_agent:
                    continue
                if int(ur.get("cache_read_tokens") or 0) == 0 and int(ur.get("cache_write_tokens") or 0) == 0:
                    u_in = int(ur.get("input_tokens") or 0)
                    u_ts = int(ur.get("created") or 0)
                    if u_in <= 0:
                        continue
                    # Match closest stage by finished_ms
                    matched_p_chars = 0
                    best_diff = 10**9
                    for st in done_stages:
                        st_ts = int(st.get("finished_ms") or st.get("started_ms") or 0) // 1000
                        diff = abs(st_ts - u_ts)
                        if diff < best_diff:
                            best_diff = diff
                            matched_p_chars = int(st.get("prompt_chars") or 0)
                    matched_p_tok = _approx_tokens_from_char_count(matched_p_chars) if best_diff <= 120 else 0
                    base_overhead = max(0, u_in - matched_p_tok)
                    break

        used_tokens = max(visible_tokens, prompt_est_tokens) + base_overhead
        if used_tokens <= 0 and (title_s or body_s or turn_list or step_rows):
            used_tokens = 1
        source = "estimated"

    pct = round(min(100.0, (used_tokens / max(1, max_tokens)) * 100.0), 1)
    status = "high" if pct >= 80.0 else ("warn" if pct >= 60.0 else "ok")
    return {
        "used_tokens": used_tokens,
        "max_tokens": max_tokens,
        "pct": pct,
        "status": status,
        "source": source,
        "model": eff_model,
        "prev_engine": prev_engine,
        "current_engine": cur_agent,
        "engine_switched": switched,
        "last_turn_tokens": last_turn_tokens,
        "task_total_tokens": task_total_tokens,
        "task_input_tokens": task_in_tok,
        "task_output_tokens": task_out_tok,
        "task_cache_read_tokens": task_cr_tok,
        "task_estimated_cost": round(task_cost, 4),
        "usage_records_count": len(usage_rows),
    }
