"""Goals 2.0 (autonomous milestone loop + AI proposal) and Plan Mode confirmation engine."""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import collab, line_context, providers, schedules, weekly_goals
from .deepseek_bridge import call_deepseek_chat
from .store import Problem, confirm, create_candidate, event, field, now, one, pack, rows, uid

PLAN_CONFIRM_PHASE = "制定方案"
_GOAL_PREFIX_SEP_RE = re.compile(r"^(?:\.\.\.|…)?\s*[·•\-—–/|：:›>]+\s*(.+)$")
_GOAL_PREFIX_PAREN_RE = re.compile(r"^(?:\.\.\.|…)?\s*(?:（(.+?)(?:）|$)|\((.+?)(?:\)|$))\s*$")


def strip_goal_title_prefix(title: str, goal_title: str) -> str:
    """Strip a redundant leading goal-title prefix (e.g. `<goal> · <subtask>` or `<goal>（<subtask>）`)
    so the concrete task title is immediately visible instead of drowned out by the goal name."""
    t = str(title or "").strip()
    g = str(goal_title or "").strip()
    if not t or not g:
        return t
    prefixes: list[str] = []
    for cand in (g, g[:22].strip()):
        if cand and cand not in prefixes:
            prefixes.append(cand)
    for pref in prefixes:
        min_len = 2 if pref == g else 4
        if len(pref) < min_len or not t.startswith(pref):
            continue
        rem = t[len(pref):]
        if not rem:
            continue
        m_sep = _GOAL_PREFIX_SEP_RE.match(rem)
        if m_sep:
            rest = m_sep.group(1).strip()
            if len(rest) >= 2:
                return rest
        m_par = _GOAL_PREFIX_PAREN_RE.match(rem)
        if m_par:
            rest = (m_par.group(1) or m_par.group(2) or "").strip()
            if len(rest) >= 2:
                return rest
    return t
GOAL_STATUSES = ("active", "paused", "blocked", "review", "done", "archived")
GOAL_AUTONOMIES = ("auto", "checkpoint")
GOAL_SCOPES = ("personal", "org")
GOAL_OWNER_TYPES = ("agent", "external", "me")
PLAN_STATUSES = ("planning", "awaiting_confirm", "approved", "executing", "revising", "cancelled")
PLAN_AUTONOMIES = ("auto", "step_confirm")

SCHEMA = """
CREATE TABLE IF NOT EXISTS goal_specs(
 goal TEXT PRIMARY KEY REFERENCES goals(id) ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'active',
 autonomy TEXT NOT NULL DEFAULT 'auto',
 scope TEXT NOT NULL DEFAULT 'personal',
 start_date TEXT NOT NULL DEFAULT '',
 phases_json TEXT NOT NULL DEFAULT '[]',
 report_schedule TEXT NOT NULL DEFAULT '',
 pm_feed_json TEXT NOT NULL DEFAULT '[]',
 pending_approvals_json TEXT NOT NULL DEFAULT '[]',
 criteria_json TEXT NOT NULL DEFAULT '[]',
 boundaries_json TEXT NOT NULL DEFAULT '[]',
 questions_json TEXT NOT NULL DEFAULT '[]',
 milestones_json TEXT NOT NULL DEFAULT '[]',
 current_milestone INTEGER NOT NULL DEFAULT 0,
 schedule_id TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 1,
 summary TEXT NOT NULL DEFAULT '',
 created INTEGER NOT NULL DEFAULT 0,
 updated INTEGER NOT NULL DEFAULT 0,
 outcome_eval_json TEXT NOT NULL DEFAULT '{}',
 replan_history_json TEXT NOT NULL DEFAULT '[]',
 budget_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS task_plans(
 task TEXT PRIMARY KEY REFERENCES tasks(id) ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'planning',
 summary TEXT NOT NULL DEFAULT '',
 criteria_json TEXT NOT NULL DEFAULT '[]',
 questions_json TEXT NOT NULL DEFAULT '[]',
 steps_json TEXT NOT NULL DEFAULT '[]',
 autonomy TEXT NOT NULL DEFAULT 'auto',
 user_note TEXT NOT NULL DEFAULT '',
 revision INTEGER NOT NULL DEFAULT 1,
 raw_plan TEXT NOT NULL DEFAULT '',
 updated INTEGER NOT NULL DEFAULT 0
);
"""


def ensure_schema_columns(db) -> None:
    """Additive-only backward-compatible column migration for goal_specs."""
    cols = {r[1] for r in db.execute("PRAGMA table_info(goal_specs)").fetchall()}
    additions = (
        ("weekly_target", "INTEGER NOT NULL DEFAULT 0"),
        ("checkins_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("scope", "TEXT NOT NULL DEFAULT 'personal'"),
        ("start_date", "TEXT NOT NULL DEFAULT ''"),
        ("phases_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("report_schedule", "TEXT NOT NULL DEFAULT ''"),
        ("pm_feed_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("pending_approvals_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("outcome_eval_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("replan_history_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("budget_json", "TEXT NOT NULL DEFAULT '{}'"),
    )
    for col_name, col_def in additions:
        if col_name not in cols:
            db.execute(f"ALTER TABLE goal_specs ADD COLUMN {col_name} {col_def}")

    # Old proposals counted Agent deliveries. Keep their tasks and historical records,
    # but resume open personal tracking goals with an empty self-report log.
    for g in rows(db, """SELECT g.id,g.title,g.due,s.start_date FROM goals g JOIN goal_specs s ON s.goal=g.id
                         WHERE s.weekly_target=0 AND s.scope='personal' AND s.status IN ('active','review','blocked','paused')
                           AND g.title LIKE '%每%'"""):
        target = weekly_goals.target_for(g["title"], "personal")
        if target and weekly_goals.valid_date(g["start_date"]) and (not g["due"] or weekly_goals.valid_date(g["due"])):
            db.execute("""UPDATE goal_specs SET weekly_target=?,status=CASE WHEN status='paused' THEN status ELSE 'active' END,
                          revision=revision+1 WHERE goal=?""", (target, g["id"]))


def _safe_json_loads(raw, default):
    if raw is None or raw == "":
        return default
    if isinstance(raw, (list, dict)):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, type(default)) else default
    except (ValueError, TypeError):
        return default


def _extract_json_block(text: str) -> dict | None:
    raw = str(text or "").strip()
    if not raw:
        return None
    fenced = re.findall(r"```(?:json)?\s*([\s\S]*?)```", raw, re.IGNORECASE)
    candidates = [*fenced, raw]
    first_brace = raw.find("{")
    last_brace = raw.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidates.append(raw[first_brace : last_brace + 1])
    for cand in candidates:
        s = cand.strip()
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                return obj
        except (ValueError, TypeError):
            continue
    return None


_GENERIC_PLAN_CRITERIA = {
    "完整回应交办内容，注明依据和待验证事项",
    "附真实构建验证与改动说明",
    "给出关键发现、可核验依据与明确结论",
    "产出完整且可独立核验的交付结果与依据说明",
}

_MODEL_MARKUP_BLOCK_RE = re.compile(
    r"<(?:\s*[|｜]+\s*DSML\s*[|｜]+\s*(?:function_calls|calls|invoke|parameter)[^>]*"
    r"|(?:antml:)?(?:function_calls|tool_call|invoke|thinking|thought)\b[^>]*)>"
    r"[\s\S]*?(?:</(?:\s*[|｜]+\s*DSML\s*[|｜]+\s*(?:function_calls|calls|invoke|parameter)[^>]*"
    r"|(?:antml:)?(?:function_calls|tool_call|invoke|thinking|thought)\b[^>]*)>|$)",
    re.IGNORECASE,
)
_MODEL_MARKUP_TAG_RE = re.compile(
    r"</?(?:\s*[|｜]+\s*DSML\s*[|｜]+[^>]*|(?:antml:)?(?:function_calls|tool_call|invoke|parameter|thinking|thought)\b[^>]*)>",
    re.IGNORECASE,
)


def _strip_model_markup(raw: str) -> str:
    """Strip leaked tool-call / DSML / thinking XML markup from raw model outputs."""
    text = str(raw or "")
    if not text:
        return ""
    cleaned = _MODEL_MARKUP_BLOCK_RE.sub("\n", text)
    cleaned = _MODEL_MARKUP_TAG_RE.sub("", cleaned)
    # Remove orphan tag-only lines like `< | DSML | calls >`
    out_lines = []
    for ln in cleaned.splitlines():
        s = ln.strip()
        if not s:
            out_lines.append("")
            continue
        if re.fullmatch(r"<\s*[/!]?[\s|｜A-Za-z0-9_:-]{1,64}\s*/?>", s) and re.search(r"dsml|call|tool|invoke|think", s, re.I):
            continue
        out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _clean_prompt_headline(body: str, fallback_title: str = "") -> str:
    """Extract a clean headline from the latest user prompt body, falling back to title."""
    raw = str(body or "").strip()
    if raw:
        for ln in raw.splitlines():
            s = ln.strip()
            if not s or s.startswith("---") or s.startswith("【工作台") or s.startswith("[system"):
                continue
            s = re.sub(r"^#+\s*", "", s).strip()
            if s:
                return s[:60]
    return str(fallback_title or "").strip()[:60]


CRITERION_KINDS = ("command", "diff", "artifact", "rubric", "human")
CRITERION_STATUSES = ("pending", "passed", "failed", "need_human")
DEFAULT_GOAL_BUDGET: dict[str, Any] = {
    "max_replan_rounds": 2,
    "replan_rounds_used": 0,
    "max_same_failure_streak": 2,
    "stop_on_proxy_violation": True,
}


def _normalize_budget(raw_budget) -> dict[str, Any]:
    src = raw_budget if isinstance(raw_budget, dict) else {}
    try:
        max_rounds = max(0, min(5, int(src.get("max_replan_rounds", DEFAULT_GOAL_BUDGET["max_replan_rounds"]))))
    except (TypeError, ValueError):
        max_rounds = DEFAULT_GOAL_BUDGET["max_replan_rounds"]
    try:
        used = max(0, int(src.get("replan_rounds_used", 0) or 0))
    except (TypeError, ValueError):
        used = 0
    try:
        max_streak = max(1, min(5, int(src.get("max_same_failure_streak", DEFAULT_GOAL_BUDGET["max_same_failure_streak"]))))
    except (TypeError, ValueError):
        max_streak = DEFAULT_GOAL_BUDGET["max_same_failure_streak"]
    return {
        "max_replan_rounds": max_rounds,
        "replan_rounds_used": used,
        "max_same_failure_streak": max_streak,
        "stop_on_proxy_violation": bool(src.get("stop_on_proxy_violation", True)),
    }


def _normalize_replan_history(raw_hist) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_hist, list):
        return out
    for idx, item in enumerate(raw_hist):
        if not isinstance(item, dict):
            continue
        out.append({
            "round": int(item.get("round") or (idx + 1)),
            "trigger": str(item.get("trigger") or "evaluator_failed")[:32],
            "failed_criteria_ids": [str(x)[:32] for x in (item.get("failed_criteria_ids") or []) if str(x).strip()][:8],
            "reason": str(item.get("reason") or "")[:300],
            "added_milestone_id": str(item.get("added_milestone_id") or "")[:40],
            "task_id": str(item.get("task_id") or "")[:40],
            "created": int(item.get("created") or 0),
        })
    return out[-12:]


def _normalize_evidence_refs(raw_refs) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_refs, list):
        return out
    for ref in raw_refs[:6]:
        if not isinstance(ref, dict):
            continue
        lbl = str(ref.get("label") or "").strip()[:120]
        if not lbl:
            continue
        out.append({
            "kind": str(ref.get("kind") or "task")[:24],
            "id": str(ref.get("id") or "")[:80],
            "label": lbl,
        })
    return out


def _normalize_criteria_list(raw_items, fallback_text: str = "", *, allow_empty: bool = False) -> list[dict]:
    items = []
    if isinstance(raw_items, str):
        raw_items = [ln.strip(" -•*\t") for ln in raw_items.splitlines() if ln.strip()]
    if isinstance(raw_items, list):
        for idx, item in enumerate(raw_items):
            if isinstance(item, str):
                txt = _strip_model_markup(item).strip()
                if txt and (not allow_empty or txt not in _GENERIC_PLAN_CRITERIA):
                    items.append({
                        "id": f"c{idx + 1}",
                        "text": txt[:240],
                        "kind": "rubric",
                        "verifier": "",
                        "anti_proxy": "",
                        "required": True,
                        "status": "pending",
                        "checked": True,
                        "evidence": "",
                        "evidence_refs": [],
                        "verified_by": "",
                        "verified_at": 0,
                        "failure_streak": 0,
                    })
            elif isinstance(item, dict):
                txt = _strip_model_markup(str(item.get("text") or item.get("title") or "")).strip()
                if txt and (not allow_empty or txt not in _GENERIC_PLAN_CRITERIA):
                    kind = str(item.get("kind") or "rubric").strip().lower()
                    if kind not in CRITERION_KINDS:
                        kind = "rubric"
                    raw_st = str(item.get("status") or "").strip().lower()
                    if raw_st not in CRITERION_STATUSES:
                        raw_st = "need_human" if kind == "human" else "pending"
                    items.append({
                        "id": str(item.get("id") or f"c{idx + 1}")[:32],
                        "text": txt[:240],
                        "kind": kind,
                        "verifier": str(item.get("verifier") or "").strip()[:240],
                        "anti_proxy": str(item.get("anti_proxy") or "").strip()[:240],
                        "required": bool(item.get("required", True)),
                        "status": raw_st,
                        "checked": bool(item.get("checked", True)),
                        "evidence": str(item.get("evidence") or "")[:400],
                        "evidence_refs": _normalize_evidence_refs(item.get("evidence_refs")),
                        "verified_by": str(item.get("verified_by") or "")[:24],
                        "verified_at": int(item.get("verified_at") or 0),
                        "failure_streak": max(0, int(item.get("failure_streak") or 0)),
                    })
    if not items and fallback_text.strip():
        for idx, ln in enumerate(fallback_text.splitlines()):
            s = ln.strip(" -•*\t")
            if s and (not allow_empty or s not in _GENERIC_PLAN_CRITERIA):
                items.append({
                    "id": f"c{idx + 1}",
                    "text": s[:240],
                    "kind": "rubric",
                    "verifier": "",
                    "anti_proxy": "",
                    "required": True,
                    "status": "pending",
                    "checked": True,
                    "evidence": "",
                    "evidence_refs": [],
                    "verified_by": "",
                    "verified_at": 0,
                    "failure_streak": 0,
                })
    if not items and not allow_empty:
        items.append({
            "id": "c1",
            "text": "产出完整且可独立核验的交付结果与依据说明",
            "kind": "rubric",
            "verifier": "",
            "anti_proxy": "",
            "required": True,
            "status": "pending",
            "checked": True,
            "evidence": "",
            "evidence_refs": [],
            "verified_by": "",
            "verified_at": 0,
            "failure_streak": 0,
        })
    return items[:8]


def _compute_outcome_summary(
    criteria: list[dict],
    outcome_eval: dict | None = None,
    budget: dict | None = None,
) -> dict[str, Any]:
    req = [c for c in (criteria or []) if isinstance(c, dict) and c.get("required", True)]
    if not req:
        req = [c for c in (criteria or []) if isinstance(c, dict)]
    total = len(req)
    passed = sum(1 for c in req if c.get("status") == "passed")
    failed = sum(1 for c in req if c.get("status") == "failed")
    need_human = sum(1 for c in req if c.get("status") == "need_human")
    pending = max(0, total - passed - failed - need_human)
    outcome_pct = int(round((passed * 100.0) / total)) if total > 0 else 0
    ev = outcome_eval if isinstance(outcome_eval, dict) else {}
    bd = _normalize_budget(budget)
    verdict = str(ev.get("verdict") or "")
    if not verdict and total > 0:
        if passed == total:
            verdict = "passed"
        elif failed > 0:
            verdict = "failed"
        elif need_human > 0 and pending == 0:
            verdict = "need_human"
        elif passed > 0:
            verdict = "partial"
        else:
            verdict = "pending"
    return {
        "total": total,
        "passed": passed,
        "failed": failed,
        "need_human": need_human,
        "pending": pending,
        "outcome_pct": outcome_pct,
        "verdict": verdict or "pending",
        "anti_proxy_warnings": list(ev.get("anti_proxy_warnings") or [])[:4],
        "summary": str(ev.get("summary") or "")[:300],
        "evaluated_at": int(ev.get("evaluated_at") or 0),
        "round": int(ev.get("round") or 0),
        "replan_rounds_used": bd["replan_rounds_used"],
        "max_replan_rounds": bd["max_replan_rounds"],
    }


def _normalize_boundaries_list(raw_items) -> list[str]:
    out = []
    if isinstance(raw_items, str):
        raw_items = [ln.strip(" -•*\t") for ln in raw_items.splitlines() if ln.strip()]
    if isinstance(raw_items, list):
        for item in raw_items:
            txt = str(item if not isinstance(item, dict) else (item.get("text") or "")).strip()
            if txt and txt not in out:
                out.append(txt[:200])
    if not out:
        out = [
            "不擅自对外发送消息、发布内容或修改外部生产账号配置",
            "遇到登录/验证码、凭据缺失、高风险删除或范围分歧时暂停交由你拍板",
        ]
    return out[:6]


def _normalize_questions_list(raw_items) -> list[dict]:
    out = []
    if not isinstance(raw_items, list):
        return out
    for idx, q in enumerate(raw_items):
        if not isinstance(q, dict):
            continue
        q_text = str(q.get("question") or q.get("title") or "").strip()
        if not q_text:
            continue
        raw_opts = q.get("options") if isinstance(q.get("options"), list) else []
        opts = []
        rec_label = ""
        for o in raw_opts[:4]:
            if isinstance(o, str):
                lbl = o.strip()
                rec = False
            elif isinstance(o, dict):
                lbl = str(o.get("label") or o.get("text") or "").strip()
                rec = bool(o.get("recommended"))
            else:
                continue
            if not lbl:
                continue
            if rec and not rec_label:
                rec_label = lbl[:120]
            opts.append({"label": lbl[:120], "recommended": rec})
        if len(opts) < 2:
            continue
        if not rec_label:
            opts[0]["recommended"] = True
            rec_label = opts[0]["label"]
        answer = str(q.get("answer") or rec_label).strip()[:120]
        custom = str(q.get("custom") or "").strip()[:240]
        out.append({
            "id": str(q.get("id") or f"q{idx + 1}")[:32],
            "question": q_text[:200],
            "options": opts,
            "answer": answer,
            "custom": custom,
        })
        if len(out) >= 3:
            break
    return out


def _normalize_scope(raw_scope, target_line: str = "") -> str:
    clean = str(raw_scope or "").strip().lower()
    if clean in GOAL_SCOPES:
        return clean
    if target_line and target_line != "personal":
        return "org"
    return "personal"


def _normalize_owner_type(raw_type, owner_label: str = "") -> str:
    clean = str(raw_type or "").strip().lower()
    if clean in GOAL_OWNER_TYPES:
        return clean
    lbl = str(owner_label or "").strip().lower()
    if lbl in ("我", "我自己", "me", "self", "本人"):
        return "me"
    if any(tok in lbl for tok in ("飞书", "同事", "外部", "协作", "·agent", "·飞书", "partner", "ext")):
        return "external"
    return "agent"


def _default_owner_label(owner_type: str) -> str:
    if owner_type == "me":
        return "我"
    if owner_type == "external":
        return "外部协作"
    return "本地 Agent"


def _default_owner_tone(owner_type: str, owner_label: str = "") -> str:
    if owner_type == "external":
        if "agent" in str(owner_label or "").lower():
            return "accent"
        return "warn"
    return ""


def _normalize_phases_list(raw_phases, milestones: list[dict] | None = None) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    if isinstance(raw_phases, list):
        for idx, p in enumerate(raw_phases):
            if isinstance(p, str):
                title = p.strip()
                pid = f"p{idx + 1}"
                date_range = ""
            elif isinstance(p, dict):
                pid = str(p.get("id") or f"p{idx + 1}").strip()[:32]
                title = str(p.get("title") or p.get("name") or "").strip()
                date_range = str(p.get("date_range") or p.get("date") or "").strip()[:40]
            else:
                continue
            if not title or pid in seen:
                continue
            seen.add(pid)
            out.append({"id": pid, "title": title[:80], "date_range": date_range})
            if len(out) >= 10:
                break
    for m in (milestones or []):
        pid = str(m.get("phase_id") or "").strip()
        ptitle = str(m.get("phase_title") or "").strip()
        pdate = str(m.get("phase_date") or "").strip()
        if pid and pid not in seen:
            seen.add(pid)
            out.append({
                "id": pid[:32],
                "title": (ptitle or f"阶段 {len(out) + 1}")[:80],
                "date_range": pdate[:40],
            })
    return out


def _normalize_approvals_list(raw_items) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_items, list):
        return out
    seen: set[str] = set()
    for idx, it in enumerate(raw_items):
        if not isinstance(it, dict):
            continue
        aid = str(it.get("id") or f"ap{idx + 1}").strip()[:48]
        if not aid or aid in seen:
            continue
        seen.add(aid)
        kind = str(it.get("kind") or "nudge").strip().lower()
        if kind not in ("nudge", "delegate", "launch", "verify_delegation", "replan_decision"):
            kind = "nudge"
        status = str(it.get("status") or "pending").strip().lower()
        if status not in ("pending", "sent", "manual", "dismissed"):
            status = "pending"
        channel = str(it.get("channel") or "feishu").strip().lower()
        if channel not in ("feishu", "team", "local"):
            channel = "feishu"
        row_out = {
            "id": aid,
            "kind": kind,
            "node_id": str(it.get("node_id") or it.get("milestone_id") or "").strip()[:48],
            "task_id": str(it.get("task_id") or "").strip()[:64],
            "delegation_id": str(it.get("delegation_id") or "").strip()[:64],
            "title": str(it.get("title") or "待确认协作动作").strip()[:120],
            "target": str(it.get("target") or "").strip()[:80],
            "wait_text": str(it.get("wait_text") or "").strip()[:40],
            "desc": str(it.get("desc") or "").strip()[:260],
            "preview_text": str(it.get("preview_text") or "").strip()[:600],
            "channel": channel,
            "status": status,
            "created": int(it.get("created") or 0),
            "updated": int(it.get("updated") or 0),
        }
        if isinstance(it.get("failed_criteria_ids"), list) and it["failed_criteria_ids"]:
            row_out["failed_criteria_ids"] = [str(x).strip()[:48] for x in it["failed_criteria_ids"] if str(x).strip()][:12]
        out.append(row_out)
        if len(out) >= 24:
            break
    return out


def _normalize_pm_feed_list(raw_items) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_items, list):
        return out
    for idx, it in enumerate(raw_items):
        if not isinstance(it, dict):
            continue
        body = str(it.get("body") or "").strip()
        if not body:
            continue
        role = str(it.get("role") or "vixi").strip().lower()
        if role not in ("vixi", "user"):
            role = "vixi"
        kind = str(it.get("kind") or ("chat" if role == "user" else "briefing")).strip().lower()
        if kind not in ("briefing", "chat", "action", "alert"):
            kind = "briefing"
        out.append({
            "id": str(it.get("id") or f"pm{idx + 1}").strip()[:48],
            "role": role,
            "kind": kind,
            "time_label": str(it.get("time_label") or "").strip()[:40],
            "body": body[:1600],
            "created": int(it.get("created") or 0),
        })
        if len(out) >= 40:
            break
    return out


def _normalize_milestones_list(raw_items, goal_title: str = "", default_criteria: str = "") -> list[dict]:
    out = []
    if isinstance(raw_items, list):
        for idx, m in enumerate(raw_items):
            if isinstance(m, str):
                title = m.strip()
                body = title
                criteria = default_criteria or "完成本阶段交付并附核验依据"
                flow = "auto"
                risk = "low"
                enabled = True
                task_id = ""
                status = "pending"
                excerpt = ""
                phase_id = ""
                phase_title = ""
                phase_date = ""
                owner_type = "agent"
                owner_label = _default_owner_label("agent")
                owner_tone = ""
                deps: list[str] = []
                due = ""
                progress = None
                wait_text = ""
                owner_member_id = ""
                owner_capability = ""
                owner_feishu_open_id = ""
                delegation_id = ""
                delegation_status = ""
            elif isinstance(m, dict):
                title = str(m.get("title") or "").strip()
                body = str(m.get("body") or m.get("detail") or title).strip()
                criteria = str(m.get("criteria") or default_criteria or "完成本阶段交付并附核验依据").strip()
                flow = str(m.get("flow") or "auto").strip().lower()
                if flow not in ("auto", "brief", "research", "build"):
                    flow = "auto"
                risk = str(m.get("risk") or "low").strip().lower()
                if risk not in ("low", "write", "external"):
                    risk = "low"
                enabled = bool(m.get("enabled", True))
                task_id = str(m.get("task_id") or "").strip()
                status = str(m.get("status") or "pending").strip().lower()
                if status not in ("pending", "running", "done", "blocked", "skipped", "waiting"):
                    status = "pending"
                if status == "waiting":
                    status = "pending"
                excerpt = str(m.get("excerpt") or "").strip()
                phase_id = str(m.get("phase_id") or m.get("phase") or "").strip()[:32]
                phase_title = str(m.get("phase_title") or "").strip()[:80]
                phase_date = str(m.get("phase_date") or "").strip()[:40]
                raw_owner_lbl = str(m.get("owner_label") or m.get("owner") or "").strip()[:48]
                owner_member_id = str(m.get("owner_member_id") or "").strip()[:64]
                owner_capability = str(m.get("owner_capability") or "").strip()[:64]
                owner_feishu_open_id = str(m.get("owner_feishu_open_id") or "").strip()[:80]
                delegation_id = str(m.get("delegation_id") or "").strip()[:64]
                delegation_status = str(m.get("delegation_status") or "").strip()[:32]
                owner_type = _normalize_owner_type(
                    m.get("owner_type") or m.get("ownerGroup") or ("external" if (owner_member_id or owner_capability) else ""),
                    raw_owner_lbl,
                )
                owner_label = raw_owner_lbl or _default_owner_label(owner_type)
                raw_tone = str(m.get("owner_tone") or m.get("ownerTone") or "").strip().lower()
                owner_tone = raw_tone if raw_tone in ("", "warn", "accent", "ok") else _default_owner_tone(owner_type, owner_label)
                if not raw_tone:
                    owner_tone = _default_owner_tone(owner_type, owner_label)
                raw_deps = m.get("deps")
                if isinstance(raw_deps, list):
                    deps = [str(d).strip()[:32] for d in raw_deps if str(d).strip()][:8]
                else:
                    deps = []
                due = str(m.get("due") or "").strip()[:20]
                raw_prog = m.get("progress") if "progress" in m else m.get("pct")
                try:
                    progress = max(0, min(100, int(raw_prog))) if raw_prog is not None and str(raw_prog) != "" else None
                except (ValueError, TypeError):
                    progress = None
                wait_text = str(m.get("wait_text") or "").strip()[:80]
            else:
                continue
            if not title:
                continue
            item = {
                "id": str((m.get("id") if isinstance(m, dict) else None) or f"m{idx + 1}")[:32],
                "title": title[:120],
                "body": body[:2000],
                "criteria": criteria[:600],
                "flow": flow,
                "risk": risk,
                "enabled": enabled,
                "task_id": task_id,
                "status": status,
                "excerpt": excerpt[:400],
                "phase_id": phase_id,
                "phase_title": phase_title,
                "phase_date": phase_date,
                "owner_type": owner_type,
                "owner_label": owner_label,
                "owner_tone": owner_tone,
                "owner_member_id": owner_member_id,
                "owner_capability": owner_capability,
                "owner_feishu_open_id": owner_feishu_open_id,
                "delegation_id": delegation_id,
                "delegation_status": delegation_status,
                "deps": deps,
                "due": due,
                "wait_text": wait_text,
            }
            if progress is not None:
                item["progress"] = progress
            out.append(item)
            if len(out) >= 24:
                break
    if not out and goal_title.strip():
        out = [{
            "id": "m1",
            "title": f"推进与交付：{goal_title.strip()[:80]}",
            "body": goal_title.strip(),
            "criteria": default_criteria or "完成目标对应交付物并提供可核验依据",
            "flow": "auto",
            "risk": "low",
            "enabled": True,
            "task_id": "",
            "status": "pending",
            "excerpt": "",
            "phase_id": "p1",
            "phase_title": "阶段 1 · 核心推进",
            "phase_date": "",
            "owner_type": "agent",
            "owner_label": "本地 Agent",
            "owner_tone": "",
            "deps": [],
            "due": "",
            "wait_text": "",
        }]
    return out


def _heuristic_goal_proposal(intent: str, line_ctx: dict | None = None) -> dict:
    clean = " ".join(str(intent or "").split()).strip()
    first_line = str(intent or "").splitlines()[0].strip() if str(intent or "").strip() else clean
    title = (first_line[:44] + "…") if len(first_line) > 45 else (first_line or "长期目标")
    low = clean.lower()
    has_code = bool((line_ctx or {}).get("root_path")) or bool(
        re.search(r"代码|重构|接口|页面|功能|bug|修复|测试|脚本|部署|构建|build|api|ui", low)
    )
    has_research = bool(re.search(r"调研|分析|竞品|对比|报告|梳理|总结|盘点|方案|选型|评估", low))
    has_external = bool(re.search(r"发布|上线|发送|邮件|飞书|公众号|推广|部署|同事|协作|联调|审批", low))
    is_org_hint = bool(re.search(r"团队|组织|协作|同事|联调|发版|上线|跨人", low))

    if has_code and not has_research:
        criteria = [
            f"围绕「{title}」完成核心实现并保持现有功能不回退",
            "通过语法检查、单元测试或真实运行验证，附实测输出摘要",
            "改动范围清晰可控，明确列出修改文件与未覆盖风险",
        ]
        phases = [
            {"id": "p1", "title": "阶段 1 · 盘点与方案", "date_range": ""},
            {"id": "p2", "title": "阶段 2 · 研发与联调", "date_range": ""},
            {"id": "p3", "title": "阶段 3 · 验收与收口", "date_range": ""},
        ]
        milestones = [
            {
                "id": "m1",
                "title": "现状调研与实现边界确认",
                "body": f"只读盘点与「{clean}」相关的现有代码、配置与测试入口，明确改造点与影响面。",
                "criteria": "输出受影响文件清单、关键约束与具体落地方案",
                "flow": "research",
                "risk": "low",
                "enabled": True,
                "phase_id": "p1",
                "phase_title": "阶段 1 · 盘点与方案",
                "owner_type": "agent",
                "owner_label": "本地 Agent",
                "deps": [],
            },
            {
                "id": "m2",
                "title": "核心功能开发与测试验证",
                "body": f"依据上一阶段方案落地「{clean}」，补齐必要回归测试并实际运行核验。",
                "criteria": "完成代码实现，相关检查与回归测试全部通过并附输出",
                "flow": "build",
                "risk": "write",
                "enabled": True,
                "phase_id": "p2",
                "phase_title": "阶段 2 · 研发与联调",
                "owner_type": "agent",
                "owner_label": "本地 Agent",
                "deps": ["m1"],
            },
            {
                "id": "m3",
                "title": "交付自检与复盘清单整理",
                "body": f"对照目标成功标准复查「{clean}」最终产物、关键截图或运行证据，汇总未决事项。",
                "criteria": "逐条核对成功标准并形成终验摘要",
                "flow": "brief",
                "risk": "low",
                "enabled": True,
                "phase_id": "p3",
                "phase_title": "阶段 3 · 验收与收口",
                "owner_type": "me" if has_external else "agent",
                "owner_label": "我" if has_external else "本地 Agent",
                "deps": ["m2"],
            },
        ]
        if has_external:
            milestones.insert(2, {
                "id": "m2_ext",
                "title": "外部协作方联调与边界确认",
                "body": f"围绕「{clean}」与外部协作方对齐接口/权限边界并记录确认结论（外发催办或委派前须人工确认）。",
                "criteria": "获得协作方明确确认并解除下游阻塞",
                "flow": "brief",
                "risk": "external",
                "enabled": True,
                "phase_id": "p2",
                "phase_title": "阶段 2 · 研发与联调",
                "owner_type": "external",
                "owner_label": "协作方·待指派",
                "owner_tone": "warn",
                "deps": ["m1"],
            })
            milestones[-1]["deps"] = ["m2", "m2_ext"]
    elif has_research:
        criteria = [
            f"针对「{title}」完成多维度信息检索与事实核验，标注来源",
            "形成结构化结论、对比依据与可直接落地的下一步建议",
        ]
        phases = [
            {"id": "p1", "title": "阶段 1 · 资料收集", "date_range": ""},
            {"id": "p2", "title": "阶段 2 · 结论产出", "date_range": ""},
        ]
        milestones = [
            {
                "id": "m1",
                "title": "资料收集与口径核对",
                "body": f"收集「{clean}」的一手资料、现有上下文与关键数据口径，排查信息缺口。",
                "criteria": "列出核实后的关键事实、来源与待确认边界",
                "flow": "research",
                "risk": "low",
                "enabled": True,
                "phase_id": "p1",
                "phase_title": "阶段 1 · 资料收集",
                "owner_type": "agent",
                "owner_label": "本地 Agent",
                "deps": [],
            },
            {
                "id": "m2",
                "title": "结构化结论与行动方案产出",
                "body": f"基于上一阶段素材形成「{clean}」最终结论报告与优先级行动建议。",
                "criteria": "输出结论先行报告，每条核心判断均有明确依据",
                "flow": "brief",
                "risk": "low",
                "enabled": True,
                "phase_id": "p2",
                "phase_title": "阶段 2 · 结论产出",
                "owner_type": "agent",
                "owner_label": "本地 Agent",
                "deps": ["m1"],
            },
        ]
    else:
        criteria = [
            f"明确产出对应「{title}」的完整可执行成果",
            "每项关键结论或交付物均附可核验的依据与状态说明",
        ]
        phases = [
            {"id": "p1", "title": "阶段 1 · 梳理与拆解", "date_range": ""},
            {"id": "p2", "title": "阶段 2 · 推进与交付", "date_range": ""},
        ]
        milestones = [
            {
                "id": "m1",
                "title": "拆解现状与执行路径",
                "body": f"围绕「{clean}」梳理现有材料、关键约束与可行做法。",
                "criteria": "给出清晰可落地的拆解结论与前置条件",
                "flow": "research",
                "risk": "low",
                "enabled": True,
                "phase_id": "p1",
                "phase_title": "阶段 1 · 梳理与拆解",
                "owner_type": "agent",
                "owner_label": "本地 Agent",
                "deps": [],
            },
            {
                "id": "m2",
                "title": "推进核心交付并完成核验",
                "body": f"按上一阶段确定的路径交付「{clean}」的核心成果并核对结果。",
                "criteria": "交付物完整可用，已对照目标核验通过",
                "flow": "brief",
                "risk": "write" if has_code else "low",
                "enabled": True,
                "phase_id": "p2",
                "phase_title": "阶段 2 · 推进与交付",
                "owner_type": "agent",
                "owner_label": "本地 Agent",
                "deps": ["m1"],
            },
        ]

    questions = []
    if len(clean) < 28 or not re.search(r"标准|指标|验收|格式|输出|交付|范围|优先", clean):
        questions.append({
            "id": "q_depth",
            "question": "推进过程中遇到非关键细节分歧时，默认怎么取舍？",
            "options": [
                {"label": "优先保证稳妥可验证，最小改动按时交付", "recommended": True},
                {"label": "优先追求覆盖全面，宁可多轮补齐细节", "recommended": False},
            ],
        })
    if has_external:
        questions.append({
            "id": "q_ext",
            "question": "涉及外部发布或发送动作时如何收口？",
            "options": [
                {"label": "先完成草稿与本地验证，外发前停下让我拍板", "recommended": True},
                {"label": "若已配置授权发布目标，验收通过后直接交付", "recommended": False},
            ],
        })

    return {
        "title": title,
        "scope": "org" if is_org_hint else "personal",
        "phases": phases,
        "report_schedule": "周三 / 周五 09:00 自动汇报进度与卡点",
        "summary": f"已按 2 层结构拆解为 {len(phases)} 个阶段、{len(milestones)} 项关联任务；汇报与预警全自动，外发催办与跨人委派均需人工一键确认。",
        "criteria": criteria,
        "boundaries": [
            "不擅自对外发送消息、发布内容或修改外部生产账号配置",
            "对外催办、新立项与跨人/跨 Agent 委派一律先停下请你一键确认",
        ],
        "questions": questions,
        "milestones": milestones,
        "source": "heuristic",
    }


def _fast_ai_goal_proposal(ctx_bundle: dict) -> dict | None:
    if (os.getenv("APLIOT_AGENT_MODE") or "auto").strip().lower() == "local":
        return None
    prov = ctx_bundle.get("fast_provider_cfg")
    use_ds = ctx_bundle.get("has_deepseek_key")
    store_root = ctx_bundle.get("store_root")
    cli_spec = ctx_bundle.get("cli_routing_spec")

    line_ctx = ctx_bundle.get("line_ctx") or {}
    team_members = ctx_bundle.get("team_members") or []
    team_caps = ctx_bundle.get("team_capabilities") or []
    ctx_summary = {
        "项目名称": ctx_bundle.get("line_name") or "",
        "项目说明": str(line_ctx.get("instructions") or "")[:600],
        "已有目录": bool(line_ctx.get("root_path")),
        "近期目标": [g["title"] for g in (ctx_bundle.get("recent_goals") or [])[:5]],
        "用户一句话意图": ctx_bundle.get("intent") or "",
    }
    if team_members:
        ctx_summary["团队成员目录"] = [
            {
                "member_id": m.get("id"),
                "name": m.get("display_name") or m.get("title"),
                "kind": m.get("member_kind") or "veeco_node",
            }
            for m in team_members[:12]
        ]
    if team_caps:
        ctx_summary["团队职能目录"] = [
            {"slug": c.get("slug"), "title": c.get("title")}
            for c in team_caps[:10]
        ]
    prompt = (
        "你是 Vixi（Veeco 目标工程助手）。请把用户的目标拆解为【结果导向（Outcome-First）】的 2 层直白结构（目标 → 2-3 个阶段分组 → 3-7 项带前后依赖的任务），不要使用 OKR / KR 术语。\n"
        "关键要求（Goal Engineering）：\n"
        "1. criteria 必须描述可验证的真实终态（Outcome）而非空泛过程，每条带 kind：\n"
        "   - diff：真实项目源码改动（verifier 可填关键文件/目录线索，anti_proxy 写明不可用临时隔离脚本代替）\n"
        "   - command：可在本机目录运行的验证命令（如 unittest/pytest/verify.sh，仅限只读/测试命令，verifier 填命令）\n"
        "   - artifact：需产出的持久化文件/截图/报告（verifier 填文件名或后缀）\n"
        "   - rubric：由独立评估器核对真实交付证据的语义标准\n"
        "   - human：必须由人工肉眼或真机拍板的终态（如视觉满意度、真机扫码）\n"
        "2. 若上下文提供了团队成员目录或职能目录，且任务明确需要同事配合，可将对应节点 owner_type 设为 external 并填入匹配的 owner_member_id、owner_capability 与 owner_label。\n"
        "请只输出一个 JSON 对象，不要附加 markdown 解释：\n"
        "{\n"
        '  "title": "精炼目标标题（<=40字）",\n'
        '  "scope": "personal 或 org",\n'
        '  "summary": "1-2句推进与验收策略说明",\n'
        '  "phases": [{"id":"p1","title":"阶段 1 · 短标题","date_range":""}],\n'
        '  "criteria": [{"id":"c1","text":"可核验终态标准","kind":"diff|command|artifact|rubric|human","verifier":"可选测试命令或路径线索","anti_proxy":"防假完成约束（如不可仅写报告未改源码）"}],\n'
        '  "boundaries": ["不做什么/何时必须停下问用户"],\n'
        '  "questions": [{"id":"q1","question":"仅存在真实分歧时提1-2题，否则[]","options":[{"label":"推荐做法","recommended":true},{"label":"备选做法","recommended":false}]}],\n'
        '  "milestones": [{"id":"m1","phase_id":"p1","title":"任务短标题","body":"具体交付要求","criteria":"本阶段验收标准","owner_type":"agent|external|me","owner_label":"本地 Agent 或 我 或 同事名","owner_member_id":"","owner_capability":"","deps":[],"flow":"research或build或brief","risk":"low或write或external"}]\n'
        "}\n"
        f"上下文：{pack(ctx_summary)}"
    )
    if not prov and not use_ds:
        # Support local CLI engines (Codex / Antigravity / Claude) when no API provider is configured!
        if cli_spec and store_root:
            try:
                from . import secretary_pulse
                cli_res = secretary_pulse._light_transport(
                    Path(store_root),
                    cli_spec,
                    time.monotonic() + 20.0,
                    pack(ctx_summary),
                    prompt,
                    "",
                    prompt,
                    (),
                )
                if cli_res and cli_res[0]:
                    parsed = _extract_json_block(cli_res[0])
                    if parsed and parsed.get("milestones"):
                        parsed["source"] = f"ai:{cli_spec.get('cli_id') or 'cli'}"
                        return parsed
            except Exception:
                return None
        return None
    payload = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.2, "max_tokens": 1800}
    try:
        if prov:
            payload["model"] = prov["model"]
            resp = providers.call_provider_chat(prov, payload, timeout=18)
        else:
            payload["model"] = os.getenv("APLIOT_DEEPSEEK_MODEL") or "deepseek-chat"
            resp = call_deepseek_chat(payload, timeout=18)
        choices = resp.get("choices") or []
        msg = choices[0].get("message") if choices and isinstance(choices[0], dict) else {}
        content = msg.get("content") if isinstance(msg, dict) else ""
        parsed = _extract_json_block(content)
        if not parsed or not parsed.get("milestones"):
            return None
        parsed["source"] = "ai"
        return parsed
    except Exception:
        return None


def read_goal_propose_context(db, store_root: Path | str | None, data: dict) -> dict:
    """Read SQLite state required for goal proposal so network calls happen outside transactions."""
    target_line = str(data.get("line") or "").strip()
    if not target_line:
        raise Problem("请选择所属组织线")
    line_row = one(db, "SELECT id,name FROM lines WHERE id=?", (target_line,))
    intent = field(data, "intent", 2000)
    due = str(data.get("due") or "").strip()[:20]
    scope = str(data.get("scope") or "").strip().lower()
    auto_sched = bool(data.get("auto_schedule_review", bool(due)))
    lctx = line_context.build_prompt_context(db, target_line, include_excerpts=False)
    recent_goals = rows(db, "SELECT id,title FROM goals WHERE line=? ORDER BY rowid DESC LIMIT 5", (target_line,))
    active_prov = providers.resolve_background_provider(db, store_root)
    fast_prov = active_prov if (active_prov and active_prov.get("key_configured")) else None
    ds_row = next((p for p in providers.list_providers(db, store_root).get("items", []) if p["id"] == "deepseek"), None)
    has_ds = bool(ds_row and ds_row.get("manually_configured") and ds_row.get("ready") and ds_row.get("worker_enabled") and ds_row.get("key_configured"))
    team_binding = {}
    team_members = []
    team_capabilities = []
    try:
        from . import team
        team_binding = team.get_line_team_binding(db, target_line)
        if team_binding.get("share_scope") == "org_shared" and team_binding.get("org_id"):
            tdir = team.list_directory(db, str(team_binding["org_id"]))
            team_members = tdir.get("members") or []
            team_capabilities = tdir.get("capabilities") or []
            if not scope:
                scope = "org"
    except Exception:
        pass
    cli_routing_spec = None
    if not fast_prov and not has_ds:
        try:
            from . import line_routing
            cand_spec = line_routing._resolve_routing_engine(db, store_root)
            if isinstance(cand_spec, dict) and cand_spec.get("kind") == "cli":
                cli_routing_spec = cand_spec
        except Exception:
            cli_routing_spec = None
    return {
        "line": target_line,
        "line_name": line_row["name"],
        "intent": intent,
        "due": due,
        "scope": scope,
        "auto_schedule_review": auto_sched,
        "line_ctx": lctx,
        "weekly_target": data.get("weekly_target"),
        "recent_goals": recent_goals,
        "fast_provider_cfg": fast_prov,
        "has_deepseek_key": has_ds,
        "cli_routing_spec": cli_routing_spec,
        "store_root": str(store_root) if store_root else "",
        "team_binding": team_binding,
        "team_members": team_members,
        "team_capabilities": team_capabilities,
    }


def build_goal_proposal(ctx_bundle: dict) -> dict:
    """Generate a structured Goal Proposal Card outside SQLite transactions."""
    scope = _normalize_scope(ctx_bundle.get("scope"), ctx_bundle["line"])
    target = weekly_goals.target_for(ctx_bundle["intent"], scope, ctx_bundle.get("weekly_target"))
    if target:
        return {**{k: ctx_bundle[k] for k in ("line", "line_name", "intent", "due")},
                "title": ctx_bundle["intent"].strip(), "scope": scope, "weekly_target": target,
                "summary": f"每周记录 {target} 次，从周一开始统计。", "autonomy": "checkpoint",
                "phases": [], "milestones": [], "criteria": [], "questions": [], "boundaries": [],
                "auto_schedule_review": False, "source": "weekly"}
    ai_raw = _fast_ai_goal_proposal(ctx_bundle)
    raw = ai_raw or _heuristic_goal_proposal(ctx_bundle["intent"], ctx_bundle.get("line_ctx"))
    title = str(raw.get("title") or "").strip()[:180] or ctx_bundle["intent"].splitlines()[0][:60]
    criteria = _normalize_criteria_list(raw.get("criteria"), "")
    metric_preview = "\n".join(c["text"] for c in criteria if c.get("checked", True))
    milestones = _normalize_milestones_list(raw.get("milestones"), title, metric_preview)
    phases = _normalize_phases_list(raw.get("phases"), milestones)
    scope = _normalize_scope(ctx_bundle.get("scope") or raw.get("scope"), ctx_bundle["line"])
    return {
        "line": ctx_bundle["line"],
        "line_name": ctx_bundle["line_name"],
        "intent": ctx_bundle["intent"],
        "title": title,
        "scope": scope,
        "phases": phases,
        "report_schedule": str(raw.get("report_schedule") or "周三 / 周五 09:00 自动汇报进度与卡点")[:80],
        "summary": str(raw.get("summary") or "")[:500],
        "criteria": criteria,
        "boundaries": _normalize_boundaries_list(raw.get("boundaries")),
        "questions": _normalize_questions_list(raw.get("questions")),
        "milestones": milestones,
        "autonomy": "auto",
        "due": ctx_bundle["due"],
        "auto_schedule_review": ctx_bundle["auto_schedule_review"],
        "source": str(raw.get("source") or "heuristic"),
    }


def propose_goal(db, store_root: Path | str | None, data: dict) -> dict:
    ctx_bundle = read_goal_propose_context(db, store_root, data)
    return build_goal_proposal(ctx_bundle)


def _format_criteria_metric(criteria: list[dict], fallback: str = "") -> str:
    checked = [c["text"] for c in criteria if c.get("checked", True) and str(c.get("text") or "").strip()]
    if not checked:
        checked = [c["text"] for c in criteria if str(c.get("text") or "").strip()]
    joined = "\n".join(checked).strip()
    return (joined or fallback or "按目标完成对应交付并附可核验依据")[:1000]


_CRITERION_KIND_LABELS = {
    "command": "命令实证",
    "diff": "代码Diff",
    "artifact": "交付产物",
    "rubric": "独立评估",
    "human": "人工核验",
}


def _has_structured_outcome_verifiers(criteria_raw) -> bool:
    norm = _normalize_criteria_list(criteria_raw, allow_empty=True)
    return any(c.get("kind") in ("command", "diff", "artifact") for c in norm)


def _goal_has_outcome_blocker(spec: dict) -> bool:
    criteria = _normalize_criteria_list(_safe_json_loads(spec.get("criteria_json"), []), allow_empty=True)
    req_c = [c for c in criteria if c.get("required", True)] or criteria
    # A task acknowledgement can arrive before the independent verifier finishes.
    # Legacy text-only goals still use their original final-review flow.
    if _has_structured_outcome_verifiers(criteria) and any(c.get("status") != "passed" for c in req_c):
        return True
    if any(c.get("status") == "failed" for c in req_c):
        return True
    approvals = _normalize_approvals_list(_safe_json_loads(spec.get("pending_approvals_json"), []))
    return any(a.get("kind") == "replan_decision" and a.get("status") == "pending" for a in approvals)


def _format_outcome_contract_block(criteria_raw, *, max_chars: int = 1200) -> str:
    norm = [
        c for c in _normalize_criteria_list(criteria_raw, allow_empty=True)
        if c.get("checked", True) and str(c.get("text") or "").strip()
    ]
    if not norm:
        return ""
    lines_out: list[str] = []
    used = 0
    for c in norm:
        klbl = _CRITERION_KIND_LABELS.get(str(c.get("kind") or "rubric"), "独立评估")
        req_lbl = "必达" if c.get("required", True) else "可选"
        ver = str(c.get("verifier") or "").strip()
        ap = str(c.get("anti_proxy") or "").strip()
        item = f"- [{klbl}·{req_lbl}] {c['text']}"
        if ver:
            item += f"（核验：{ver[:120]}）"
        if ap:
            item += f"；防假完成：{ap[:100]}"
        if used + len(item) + 1 > max_chars:
            break
        lines_out.append(item)
        used += len(item) + 1
    return "\n".join(lines_out).strip()


def _build_milestone_task_body(goal_row: dict, spec: dict, milestone: dict, prev_excerpt: str = "") -> str:
    criteria = _safe_json_loads(spec.get("criteria_json"), [])
    boundaries = _safe_json_loads(spec.get("boundaries_json"), [])
    questions = _safe_json_loads(spec.get("questions_json"), [])
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    m_pos = next((i + 1 for i, m in enumerate(milestones) if m.get("id") == milestone.get("id")), 1)
    parts = [
        f"【长期目标】{goal_row['title']}",
        f"【当前里程碑 {m_pos}/{max(1, len(milestones))}】{milestone['title']}",
        f"【本阶段具体任务】\n{milestone.get('body') or milestone['title']}",
    ]
    contract_block = _format_outcome_contract_block(criteria, max_chars=1200)
    if contract_block:
        parts.append("【总目标终态验收契约（独立评估器将自动实证核验）】\n" + contract_block)
    else:
        checked_criteria = [c["text"] for c in criteria if isinstance(c, dict) and c.get("checked", True) and c.get("text")]
        if checked_criteria:
            parts.append("【总目标成功标准】\n" + "\n".join(f"- {c}" for c in checked_criteria))
    answered = []
    for q in questions:
        ans = str(q.get("custom") or q.get("answer") or "").strip()
        if ans:
            answered.append(f"- {q.get('question')} → {ans}")
    if answered:
        parts.append("【用户已确认口径】\n" + "\n".join(answered))
    if boundaries:
        parts.append("【执行边界（严守）】\n" + "\n".join(f"- {b}" for b in boundaries))
    if prev_excerpt:
        parts.append(f"【上一里程碑交付摘要】\n{prev_excerpt[:1200]}")
    return "\n\n".join(parts)


def _dispatch_milestone_task(
    db,
    gid: str,
    m_idx: int,
    *,
    prev_task_id: str = "",
    prev_excerpt: str = "",
    auto_confirm: bool = True,
    agent: str = "auto",
) -> str:
    goal_row = dict(one(db, "SELECT * FROM goals WHERE id=?", (gid,)))
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if spec["weekly_target"]:
        return ""
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    if not (0 <= m_idx < len(milestones)):
        return ""
    m = milestones[m_idx]
    ext_key = f"goal:{gid}:m:{m['id']}:{uid()[:6]}" if m.get("task_id") else f"goal:{gid}:m:{m['id']}"
    existing = db.execute(
        "SELECT id FROM candidates WHERE line=? AND source=? AND external=?",
        (goal_row["line"], "目标:" + gid, ext_key),
    ).fetchone()
    if existing:
        return existing["id"]
    body = _build_milestone_task_body(goal_row, spec, m, prev_excerpt=prev_excerpt)
    flow = m.get("flow") if m.get("flow") in ("brief", "research", "build") else "auto"
    raw_m_title = strip_goal_title_prefix(str(m.get("title") or "").strip(), str(goal_row.get("title") or ""))
    task_title = (raw_m_title or str(m.get("title") or "").strip() or str(goal_row.get("title") or "未命名任务").strip())[:60]
    ms_crit = str(m.get("criteria") or "完成本里程碑交付并附核验依据").strip()
    contract_hint = _format_outcome_contract_block(_safe_json_loads(spec.get("criteria_json"), []), max_chars=900)
    cand_criteria = (
        f"【本里程碑交付要求】{ms_crit}\n【总目标终态验收契约（独立评估器将自动核验）】\n{contract_hint}"
        if contract_hint and not m.get("is_replan")
        else ms_crit
    )[:1500]
    cid = create_candidate(
        db,
        {
            "line": goal_row["line"],
            "goal": gid,
            "title": task_title,
            "body": body,
            "criteria": cand_criteria,
            "flow": flow,
            "_auto_flow_inferred": True,
            "agent": agent if agent else "auto",
            "reviewer": "auto",
        },
        source="目标:" + gid,
        external=ext_key,
    )
    if auto_confirm:
        confirm(db, [{"id": cid, "version": 1}])
        if prev_task_id:
            try:
                collab.create_link(
                    db,
                    goal_row["line"],
                    cid,
                    prev_task_id,
                    "context_ref",
                    score=0.9,
                    reason="同长期目标上一里程碑交付上下文",
                )
            except Exception:
                pass
        m["status"] = "running"
    else:
        m["status"] = "pending"
    m["task_id"] = cid
    milestones[m_idx] = m
    db.execute(
        "UPDATE goal_specs SET milestones_json=?,current_milestone=?,updated=? WHERE goal=?",
        (pack(milestones), m_idx, now(), gid),
    )
    return cid


def _maybe_create_due_schedule(db, line_id: str, gid: str, title: str, metric: str, due: str) -> str:
    clean_due = str(due or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", clean_due):
        return ""
    try:
        tz = schedules._resolve_tz("")
        y, mo, d = (int(x) for x in clean_due.split("-"))
        run_ts = int(datetime(y, mo, d, 9, 30, 0, tzinfo=tz).timestamp())
    except (ValueError, TypeError):
        return ""
    if run_ts <= now() + 60:
        return ""
    res = schedules.mutate(
        db,
        "create",
        {
            "line": line_id,
            "title": f"目标复盘 · {title[:40]}",
            "instructions": f"对照成功标准复盘长期目标「{title}」当前交付进展、未决风险与下一步建议。\n\n成功标准：\n{metric}",
            "repeat_kind": "once",
            "once_date": clean_due,
            "once_time": "09:30",
            "confirm_mode": "auto",
            "flow": "brief",
            "session_kind": "goal",
            "session_id": gid,
            "request_id": f"goal_due_{gid}",
        },
    )
    return str(res.get("id") or "")


def _parse_iso_date(raw: str) -> datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(s[:10], fmt)
        except ValueError:
            continue
    return None


def _short_md_date(raw: str) -> str:
    dt = _parse_iso_date(raw)
    if dt:
        return dt.strftime("%m/%d")
    s = str(raw or "").strip()
    return s[:10]


def _fmt_time_hm(ts: int) -> str:
    if not ts:
        return "刚刚"
    try:
        dt = datetime.fromtimestamp(ts)
        now_dt = datetime.now()
        if dt.date() == now_dt.date():
            return f"今天 {dt.strftime('%H:%M')}"
        return dt.strftime("%m/%d %H:%M")
    except Exception:
        return "刚刚"


def ensure_default_goal_spec(db, gid: str, title: str, metric: str, scope: str = "") -> None:
    """Create a lightweight default goal_specs row for legacy /api/goal or CEO channel goals."""
    exists = db.execute("SELECT 1 FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if exists:
        return
    stamp = now()
    g_row = db.execute("SELECT line FROM goals WHERE id=?", (gid,)).fetchone()
    line_id = str(g_row["line"] if g_row else "personal")
    resolved_scope = _normalize_scope(scope, line_id)
    start_date = datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")
    criteria = _normalize_criteria_list([], fallback_text=metric or title)
    milestones = _normalize_milestones_list([], goal_title=title, default_criteria=metric)
    phases = _normalize_phases_list([], milestones)
    db.execute(
        """INSERT INTO goal_specs(goal,status,autonomy,scope,start_date,phases_json,report_schedule,
           pm_feed_json,pending_approvals_json,criteria_json,boundaries_json,questions_json,
           milestones_json,current_milestone,schedule_id,revision,summary,created,updated)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            gid,
            "active",
            "auto",
            resolved_scope,
            start_date,
            pack(phases),
            "周三 / 周五 09:00 自动汇报进度与卡点",
            "[]",
            "[]",
            pack(criteria),
            pack(_normalize_boundaries_list([])),
            "[]",
            pack(milestones),
            0,
            "",
            1,
            "",
            stamp,
            stamp,
        ),
    )

    target = weekly_goals.target_for(title, resolved_scope)
    if target:
        due = one(db, "SELECT due FROM goals WHERE id=?", (gid,))["due"]
        if due and not weekly_goals.valid_date(due):
            raise Problem("请选择有效的目标截止日期")
        db.execute("UPDATE goal_specs SET weekly_target=?,milestones_json='[]' WHERE goal=?", (target, gid))


def launch_goal(db, data: dict) -> dict:
    """Create a structured Goal 2.0 and immediately launch initial local milestone (idempotent via request_id)."""
    target_line = str(data.get("line") or "").strip()
    if not target_line:
        raise Problem("请选择所属组织线")
    one(db, "SELECT id FROM lines WHERE id=?", (target_line,))
    req_id = str(data.get("request_id") or "").strip()[:120]
    req_key = f"goal_req:{target_line}:{req_id}" if req_id else ""
    if req_key:
        known = db.execute("SELECT value FROM meta WHERE key=?", (req_key,)).fetchone()
        if known and known["value"]:
            existing = db.execute("SELECT id FROM goals WHERE id=?", (known["value"],)).fetchone()
            if existing:
                detail = get_goal_detail(db, existing["id"])
                return {
                    "id": existing["id"],
                    "goal": detail,
                    "first_task_id": detail.get("active_task_id") or "",
                    "schedule_id": detail.get("schedule_id") or "",
                }

    title = field({"title": data.get("title") or ""}, "title", 180)
    summary = str(data.get("summary") or "").strip()[:500]
    due = str(data.get("due") or "").strip()[:20]
    scope = _normalize_scope(data.get("scope"), target_line)
    stamp = now()
    start_date = str(data.get("start_date") or datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")).strip()[:20]
    target = weekly_goals.target_for(title, scope, data.get("weekly_target"))
    if target:
        if not weekly_goals.valid_date(start_date) or (due and (not weekly_goals.valid_date(due) or due < start_date)):
            raise Problem("请选择有效的目标起止日期")
        gid = uid()
        db.execute("INSERT INTO goals VALUES(?,?,?,?,?)", (gid, target_line, title, f"每周本人记录 {target} 次", due))
        ensure_default_goal_spec(db, gid, title, title, scope)
        db.execute("UPDATE goal_specs SET start_date=?,weekly_target=?,milestones_json='[]',autonomy='checkpoint' WHERE goal=?", (start_date, target, gid))
        if req_key:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (req_key, gid))
        return {"id": gid, "goal": get_goal_detail(db, gid), "first_task_id": "", "schedule_id": ""}
    report_schedule = str(data.get("report_schedule") or "周三 / 周五 09:00 自动汇报进度与卡点").strip()[:80]
    autonomy = str(data.get("autonomy") or "auto").strip().lower()
    if autonomy not in GOAL_AUTONOMIES:
        raise Problem("无效的目标推进模式")
    criteria = _normalize_criteria_list(data.get("criteria"), fallback_text=str(data.get("metric") or ""))
    budget = _normalize_budget(data.get("budget"))
    metric = _format_criteria_metric(criteria, fallback=summary or title)
    boundaries = _normalize_boundaries_list(data.get("boundaries"))
    questions = _normalize_questions_list(data.get("questions"))
    milestones = _normalize_milestones_list(data.get("milestones"), goal_title=title, default_criteria=metric)
    phases = _normalize_phases_list(data.get("phases"), milestones)
    pending_approvals = _normalize_approvals_list(data.get("pending_approvals"))
    pm_feed = _normalize_pm_feed_list(data.get("pm_feed"))
    enabled_indices = [i for i, m in enumerate(milestones) if m.get("enabled", True)]
    if not enabled_indices:
        milestones[0]["enabled"] = True
        enabled_indices = [0]

    # Pick first unblocked local-agent milestone to dispatch (respecting human-in-the-loop for external delegations)
    launch_idx = next(
        (
            i for i in enabled_indices
            if milestones[i].get("status", "pending") == "pending"
            and not milestones[i].get("deps")
            and milestones[i].get("owner_type", "agent") != "external"
        ),
        enabled_indices[0],
    )
    should_dispatch = bool(data.get("launch_first", True)) and milestones[launch_idx].get("status", "pending") == "pending" and milestones[launch_idx].get("owner_type", "agent") != "external"

    gid = uid()
    db.execute("INSERT INTO goals VALUES(?,?,?,?,?)", (gid, target_line, title, metric, due))
    sched_id = ""
    if due and data.get("auto_schedule_review", True):
        sched_id = _maybe_create_due_schedule(db, target_line, gid, title, metric, due)
    db.execute(
        """INSERT INTO goal_specs(goal,status,autonomy,scope,start_date,phases_json,report_schedule,
           pm_feed_json,pending_approvals_json,criteria_json,boundaries_json,questions_json,
           milestones_json,current_milestone,schedule_id,revision,summary,created,updated,
           outcome_eval_json,replan_history_json,budget_json)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            gid,
            "active",
            autonomy,
            scope,
            start_date,
            pack(phases),
            report_schedule,
            pack(pm_feed),
            pack(pending_approvals),
            pack(criteria),
            pack(boundaries),
            pack(questions),
            pack(milestones),
            launch_idx,
            sched_id,
            1,
            summary,
            stamp,
            stamp,
            "{}",
            "[]",
            pack(budget),
        ),
    )
    if req_key:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (req_key, gid))
    first_tid = ""
    if should_dispatch:
        first_tid = _dispatch_milestone_task(
            db,
            gid,
            launch_idx,
            auto_confirm=True,
            agent=str(data.get("agent") or "auto"),
        )
    return {
        "id": gid,
        "goal": get_goal_detail(db, gid),
        "first_task_id": first_tid,
        "schedule_id": sched_id,
    }


def _compute_goal_tree_view(
    goal_row: dict,
    *,
    line_name: str,
    scope: str,
    start_date: str,
    raw_phases: list[dict],
    milestones: list[dict],
    tasks_for_goal: list[dict],
    pending_approvals: list[dict],
    pm_feed: list[dict],
    created: int,
) -> dict:
    gid = goal_row["id"]
    task_by_id = {t["id"]: t for t in tasks_for_goal}
    mapped_task_ids: set[str] = set()

    # Ensure every enabled milestone has a phase_id
    phases = [dict(p) for p in raw_phases if isinstance(p, dict) and p.get("id")]
    phase_by_id = {p["id"]: p for p in phases}
    if not phases:
        default_p = {"id": "p1", "title": "阶段 1 · 核心推进", "date_range": ""}
        phases.append(default_p)
        phase_by_id["p1"] = default_p

    nodes: list[dict] = []
    enabled_ms = [m for m in milestones if m.get("enabled", True)]
    for idx, m in enumerate(enabled_ms):
        mid = str(m.get("id") or f"m{idx + 1}")
        tid = str(m.get("task_id") or "")
        linked_t = task_by_id.get(tid) if tid else None
        if tid and linked_t:
            mapped_task_ids.add(tid)

        pid = str(m.get("phase_id") or "").strip()
        if not pid:
            pid = phases[0]["id"]
        elif pid not in phase_by_id:
            new_p = {
                "id": pid,
                "title": str(m.get("phase_title") or f"阶段 {len(phases) + 1}")[:80],
                "date_range": str(m.get("phase_date") or "")[:40],
            }
            phases.append(new_p)
            phase_by_id[pid] = new_p

        raw_st = str(m.get("status") or "pending").lower()
        if linked_t:
            tst = str(linked_t.get("status") or "").lower()
            if tst == "done":
                st = "done"
            elif tst == "blocked":
                st = "blocked"
            elif tst in ("running", "queued", "waiting", "publishing", "remote"):
                st = "running"
            else:
                st = raw_st
        else:
            st = raw_st if raw_st in ("done", "running", "blocked", "pending", "skipped") else "pending"
        node_status = "waiting" if st == "pending" else st

        owner_label = str(m.get("owner_label") or "").strip()
        owner_type = _normalize_owner_type(m.get("owner_type"), owner_label)
        if not owner_label:
            owner_label = _default_owner_label(owner_type)
        owner_tone = str(m.get("owner_tone") or _default_owner_tone(owner_type, owner_label))

        if node_status == "done":
            pct = 100
        elif m.get("progress") is not None:
            pct = max(0, min(100, int(m["progress"])))
        elif node_status == "blocked":
            pct = 20
        elif node_status == "running":
            pct = 50
        else:
            pct = 0

        deps = [str(d).strip() for d in (m.get("deps") or []) if str(d).strip()]
        wait_text = str(m.get("wait_text") or "").strip()
        due_txt = _short_md_date(m.get("due") or "")
        nodes.append({
            "id": mid,
            "task_id": tid,
            "phase_id": pid,
            "owner_type": owner_type,
            "owner_group": f"o_{owner_type}",
            "owner_label": owner_label,
            "owner_tone": owner_tone,
            "owner_member_id": str(m.get("owner_member_id") or ""),
            "owner_capability": str(m.get("owner_capability") or ""),
            "owner_feishu_open_id": str(m.get("owner_feishu_open_id") or ""),
            "delegation_id": str(m.get("delegation_id") or ""),
            "delegation_status": str(m.get("delegation_status") or ""),
            "title": str(m.get("title") or "").strip(),
            "body": str(m.get("body") or "").strip(),
            "status": node_status,
            "pct": pct,
            "due": due_txt,
            "raw_due": str(m.get("due") or ""),
            "deps": deps,
            "wait_text": wait_text,
            "reason": str(linked_t.get("reason") or "") if linked_t else "",
            "excerpt": str(m.get("excerpt") or (linked_t.get("delivery_excerpt") if linked_t else "") or "")[:240],
        })

    # Include any goal-linked tasks not referenced by milestones (excluding internal final_review)
    extra_tasks = [
        t for t in tasks_for_goal
        if t["id"] not in mapped_task_ids and str(t.get("external") or "") != f"goal:{gid}:final_review"
    ]
    if extra_tasks:
        extra_pid = phases[-1]["id"]
        for t in extra_tasks:
            tst = str(t.get("status") or "").lower()
            nst = "done" if tst == "done" else ("blocked" if tst == "blocked" else ("running" if tst in ("running", "queued", "waiting", "publishing", "remote") else "waiting"))
            nodes.append({
                "id": f"task_{t['id']}",
                "task_id": t["id"],
                "phase_id": extra_pid,
                "owner_type": "agent",
                "owner_group": "o_agent",
                "owner_label": "本地 Agent",
                "owner_tone": "",
                "title": strip_goal_title_prefix(str(t.get("title") or t["id"]), str(goal_row.get("title") or "")),
                "body": "",
                "status": nst,
                "pct": 100 if nst == "done" else (20 if nst == "blocked" else (50 if nst == "running" else 0)),
                "due": "",
                "raw_due": "",
                "deps": [],
                "wait_text": "",
                "reason": str(t.get("reason") or ""),
                "excerpt": str(t.get("delivery_excerpt") or "")[:240],
            })

    node_by_id = {n["id"]: n for n in nodes}
    children_map: dict[str, list[str]] = {n["id"]: [] for n in nodes}
    for n in nodes:
        valid_deps = [d for d in n["deps"] if d in node_by_id and d != n["id"]]
        n["deps"] = valid_deps
        for d in valid_deps:
            children_map[d].append(n["id"])

    # Compute downstream impact & status text & BFS risk chain
    risk_nodes: set[str] = set()
    risk_edges: set[str] = set()
    blocked_ids = [n["id"] for n in nodes if n["status"] == "blocked"]
    for bid in blocked_ids:
        risk_nodes.add(bid)
        queue = [bid]
        visited = {bid}
        while queue:
            cur = queue.pop(0)
            for nxt in children_map.get(cur, []):
                risk_edges.add(f"{cur}->{nxt}")
                risk_nodes.add(nxt)
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)

    def _count_all_downstream(nid: str) -> list[str]:
        res: list[str] = []
        q = list(children_map.get(nid, []))
        seen = set(q)
        while q:
            c = q.pop(0)
            res.append(c)
            for nxt in children_map.get(c, []):
                if nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)
        return res

    for n in nodes:
        up_nodes = [node_by_id[d] for d in n["deps"] if d in node_by_id]
        down_ids = _count_all_downstream(n["id"])
        down_nodes = [node_by_id[d] for d in down_ids if d in node_by_id]
        n["downstream_ids"] = down_ids
        if up_nodes:
            n["upstream_text"] = "、".join(
                (f"✓ {u['title']}" if u["status"] == "done" else u["title"]) for u in up_nodes
            )
        else:
            n["upstream_text"] = "无"
        if down_nodes:
            n["downstream_text"] = " → ".join(d["title"] for d in down_nodes[:3]) + ("…" if len(down_nodes) > 3 else "")
        else:
            n["downstream_text"] = "目标收口"

        if n["status"] == "done":
            n["status_text"] = "已完成"
        elif n["status"] == "blocked":
            if n["wait_text"]:
                n["status_text"] = f"{n['wait_text']} · 阻塞 {len(down_ids)} 项" if down_ids else n["wait_text"]
            elif n["reason"]:
                n["status_text"] = n["reason"][:24]
            else:
                n["status_text"] = f"卡点 · 阻塞 {len(down_ids)} 项" if down_ids else "等待处理"
        elif n["status"] == "running":
            n["status_text"] = f"推进中 · {n['pct']}%"
        else:
            unmet = [u for u in up_nodes if u["status"] != "done"]
            if unmet:
                if len(unmet) == 1:
                    n["status_text"] = f"待「{unmet[0]['title'][:10]}」完成后启动"
                else:
                    action_tail = "确认委派" if n["owner_type"] == "external" else "启动"
                    n["status_text"] = f"待前 {len(unmet)} 项就绪后{action_tail}"
            else:
                n["status_text"] = "待确认委派" if n["owner_type"] == "external" else "待启动"

    # Build Phase Branch summaries
    enriched_phases: list[dict] = []
    risk_branch_ids: set[str] = set()
    for p in phases:
        p_nodes = [n for n in nodes if n["phase_id"] == p["id"]]
        if not p_nodes and len(phases) > 1:
            continue
        p_total = len(p_nodes)
        p_done = sum(1 for n in p_nodes if n["status"] == "done")
        p_blk = sum(1 for n in p_nodes if n["status"] == "blocked")
        p_run = sum(1 for n in p_nodes if n["status"] == "running")
        p_pct = round(sum(n["pct"] for n in p_nodes) / p_total) if p_total else 0
        if p_blk > 0:
            p_st = "warn"
            p_sum = f"{p_done}/{p_total} · {p_blk} 处卡点"
        elif p_total > 0 and p_done == p_total:
            p_st = "ok"
            p_sum = f"{p_done}/{p_total} 已收口"
        elif p_run > 0 or p_done > 0:
            p_st = "accent"
            p_sum = f"{p_done}/{p_total} 推进中"
        else:
            p_st = "muted"
            p_sum = f"0/{p_total} 待启动"
        if any(n["id"] in risk_nodes for n in p_nodes):
            risk_branch_ids.add(p["id"])
        enriched_phases.append({
            "id": p["id"],
            "title": p["title"],
            "date": p.get("date_range") or "",
            "pct": p_pct,
            "status": p_st,
            "summary": p_sum,
            "done": p_done,
            "total": p_total,
            "blocked": p_blk,
        })

    # Build Owner Branch summaries
    owner_meta = [
        ("o_agent", "agent", "本地 Agent"),
        ("o_external", "external", "外部协作（同事 / Agent）"),
        ("o_me", "me", "我自己（决策与拍板）"),
    ]
    enriched_owners: list[dict] = []
    for og_id, o_type, og_title in owner_meta:
        o_nodes = [n for n in nodes if n["owner_type"] == o_type]
        if not o_nodes:
            continue
        o_total = len(o_nodes)
        o_done = sum(1 for n in o_nodes if n["status"] == "done")
        o_blk = sum(1 for n in o_nodes if n["status"] == "blocked")
        o_run = sum(1 for n in o_nodes if n["status"] == "running")
        o_wait = o_total - o_done - o_blk - o_run
        o_pct = round(sum(n["pct"] for n in o_nodes) / o_total) if o_total else 0
        bits = []
        if o_done:
            bits.append(f"{o_done} 完成")
        if o_run:
            bits.append(f"{o_run} 推进")
        if o_blk:
            bits.append(f"{o_blk} 卡点")
        if o_wait:
            bits.append(f"{o_wait} 待锁")
        o_st = "warn" if o_blk > 0 else ("ok" if o_done == o_total else ("accent" if o_run > 0 else "muted"))
        if any(n["id"] in risk_nodes for n in o_nodes):
            risk_branch_ids.add(og_id)
        enriched_owners.append({
            "id": og_id,
            "owner_type": o_type,
            "title": og_title,
            "date": f"{o_total} 项",
            "pct": o_pct,
            "status": o_st,
            "summary": " · ".join(bits) if bits else f"0/{o_total}",
            "done": o_done,
            "total": o_total,
            "blocked": o_blk,
        })

    # Time progress & remaining days
    due_dt = _parse_iso_date(goal_row.get("due") or "")
    start_dt = _parse_iso_date(start_date) or (datetime.fromtimestamp(created) if created else None)
    now_dt = datetime.now()
    days_left = None
    time_pct = None
    date_range_text = ""
    if due_dt:
        days_left = (due_dt.date() - now_dt.date()).days
        if start_dt and due_dt > start_dt:
            total_span = max(1.0, (due_dt - start_dt).total_seconds())
            elapsed = max(0.0, min(total_span, (now_dt - start_dt).total_seconds()))
            time_pct = int(round((elapsed / total_span) * 100))
        else:
            time_pct = 100 if days_left <= 0 else 50
        s_lbl = start_dt.strftime("%m/%d") if start_dt else ""
        d_lbl = due_dt.strftime("%m/%d")
        date_range_text = f"{s_lbl} → {d_lbl}" if s_lbl else f"截止 {d_lbl}"

    total_n = len(nodes)
    done_n = sum(1 for n in nodes if n["status"] == "done")
    running_n = sum(1 for n in nodes if n["status"] == "running")
    blocked_n = sum(1 for n in nodes if n["status"] == "blocked")
    waiting_n = sum(1 for n in nodes if n["status"] == "waiting")
    pct_overall = round((done_n / total_n) * 100) if total_n else 0

    if risk_nodes:
        risk_chain_ids = sorted({gid, *risk_nodes, *risk_branch_ids})
    else:
        risk_chain_ids = []

    # Synthesize auto-approval suggestion ONLY if an external node is blocked and no approval exists for it yet
    approvals_out = [dict(a) for a in pending_approvals]
    existing_ap_nodes = {a.get("node_id") for a in approvals_out if a.get("node_id")}
    for n in nodes:
        if n["status"] == "blocked" and n["owner_type"] == "external" and n["id"] not in existing_ap_nodes:
            down_cnt = len(n.get("downstream_ids") or [])
            approvals_out.append({
                "id": f"auto_nudge_{n['id']}",
                "kind": "nudge",
                "node_id": n["id"],
                "task_id": n.get("task_id") or "",
                "title": f"待确认 · 催办 {n['owner_label']}",
                "target": n["owner_label"],
                "wait_text": n.get("wait_text") or "等待中",
                "desc": f"「{n['title']}」" + (f"阻塞下游 {down_cnt} 项，拟发提醒：" if down_cnt else "当前受阻，拟发跟进提醒："),
                "preview_text": f"辛苦看下「{n['title']}」，确认完成后即可继续推进下游事项，预计很快可收口～",
                "channel": "feishu",
                "status": "pending",
                "created": created or now(),
                "updated": created or now(),
            })

    active_pending_approvals = [a for a in approvals_out if a.get("status") == "pending"]

    # Automatic Vixi briefing (calm prose)
    pace_txt = ""
    if time_pct is not None:
        if pct_overall + 5 < time_pct:
            pace_txt = f"，略慢于时间进度（{time_pct}%）"
        elif pct_overall >= time_pct + 5:
            pace_txt = f"，快于时间进度（{time_pct}%）"
        else:
            pace_txt = f"，与时间进度（{time_pct}%）基本持平"
    active_node = next((n for n in nodes if n["status"] == "running"), None)
    blocked_node = next((n for n in nodes if n["status"] == "blocked"), None)
    tail_bits = []
    if active_node:
        tail_bits.append(f"「{active_node['title']}」正推进至 {active_node['pct']}%")
    if blocked_node:
        tail_bits.append(f"「{blocked_node['title']}」（{blocked_node['owner_label']}）存在卡点")
    if not tail_bits and done_n == total_n and total_n > 0:
        tail_bits.append("全部关联任务已完成，可核对收口")
    auto_briefing = (
        f"当前完成 {done_n}/{total_n}（{pct_overall}%）{pace_txt}。"
        + ("；".join(tail_bits) + "。" if tail_bits else "所有阶段节奏正常。")
    )

    next_gate_node = next(
        (n for n in nodes if n["status"] == "waiting" and n.get("deps")),
        None,
    )
    if next_gate_node:
        if next_gate_node["owner_type"] == "external":
            next_hint = f"下一步：前置就绪后，将请你确认委派「{next_gate_node['title']}」给 {next_gate_node['owner_label']}。"
        else:
            next_hint = f"下一步：前置就绪后，将自动解锁「{next_gate_node['title']}」（{next_gate_node['owner_label']}）。"
    else:
        next_hint = ""

    scope_label = f"团队 · {line_name}" if scope == "org" else "个人"

    return {
        "scope": scope,
        "scope_label": scope_label,
        "line_name": line_name,
        "start_date": start_date,
        "date_range_text": date_range_text,
        "time_pct": time_pct,
        "days_left": days_left,
        "pct": pct_overall,
        "phases": enriched_phases,
        "owners": enriched_owners,
        "nodes": nodes,
        "status_counts": {
            "done": done_n,
            "running": running_n,
            "blocked": blocked_n,
            "waiting": waiting_n,
        },
        "risk_chain_ids": risk_chain_ids,
        "risk_dep_edges": sorted(risk_edges),
        "pending_approvals": approvals_out,
        "pending_approvals_count": len(active_pending_approvals),
        "pm_feed": pm_feed,
        "auto_briefing": auto_briefing,
        "next_hint": next_hint,
    }


def _archive_goal_task_matters(db, task_ids: list[str], *, stamp: int, verify_source: str = "manual") -> int:
    """Record verification and archive any unarchived bot_matters linked to the given goal task IDs."""
    clean_ids = [str(tid or "").strip() for tid in (task_ids or []) if str(tid or "").strip()]
    if not clean_ids:
        return 0
    archived = 0
    for tid in clean_ids:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{tid}", str(stamp)))
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{tid}", str(stamp)))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{tid}", verify_source))
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:explicit:{tid}",))
        try:
            mat_rows = rows(
                db,
                """SELECT DISTINCT m.id
                   FROM bot_matters m
                   LEFT JOIN bot_matter_links l ON l.matter_id = m.id
                   WHERE m.bucket != 'archived'
                     AND (m.source_fingerprint = ? OR (l.source_kind = 'task' AND l.source_id = ?))""",
                (f"task:{tid}", tid),
            )
            for mr in mat_rows:
                mid = str(mr["id"])
                db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"verify:matter:{mid}", verify_source))
                db.execute("DELETE FROM meta WHERE key=?", (f"verify:explicit:matter:{mid}",))
                db.execute(
                    "UPDATE bot_matters SET bucket='archived', sub_bucket='archived', one_line_meta='', revision=revision+1, updated_at=? WHERE id=?",
                    (stamp, mid),
                )
                archived += 1
        except Exception:
            pass
    return archived


def _pending_verify_matter_map(db) -> dict[str, dict]:
    """Return `{task_id: {matter_id, revision}}` for currently active `todo/verify` task matters."""
    out: dict[str, dict] = {}
    try:
        m_rows = rows(
            db,
            "SELECT id, source_fingerprint, revision FROM bot_matters WHERE bucket='todo' AND sub_bucket='verify'",
        )
        for r in m_rows:
            fp = str(r.get("source_fingerprint") or "")
            if fp.startswith("task:") and fp[5:].strip():
                tid = fp[5:].strip()
                out[tid] = {"matter_id": str(r["id"]), "revision": int(r.get("revision") or 1)}
        l_rows = rows(
            db,
            """SELECT l.source_id, m.id AS matter_id, m.revision
               FROM bot_matter_links l
               JOIN bot_matters m ON m.id = l.matter_id
               WHERE l.source_kind='task' AND m.bucket='todo' AND m.sub_bucket='verify'""",
        )
        for r in l_rows:
            tid = str(r.get("source_id") or "").strip()
            if tid and tid not in out:
                out[tid] = {"matter_id": str(r["matter_id"]), "revision": int(r.get("revision") or 1)}
    except Exception:
        pass
    return out


def _enrich_goal_row(
    goal_row: dict,
    spec_row: dict | None,
    tasks_for_goal: list[dict],
    cands_for_goal: list[dict],
    *,
    line_name: str = "",
    pending_verify_by_task: dict[str, dict] | None = None,
) -> dict:
    gid = goal_row["id"]
    resolved_line_name = line_name or goal_row.get("line") or "个人工作"
    if spec_row:
        spec_d = dict(spec_row)
        criteria = _normalize_criteria_list(_safe_json_loads(spec_d.get("criteria_json"), []), allow_empty=True)
        boundaries = _safe_json_loads(spec_d.get("boundaries_json"), [])
        questions = _safe_json_loads(spec_d.get("questions_json"), [])
        milestones = _safe_json_loads(spec_d.get("milestones_json"), [])
        raw_phases = _safe_json_loads(spec_d.get("phases_json"), [])
        pending_approvals = _normalize_approvals_list(_safe_json_loads(spec_d.get("pending_approvals_json"), []))
        pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec_d.get("pm_feed_json"), []))
        outcome_eval = _safe_json_loads(spec_d.get("outcome_eval_json"), {})
        replan_history = _normalize_replan_history(_safe_json_loads(spec_d.get("replan_history_json"), []))
        budget = _normalize_budget(_safe_json_loads(spec_d.get("budget_json"), {}))
        status = spec_d["status"] if spec_d.get("status") in GOAL_STATUSES else "active"
        autonomy = spec_d["autonomy"] if spec_d.get("autonomy") in GOAL_AUTONOMIES else "auto"
        scope = _normalize_scope(spec_d.get("scope"), goal_row.get("line") or "")
        start_date = str(spec_d.get("start_date") or "")
        report_schedule = str(spec_d.get("report_schedule") or "周三 / 周五 09:00 自动汇报进度与卡点")
        current_milestone = int(spec_d.get("current_milestone") or 0)
        schedule_id = spec_d.get("schedule_id") or ""
        revision = int(spec_d.get("revision") or 1)
        summary = spec_d.get("summary") or ""
        created = int(spec_d.get("created") or 0)
        updated = int(spec_d.get("updated") or 0)
    else:
        criteria = _normalize_criteria_list([], fallback_text=goal_row.get("metric") or "")
        boundaries = []
        questions = []
        milestones = []
        raw_phases = []
        pending_approvals = []
        pm_feed = []
        outcome_eval = {}
        replan_history = []
        budget = _normalize_budget({})
        has_blocked = any(t["status"] == "blocked" for t in tasks_for_goal)
        has_active = any(t["status"] in ("queued", "running", "waiting", "publishing", "remote") for t in tasks_for_goal)
        all_done = bool(tasks_for_goal) and all(t["status"] == "done" for t in tasks_for_goal)
        status = "blocked" if has_blocked else ("active" if has_active else ("review" if all_done else "active"))
        autonomy = "auto"
        scope = _normalize_scope("", goal_row.get("line") or "")
        start_date = ""
        report_schedule = "周三 / 周五 09:00 自动汇报进度与卡点"
        current_milestone = 0
        schedule_id = ""
        revision = 1
        summary = ""
        created = 0
        updated = 0

    task_by_id = {t["id"]: t for t in tasks_for_goal}
    for m in milestones:
        tid = m.get("task_id") or ""
        if tid and tid in task_by_id:
            st = task_by_id[tid]["status"]
            if st == "done":
                m["status"] = "done"
            elif st == "blocked":
                m["status"] = "blocked"
            elif st in ("queued", "running", "waiting", "publishing", "remote"):
                m["status"] = "running"

    enabled_ms = [m for m in milestones if m.get("enabled", True)]
    if enabled_ms:
        done_ms = sum(1 for m in enabled_ms if m.get("status") == "done")
        total_ms = len(enabled_ms)
    else:
        done_ms = sum(1 for t in tasks_for_goal if t["status"] == "done")
        total_ms = len(tasks_for_goal)

    active_task = next((t for t in tasks_for_goal if t["status"] in ("running", "queued", "waiting", "publishing")), None)
    blocked_task = next((t for t in tasks_for_goal if t["status"] == "blocked"), None)
    final_review_task = next(
        (t for t in tasks_for_goal if str(t.get("external") or "") == f"goal:{gid}:final_review"),
        None,
    )
    pending_cands = [c for c in cands_for_goal if c["status"] == "pending"]
    if status == "active" and blocked_task and not active_task:
        status = "blocked"

    tree_view = _compute_goal_tree_view(
        goal_row,
        line_name=resolved_line_name,
        scope=scope,
        start_date=start_date,
        raw_phases=raw_phases,
        milestones=milestones,
        tasks_for_goal=tasks_for_goal,
        pending_approvals=pending_approvals,
        pm_feed=pm_feed,
        created=created,
    )
    blocked_nodes_count = tree_view["status_counts"]["blocked"]
    pv_map = pending_verify_by_task if isinstance(pending_verify_by_task, dict) else {}
    pending_verify_count = 0
    for nd in tree_view["nodes"]:
        ntid = str(nd.get("task_id") or "").strip()
        pv = pv_map.get(ntid) if ntid else None
        nd["pending_verify"] = bool(pv)
        nd["verify_matter_id"] = str(pv["matter_id"]) if pv else ""
        nd["verify_matter_revision"] = int(pv["revision"]) if pv else 0
        if pv:
            pending_verify_count += 1
    if final_review_task and final_review_task["id"] in pv_map:
        pending_verify_count += 1

    enriched = {
        **goal_row,
        "status": status,
        "autonomy": autonomy,
        "scope": tree_view["scope"],
        "scope_label": tree_view["scope_label"],
        "line_name": tree_view["line_name"],
        "start_date": tree_view["start_date"],
        "date_range_text": tree_view["date_range_text"],
        "time_pct": tree_view["time_pct"],
        "days_left": tree_view["days_left"],
        "pct": tree_view["pct"],
        "report_schedule": report_schedule,
        "phases": tree_view["phases"],
        "owners": tree_view["owners"],
        "nodes": tree_view["nodes"],
        "status_counts": tree_view["status_counts"],
        "risk_chain_ids": tree_view["risk_chain_ids"],
        "risk_dep_edges": tree_view["risk_dep_edges"],
        "pending_approvals": tree_view["pending_approvals"],
        "pending_approvals_count": tree_view["pending_approvals_count"],
        "pending_verify_count": pending_verify_count,
        "pm_feed": tree_view["pm_feed"],
        "auto_briefing": tree_view["auto_briefing"],
        "next_hint": tree_view["next_hint"],
        "criteria": criteria,
        "outcome_eval": outcome_eval,
        "outcome_summary": _compute_outcome_summary(criteria, outcome_eval, budget),
        "replan_history": replan_history,
        "budget": budget,
        "boundaries": boundaries,
        "questions": questions,
        "milestones": milestones,
        "current_milestone": current_milestone,
        "schedule_id": schedule_id,
        "revision": revision,
        "summary": summary,
        "created": created,
        "updated": updated,
        "done_count": done_ms,
        "total_count": total_ms,
        "task_done_count": sum(1 for t in tasks_for_goal if t["status"] == "done"),
        "task_total_count": len(tasks_for_goal),
        "blocked_count": max(sum(1 for t in tasks_for_goal if t["status"] == "blocked"), blocked_nodes_count),
        "pending_candidates_count": len(pending_cands),
        "active_task_id": active_task["id"] if active_task else "",
        "active_task_title": active_task["title"] if active_task else "",
        "active_task_status": active_task["status"] if active_task else "",
        "blocked_task_id": blocked_task["id"] if blocked_task else "",
        "blocked_task_reason": blocked_task.get("reason") or "" if blocked_task else "",
        "final_review_task_id": final_review_task["id"] if final_review_task else "",
    }

    if spec_row and spec_row.get("weekly_target"):
        view = weekly_goals.progress(spec_row, goal_row["due"], datetime.fromtimestamp(now()).date())
        count, target = view["count"], view["target"]
        period = "截止当周" if view["last_day"] < view["today"] else "本周"
        enriched.update(weekly=view, pct=min(100, count * 100 // target), total_count=target, done_count=count,
                        status=spec_row["status"], summary=f"每周目标 {target} 次，已达标 {view['weeks_met']} 周",
                        autonomy="checkpoint", milestones=[], phases=[], nodes=[], owners=[], criteria=[], boundaries=[],
                        pm_feed=[], pending_approvals=[], pending_approvals_count=0, report_schedule="",
                        auto_briefing=f"{period}本人已记录 {count}/{target} 次", metric=f"每周本人记录 {target} 次",
                        status_counts=dict.fromkeys(tree_view["status_counts"], 0), risk_chain_ids=[], risk_dep_edges=[],
                        next_hint="按实际完成日期记录", final_review_task_id="",
                        active_task_id="", blocked_task_id="", pending_verify_count=0, blocked_count=0)
    return enriched


def list_enriched_goals(db) -> list[dict]:
    g_rows = rows(db, "SELECT * FROM goals ORDER BY rowid DESC")
    if not g_rows:
        return []
    line_names = {r["id"]: r["name"] for r in rows(db, "SELECT id,name FROM lines")}
    specs = {r["goal"]: r for r in rows(db, "SELECT * FROM goal_specs")}
    t_rows = rows(
        db,
        """SELECT t.id,t.status,t.reason,t.updated,c.goal,c.title,c.external
           FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal IS NOT NULL AND c.goal!=''""",
    )
    c_rows = rows(
        db,
        "SELECT id,goal,title,status FROM candidates WHERE goal IS NOT NULL AND goal!=''",
    )
    t_by_goal: dict[str, list[dict]] = {}
    for t in t_rows:
        t_by_goal.setdefault(t["goal"], []).append(t)
    c_by_goal: dict[str, list[dict]] = {}
    for c in c_rows:
        c_by_goal.setdefault(c["goal"], []).append(c)
    pv_map = _pending_verify_matter_map(db)
    return [
        _enrich_goal_row(
            g,
            specs.get(g["id"]),
            t_by_goal.get(g["id"], []),
            c_by_goal.get(g["id"], []),
            line_name=line_names.get(g["line"], g["line"]),
            pending_verify_by_task=pv_map,
        )
        for g in g_rows
    ]


def get_goal_detail(db, gid: str) -> dict:
    g = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    line_row = db.execute("SELECT name FROM lines WHERE id=?", (g["line"],)).fetchone()
    line_name = str(line_row["name"] if line_row else g["line"])
    spec = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    spec_dict = dict(spec) if spec else None
    t_rows = rows(
        db,
        """SELECT t.id,t.status,t.stage,t.reason,t.updated,c.goal,c.title,c.external,
           (SELECT substr(d.body,1,500) FROM deliveries d WHERE d.task=t.id LIMIT 1) AS delivery_excerpt
           FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=? ORDER BY t.created ASC""",
        (gid,),
    )
    c_rows = rows(db, "SELECT id,goal,title,status FROM candidates WHERE goal=? ORDER BY created ASC", (gid,))
    enriched = _enrich_goal_row(
        g,
        spec_dict,
        t_rows,
        c_rows,
        line_name=line_name,
        pending_verify_by_task=_pending_verify_matter_map(db),
    )
    enriched["tasks"] = t_rows
    enriched["pending_candidates"] = [c for c in c_rows if c["status"] == "pending"]
    try:
        from . import team
        tb = team.get_line_team_binding(db, g["line"])
        enriched["team_binding"] = tb
        deleg_rows = rows(db, "SELECT * FROM team_delegations WHERE goal_id=? ORDER BY updated_at DESC", (gid,))
        enriched["delegations"] = deleg_rows
        deleg_by_id = {d["id"]: d for d in deleg_rows}
        deleg_by_node = {}
        for d in deleg_rows:
            if d.get("goal_node_id") and d["goal_node_id"] not in deleg_by_node:
                deleg_by_node[d["goal_node_id"]] = d
        for n in enriched.get("nodes") or []:
            dl = deleg_by_id.get(n.get("delegation_id") or "") or deleg_by_node.get(n.get("id") or "")
            if dl:
                n["delegation_id"] = dl["id"]
                n["delegation_status"] = dl["status"]
                if dl.get("delivery_summary") and not n.get("excerpt"):
                    n["excerpt"] = str(dl["delivery_summary"])[:240]
    except Exception:
        enriched["team_binding"] = {"line_id": g["line"], "share_scope": "personal", "org_id": "", "shared_line_id": ""}
        enriched["delegations"] = []
    return enriched


def _advance_goal_after_node_done(
    db,
    gid: str,
    *,
    prev_task_id: str = "",
    prev_excerpt: str = "",
) -> dict:
    """Unlock next ready milestone(s) or final review once a milestone node reaches `done`."""
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row:
        return {"dispatched_task_id": ""}
    spec = dict(spec_row)
    if spec["weekly_target"] or spec["status"] in ("paused", "done", "archived"):
        return {"dispatched_task_id": ""}
    stamp = now()
    milestones = _safe_json_loads(spec["milestones_json"], [])
    done_ids = {m.get("id") for m in milestones if m.get("status") == "done"}

    def _deps_ready(m: dict) -> bool:
        deps = m.get("deps") or []
        return all(d in done_ids for d in deps if d)

    ready_indices = [
        i for i, m in enumerate(milestones)
        if m.get("enabled", True) and m.get("status") == "pending" and _deps_ready(m)
    ]
    next_idx = next(
        (i for i in ready_indices if milestones[i].get("owner_type", "agent") != "me"),
        ready_indices[0] if ready_indices else -1,
    )
    if next_idx >= 0:
        nxt_m = milestones[next_idx]
        if nxt_m.get("owner_type") == "me":
            db.execute(
                "UPDATE goal_specs SET status='active',summary=?,revision=revision+1,updated=? WHERE goal=?",
                (f"前置已完成，待你推进「{nxt_m.get('title')}」", stamp, gid),
            )
            return {"dispatched_task_id": ""}
        if nxt_m.get("owner_type") == "external":
            approvals = _normalize_approvals_list(_safe_json_loads(spec.get("pending_approvals_json"), []))
            if not any(a.get("node_id") == nxt_m.get("id") and a.get("status") == "pending" for a in approvals):
                approvals.insert(0, {
                    "id": f"del_{nxt_m.get('id')}_{uid()[:6]}",
                    "kind": "delegate",
                    "node_id": str(nxt_m.get("id") or ""),
                    "task_id": "",
                    "delegation_id": str(nxt_m.get("delegation_id") or ""),
                    "title": f"待确认 · 委派给 {nxt_m.get('owner_label') or '外部协作'}",
                    "target": str(nxt_m.get("owner_label") or "外部协作"),
                    "wait_text": "前置已就绪",
                    "desc": f"前置依赖已全部完成，拟将「{nxt_m.get('title')}」委派给 {nxt_m.get('owner_label') or '外部协作'}：",
                    "preview_text": str(nxt_m.get("body") or nxt_m.get("title") or "")[:360],
                    "channel": "team",
                    "status": "pending",
                    "created": stamp,
                    "updated": stamp,
                })
            db.execute(
                "UPDATE goal_specs SET pending_approvals_json=?,summary=?,revision=revision+1,updated=? WHERE goal=?",
                (pack(approvals), f"前置已就绪，待你确认委派「{nxt_m.get('title')}」", stamp, gid),
            )
            return {"dispatched_task_id": ""}
        if spec["autonomy"] == "auto":
            dtid = _dispatch_milestone_task(db, gid, next_idx, prev_task_id=prev_task_id, prev_excerpt=prev_excerpt, auto_confirm=True)
            db.execute("UPDATE goal_specs SET status='active',revision=revision+1,updated=? WHERE goal=?", (stamp, gid))
            return {"dispatched_task_id": dtid}
        _dispatch_milestone_task(db, gid, next_idx, prev_task_id=prev_task_id, prev_excerpt=prev_excerpt, auto_confirm=False)
        db.execute(
            "UPDATE goal_specs SET status='blocked',summary=?,revision=revision+1,updated=? WHERE goal=?",
            ("上一里程碑已完成，等待你在待确认中放行下一里程碑", stamp, gid),
        )
        return {"dispatched_task_id": ""}

    if any(m.get("enabled", True) and m.get("status") not in ("done", "skipped") for m in milestones):
        return {"dispatched_task_id": ""}

    enabled_ms = [m for m in milestones if m.get("enabled", True)]
    enabled_done = [m for m in enabled_ms if m.get("status") == "done"]
    has_agent_deliverables = any(bool(m.get("task_id")) for m in enabled_done)
    raw_criteria = _safe_json_loads(spec["criteria_json"], [])
    has_structured_eval = _has_structured_outcome_verifiers(raw_criteria)
    has_final = db.execute(
        "SELECT id FROM candidates WHERE goal=? AND external=?",
        (gid, f"goal:{gid}:final_review"),
    ).fetchone()
    if (
        not has_structured_eval
        and len(enabled_ms) >= 2
        and not has_final
        and len(enabled_done) >= 2
        and has_agent_deliverables
    ):
        goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
        criteria = raw_criteria
        criteria_txt = "\n".join(f"- {c['text']}" for c in criteria if c.get("checked", True)) or goal_row["metric"]
        summary_lines = "\n".join(
            f"- {m['title']}：{m.get('excerpt') or '已完成'}" for m in enabled_ms
        )
        cid = create_candidate(
            db,
            {
                "line": goal_row["line"],
                "goal": gid,
                "title": f"终验：{goal_row['title'][:32]}",
                "body": f"请汇总检查目标「{goal_row['title']}」各里程碑交付产物，逐条核对是否满足下列成功标准，给出结论与实际证据摘要。\n\n【成功标准】\n{criteria_txt}\n\n【里程碑产出】\n{summary_lines}",
                "criteria": "逐条对照目标成功标准给出证据与未决项清单",
                "flow": "brief",
                "_auto_flow_inferred": True,
                "agent": "auto",
                "reviewer": "auto",
            },
            source="目标:" + gid,
            external=f"goal:{gid}:final_review",
        )
        confirm(db, [{"id": cid, "version": 1}])
        for m in enabled_ms:
            if m.get("task_id"):
                try:
                    collab.create_link(db, goal_row["line"], cid, m["task_id"], "context_ref", score=0.95, reason="终验汇总里程碑产物")
                except Exception:
                    pass
        db.execute(
            "UPDATE goal_specs SET status='active',summary='里程碑全部交付，正在自动终验核对…',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
        return {"dispatched_task_id": cid}
    if spec.get("status") == "blocked" and _goal_has_outcome_blocker(spec):
        return {"dispatched_task_id": ""}
    review_summary = (
        "所有里程碑已交付，正在按终态验收契约独立评估…"
        if has_structured_eval
        else "所有里程碑已交付，待你确认达成"
    )
    db.execute(
        "UPDATE goal_specs SET status='review',summary=?,revision=revision+1,updated=? WHERE goal=?",
        (review_summary, stamp, gid),
    )
    return {"dispatched_task_id": ""}


def on_goal_delegation_updated(
    db,
    delegation_row: dict,
    *,
    actor_name: str = "",
    via: str = "veeco",
    note: str = "",
) -> dict:
    """Sync a team_delegations state change back onto its Goal Tree node and unlock downstream DAG."""
    gid = str(delegation_row.get("goal_id") or "").strip()
    if not gid:
        return {"updated": False, "dispatched_task_id": ""}
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row:
        return {"updated": False, "dispatched_task_id": ""}
    spec = dict(spec_row)
    if spec["weekly_target"] or spec["status"] in ("done", "archived"):
        return {"updated": False, "dispatched_task_id": ""}

    deleg_id = str(delegation_row.get("id") or "").strip()
    node_id = str(delegation_row.get("goal_node_id") or "").strip()
    d_status = str(delegation_row.get("status") or "").strip().lower()
    summary = str(delegation_row.get("delivery_summary") or "").strip()
    reject_reason = str(delegation_row.get("reject_reason") or "").strip()
    peer = str(actor_name or delegation_row.get("peer_display_name") or "协作方").strip()
    via_txt = (
        "通过飞书卡片"
        if via == "feishu_card"
        else ("通过飞书私聊回复" if via == "lark_cli_reply" else "在 Veeco 团队端")
    )

    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    m_idx = next(
        (i for i, m in enumerate(milestones) if (deleg_id and m.get("delegation_id") == deleg_id) or (node_id and m.get("id") == node_id)),
        -1,
    )
    if m_idx < 0:
        return {"updated": False, "dispatched_task_id": ""}

    m = milestones[m_idx]
    m["delegation_id"] = deleg_id
    m["delegation_status"] = d_status
    if delegation_row.get("peer_member_id"):
        m["owner_member_id"] = str(delegation_row["peer_member_id"])
    if delegation_row.get("peer_display_name") and m.get("owner_label") in ("", "外部协作", "协作方·待指派"):
        m["owner_label"] = str(delegation_row["peer_display_name"])

    stamp = now()
    approvals = _normalize_approvals_list(_safe_json_loads(spec.get("pending_approvals_json"), []))
    pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))
    goal_status = spec["status"]
    feed_msg = ""
    feed_kind = "action"

    if d_status == "pending_accept":
        m["status"] = "running"
        m["progress"] = 15
        if via == "feishu_card":
            m["wait_text"] = "已推送飞书卡 · 待接单"
            feed_msg = f"已向 {peer} 推送飞书委派交互卡（「{m['title']}」），对方点击确认接单或交付后将自动刷新树图。"
        elif via == "lark_cli_user":
            m["wait_text"] = "已发个人飞书 · 待确认"
            feed_msg = f"未配置企业应用，已自动降级通过本机个人飞书（lark-cli）向 {peer} 发送「{m['title']}」私聊提醒（不含卡片按钮回调）。"
        else:
            m["wait_text"] = "已委派 · 待对方接单"
    elif d_status in ("accepted", "running"):
        m["status"] = "running"
        m["progress"] = max(int(m.get("progress") or 0), 45)
        m["wait_text"] = "对方已接单推进中"
        if goal_status == "blocked":
            goal_status = "active"
        feed_msg = f"{peer} {via_txt}确认接单「{m['title']}」，正在推进中。" + (f"（{note}）" if note else "")
    elif d_status == "waiting_review":
        m["status"] = "running"
        m["progress"] = 85
        m["wait_text"] = "已提交交付 · 待你验收"
        if summary:
            m["excerpt"] = summary[:360]
        if not any(a.get("kind") == "verify_delegation" and a.get("delegation_id") == deleg_id and a.get("status") == "pending" for a in approvals):
            approvals.insert(0, {
                "id": f"ver_{m['id']}_{uid()[:6]}",
                "kind": "verify_delegation",
                "node_id": str(m.get("id") or ""),
                "task_id": "",
                "delegation_id": deleg_id,
                "title": f"待验收 · {peer} 已提交「{m['title'][:24]}」",
                "target": peer,
                "wait_text": "待你验收",
                "desc": f"{peer} 已提交脱敏交付摘要，确认通过后将自动点亮节点并解锁下游任务：",
                "preview_text": (summary or "对方已确认完成该委派节点。")[:500],
                "channel": "team",
                "status": "pending",
                "created": stamp,
                "updated": stamp,
            })
        feed_msg = f"{peer} {via_txt}提交了「{m['title']}」的交付摘要，已置顶到上方待验收区。"
    elif d_status == "completed":
        m["status"] = "done"
        m["progress"] = 100
        m["wait_text"] = ""
        if summary:
            m["excerpt"] = summary[:360]
        for ap in approvals:
            if ap.get("status") == "pending" and (ap.get("node_id") == m.get("id") or ap.get("delegation_id") == deleg_id):
                ap["status"] = "sent"
                ap["updated"] = stamp
        if goal_status == "blocked":
            goal_status = "active"
        feed_msg = f"{peer} {via_txt}已完成「{m['title']}」并交付，已自动检查解锁下游节点。"
    elif d_status == "rejected":
        m["status"] = "blocked"
        m["progress"] = 20
        m["wait_text"] = "对方退回委派"
        if reject_reason:
            m["excerpt"] = reject_reason[:360]
        goal_status = "blocked"
        feed_kind = "alert"
        feed_msg = f"{peer} {via_txt}退回了委派「{m['title']}」：{reject_reason or '暂无法承接'}。"
    elif d_status == "canceled":
        m["status"] = "pending"
        m["progress"] = 0
        m["wait_text"] = "委派已撤回"
        m["delegation_id"] = ""

    if feed_msg:
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": feed_kind,
            "time_label": _fmt_time_hm(stamp),
            "body": feed_msg,
            "created": stamp,
        })

    milestones[m_idx] = m
    db.execute(
        """UPDATE goal_specs
           SET status=?, milestones_json=?, pending_approvals_json=?, pm_feed_json=?, revision=revision+1, updated=?
           WHERE goal=?""",
        (goal_status, pack(milestones), pack(approvals), pack(pm_feed[-40:]), stamp, gid),
    )

    dispatched_tid = ""
    if d_status == "completed":
        adv = _advance_goal_after_node_done(db, gid, prev_excerpt=summary)
        dispatched_tid = str(adv.get("dispatched_task_id") or "")
    return {"updated": True, "dispatched_task_id": dispatched_tid}


def on_goal_task_finished(db, tid: str) -> None:
    """Advance autonomous Goal milestones when a goal-linked task finishes."""
    cand = db.execute("SELECT id,line,goal,title,external FROM candidates WHERE id=?", (tid,)).fetchone()
    if not cand or not cand["goal"]:
        return
    t_row = db.execute("SELECT status FROM tasks WHERE id=?", (tid,)).fetchone()
    if t_row and str(t_row["status"] or "") != "done":
        return
    gid = cand["goal"]
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row:
        return
    spec = dict(spec_row)
    if spec["weekly_target"] or spec["status"] in ("paused", "done", "archived"):
        return
    deliv = db.execute("SELECT body FROM deliveries WHERE task=?", (tid,)).fetchone()
    excerpt = str(deliv["body"] if deliv else "")[:500]
    stamp = now()

    if str(cand["external"] or "") == f"goal:{gid}:final_review":
        cur_ms = _safe_json_loads(spec.get("milestones_json"), [])
        if (
            spec.get("status") == "blocked"
            or _goal_has_outcome_blocker(spec)
            or any(m.get("enabled", True) and m.get("status") not in ("done", "skipped") for m in cur_ms)
        ):
            return
        db.execute(
            "UPDATE goal_specs SET status='review',summary=?,revision=revision+1,updated=? WHERE goal=?",
            (f"终验核对完成，待你确认达成：{excerpt[:180]}" if excerpt else "终验核对完成，待你确认达成", stamp, gid),
        )
        return

    milestones = _safe_json_loads(spec["milestones_json"], [])
    matched_idx = next((i for i, m in enumerate(milestones) if m.get("task_id") == tid), -1)
    if matched_idx >= 0:
        milestones[matched_idx]["status"] = "done"
        milestones[matched_idx]["progress"] = 100
        if excerpt:
            milestones[matched_idx]["excerpt"] = excerpt[:360]
        db.execute("UPDATE goal_specs SET milestones_json=?,updated=? WHERE goal=?", (pack(milestones), stamp, gid))

    _advance_goal_after_node_done(db, gid, prev_task_id=tid, prev_excerpt=excerpt)


def on_goal_task_verified(db, tid: str, *, verify_source: str = "manual") -> dict:
    """Sync explicit task verification back to its parent Goal so verified goals never stay stuck in review."""
    clean_tid = str(tid or "").strip()
    if not clean_tid:
        return {"updated": False, "goal_id": "", "completed": False}
    cand = db.execute("SELECT id,line,goal,title,external FROM candidates WHERE id=?", (clean_tid,)).fetchone()
    if not cand or not cand["goal"]:
        return {"updated": False, "goal_id": "", "completed": False}
    gid = str(cand["goal"])
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row:
        return {"updated": False, "goal_id": gid, "completed": False}
    spec = dict(spec_row)
    if spec["weekly_target"] or spec["status"] in ("done", "archived"):
        return {"updated": False, "goal_id": gid, "completed": False}

    stamp = now()
    ext = str(cand["external"] or "")
    pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))

    if ext == f"goal:{gid}:final_review":
        if _goal_has_outcome_blocker(spec):
            return {"updated": False, "goal_id": gid, "completed": False}
        criteria = _safe_json_loads(spec.get("criteria_json"), [])
        for c in criteria:
            c["checked"] = True
        milestones = _safe_json_loads(spec.get("milestones_json"), [])
        for m in milestones:
            if m.get("enabled", True) and m.get("status") not in ("done", "skipped"):
                m["status"] = "done"
                m["progress"] = 100
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": "action",
            "time_label": _fmt_time_hm(stamp),
            "body": "终验任务已验收通过，目标已自动标记达成并归档关联待验收事项。",
            "created": stamp,
        })
        db.execute(
            """UPDATE goal_specs
               SET status='done', criteria_json=?, milestones_json=?, summary='终验已通过，目标达成',
                   pm_feed_json=?, revision=revision+1, updated=?
               WHERE goal=?""",
            (pack(criteria), pack(milestones), pack(pm_feed[-40:]), stamp, gid),
        )
        done_tids = [
            str(r["id"])
            for r in rows(
                db,
                "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=? AND t.status='done'",
                (gid,),
            )
        ]
        _archive_goal_task_matters(db, done_tids, stamp=stamp, verify_source=verify_source or "manual")
        return {"updated": True, "goal_id": gid, "completed": True}

    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    matched_idx = next((i for i, m in enumerate(milestones) if m.get("task_id") == clean_tid), -1)
    updated_ms = False
    if matched_idx >= 0 and milestones[matched_idx].get("status") != "done":
        milestones[matched_idx]["status"] = "done"
        milestones[matched_idx]["progress"] = 100
        db.execute(
            "UPDATE goal_specs SET milestones_json=?, revision=revision+1, updated=? WHERE goal=?",
            (pack(milestones), stamp, gid),
        )
        _advance_goal_after_node_done(db, gid, prev_task_id=clean_tid)
        updated_ms = True
        spec = dict(db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone())

    # If the goal is already waiting in review AND its final_review task (when present) was already verified/acked
    # AND no unfinished tasks or unarchived `verify` / `recent_done` matters remain for this goal, auto-complete cleanly.
    if spec.get("status") == "review" and not _goal_has_outcome_blocker(spec):
        final_row = db.execute(
            "SELECT id FROM candidates WHERE goal=? AND external=?",
            (gid, f"goal:{gid}:final_review"),
        ).fetchone()
        final_ready = True
        if final_row:
            final_acked = db.execute(
                "SELECT value FROM meta WHERE key=?",
                (f"ack:done:{final_row['id']}",),
            ).fetchone()
            final_ready = bool(final_acked and str(final_acked["value"] or "").strip())
        if final_ready:
            goal_task_rows = rows(
                db,
                "SELECT c.id, COALESCE(t.status, '') AS status FROM candidates c LEFT JOIN tasks t ON t.id=c.id WHERE c.goal=?",
                (gid,),
            )
            goal_tids = [str(r["id"]) for r in goal_task_rows]
            all_tasks_done = all(str(r.get("status") or "") in ("", "done") for r in goal_task_rows)
            open_mat_tids: set[str] = set()
            if goal_tids:
                placeholders = ",".join("?" for _ in goal_tids)
                for mr in rows(
                    db,
                    f"""SELECT c.id AS task_id
                        FROM bot_matters m
                        LEFT JOIN bot_matter_links l ON l.matter_id = m.id AND l.source_kind = 'task'
                        JOIN candidates c ON (m.source_fingerprint = ('task:' || c.id) OR l.source_id = c.id)
                        WHERE c.id IN ({placeholders})
                          AND m.bucket != 'archived'
                          AND m.sub_bucket IN ('verify', 'recent_done')""",
                    tuple(goal_tids),
                ):
                    open_mat_tids.add(str(mr["task_id"]))
            remaining = [t for t in goal_tids if t != clean_tid and t in open_mat_tids]
            if all_tasks_done and not remaining:
                criteria = _safe_json_loads(spec.get("criteria_json"), [])
                for c in criteria:
                    c["checked"] = True
                pm_feed.append({
                    "id": f"pm_{uid()[:8]}",
                    "role": "vixi",
                    "kind": "action",
                    "time_label": _fmt_time_hm(stamp),
                    "body": "全部交付项与终验均已验收通过，目标已自动标记达成。",
                    "created": stamp,
                })
                db.execute(
                    """UPDATE goal_specs
                       SET status='done', criteria_json=?, summary='目标已验收达成',
                           pm_feed_json=?, revision=revision+1, updated=?
                       WHERE goal=?""",
                    (pack(criteria), pack(pm_feed[-40:]), stamp, gid),
                )
                done_tids = [
                    str(r["id"])
                    for r in rows(
                        db,
                        "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=? AND t.status='done'",
                        (gid,),
                    )
                ]
                _archive_goal_task_matters(db, done_tids, stamp=stamp, verify_source=verify_source or "manual")
                return {"updated": True, "goal_id": gid, "completed": True}
    return {"updated": updated_ms, "goal_id": gid, "completed": False}


def reconcile_verified_review_goals(db, *, stamp: int | None = None) -> list[str]:
    """Auto-complete `status='review'` agent-backed goals whose linked tasks were already verified/acked."""
    cur_ts = int(stamp or now())
    completed_ids: list[str] = []
    try:
        review_specs = rows(db, "SELECT * FROM goal_specs WHERE status='review' AND weekly_target=0")
    except Exception:
        return completed_ids
    for spec in review_specs:
        gid = str(spec.get("goal") or "").strip()
        if not gid or _goal_has_outcome_blocker(spec):
            continue
        milestones = _safe_json_loads(spec.get("milestones_json"), [])
        enabled_ms = [m for m in milestones if m.get("enabled", True)]
        if enabled_ms and any(m.get("status") not in ("done", "skipped") for m in enabled_ms):
            continue
        t_rows = rows(
            db,
            """SELECT c.id, t.status,
                      (SELECT value FROM meta WHERE key = ('ack:done:' || c.id)) AS ack_done
               FROM candidates c
               JOIN tasks t ON t.id = c.id
               WHERE c.goal = ?""",
            (gid,),
        )
        if not t_rows:
            continue
        if any(str(r.get("status") or "") != "done" or not str(r.get("ack_done") or "").strip() for r in t_rows):
            continue
        tids = [str(r["id"]) for r in t_rows]
        placeholders = ",".join("?" for _ in tids)
        open_mats = rows(
            db,
            f"""SELECT m.id
                FROM bot_matters m
                LEFT JOIN bot_matter_links l ON l.matter_id = m.id AND l.source_kind = 'task'
                JOIN candidates c ON (m.source_fingerprint = ('task:' || c.id) OR l.source_id = c.id)
                WHERE c.id IN ({placeholders})
                  AND m.bucket != 'archived'
                  AND m.sub_bucket IN ('verify', 'recent_done')
                LIMIT 1""",
            tuple(tids),
        )
        if open_mats:
            continue
        criteria = _safe_json_loads(spec.get("criteria_json"), [])
        for c in criteria:
            c["checked"] = True
        pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": "action",
            "time_label": _fmt_time_hm(cur_ts),
            "body": "关联任务与终验均已验收完成，目标状态已自动同步为达成。",
            "created": cur_ts,
        })
        db.execute(
            """UPDATE goal_specs
               SET status='done', criteria_json=?, summary='目标已验收达成',
                   pm_feed_json=?, revision=revision+1, updated=?
               WHERE goal=?""",
            (pack(criteria), pack(pm_feed[-40:]), cur_ts, gid),
        )
        completed_ids.append(gid)
    return completed_ids


def on_goal_task_blocked(db, tid: str, reason: str = "") -> None:
    cand = db.execute("SELECT goal FROM candidates WHERE id=?", (tid,)).fetchone()
    if not cand or not cand["goal"]:
        return
    gid = cand["goal"]
    spec_row = db.execute("SELECT * FROM goal_specs WHERE goal=?", (gid,)).fetchone()
    if not spec_row or spec_row["weekly_target"] or spec_row["status"] in ("done", "archived", "paused"):
        return
    milestones = _safe_json_loads(spec_row["milestones_json"], [])
    for m in milestones:
        if m.get("task_id") == tid:
            m["status"] = "blocked"
            break
    short_reason = " ".join(str(reason or "").split())[:180]
    summary = f"推进受阻：{short_reason}" if short_reason else "推进受阻，需你拍板处理"
    db.execute(
        "UPDATE goal_specs SET status='blocked',milestones_json=?,summary=?,revision=revision+1,updated=? WHERE goal=?",
        (pack(milestones), summary, now(), gid),
    )


def update_goal(db, data: dict) -> dict:
    gid = str(data.get("id") or "").strip()
    if not gid:
        raise Problem("缺少目标 ID")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if spec["weekly_target"]:
        raise Problem("此目标按本人打卡记录跟踪，请打开打卡记录")
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    title = field({"title": data.get("title", goal_row["title"])}, "title", 180)
    summary = str(data.get("summary") if "summary" in data else spec["summary"]).strip()[:500]
    due = str(data.get("due") if "due" in data else goal_row["due"]).strip()[:20]
    scope = _normalize_scope(data.get("scope") if "scope" in data else spec.get("scope"), goal_row["line"])
    start_date = str(data.get("start_date") if "start_date" in data else spec.get("start_date") or "").strip()[:20]
    report_schedule = str(
        data.get("report_schedule") if "report_schedule" in data else (spec.get("report_schedule") or "周三 / 周五 09:00 自动汇报进度与卡点")
    ).strip()[:80]
    autonomy = str(data.get("autonomy") if "autonomy" in data else spec["autonomy"]).strip().lower()
    if autonomy not in GOAL_AUTONOMIES:
        raise Problem("无效的推进模式")
    criteria = (
        _normalize_criteria_list(data["criteria"], fallback_text=str(data.get("metric") or ""))
        if "criteria" in data
        else _safe_json_loads(spec["criteria_json"], [])
    )
    boundaries = (
        _normalize_boundaries_list(data["boundaries"])
        if "boundaries" in data
        else _safe_json_loads(spec["boundaries_json"], [])
    )
    milestones = (
        _normalize_milestones_list(data["milestones"], goal_title=title, default_criteria=goal_row["metric"])
        if "milestones" in data
        else _safe_json_loads(spec["milestones_json"], [])
    )
    phases = (
        _normalize_phases_list(data["phases"], milestones)
        if "phases" in data
        else _normalize_phases_list(_safe_json_loads(spec.get("phases_json"), []), milestones)
    )
    pending_approvals = (
        _normalize_approvals_list(data["pending_approvals"])
        if "pending_approvals" in data
        else _normalize_approvals_list(_safe_json_loads(spec.get("pending_approvals_json"), []))
    )
    metric = _format_criteria_metric(criteria, fallback=summary or title)
    sched_id = spec["schedule_id"] or ""
    if due and due != goal_row["due"] and data.get("auto_schedule_review", True) and not sched_id:
        sched_id = _maybe_create_due_schedule(db, goal_row["line"], gid, title, metric, due)

    db.execute("UPDATE goals SET title=?,metric=?,due=? WHERE id=?", (title, metric, due, gid))
    db.execute(
        """UPDATE goal_specs SET autonomy=?,scope=?,start_date=?,phases_json=?,report_schedule=?,
           pending_approvals_json=?,criteria_json=?,boundaries_json=?,milestones_json=?,
           schedule_id=?,summary=?,revision=revision+1,updated=? WHERE goal=?""",
        (
            autonomy,
            scope,
            start_date,
            pack(phases),
            report_schedule,
            pack(pending_approvals),
            pack(criteria),
            pack(boundaries),
            pack(milestones),
            sched_id,
            summary,
            now(),
            gid,
        ),
    )
    return {"id": gid, "goal": get_goal_detail(db, gid)}


def _try_dispatch_team_delegation_for_node(db, goal_row: dict, m: dict, *, gid: str) -> tuple[dict | None, str]:
    """Attempt to dispatch a real Org Hub team delegation for an external goal node."""
    try:
        from . import team
        binding = team.get_line_team_binding(db, goal_row["line"])
        if binding.get("share_scope") != "org_shared" or not binding.get("org_id") or binding.get("org_status") != "active":
            return None, "unbound_line"
        org_id = str(binding["org_id"])
        mem_id = str(m.get("owner_member_id") or "").strip()
        cap_slug = str(m.get("owner_capability") or "").strip()
        label = str(m.get("owner_label") or "").strip()
        if not mem_id and not cap_slug:
            resolved_id, _ = team._resolve_local_peer_hint(db, org_id, "", label)
            mem_id = resolved_id
        if not mem_id and not cap_slug:
            return None, "missing_member"
        deleg = team.create_outbound_delegation(
            db,
            line_id=goal_row["line"],
            title=str(m.get("title") or goal_row["title"]),
            brief=str(m.get("body") or m.get("title") or ""),
            criteria=str(m.get("criteria") or "完成目标节点交付并提交脱敏摘要"),
            due=str(m.get("due") or ""),
            target_member_id=mem_id,
            target_capability_slug=cap_slug,
            peer_label_hint=label,
            goal_id=gid,
            goal_node_id=str(m.get("id") or ""),
            auto_send=True,
        )
        return deleg, "team"
    except Exception as exc:
        return None, str(exc)[:120]


def _resolve_node_feishu_open_id(db, line_id: str, m: dict | None) -> str:
    if not m:
        return ""
    direct = str(m.get("owner_feishu_open_id") or "").strip()
    if direct:
        return direct
    try:
        from . import team
        binding = team.get_line_team_binding(db, line_id)
        if not binding.get("org_id"):
            return ""
        org_id = str(binding["org_id"])
        mem_id, _ = team._resolve_local_peer_hint(db, org_id, str(m.get("owner_member_id") or ""), str(m.get("owner_label") or ""))
        if not mem_id:
            return ""
        row = db.execute(
            "SELECT data_json FROM team_directory_cache WHERE org_id=? AND kind='member' AND item_id=?",
            (org_id, mem_id),
        ).fetchone()
        if row and row["data_json"]:
            info = _safe_json_loads(row["data_json"], {})
            ext = info.get("external_identity") if isinstance(info.get("external_identity"), dict) else {}
            return str(ext.get("feishu_open_id") or "").strip()
    except Exception:
        pass
    return ""


def handle_goal_approval(db, data: dict) -> dict:
    """Human-in-the-loop confirmation for goal nudge / delegation / verify cards."""
    gid = str(data.get("goal_id") or data.get("id") or "").strip()
    aid = str(data.get("approval_id") or "").strip()
    raw_action = str(data.get("action") or data.get("decision") or "confirm").strip().lower()
    action_aliases = {
        "approve": "confirm",
        "approved": "confirm",
        "accept": "confirm",
        "reject": "dismiss",
        "rejected": "dismiss",
        "ignore": "dismiss",
    }
    action = action_aliases.get(raw_action, raw_action)
    if not gid or not aid or action not in ("confirm", "manual", "dismiss"):
        raise Problem("无效的确认请求参数")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if spec["weekly_target"]:
        raise Problem("此目标按本人打卡记录跟踪，请打开打卡记录")
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    detail_before = get_goal_detail(db, gid)
    approvals = _normalize_approvals_list(detail_before.get("pending_approvals") or [])
    target_ap = next((a for a in approvals if a["id"] == aid), None)
    if not target_ap:
        raise Problem("未找到对应的待确认事项", 404)

    stamp = now()
    pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    dispatched_task_id = ""
    delegation_id = ""
    wake_team = False
    direct_feishu_nudge: dict | None = None
    delivery_channel = "local"

    if action == "confirm":
        target_ap["status"] = "sent"
        target_ap["updated"] = stamp
        if target_ap["kind"] == "verify_delegation":
            did = str(target_ap.get("delegation_id") or "").strip()
            if did:
                from . import team
                team.verify_outbound_delegation(db, did, decision="complete")
                wake_team = True
                delegation_id = did
                delivery_channel = "team"
                return {
                    "ok": True,
                    "goal": get_goal_detail(db, gid),
                    "delegation_id": delegation_id,
                    "delivery_channel": delivery_channel,
                    "wake_team_sync": wake_team,
                }
        elif target_ap["kind"] == "nudge":
            node_ref = next((m for m in milestones if m.get("id") == target_ap.get("node_id")), None)
            if node_ref:
                node_ref["wait_text"] = "已发催办 · 等待回复"
            did = str(target_ap.get("delegation_id") or (node_ref.get("delegation_id") if node_ref else "") or "").strip()
            preview_txt = str(target_ap.get("preview_text") or f"辛苦看下「{target_ap['title']}」的最新进展～").strip()
            if did:
                try:
                    from . import team
                    team.nudge_outbound_delegation(db, did, message=preview_txt)
                    wake_team = True
                    delegation_id = did
                    delivery_channel = "team_feishu"
                except Exception:
                    pass
            else:
                oid = _resolve_node_feishu_open_id(db, goal_row["line"], node_ref)
                if oid:
                    direct_feishu_nudge = {
                        "open_id": oid,
                        "text": preview_txt,
                        "goal_id": gid,
                        "target": target_ap.get("target") or "协作方",
                        "idempotency_key": f"veeco_ap_{aid[:30]}_{spec['revision']}",
                    }
                    delivery_channel = "feishu_direct"
            if delivery_channel == "team_feishu":
                body_msg = f"已按你的确认通过 Org Hub / 飞书向 {target_ap['target'] or '协作方'} 发出进度催办，对方回复后将自动刷新树图。"
            elif delivery_channel == "feishu_direct":
                body_msg = f"已按你的确认触发对 {target_ap['target'] or '协作方'} 的飞书催办提醒，收到回复后将自动更新状态。"
            else:
                body_msg = f"已按你的确认记录对 {target_ap['target'] or '协作方'} 的催办提醒（绑定团队共享线或飞书成员后可一键直发飞书卡片）。"
            pm_feed.append({
                "id": f"pm_{uid()[:8]}",
                "role": "vixi",
                "kind": "action",
                "time_label": _fmt_time_hm(stamp),
                "body": body_msg,
                "created": stamp,
            })
        elif target_ap["kind"] == "delegate":
            m_idx = next((i for i, m in enumerate(milestones) if m.get("id") == target_ap.get("node_id")), -1)
            if m_idx >= 0:
                m_ref = milestones[m_idx]
                deleg, reason_code = _try_dispatch_team_delegation_for_node(db, goal_row, m_ref, gid=gid)
                if deleg:
                    delegation_id = str(deleg["id"])
                    wake_team = True
                    delivery_channel = "team"
                    m_ref["delegation_id"] = delegation_id
                    m_ref["delegation_status"] = str(deleg.get("status") or "queued_outbox")
                    m_ref["status"] = "running"
                    m_ref["progress"] = 15
                    m_ref["wait_text"] = "已发出委派 · 待对方接单"
                    milestones[m_idx] = m_ref
                    pm_feed.append({
                        "id": f"pm_{uid()[:8]}",
                        "role": "vixi",
                        "kind": "action",
                        "time_label": _fmt_time_hm(stamp),
                        "body": f"已通过团队委派向 {deleg.get('peer_display_name') or m_ref.get('owner_label') or '协作方'} 发出「{m_ref['title']}」（自动推送 Veeco 收件箱 / 飞书卡片），对方确认接单或交付后将自动刷新树图。",
                        "created": stamp,
                    })
                else:
                    if not m_ref.get("task_id"):
                        dispatched_task_id = _dispatch_milestone_task(db, gid, m_idx, auto_confirm=True)
                        milestones = _safe_json_loads(one(db, "SELECT milestones_json FROM goal_specs WHERE goal=?", (gid,))["milestones_json"], [])
                    hint_tail = (
                        "（当前工作线未绑定团队共享线，已暂转本地跟踪任务；绑定共享线后可直发同事与飞书卡片）"
                        if reason_code == "unbound_line"
                        else "（未匹配到具体团队成员，已暂转本地跟踪任务；可在节点中指定组织成员直派）"
                    )
                    pm_feed.append({
                        "id": f"pm_{uid()[:8]}",
                        "role": "vixi",
                        "kind": "action",
                        "time_label": _fmt_time_hm(stamp),
                        "body": f"已按你的确认启动「{target_ap['title']}」{hint_tail}。",
                        "created": stamp,
                    })
        elif target_ap["kind"] == "replan_decision":
            from . import goal_evaluator
            failed_ids = [
                str(c.get("id") or "")
                for c in _normalize_criteria_list(_safe_json_loads(spec.get("criteria_json"), []), allow_empty=True)
                if c.get("status") == "failed"
            ]
            re_res = goal_evaluator.dispatch_remediation_milestone(
                db,
                gid,
                failed_criteria_ids=failed_ids,
                trigger="human_approved_replan",
                reason=str(data.get("note") or target_ap.get("desc") or "用户确认补课重跑未达标项"),
                reset_streaks=True,
            )
            dispatched_task_id = str(re_res.get("task_id") or "")
            fresh_spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
            milestones = _safe_json_loads(fresh_spec.get("milestones_json"), [])
            pm_feed = _normalize_pm_feed_list(_safe_json_loads(fresh_spec.get("pm_feed_json"), []))
        else:
            pm_feed.append({
                "id": f"pm_{uid()[:8]}",
                "role": "vixi",
                "kind": "action",
                "time_label": _fmt_time_hm(stamp),
                "body": f"已确认执行「{target_ap['title']}」。",
                "created": stamp,
            })
    elif action == "manual":
        target_ap["status"] = "manual"
        target_ap["updated"] = stamp
        if target_ap["kind"] == "verify_delegation" and target_ap.get("delegation_id"):
            from . import team
            team.verify_outbound_delegation(
                db,
                str(target_ap["delegation_id"]),
                decision="revision",
                note=str(data.get("note") or "请按验收口径补充完善后再提交"),
            )
            wake_team = True
            return {
                "ok": True,
                "goal": get_goal_detail(db, gid),
                "delegation_id": str(target_ap["delegation_id"]),
                "delivery_channel": "team",
                "wake_team_sync": True,
            }
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": "action",
            "time_label": _fmt_time_hm(stamp),
            "body": f"已将「{target_ap['title']}」转为由你亲自沟通；沟通完告诉我一句，我来更新节点进度。",
            "created": stamp,
        })
    else:
        target_ap["status"] = "dismissed"
        target_ap["updated"] = stamp

    db.execute(
        """UPDATE goal_specs SET pending_approvals_json=?,pm_feed_json=?,milestones_json=?,
           revision=revision+1,updated=? WHERE goal=?""",
        (pack(approvals), pack(pm_feed[-40:]), pack(milestones), stamp, gid),
    )
    return {
        "ok": True,
        "goal": get_goal_detail(db, gid),
        "dispatched_task_id": dispatched_task_id,
        "delegation_id": delegation_id,
        "delivery_channel": delivery_channel,
        "wake_team_sync": wake_team,
        "direct_feishu_nudge": direct_feishu_nudge,
    }


def add_goal_node(db, data: dict) -> dict:
    """Add a task node into a goal's 2-layer progress tree."""
    gid = str(data.get("goal_id") or data.get("id") or "").strip()
    if not gid:
        raise Problem("缺少目标 ID")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if spec["weekly_target"]:
        raise Problem("此目标按本人打卡记录跟踪，请打开打卡记录")
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    title = field({"title": data.get("title") or ""}, "title", 120)
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    phases = _normalize_phases_list(_safe_json_loads(spec.get("phases_json"), []), milestones)
    phase_id = str(data.get("phase_id") or (phases[-1]["id"] if phases else "p1")).strip()[:32]
    phase_title = str(data.get("phase_title") or "").strip()[:80]
    if not any(p["id"] == phase_id for p in phases):
        phases.append({"id": phase_id, "title": phase_title or f"阶段 {len(phases) + 1}", "date_range": ""})
    else:
        phase_title = next((p["title"] for p in phases if p["id"] == phase_id), phase_title)

    owner_label = str(data.get("owner_label") or "").strip()[:48]
    owner_member_id = str(data.get("owner_member_id") or "").strip()[:64]
    owner_capability = str(data.get("owner_capability") or "").strip()[:64]
    owner_feishu_open_id = str(data.get("owner_feishu_open_id") or "").strip()[:80]
    owner_type = _normalize_owner_type(
        data.get("owner_type") or ("external" if (owner_member_id or owner_capability) else ""),
        owner_label,
    )
    if not owner_label:
        owner_label = _default_owner_label(owner_type)
    deps = [str(d).strip()[:32] for d in (data.get("deps") or []) if str(d).strip()][:8] if isinstance(data.get("deps"), list) else []
    due = str(data.get("due") or "").strip()[:20]
    node_id = f"m_{uid()[:8]}"
    new_node = {
        "id": node_id,
        "title": title,
        "body": str(data.get("body") or title).strip()[:2000],
        "criteria": str(data.get("criteria") or "完成本节点交付并核验").strip()[:600],
        "flow": str(data.get("flow") or "auto").strip().lower() if str(data.get("flow") or "auto").strip().lower() in ("auto", "brief", "research", "build") else "auto",
        "risk": "external" if owner_type == "external" else "low",
        "enabled": True,
        "task_id": str(data.get("task_id") or "").strip(),
        "status": "pending",
        "excerpt": "",
        "phase_id": phase_id,
        "phase_title": phase_title,
        "phase_date": "",
        "owner_type": owner_type,
        "owner_label": owner_label,
        "owner_tone": _default_owner_tone(owner_type, owner_label),
        "owner_member_id": owner_member_id,
        "owner_capability": owner_capability,
        "owner_feishu_open_id": owner_feishu_open_id,
        "delegation_id": "",
        "delegation_status": "",
        "deps": deps,
        "due": due,
        "wait_text": "",
    }
    milestones.append(new_node)
    stamp = now()
    db.execute(
        "UPDATE goal_specs SET phases_json=?,milestones_json=?,revision=revision+1,updated=? WHERE goal=?",
        (pack(phases), pack(milestones), stamp, gid),
    )
    dispatched_tid = ""
    if bool(data.get("launch_now")) and owner_type != "external" and not new_node["task_id"]:
        dispatched_tid = _dispatch_milestone_task(db, gid, len(milestones) - 1, auto_confirm=True)
    return {"ok": True, "node_id": node_id, "task_id": dispatched_tid, "goal": get_goal_detail(db, gid)}


def update_goal_node(db, data: dict) -> dict:
    """Update a node's status/progress/owner/due or launch a pending local-agent node into a real task."""
    gid = str(data.get("goal_id") or data.get("id") or "").strip()
    nid = str(data.get("node_id") or "").strip()
    if not gid or not nid:
        raise Problem("缺少目标或节点 ID")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if spec["weekly_target"]:
        raise Problem("此目标按本人打卡记录跟踪，请打开打卡记录")
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    m_idx = next((i for i, m in enumerate(milestones) if m.get("id") == nid), -1)
    if m_idx < 0:
        raise Problem("未找到对应任务节点", 404)
    m = milestones[m_idx]
    stamp = now()
    launched_tid = ""

    if "status" in data:
        nst = str(data["status"] or "pending").strip().lower()
        if nst == "waiting":
            nst = "pending"
        if nst in ("pending", "running", "done", "blocked", "skipped"):
            m["status"] = nst
            if nst == "done":
                m["progress"] = 100
    if "progress" in data and data["progress"] is not None:
        try:
            m["progress"] = max(0, min(100, int(data["progress"])))
        except (ValueError, TypeError):
            pass
    if "due" in data:
        m["due"] = str(data["due"] or "").strip()[:20]
    if "owner_label" in data:
        lbl = str(data["owner_label"] or "").strip()[:48]
        otype = _normalize_owner_type(data.get("owner_type") or m.get("owner_type"), lbl)
        m["owner_type"] = otype
        m["owner_label"] = lbl or _default_owner_label(otype)
        m["owner_tone"] = _default_owner_tone(otype, m["owner_label"])
    if "owner_member_id" in data:
        m["owner_member_id"] = str(data.get("owner_member_id") or "").strip()[:64]
    if "owner_capability" in data:
        m["owner_capability"] = str(data.get("owner_capability") or "").strip()[:64]
    if "owner_feishu_open_id" in data:
        m["owner_feishu_open_id"] = str(data.get("owner_feishu_open_id") or "").strip()[:80]
    if "wait_text" in data:
        m["wait_text"] = str(data["wait_text"] or "").strip()[:80]
    if "deps" in data and isinstance(data["deps"], list):
        m["deps"] = [str(d).strip()[:32] for d in data["deps"] if str(d).strip() and str(d).strip() != nid][:8]

    wake_team = False
    delegation_id = str(m.get("delegation_id") or "")
    direct_feishu_nudge: dict | None = None
    pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))
    feed_changed = False

    if bool(data.get("delegate_now")):
        deleg, reason_code = _try_dispatch_team_delegation_for_node(db, goal_row, m, gid=gid)
        if not deleg:
            msg = (
                "当前工作线尚未绑定团队共享线，请先在「团队协作 → 共享工作线」绑定后再发起跨人委派"
                if reason_code == "unbound_line"
                else ("请先为该节点选择具体的团队成员或职能角色" if reason_code == "missing_member" else f"发起跨人委派失败：{reason_code}")
            )
            raise Problem(msg, 400)
        delegation_id = str(deleg["id"])
        wake_team = True
        m["delegation_id"] = delegation_id
        m["delegation_status"] = str(deleg.get("status") or "queued_outbox")
        m["status"] = "running"
        m["progress"] = 15
        m["wait_text"] = "已发出委派 · 待对方接单"
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": "action",
            "time_label": _fmt_time_hm(stamp),
            "body": f"已向 {deleg.get('peer_display_name') or m.get('owner_label') or '协作方'} 发出跨人委派「{m['title']}」（自动投递 Veeco 协同收件箱 / 飞书卡片）。",
            "created": stamp,
        })
        feed_changed = True
    elif bool(data.get("nudge_now")):
        nudge_msg = str(data.get("message") or f"辛苦看下「{m['title']}」的最新进展，确认完成后即可解锁下游任务～").strip()[:500]
        if delegation_id:
            from . import team
            team.nudge_outbound_delegation(db, delegation_id, message=nudge_msg)
            wake_team = True
            m["wait_text"] = "已发催办 · 等待回复"
            pm_feed.append({
                "id": f"pm_{uid()[:8]}",
                "role": "vixi",
                "kind": "action",
                "time_label": _fmt_time_hm(stamp),
                "body": f"已通过团队通道/飞书向 {m.get('owner_label') or '协作方'} 发送「{m['title']}」的进度提醒。",
                "created": stamp,
            })
            feed_changed = True
        else:
            oid = _resolve_node_feishu_open_id(db, goal_row["line"], m)
            if oid:
                direct_feishu_nudge = {
                    "open_id": oid,
                    "text": nudge_msg,
                    "goal_id": gid,
                    "target": m.get("owner_label") or "协作方",
                    "idempotency_key": f"veeco_nd_{nid[:26]}_{spec['revision']}",
                }
            m["wait_text"] = "已发催办 · 等待回复"
            pm_feed.append({
                "id": f"pm_{uid()[:8]}",
                "role": "vixi",
                "kind": "action",
                "time_label": _fmt_time_hm(stamp),
                "body": f"已记录对 {m.get('owner_label') or '协作方'} 的催办提醒" + ("并触发飞书消息。" if oid else "。"),
                "created": stamp,
            })
            feed_changed = True

    milestones[m_idx] = m
    next_goal_status = spec["status"]
    req_status = str(data.get("status") or "").strip().lower()
    if req_status in ("pending", "waiting", "running") and next_goal_status in ("review", "done"):
        next_goal_status = "active"
    if feed_changed or next_goal_status != spec["status"]:
        db.execute(
            "UPDATE goal_specs SET status=?,milestones_json=?,pm_feed_json=?,revision=revision+1,updated=? WHERE goal=?",
            (next_goal_status, pack(milestones), pack(pm_feed[-40:]), stamp, gid),
        )
    else:
        db.execute(
            "UPDATE goal_specs SET milestones_json=?,revision=revision+1,updated=? WHERE goal=?",
            (pack(milestones), stamp, gid),
        )

    if bool(data.get("launch_task")) and not m.get("task_id"):
        launched_tid = _dispatch_milestone_task(db, gid, m_idx, auto_confirm=True)
    elif req_status == "done":
        linked_tid = str(m.get("task_id") or "").strip()
        if linked_tid:
            t_row = db.execute("SELECT status FROM tasks WHERE id=?", (linked_tid,)).fetchone()
            if t_row and str(t_row["status"] or "") != "done":
                db.execute(
                    "UPDATE tasks SET status='done', reason='', wake=0, lease='', expires=0, updated=? WHERE id=?",
                    (stamp, linked_tid),
                )
                event(db, linked_tid, "delivered", "用户已在目标树手动验收完成")
                try:
                    from . import work_tracks
                    work_tracks.auto_sync_entity(db, "task", linked_tid)
                except Exception:
                    pass
            _archive_goal_task_matters(db, [linked_tid], stamp=stamp, verify_source="manual")
        adv = _advance_goal_after_node_done(db, gid, prev_excerpt=str(m.get("excerpt") or ""))
        launched_tid = str(adv.get("dispatched_task_id") or "")

    return {
        "ok": True,
        "task_id": launched_tid or str(m.get("task_id") or ""),
        "delegation_id": delegation_id,
        "wake_team_sync": wake_team,
        "direct_feishu_nudge": direct_feishu_nudge,
        "goal": get_goal_detail(db, gid),
    }


def goal_pm_chat(db, data: dict) -> dict:
    """Focused Vixi Project-Manager chat inside the right panel of a Goal Progress Tree."""
    gid = str(data.get("goal_id") or data.get("id") or "").strip()
    text = field({"text": data.get("text") or ""}, "text", 1200)
    if not gid:
        raise Problem("缺少目标 ID")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if spec["weekly_target"]:
        raise Problem("此目标按本人打卡记录跟踪，请打开打卡记录")
    detail = get_goal_detail(db, gid)
    stamp = now()
    time_lbl = _fmt_time_hm(stamp)

    pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))
    milestones = _safe_json_loads(spec.get("milestones_json"), [])
    phases = _normalize_phases_list(_safe_json_loads(spec.get("phases_json"), []), milestones)
    approvals = _normalize_approvals_list(detail.get("pending_approvals") or [])

    pm_feed.append({
        "id": f"pm_u_{uid()[:8]}",
        "role": "user",
        "kind": "chat",
        "time_label": time_lbl,
        "body": text,
        "created": stamp,
    })

    reply_body = ""
    reply_kind = "chat"
    mutated = False

    # 1. Natural language: add a new task node to tree
    m_add = re.search(r"(?:加一个|新增|添加|增加)(?:任务|节点)?[：:\s「『\"']*(.+?)[」』\"']*$", text)
    if m_add and not re.search(r"周报|简报|汇报|催", text):
        new_title = m_add.group(1).strip(" 。，,!！")[:80]
        if new_title:
            target_phase = phases[-1] if phases else {"id": "p1", "title": "阶段 1 · 核心推进", "date_range": ""}
            if not phases:
                phases.append(target_phase)
            owner_type = "me" if re.search(r"我自己|由我|我来", text) else ("external" if re.search(r"同事|飞书|外部|协作|agent", text, re.I) else "agent")
            owner_label = _default_owner_label(owner_type)
            nid = f"m_{uid()[:8]}"
            milestones.append({
                "id": nid,
                "title": new_title,
                "body": new_title,
                "criteria": "完成该节点交付并核验",
                "flow": "auto",
                "risk": "external" if owner_type == "external" else "low",
                "enabled": True,
                "task_id": "",
                "status": "pending",
                "excerpt": "",
                "phase_id": target_phase["id"],
                "phase_title": target_phase["title"],
                "phase_date": "",
                "owner_type": owner_type,
                "owner_label": owner_label,
                "owner_tone": _default_owner_tone(owner_type, owner_label),
                "deps": [],
                "due": "",
                "wait_text": "",
            })
            mutated = True
            reply_kind = "action"
            reply_body = f"已在「{target_phase['title']}」下新增节点「{new_title}」（执行方：{owner_label}），左侧树图已实时刷新。"

    # 2. Natural language: draft a nudge confirmation card (NEVER auto-send!)
    if not reply_body and re.search(r"催办|催一下|提醒.{1,12}", text):
        blocked_node = next((n for n in detail["nodes"] if n["status"] == "blocked"), None)
        target_lbl = blocked_node["owner_label"] if blocked_node else "外部协作方"
        node_title = blocked_node["title"] if blocked_node else goal_row["title"]
        ap_id = f"nudge_{uid()[:8]}"
        approvals.insert(0, {
            "id": ap_id,
            "kind": "nudge",
            "node_id": blocked_node["id"] if blocked_node else "",
            "task_id": blocked_node.get("task_id", "") if blocked_node else "",
            "title": f"待确认 · 催办 {target_lbl}",
            "target": target_lbl,
            "wait_text": "刚刚拟稿",
            "desc": f"针对「{node_title}」拟好提醒，确认后才会外发：",
            "preview_text": f"辛苦看下「{node_title}」的最新进展，确认后这边即可继续推进下游任务～",
            "channel": "feishu",
            "status": "pending",
            "created": stamp,
            "updated": stamp,
        })
        mutated = True
        reply_kind = "action"
        reply_body = f"已为你拟好给 {target_lbl} 的催办卡片并置顶到上方待确认区；按边界约定，外发前不会自动发送，等你一键确认。"

    # 3. Natural language: instant progress briefing / weekly report
    if not reply_body and re.search(r"周报|简报|汇报|总结|进度", text):
        sc = detail["status_counts"]
        blk_names = "、".join(n["title"] for n in detail["nodes"] if n["status"] == "blocked")
        run_names = "、".join(n["title"] for n in detail["nodes"] if n["status"] == "running")
        parts = [
            f"目标「{goal_row['title']}」当前总进度 {detail['pct']}%（已完成 {sc['done']}/{len(detail['nodes'])}，推进中 {sc['running']}，卡点 {sc['blocked']}，待解锁 {sc['waiting']}）。",
        ]
        if run_names:
            parts.append(f"正在推进：{run_names}。")
        if blk_names:
            parts.append(f"当前卡点：{blk_names}（建议优先确认上方催办或手动跟进）。")
        if detail.get("days_left") is not None:
            parts.append(f"距离截止日期还剩 {detail['days_left']} 天。")
        reply_kind = "briefing"
        reply_body = " ".join(parts)

    # 4. Default calm Vixi PM response grounded in real tree state
    if not reply_body:
        sc = detail["status_counts"]
        reply_body = (
            f"已记录在「{goal_row['title']}」推进流中。当前进度 {detail['pct']}%（{sc['done']}/{len(detail['nodes'])} 已完成"
            + (f"，{sc['blocked']} 处卡点" if sc["blocked"] else "")
            + "）。你可以直接说「加一个任务：…」「催一下协作方」或「出周报」让我实时调整树图与汇报。"
        )

    pm_feed.append({
        "id": f"pm_v_{uid()[:8]}",
        "role": "vixi",
        "kind": reply_kind,
        "time_label": _fmt_time_hm(stamp),
        "body": reply_body,
        "created": stamp,
    })

    db.execute(
        """UPDATE goal_specs SET phases_json=?,milestones_json=?,pending_approvals_json=?,
           pm_feed_json=?,revision=revision+1,updated=? WHERE goal=?""",
        (pack(phases), pack(milestones), pack(approvals), pack(pm_feed[-40:]), stamp, gid),
    )
    return {
        "ok": True,
        "mutated": mutated,
        "reply": reply_body,
        "goal": get_goal_detail(db, gid),
    }


def goal_action(db, data: dict) -> dict:
    gid = str(data.get("id") or "").strip()
    action = str(data.get("action") or "").strip().lower()
    if not gid or action not in ("checkin", "undo_checkin", "pause", "resume", "complete", "reopen", "reactivate", "archive", "unarchive", "delete"):
        raise Problem("未知的目标操作")
    goal_row = one(db, "SELECT * FROM goals WHERE id=?", (gid,))
    ensure_default_goal_spec(db, gid, goal_row["title"], goal_row["metric"])
    spec = dict(one(db, "SELECT * FROM goal_specs WHERE goal=?", (gid,)))
    if data.get("revision") is not None and int(data["revision"]) != int(spec["revision"]):
        raise Problem("目标已在其他终端更新，请刷新后重试", 409)

    stamp = now()
    cancel_ids: list[str] = []

    if spec["weekly_target"]:
        view = weekly_goals.progress(spec, goal_row["due"], datetime.fromtimestamp(stamp).date())
        if action in ("checkin", "undo_checkin"):
            weekly_goals.record(db, spec, data, view, stamp)
            return {"ok": True, "goal": get_goal_detail(db, gid), "cancel_ids": []}
        if action == "complete":
            if spec["status"] != "active" or not view["can_complete"]:
                raise Problem("到截止日且每周均有足够打卡记录后，才能确认整个目标达成")
            db.execute("UPDATE goal_specs SET status='done',revision=revision+1,updated=? WHERE goal=?", (stamp, gid))
            return {"ok": True, "goal": get_goal_detail(db, gid), "cancel_ids": []}
        if action == "reopen":
            raise Problem("请使用恢复推进继续记录")
        if action in ("pause", "resume"):
            if spec["status"] != ("active" if action == "pause" else "paused"):
                raise Problem("当前目标状态不支持此操作", 409)
            new_status = "paused" if action == "pause" else "active"
            db.execute("UPDATE goal_specs SET status=?,revision=revision+1,updated=? WHERE goal=?", (new_status, stamp, gid))
            return {"ok": True, "goal": get_goal_detail(db, gid), "cancel_ids": []}
    elif action in ("checkin", "undo_checkin"):
        raise Problem("此目标没有启用按周打卡")

    if action == "delete":
        sched_id = spec.get("schedule_id") or ""
        if sched_id:
            try:
                schedules.mutate(db, "delete", {"id": sched_id})
            except Exception:
                pass
        db.execute("UPDATE candidates SET goal=NULL WHERE goal=?", (gid,))
        db.execute("DELETE FROM goal_specs WHERE goal=?", (gid,))
        db.execute("DELETE FROM goals WHERE id=?", (gid,))
        return {"ok": True, "deleted": gid, "cancel_ids": []}

    if action == "pause":
        active_tasks = rows(
            db,
            """SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id
               WHERE c.goal=? AND t.status IN ('queued','running','waiting','remote')""",
            (gid,),
        )
        for row in active_tasks:
            tid = row["id"]
            rel = db.execute("SELECT state FROM releases WHERE task=?", (tid,)).fetchone()
            if rel and rel["state"] != "ready":
                continue
            db.execute(
                "UPDATE tasks SET status='paused',reason='目标已暂停',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
                (stamp, tid),
            )
            event(db, tid, "pause", "所属长期目标已暂停")
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", tid)
            except Exception:
                pass
            cancel_ids.append(tid)
        db.execute(
            "UPDATE goal_specs SET status='paused',summary='已暂停推进',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "resume":
        paused_tasks = rows(
            db,
            """SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id
               WHERE c.goal=? AND t.status='paused'""",
            (gid,),
        )
        for row in paused_tasks:
            db.execute(
                "UPDATE tasks SET status='queued',reason='',wake=0,lease='',expires=0,tries=0,updated=? WHERE id=?",
                (stamp, row["id"]),
            )
            event(db, row["id"], "resume", "恢复长期目标推进")
            try:
                from . import work_tracks
                work_tracks.auto_sync_entity(db, "task", row["id"])
            except Exception:
                pass
        if not paused_tasks:
            milestones = _safe_json_loads(spec["milestones_json"], [])
            next_idx = next(
                (i for i, m in enumerate(milestones) if m.get("enabled", True) and m.get("status") == "pending"),
                -1,
            )
            has_running = db.execute(
                """SELECT 1 FROM tasks t JOIN candidates c ON c.id=t.id
                   WHERE c.goal=? AND t.status IN ('queued','running','waiting','publishing')""",
                (gid,),
            ).fetchone()
            if next_idx >= 0 and not has_running:
                _dispatch_milestone_task(db, gid, next_idx, auto_confirm=True)
        db.execute(
            "UPDATE goal_specs SET status='active',summary='已恢复推进',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "complete":
        criteria = _normalize_criteria_list(_safe_json_loads(spec["criteria_json"], []), allow_empty=True)
        for c in criteria:
            c["checked"] = True
            if c.get("status") != "passed":
                prev_st = c.get("status")
                c["status"] = "passed"
                c["verified_by"] = "human"
                c["verified_at"] = stamp
                c["failure_streak"] = 0
                if not c.get("evidence") or prev_st == "failed":
                    c["evidence"] = "已由你手动确认整个目标达成"
        milestones = _safe_json_loads(spec.get("milestones_json"), [])
        for m in milestones:
            if m.get("enabled", True) and m.get("status") not in ("done", "skipped"):
                m["status"] = "done"
                m["progress"] = 100
        approvals = _normalize_approvals_list(_safe_json_loads(spec.get("pending_approvals_json"), []))
        for ap in approvals:
            if ap.get("kind") == "replan_decision" and ap.get("status") == "pending":
                ap["status"] = "dismissed"
                ap["updated"] = stamp
        budget = _normalize_budget(_safe_json_loads(spec.get("budget_json"), {}))
        prev_eval = _safe_json_loads(spec.get("outcome_eval_json"), {})
        sum_obj = _compute_outcome_summary(criteria, prev_eval, budget)
        next_eval = {
            **prev_eval,
            "verdict": "passed",
            "score_passed": sum_obj["passed"],
            "score_total": sum_obj["total"],
            "evaluated_at": stamp,
        }
        pm_feed = _normalize_pm_feed_list(_safe_json_loads(spec.get("pm_feed_json"), []))
        note_txt = str(data.get("note") or "").strip()[:240]
        pm_feed.append({
            "id": f"pm_{uid()[:8]}",
            "role": "vixi",
            "kind": "action",
            "time_label": _fmt_time_hm(stamp),
            "body": f"已手动验收确认目标达成{f'（{note_txt}）' if note_txt else ''}。",
            "created": stamp,
        })
        db.execute(
            """UPDATE goal_specs
               SET status='done',criteria_json=?,outcome_eval_json=?,pending_approvals_json=?,
                   milestones_json=?,summary='目标已验收达成',pm_feed_json=?,revision=revision+1,updated=?
               WHERE goal=?""",
            (pack(criteria), pack(next_eval), pack(approvals), pack(milestones), pack(pm_feed[-40:]), stamp, gid),
        )
        done_tids = [
            str(r["id"])
            for r in rows(
                db,
                "SELECT t.id FROM tasks t JOIN candidates c ON c.id=t.id WHERE c.goal=? AND t.status='done'",
                (gid,),
            )
        ]
        _archive_goal_task_matters(db, done_tids, stamp=stamp, verify_source="manual")
    elif action == "reactivate":
        db.execute(
            "UPDATE goal_specs SET status='active',summary='已恢复为推进中',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "reopen":
        note = str(data.get("note") or "").strip()[:1000]
        milestones = _safe_json_loads(spec["milestones_json"], [])
        new_idx = len(milestones)
        milestones.append({
            "id": f"m{new_idx + 1}",
            "title": f"补充返工：{(note[:36] if note else '继续完善交付')}",
            "body": note or "根据用户复核意见补充完善目标交付物并重新核验。",
            "criteria": "解决补充意见并满足全部目标成功标准",
            "flow": "auto",
            "risk": "low",
            "enabled": True,
            "task_id": "",
            "status": "pending",
            "excerpt": "",
        })
        db.execute(
            "UPDATE goal_specs SET status='active',milestones_json=?,summary='已重启并追加里程碑推进',revision=revision+1,updated=? WHERE goal=?",
            (pack(milestones), stamp, gid),
        )
        _dispatch_milestone_task(db, gid, new_idx, auto_confirm=True)
    elif action == "archive":
        db.execute(
            "UPDATE goal_specs SET status='archived',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )
    elif action == "unarchive":
        db.execute(
            "UPDATE goal_specs SET status='active',revision=revision+1,updated=? WHERE goal=?",
            (stamp, gid),
        )

    return {"ok": True, "goal": get_goal_detail(db, gid), "cancel_ids": cancel_ids}


# ---------------------------------------------------------------------------
# Plan Mode + Inline Plan Confirmation Form
# ---------------------------------------------------------------------------


def plan_phases_for_flow(flow: str) -> list[str]:
    clean = str(flow or "brief").strip().lower()
    if clean == "build":
        return [PLAN_CONFIRM_PHASE, "研发", "测试与验收"]
    if clean == "research":
        return [PLAN_CONFIRM_PHASE, "撰写报告", "验收"]
    return [PLAN_CONFIRM_PHASE, "交付草稿", "验收"]


def has_task_plan(db, tid: str) -> bool:
    return bool(db.execute("SELECT 1 FROM task_plans WHERE task=?", (tid,)).fetchone())


def init_task_plan(db, tid: str, flow: str, autonomy: str = "auto") -> dict:
    clean_autonomy = str(autonomy or "auto").strip().lower()
    if clean_autonomy not in PLAN_AUTONOMIES:
        clean_autonomy = "auto"
    phases = plan_phases_for_flow(flow)
    stamp = now()
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", ("task_phases:" + tid, pack(phases)))
    db.execute(
        """INSERT INTO task_plans(task,status,summary,criteria_json,questions_json,steps_json,autonomy,user_note,revision,raw_plan,updated)
           VALUES(?,?,?,?,?,?,?,?,1,?,?)
           ON CONFLICT(task) DO UPDATE SET
             status='planning', summary='', criteria_json='[]', questions_json='[]', steps_json='[]',
             autonomy=excluded.autonomy, user_note='', revision=task_plans.revision+1, raw_plan='', updated=excluded.updated""",
        (tid, "planning", "", "[]", "[]", "[]", clean_autonomy, "", "", stamp),
    )
    return {"task": tid, "phases": phases, "status": "planning"}


def _normalize_plan_steps(raw_steps, fallback_title: str = "") -> list[dict]:
    steps = []
    if isinstance(raw_steps, list):
        for idx, s in enumerate(raw_steps):
            if isinstance(s, str):
                title = s.strip()
                detail = title
                risk = "low"
                enabled = True
                done = False
            elif isinstance(s, dict):
                title = str(s.get("title") or "").strip()
                detail = str(s.get("detail") or s.get("body") or title).strip()
                risk = str(s.get("risk") or "low").strip().lower()
                if risk not in ("low", "write", "external"):
                    risk = "low"
                enabled = bool(s.get("enabled", True))
                done = bool(s.get("done", False))
            else:
                continue
            if not title:
                continue
            steps.append({
                "id": str((s.get("id") if isinstance(s, dict) else None) or f"s{idx + 1}")[:32],
                "title": title[:140],
                "detail": detail[:600],
                "risk": risk,
                "enabled": enabled,
                "done": done,
            })
            if len(steps) >= 8:
                break
    if not steps:
        steps = [{
            "id": "s1",
            "title": f"处理：{fallback_title[:44] or '当前任务'}",
            "detail": "按需求推进并给出清晰结论",
            "risk": "low",
            "enabled": True,
            "done": False,
        }]
    return steps


def parse_plan_output(output: str, fallback_title: str = "", fallback_criteria: str = "") -> dict:
    """Parse structured JSON plan output, falling back gracefully to Markdown bullets."""
    raw = _strip_model_markup(output)
    clean_title = str(fallback_title or "").strip()[:60]
    parsed = _extract_json_block(raw)
    if parsed:
        summary = _strip_model_markup(str(parsed.get("summary") or "")).strip()[:500]
        criteria = _normalize_criteria_list(parsed.get("criteria"), fallback_text=fallback_criteria, allow_empty=True)
        questions = _normalize_questions_list(parsed.get("questions"))
        steps = _normalize_plan_steps(parsed.get("steps"), fallback_title=clean_title)
        if not summary:
            summary = f"围绕「{clean_title}」整理了 {len(steps)} 步执行方案，确认后立即推进。" if clean_title else f"已制定 {len(steps)} 步执行方案，请确认后开始。"
        return {
            "summary": summary,
            "criteria": criteria,
            "questions": questions,
            "steps": steps,
        }

    # Heuristic markdown fallback
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    summary = ""
    step_lines = []
    for ln in lines:
        m = re.match(r"^(?:\d+[.)、]|[-*•])\s+(.+)$", ln)
        if m:
            txt = _strip_model_markup(m.group(1)).strip()
            if txt:
                step_lines.append(txt)
        elif not summary and not ln.startswith("#") and not ln.startswith("```"):
            cand_sum = _strip_model_markup(ln.lstrip("*")).strip()[:400]
            if cand_sum and not re.fullmatch(r"[\W_]+", cand_sum):
                summary = cand_sum
    if not summary:
        summary = (
            f"将围绕「{clean_title}」分 {len(step_lines) or 1} 步执行并给出结论，确认后开始。"
            if clean_title
            else f"已整理初步方案（{len(step_lines) or 1} 步），请核对并确认执行。"
        )
    steps = _normalize_plan_steps(
        [{"title": s[:80], "detail": s, "risk": "write" if re.search(r"修改|写入|删除|编辑|patch|write", s, re.I) else "low"} for s in step_lines[:8]],
        fallback_title=clean_title,
    )
    criteria = _normalize_criteria_list([], fallback_text=fallback_criteria, allow_empty=True)
    return {"summary": summary, "criteria": criteria, "questions": [], "steps": steps}


def on_plan_stage_finished(db, tid: str, output: str) -> None:
    cand = one(db, "SELECT title,body,criteria FROM candidates WHERE id=?", (tid,))
    effective_title = _clean_prompt_headline(cand.get("body") or "", cand.get("title") or "")
    parsed = parse_plan_output(output, fallback_title=effective_title, fallback_criteria=cand["criteria"])
    stamp = now()
    existing = db.execute("SELECT revision,autonomy FROM task_plans WHERE task=?", (tid,)).fetchone()
    if existing:
        db.execute(
            """UPDATE task_plans SET status='awaiting_confirm',summary=?,criteria_json=?,questions_json=?,
               steps_json=?,raw_plan=?,revision=revision+1,updated=? WHERE task=?""",
            (
                parsed["summary"],
                pack(parsed["criteria"]),
                pack(parsed["questions"]),
                pack(parsed["steps"]),
                str(output or "")[:20000],
                stamp,
                tid,
            ),
        )
    else:
        db.execute(
            """INSERT INTO task_plans(task,status,summary,criteria_json,questions_json,steps_json,autonomy,user_note,revision,raw_plan,updated)
               VALUES(?,?,?,?,?,?,?,?,1,?,?)""",
            (
                tid,
                "awaiting_confirm",
                parsed["summary"],
                pack(parsed["criteria"]),
                pack(parsed["questions"]),
                pack(parsed["steps"]),
                "auto",
                "",
                str(output or "")[:20000],
                stamp,
            ),
        )
    db.execute(
        "UPDATE tasks SET status='waiting',stage=1,lease='',tries=0,reason='plan_confirm',wake=0,updated=? WHERE id=?",
        (stamp, tid),
    )
    event(db, tid, "plan_ready", parsed["summary"])
    try:
        from . import work_tracks
        work_tracks.auto_sync_entity(db, "task", tid)
    except Exception:
        pass


def _row_to_plan_dict(row, fallback_title: str = "") -> dict:
    if not row:
        return {}
    raw_summary = str(row["summary"] or "")
    steps = _safe_json_loads(row["steps_json"], [])
    criteria = _safe_json_loads(row["criteria_json"], [])
    # Auto-heal legacy rows persisted before DSML/fallback-title cleanup
    needs_heal = bool(
        re.search(r"DSML|function_calls|tool_call", raw_summary, re.IGNORECASE)
        or (steps and len(steps) == 1 and str(steps[0].get("detail") or "") == "按计划完成核心改动与本地核验")
    )
    if needs_heal:
        re_parsed = parse_plan_output(row.get("raw_plan") or raw_summary, fallback_title=fallback_title)
        raw_summary = re_parsed["summary"]
        if not steps or (len(steps) == 1 and str(steps[0].get("detail") or "") == "按计划完成核心改动与本地核验"):
            steps = re_parsed["steps"]
        criteria = [c for c in criteria if str(c.get("text") or "").strip() not in _GENERIC_PLAN_CRITERIA]
    return {
        "task": row["task"],
        "status": row["status"],
        "summary": raw_summary,
        "criteria": criteria,
        "questions": _safe_json_loads(row["questions_json"], []),
        "steps": steps,
        "autonomy": row["autonomy"] if row["autonomy"] in PLAN_AUTONOMIES else "auto",
        "user_note": row["user_note"] or "",
        "revision": int(row["revision"] or 1),
        "updated": int(row["updated"] or 0),
    }


def get_task_plan(db, tid: str) -> dict | None:
    row = db.execute(
        "SELECT p.*, c.title AS _cand_title, c.body AS _cand_body FROM task_plans p LEFT JOIN candidates c ON c.id=p.task WHERE p.task=?",
        (tid,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    fb = _clean_prompt_headline(d.get("_cand_body") or "", d.get("_cand_title") or "")
    return _row_to_plan_dict(d, fallback_title=fb)


def task_plans_map(db) -> dict[str, dict]:
    out = {}
    for row in rows(
        db,
        "SELECT p.*, c.title AS _cand_title, c.body AS _cand_body FROM task_plans p LEFT JOIN candidates c ON c.id=p.task",
    ):
        fb = _clean_prompt_headline(row.get("_cand_body") or "", row.get("_cand_title") or "")
        out[row["task"]] = _row_to_plan_dict(row, fallback_title=fb)
    return out


def confirm_task_plan(db, data: dict) -> dict:
    tid = str(data.get("id") or data.get("task") or "").strip()
    decision = str(data.get("decision") or "approve").strip().lower()
    if not tid or decision not in ("approve", "revise", "cancel"):
        raise Problem("无效的方案确认请求")
    t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
    cand = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
    plan_row = db.execute("SELECT * FROM task_plans WHERE task=?", (tid,)).fetchone()
    if not plan_row:
        raise Problem("当前任务没有待确认的执行方案", 404)
    plan = dict(plan_row)

    req_id = str(data.get("request_id") or "").strip()[:120]
    if req_id:
        known = db.execute("SELECT value FROM meta WHERE key=?", (f"plan_req:{tid}:{req_id}",)).fetchone()
        if known:
            return {"ok": True, "id": tid, "decision": decision, "plan": get_task_plan(db, tid)}

    if data.get("revision") is not None and int(data["revision"]) != int(plan["revision"]):
        raise Problem("方案已在其他终端更新，请刷新后重试", 409)

    stamp = now()
    if decision == "cancel":
        db.execute(
            "UPDATE task_plans SET status='cancelled',revision=revision+1,updated=? WHERE task=?",
            (stamp, tid),
        )
        db.execute(
            "UPDATE tasks SET status='paused',reason='已取消执行方案',wake=0,lease='',updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "plan_cancelled", "用户取消了当前执行方案")
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
    elif decision == "revise":
        note = str(data.get("user_note") or data.get("feedback") or "").strip()[:2000]
        if not note:
            raise Problem("请输入需要调整方案的意见")
        db.execute(
            "UPDATE task_plans SET status='revising',user_note=?,revision=revision+1,updated=? WHERE task=?",
            (note, stamp, tid),
        )
        db.execute("DELETE FROM steps WHERE task=? AND stage=0", (tid,))
        db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid}",))
        db.execute(
            "UPDATE tasks SET status='queued',stage=0,reason='',wake=0,lease='',tries=0,updated=? WHERE id=?",
            (stamp, tid),
        )
        event(db, tid, "material", f"方案修订意见：{note}")
        event(db, tid, "plan_revised", note)
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
    else:
        if plan["status"] not in ("awaiting_confirm", "planning", "revising"):
            raise Problem("当前方案状态无需重复批准", 409)
        criteria = (
            _normalize_criteria_list(data["criteria"], fallback_text="", allow_empty=True)
            if "criteria" in data
            else _safe_json_loads(plan["criteria_json"], [])
        )
        raw_qs = data.get("questions") if "questions" in data else _safe_json_loads(plan["questions_json"], [])
        questions = _normalize_questions_list(raw_qs)
        steps = (
            _normalize_plan_steps(data["steps"], fallback_title=cand["title"])
            if "steps" in data
            else _safe_json_loads(plan["steps_json"], [])
        )
        if not any(s.get("enabled", True) for s in steps):
            raise Problem("请至少保留一个执行步骤")
        autonomy = str(data.get("autonomy") or plan["autonomy"] or "auto").strip().lower()
        if autonomy not in PLAN_AUTONOMIES:
            autonomy = "auto"
        user_note = str(data.get("user_note") or "").strip()[:2000]
        new_criteria_text = _format_criteria_metric(criteria, fallback=cand["criteria"])

        db.execute(
            """UPDATE task_plans SET status='approved',criteria_json=?,questions_json=?,steps_json=?,
               autonomy=?,user_note=?,revision=revision+1,updated=? WHERE task=?""",
            (pack(criteria), pack(questions), pack(steps), autonomy, user_note, stamp, tid),
        )
        db.execute("UPDATE candidates SET criteria=?,version=version+1 WHERE id=?", (new_criteria_text, tid))

        lines = ["【用户已批准执行方案】"]
        if plan["summary"]:
            lines.append(f"方案概述：{plan['summary']}")
        checked_c = [c["text"] for c in criteria if c.get("checked", True)]
        if checked_c:
            lines.append("验收标准：\n" + "\n".join(f"- {x}" for x in checked_c))
        q_lines = []
        for q in questions:
            ans = str(q.get("custom") or q.get("answer") or "").strip()
            if ans:
                q_lines.append(f"- {q['question']} → {ans}")
        if q_lines:
            lines.append("已确认决策：\n" + "\n".join(q_lines))
        enabled_s = [s for s in steps if s.get("enabled", True)]
        lines.append(
            "批准执行步骤：\n"
            + "\n".join(f"{i + 1}. {s['title']}" + (f"（{s['detail']}）" if s.get("detail") and s["detail"] != s["title"] else "") for i, s in enumerate(enabled_s))
        )
        if user_note:
            lines.append(f"补充指示：{user_note}")
        lines.append("推进策略：" + ("全自动推进直至验收交付" if autonomy == "auto" else "关键节点留意提示"))
        compiled = "\n\n".join(lines)

        event(db, tid, "material", compiled)
        event(db, tid, "plan_approved", plan["summary"] or "已批准执行方案")
        next_stage = max(1, int(t["stage"] or 0))
        db.execute("DELETE FROM meta WHERE key=?", (f"task_question:{tid}",))
        db.execute(
            "UPDATE tasks SET status='queued',stage=?,reason='',wake=0,lease='',tries=0,updated=? WHERE id=?",
            (next_stage, stamp, tid),
        )
        try:
            from . import work_tracks
            work_tracks.auto_sync_entity(db, "task", tid)
        except Exception:
            pass
        if cand["agent"] == "auto":
            from . import task_todolist
            from .store import task_phases
            rnd = max(1, db.execute("SELECT count(*) FROM events WHERE task=? AND kind='turn_user'", (tid,)).fetchone()[0])
            task_todolist.sync_from_approved_plan(
                db, tid, steps, task_phases(db, tid, cand["flow"]), round_no=rnd,
            )

    if req_id:
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"plan_req:{tid}:{req_id}", "1"))
    return {"ok": True, "id": tid, "decision": decision, "plan": get_task_plan(db, tid)}


def compact_session(db, kind: str, target_id: str) -> dict:
    """Create a compact summary checkpoint for a task session or agent chat thread."""
    clean_kind = str(kind or "").strip().lower()
    tid = str(target_id or "").strip()
    if not tid or clean_kind not in ("task", "thread"):
        raise Problem("请指定需要压缩的会话")
    stamp = now()
    if clean_kind == "task":
        t = one(db, "SELECT * FROM tasks WHERE id=?", (tid,))
        c = one(db, "SELECT * FROM candidates WHERE id=?", (tid,))
        from .store import task_turns
        turns = task_turns(db, tid, task_row=t, candidate_row=c)
        key_points = []
        for tr in turns[-6:]:
            role = "用户" if tr["role"] == "user" else "助手"
            snippet = " ".join(str(tr.get("text") or "").split())[:140]
            if snippet:
                key_points.append(f"- {role}（第{tr['round']}轮）：{snippet}")
        summary = f"已压缩 {len(turns)} 轮对话上下文：\n" + ("\n".join(key_points) or f"- 任务：{c['title']}")
        event(db, tid, "material", f"【会话上下文压缩摘要】\n{summary}")
        event(db, tid, "compact", summary[:400])
        try:
            from . import task_sessions
            task_sessions.clear_task_sessions(db, tid)
        except Exception:
            pass
        return {"ok": True, "kind": "task", "id": tid, "summary": summary}

    thread = one(db, "SELECT * FROM agent_threads WHERE id=?", (tid,))
    msgs = rows(
        db,
        "SELECT role,content,created FROM agent_messages WHERE thread=? ORDER BY created ASC,rowid ASC",
        (tid,),
    )
    snippets = []
    for m in msgs[-8:]:
        role = "用户" if m["role"] == "user" else "助手"
        txt = " ".join(str(m.get("content") or "").split())[:120]
        if txt:
            snippets.append(f"- {role}：{txt}")
    summary = f"**会话上下文压缩摘要**（已归拢近 {len(msgs)} 条消息）\n\n" + ("\n".join(snippets) or "当前会话暂无更多历史。")
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid(), tid, "assistant", summary, "compact", thread["model"], "[]", "[]", stamp),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, tid))
    from .agent_core import get_thread
    return {"ok": True, "kind": "thread", "id": tid, "summary": summary, "thread": get_thread(db, tid)}
