"""Lossless cross-engine handoff packet & context window meter (org-line isolated)."""
from __future__ import annotations

import math

from . import artifacts, providers
from .store import rows


def _engine_context_limit(db, agent: str, model_params: dict | None = None) -> int:
    params = model_params if isinstance(model_params, dict) else {}
    cw_toks = providers.context_window_to_tokens(params.get("context_window"))
    if cw_toks > 0:
        return cw_toks
    aid = str(agent or "").strip()
    if aid in ("codex", "claude", "antigravity", "gemini") or aid.startswith("cli:"):
        cli_cw = providers.cli_agent_params(aid, db=db).get("context_window") or ""
        cli_toks = providers.context_window_to_tokens(cli_cw)
        if cli_toks > 0:
            return cli_toks
        return 200_000
    if aid.startswith("model:"):
        pid = aid.split(":", 1)[1].split(":", 1)[0]
        ent = providers.resolve_active_provider(db, None, pid) or {}
        if not ent:
            ent = (providers._load_config(db).get("providers") or {}).get(pid) or {}
        p_toks = providers.context_window_to_tokens(ent.get("context_window"))
        if p_toks > 0:
            return p_toks
        return 128_000
    return 128_000


def _approx_tokens(text: str) -> int:
    s = str(text or "")
    if not s:
        return 0
    # Conservative CJK + ASCII mixed estimate (~2.2 chars/token average)
    return max(1, math.ceil(len(s) / 2.2))


def build_handoff_context(
    db,
    tid: str,
    *,
    target_agent: str,
    turns: list[dict] | None = None,
    store_root=None,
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
    max_tokens = _engine_context_limit(db, cur_agent, model_params=model_params)

    total_chars = len(str(c.get("title") or "")) + len(str(c.get("body") or ""))
    turn_list = turns or []
    prev_engine = ""
    for tr in turn_list:
        total_chars += len(str(tr.get("text") or ""))
        if tr.get("role") == "assistant" and tr.get("agent"):
            prev_engine = str(tr["agent"])

    if not turn_list:
        step_rows = rows(db, "SELECT agent, output FROM steps WHERE task=? ORDER BY stage", (tid,))
        for sr in step_rows:
            total_chars += len(str(sr.get("output") or ""))
            if sr.get("agent"):
                prev_engine = str(sr["agent"])

    used_tokens = _approx_tokens("x" * total_chars)
    pct = round(min(100.0, (used_tokens / max(1, max_tokens)) * 100.0), 1)
    status = "high" if pct >= 80.0 else ("warn" if pct >= 60.0 else "ok")
    switched = bool(prev_engine and cur_agent not in ("", "auto") and prev_engine != cur_agent)
    return {
        "used_tokens": used_tokens,
        "max_tokens": max_tokens,
        "pct": pct,
        "status": status,
        "prev_engine": prev_engine,
        "current_engine": cur_agent,
        "engine_switched": switched,
    }
