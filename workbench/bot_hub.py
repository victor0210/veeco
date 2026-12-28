"""Veeco Bot — Unified First-Layer Local Proxy & 4-Bucket State Console.

Aggregates local tasks, candidates, unfinished work tracks, workflow gates,
Feishu personal proxy items, and Veeco Team collaborative inquiries into four
structured operational buckets (`action_required`, `in_progress`, `inbox_digest`,
`completed`), while providing A1 autonomy configuration and single-entry
proactive routing (`POST /api/bot/dispatch`).
"""
from __future__ import annotations

from functools import lru_cache
import json
import re
from pathlib import Path
from typing import Any

from . import agent_core, feishu_proxy, line_routing, my_workflows, team, work_tracks
from .task_titles import compact_title
from .store import Problem, ack_map, create_candidate, now, one, pack, rows, uid

BOT_CONFIG_KEY = "veeco_bot:config"
BOT_ACTIVE_THREAD_KEY = "veeco_bot:active_thread_id"
BOT_THREAD_META_PREFIX = "bot:thread:"
BOT_THREAD_OWNER_META_PREFIX = "bot:thread_member:"

AUTONOMY_LEVELS = ("A0", "A1", "A2")
TROUBLESHOOTING_POLICIES = ("auto_fix_or_confirm", "always_confirm_fix")
AUTONOMY_META: dict[str, dict[str, str]] = {
    "A0": {
        "id": "A0",
        "label": "A0 · 仅归并提醒",
        "short": "A0 提醒",
        "desc": "只做消息归并、去重与策略过滤，不自动预研或拟稿。",
    },
    "A1": {
        "id": "A1",
        "label": "A1 · 预研拟稿 + 1 键拍板",
        "short": "A1 拟稿拍板",
        "desc": "默认模式：自动归并 + 只读预研 + 拟定回复/任务草案；外发消息、建重任务与敏感操作一律由你 1 键拍板。",
    },
    "A2": {
        "id": "A2",
        "label": "A2 · 站内低风险自动推进",
        "short": "A2 低风险推进",
        "desc": "站内低风险复核项可自动推进；飞书外发、Team 外发、高风险任务与退款仍由你 1 键拍板。",
    },
}

POLICY_ACTIONS = ("promote_action", "digest", "mute")
POLICY_SENDER_KINDS = ("", "app_bot", "human", "work_track")
POLICY_PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "id": "balanced",
        "label": "均衡过滤（默认）",
        "short": "均衡过滤",
        "desc": "真人提问、阻塞任务与待确认草案进「待拍板」；飞书应用/机器人通知（邮箱助手、Production、PR 等）默认折叠进「信息摘要」，仅命中 P0/故障/待你审批或自定义规则才升格。",
        "app_bot_default": "digest",
        "work_tracks_in_action": True,
        "high_signal_keywords": ["p0", "故障", "线上事故", "宕机", "待你审批", "审批提醒"],
    },
    "focus_deep": {
        "id": "focus_deep",
        "label": "深度专注 · 极简零打扰",
        "short": "深度专注",
        "desc": "只保留阻塞任务、Agent 提问、待确认草案与高敏 Team 问询在「待拍板」；应用/机器人通知默认静默过滤，普通群聊与未竟项折叠进摘要。",
        "app_bot_default": "mute",
        "work_tracks_in_action": False,
        "high_signal_keywords": ["p0", "线上事故", "宕机"],
    },
    "ops_oncall": {
        "id": "ops_oncall",
        "label": "研发 / 运维值班",
        "short": "研发值班",
        "desc": "Production、正式环境、线上告警、构建/部署失败与 PR 提醒自动升格「待拍板」；其他应用通知折叠进摘要。",
        "app_bot_default": "digest",
        "work_tracks_in_action": True,
        "high_signal_keywords": [
            "production", "正式环境", "告警", "故障", "报错", "失败",
            "pr", "pull request", "review", "ci", "部署", "发布", "p0", "p1",
        ],
    },
    "biz_pm": {
        "id": "biz_pm",
        "label": "产品 / 商务协同",
        "short": "产品商务",
        "desc": "客户反馈、飞书真人提问、审批与同事问询优先进「待拍板」；研发 CI/PR/流水线等机器通知折叠归并。",
        "app_bot_default": "digest",
        "work_tracks_in_action": True,
        "high_signal_keywords": ["客户", "审批", "合同", "退款", "报价", "投诉"],
    },
    "custom": {
        "id": "custom",
        "label": "自定义策略",
        "short": "自定义",
        "desc": "完全按自定义规则槽位与默认路由执行，可在消息上 1 键调整或直接在对话里告诉 Bot。",
        "app_bot_default": "digest",
        "work_tracks_in_action": True,
        "high_signal_keywords": [],
    },
}

DEFAULT_POLICY_SLOT: dict[str, Any] = {
    "preset": "balanced",
    "app_bot_default": "digest",
    "work_tracks_in_action": True,
    "rules": [],
}

VERIFY_POLICY_MODES = ("tier_a", "tier_b", "all")
VERIFY_AUTO_ARCHIVE_HOURS = (1, 2, 4, 24)
RECENT_DONE_MAX_ITEMS = 20
DEFAULT_VERIFY_POLICY: dict[str, Any] = {
    "mode": "tier_a",
    "auto_archive_hours": 24,
    "max_recent_items": RECENT_DONE_MAX_ITEMS,
}

APPROVAL_MODES = ("direct", "turbo", "sandbox", "review")
DEFAULT_APPROVAL_MODE = "turbo"


def normalize_approval_mode(raw: Any, *, default: str = DEFAULT_APPROVAL_MODE, strict: bool = False) -> str:
    """Normalize Bot approval mode (`direct` | `turbo` | `sandbox` | `review`)."""
    val = str(raw or "").strip().lower()
    if val == "read_only":
        from .store import validate_task_exec_mode
        validate_task_exec_mode(val)
    if val in APPROVAL_MODES:
        return val
    if strict:
        raise Problem("无效的执行审批模式")
    return default


DEFAULT_BOT_CONFIG: dict[str, Any] = {
    "autonomy_level": "A1",
    "single_entry": True,
    "approval_mode": DEFAULT_APPROVAL_MODE,
    "auto_start_low_risk": True,
    "auto_start_feedback": True,
    "fast_text": True,
    "troubleshooting_policy": "auto_fix_or_confirm",
    "sources": {
        "local": True,
        "feishu": True,
        "team": True,
    },
    "policy_slot": DEFAULT_POLICY_SLOT,
    "verify_policy": DEFAULT_VERIFY_POLICY,
}

_APP_BOT_SIGNAL_RE = re.compile(
    r"(?:助手|通知|提醒|机器人|\bbot\b|production|正式环境|环境[:：]|github|gitlab|jira|linear|sentry|pagerduty|datadog|jenkins|ci/cd|\bci\b|\bpr\b|pull request|流水线|构建|告警|监控|邮箱|邮件|审批|日历|云文档|系统消息)",
    re.IGNORECASE,
)

_SUMMARY_PROGRESS_CUE_RE = re.compile(
    r"(?:进展|进度|状态|近况|情况|汇总|总结|梳理|盘点|概览|概况|列出|统计|有哪些|做了哪些|到哪|版本|回顾|整理)",
    re.IGNORECASE,
)
_INLINE_META_STOP_RE = re.compile(
    r"^(?:#{1,5}\s*|\*{2}\s*)(?:依据与备注|依据与说明|核查依据|参考依据|待验证事项|待核实事项|数据来源|查询参数|附录|References|Notes)(?:\s*[：:*]*)$",
    re.IGNORECASE,
)
_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\((?:[^()\s]+(?:\([^()]*\)[^()\s]*)*)\)")
_FENCE_BLOCK_RE = re.compile(r"```[\s\S]*?```", re.MULTILINE)


def classify_task_semantic_kind(
    flow: str,
    *,
    changed_files_count: int = 0,
    artifacts_count: int = 0,
    has_target: bool = False,
    title: str = "",
    body: str = "",
) -> str:
    """Classify a task into a concise user-facing semantic category.

    Returns one of:
    - ``'delivery'``: explicit external target or formal downloadable artifacts -> ``已交付``
    - ``'build'``: engineering / code-change flow or git file edits -> ``已完成``
    - ``'research'``: research / archive synthesis without code edits -> ``已整理``
    - ``'summary'``: progress lookup / status check / info summary without code edits -> ``已汇总``
    - ``'qa'``: lightweight quick Q&A without code edits -> ``已回复``
    """
    clean_flow = str(flow or "").strip().lower()
    if bool(has_target) or int(artifacts_count or 0) > 0:
        return "delivery"
    if clean_flow == "build" or int(changed_files_count or 0) > 0:
        return "build"
    if clean_flow in ("research", "archive"):
        return "research"
    combined = f"{str(title or '').strip()} {str(body or '').strip()}".strip()
    if clean_flow == "quick":
        return "summary" if _SUMMARY_PROGRESS_CUE_RE.search(combined) else "qa"
    return "summary"


def is_info_summary_semantic(semantic_kind: str) -> bool:
    return str(semantic_kind or "").strip().lower() in ("qa", "summary", "research")


def semantic_done_label(semantic_kind: str) -> str:
    return {
        "qa": "已回复",
        "summary": "已汇总",
        "research": "已整理",
        "build": "已完成",
        "delivery": "已交付",
    }.get(str(semantic_kind or "").strip().lower(), "已完成")


def semantic_running_label(semantic_kind: str, *, flow: str = "") -> str:
    clean_flow = str(flow or "").strip().lower()
    if clean_flow == "archive":
        return "整理中"
    if semantic_kind == "research":
        return "调研中"
    if clean_flow == "quick":
        return "查询中"
    return "执行中"


_MD_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_MD_UNDER_BOLD_RE = re.compile(r"__([^_]+)__")
_MD_STRIKE_RE = re.compile(r"~~([^~]+)~~")
_MD_CODE_RE = re.compile(r"`([^`]+)`")
_WS_COLLAPSE_RE = re.compile(r"\s+")
_HR_LINE_RE = re.compile(r"[-*_]{3,}")
_TABLE_SEP_RE = re.compile(r"\|?[\s:|-]+\|?")
_BULLET_PREFIX_RE = re.compile(r"^(?:[-*+•]|\d+[.)、])\s+")
_HEADING_PREFIX_RE = re.compile(r"^#{1,6}\s+")
_STRIP_LINE_PREFIX_RE = re.compile(r"^(?:#{1,6}\s+|>\s*|(?:[-*+•]|\d+[.)、])\s+)")
_GENERIC_HEADING_RE = re.compile(
    r"(?:(?:[一二三四五六七八九十]+[、.]|\d+[.、])\s*)?"
    r"(?:改动说明|关键改动|核心结论|总结|汇总|摘要|结论|概述|进展概览|当前进展|关键信息|关键结论|关键体验优化|根因定位|现状定位|现状汇总|变更明细|详细说明|处理结果|交付说明)"
)
_NORM_PUNCT_RE = re.compile(r"[\s：:，,。.!！?？]+")


def _clean_md_inline(text: str) -> str:
    s = _MD_LINK_RE.sub(r"\1", str(text or ""))
    s = _MD_BOLD_RE.sub(r"\1", s)
    s = _MD_UNDER_BOLD_RE.sub(r"\1", s)
    s = _MD_STRIKE_RE.sub(r"\1", s)
    s = _MD_CODE_RE.sub(r"\1", s)
    s = _WS_COLLAPSE_RE.sub(" ", s).strip()
    return s


@lru_cache(maxsize=1024)
def _extract_task_inline_summary_cached(
    raw: str,
    max_lines: int,
    max_chars: int,
) -> tuple[str, tuple[str, ...], tuple[str, ...], bool]:
    try:
        from . import turn_distill
        raw = turn_distill.strip_protocol_blocks(raw) or raw
    except Exception:
        pass
    cleaned_body = _FENCE_BLOCK_RE.sub("", raw)
    headline = ""
    bullets: list[str] = []
    extra_lines: list[str] = []
    truncated = False
    total_chars = 0
    seen_norm: set[str] = set()

    for raw_ln in cleaned_body.splitlines():
        s = raw_ln.strip()
        if not s:
            continue
        if _INLINE_META_STOP_RE.match(s):
            truncated = True
            break
        if _HR_LINE_RE.fullmatch(s):
            continue
        if _TABLE_SEP_RE.fullmatch(s) and "-" in s and "|" in s:
            continue
        if s.startswith("![") and "](" in s:
            continue
        is_bullet = bool(_BULLET_PREFIX_RE.match(s))
        is_heading = bool(_HEADING_PREFIX_RE.match(s))
        if s.startswith("|") and s.endswith("|"):
            cells = [c_clean for c in s.strip("|").split("|") if (c_clean := _clean_md_inline(c))]
            if not cells:
                continue
            line_txt = " · ".join(cells[:4])
            is_bullet = True
        else:
            stripped = _STRIP_LINE_PREFIX_RE.sub("", s).strip()
            line_txt = _clean_md_inline(stripped)
        if not line_txt or len(line_txt) < 2:
            continue
        if is_heading and _GENERIC_HEADING_RE.fullmatch(line_txt):
            continue
        norm_key = _NORM_PUNCT_RE.sub("", line_txt).lower()[:60]
        if norm_key in seen_norm:
            continue
        seen_norm.add(norm_key)

        budget = max(40, max_chars - total_chars)
        per_line_cap = min(130 if not headline else 115, budget)
        if len(line_txt) > per_line_cap:
            line_txt = line_txt[: per_line_cap - 1].rstrip(" ，,、;；:") + "…"
            truncated = True

        if not headline and not is_bullet:
            headline = line_txt
            total_chars += len(line_txt)
        elif is_bullet:
            if len(bullets) < max(1, max_lines - (1 if headline else 0)):
                bullets.append(line_txt)
                total_chars += len(line_txt)
            else:
                truncated = True
                break
        else:
            if len(bullets) + len(extra_lines) < max(1, max_lines - 1):
                extra_lines.append(line_txt)
                total_chars += len(line_txt)
            else:
                truncated = True
                break
        if total_chars >= max_chars:
            truncated = True
            break

    if not headline and bullets:
        headline = bullets.pop(0)
    merged_bullets = (bullets + extra_lines)[: max(0, max_lines - (1 if headline else 0))]
    all_lines = ([headline] if headline else []) + merged_bullets
    if len(raw) > max_chars + 80:
        truncated = True
    return headline, tuple(merged_bullets), tuple(all_lines), truncated


def extract_task_inline_summary(
    delivery_body: str,
    *,
    max_lines: int = 4,
    max_chars: int = 340,
) -> dict[str, Any]:
    """Extract a crisp 1–4 line conclusion summary from a task delivery for Bot inline display."""
    raw = str(delivery_body or "").strip()
    if not raw:
        return {"headline": "", "bullets": [], "lines": [], "truncated": False}
    headline, bullets, all_lines, truncated = _extract_task_inline_summary_cached(
        raw, int(max_lines), int(max_chars)
    )
    return {
        "headline": headline,
        "bullets": list(bullets),
        "lines": list(all_lines),
        "truncated": truncated,
    }


def _clean_text(val: Any, max_len: int = 240) -> str:
    s = re.sub(r"\s+", " ", str(val or "")).strip()
    if len(s) > max_len:
        return s[: max_len - 1].rstrip() + "…"
    return s


def _json_loads(raw: Any, fallback: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _normalize_policy_rule(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    action = str(raw.get("action") or "digest").strip().lower()
    if action not in POLICY_ACTIONS:
        action = "digest"
    match_in = raw.get("match") if isinstance(raw.get("match"), dict) else {}
    src = str(match_in.get("source") or raw.get("source") or "").strip().lower()
    if src not in ("", "local", "feishu", "team"):
        src = ""
    skind = str(match_in.get("sender_kind") or raw.get("sender_kind") or "").strip().lower()
    if skind not in POLICY_SENDER_KINDS:
        skind = ""
    raw_kws = match_in.get("keywords") if "keywords" in match_in else raw.get("keywords")
    if isinstance(raw_kws, str):
        kws = [k.strip() for k in re.split(r"[,，、;\n]+", raw_kws) if k.strip()]
    elif isinstance(raw_kws, list):
        kws = [str(k).strip() for k in raw_kws if str(k).strip()]
    else:
        kws = []
    kws = kws[:12]
    m_line = str(match_in.get("line") or raw.get("line") or "").strip()[:80]
    rid = str(raw.get("id") or "").strip()[:64] or f"rule_{uid()[:10]}"
    name = _clean_text(raw.get("name") or (" / ".join(kws[:2]) if kws else "自定义规则"), 80)
    return {
        "id": rid,
        "name": name,
        "enabled": bool(raw.get("enabled", True)),
        "match": {
            "source": src,
            "sender_kind": skind,
            "keywords": kws,
            "line": m_line,
        },
        "action": action,
    }


def _normalize_policy_slot(raw: Any) -> dict[str, Any]:
    saved = raw if isinstance(raw, dict) else {}
    preset = str(saved.get("preset") or DEFAULT_POLICY_SLOT["preset"]).strip().lower()
    if preset not in POLICY_PRESETS:
        preset = "balanced"
    preset_meta = POLICY_PRESETS[preset]
    app_bot_def = str(saved.get("app_bot_default") or preset_meta["app_bot_default"]).strip().lower()
    if app_bot_def not in POLICY_ACTIONS:
        app_bot_def = preset_meta["app_bot_default"]
    wt_act = bool(saved["work_tracks_in_action"]) if "work_tracks_in_action" in saved else bool(preset_meta["work_tracks_in_action"])
    rules_raw = saved.get("rules") if isinstance(saved.get("rules"), list) else []
    rules: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for item in rules_raw[:40]:
        norm = _normalize_policy_rule(item)
        if norm and norm["id"] not in seen_ids:
            seen_ids.add(norm["id"])
            rules.append(norm)
    return {
        "preset": preset,
        "preset_meta": {
            "id": preset_meta["id"],
            "label": preset_meta["label"],
            "short": preset_meta["short"],
            "desc": preset_meta["desc"],
        },
        "app_bot_default": app_bot_def,
        "work_tracks_in_action": wt_act,
        "rules": rules,
    }


def _normalize_verify_policy(raw: Any) -> dict[str, Any]:
    src = raw if isinstance(raw, dict) else {}
    mode = str(src.get("mode") or DEFAULT_VERIFY_POLICY["mode"]).strip().lower()
    if mode not in VERIFY_POLICY_MODES:
        mode = DEFAULT_VERIFY_POLICY["mode"]
    user_set_hours = bool(src.get("user_set_hours"))
    if user_set_hours:
        try:
            hours = int(src.get("auto_archive_hours") or DEFAULT_VERIFY_POLICY["auto_archive_hours"])
        except (TypeError, ValueError):
            hours = DEFAULT_VERIFY_POLICY["auto_archive_hours"]
        if hours not in VERIFY_AUTO_ARCHIVE_HOURS:
            hours = DEFAULT_VERIFY_POLICY["auto_archive_hours"]
    else:
        hours = DEFAULT_VERIFY_POLICY["auto_archive_hours"]
    try:
        max_recent = int(src.get("max_recent_items") or RECENT_DONE_MAX_ITEMS)
    except (TypeError, ValueError):
        max_recent = RECENT_DONE_MAX_ITEMS
    max_recent = max(1, min(50, max_recent))
    out: dict[str, Any] = {
        "mode": mode,
        "auto_archive_hours": hours,
        "max_recent_items": max_recent,
    }
    if user_set_hours:
        out["user_set_hours"] = True
    return out


def get_config(db) -> dict[str, Any]:
    """Read-only Veeco Bot configuration (never acquires SQLite write lock)."""
    cfg: dict[str, Any] = {
        "autonomy_level": DEFAULT_BOT_CONFIG["autonomy_level"],
        "single_entry": DEFAULT_BOT_CONFIG["single_entry"],
        "approval_mode": DEFAULT_BOT_CONFIG["approval_mode"],
        "auto_start_low_risk": DEFAULT_BOT_CONFIG["auto_start_low_risk"],
        "auto_start_feedback": DEFAULT_BOT_CONFIG["auto_start_feedback"],
        "fast_text": DEFAULT_BOT_CONFIG["fast_text"],
        "troubleshooting_policy": DEFAULT_BOT_CONFIG["troubleshooting_policy"],
        "sources": dict(DEFAULT_BOT_CONFIG["sources"]),
        "policy_slot": _normalize_policy_slot(DEFAULT_POLICY_SLOT),
        "verify_policy": _normalize_verify_policy(DEFAULT_VERIFY_POLICY),
        "default_model": "",
        "default_agent": "",
        "default_model_params": {},
        "cooldown_seconds": 120,
        "auto_paused": False,
    }
    row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_CONFIG_KEY,)).fetchone()
    if row and row["value"]:
        saved = _json_loads(row["value"], {})
        if isinstance(saved, dict):
            lvl = str(saved.get("autonomy_level") or "").strip().upper()
            if lvl in AUTONOMY_LEVELS:
                cfg["autonomy_level"] = lvl
            if "single_entry" in saved:
                cfg["single_entry"] = bool(saved.get("single_entry"))
            for flag in ("auto_start_feedback", "fast_text"):
                if flag in saved:
                    cfg[flag] = saved[flag] is True
            if "auto_start_low_risk" in saved:
                cfg["auto_start_low_risk"] = saved["auto_start_low_risk"] is True
            raw_am = str(saved.get("approval_mode") or "").strip().lower()
            if raw_am in APPROVAL_MODES:
                cfg["approval_mode"] = raw_am
            elif "auto_start_low_risk" in saved and not cfg["auto_start_low_risk"]:
                cfg["approval_mode"] = "review"
            raw_tp = str(saved.get("troubleshooting_policy") or "").strip().lower()
            if raw_tp in TROUBLESHOOTING_POLICIES:
                cfg["troubleshooting_policy"] = raw_tp
            saved_sources = saved.get("sources")
            if isinstance(saved_sources, dict):
                for key in ("local", "feishu", "team"):
                    if key in saved_sources:
                        cfg["sources"][key] = bool(saved_sources[key])
            if isinstance(saved.get("policy_slot"), dict):
                cfg["policy_slot"] = _normalize_policy_slot(saved["policy_slot"])
            if isinstance(saved.get("verify_policy"), dict):
                cfg["verify_policy"] = _normalize_verify_policy(saved["verify_policy"])
            if "default_model" in saved:
                cfg["default_model"] = str(saved.get("default_model") or "").strip()[:120]
            if "default_agent" in saved:
                cfg["default_agent"] = str(saved.get("default_agent") or "").strip()[:80]
            if isinstance(saved.get("default_model_params"), dict):
                cfg["default_model_params"] = dict(saved["default_model_params"])
            if "cooldown_seconds" in saved:
                try:
                    cd = int(saved.get("cooldown_seconds") or 120)
                    if cd in (30, 120, 300):
                        cfg["cooldown_seconds"] = cd
                except (TypeError, ValueError):
                    pass
            if "auto_paused" in saved:
                cfg["auto_paused"] = bool(saved.get("auto_paused"))
    from . import composer_models
    cfg["quick_models"] = composer_models.bot_rules(db)
    cfg["autonomy_meta"] = AUTONOMY_META[cfg["autonomy_level"]]
    cfg["policy_presets"] = [
        {"id": v["id"], "label": v["label"], "short": v["short"], "desc": v["desc"],
         "app_bot_default": v["app_bot_default"], "work_tracks_in_action": v["work_tracks_in_action"]}
        for v in POLICY_PRESETS.values()
    ]
    return cfg


def _persist_config(db, next_cfg: dict[str, Any]) -> dict[str, Any]:
    ps = next_cfg.get("policy_slot") or {}
    stored = {
        "autonomy_level": next_cfg["autonomy_level"],
        "single_entry": bool(next_cfg["single_entry"]),
        "approval_mode": normalize_approval_mode(next_cfg.get("approval_mode")),
        "auto_start_low_risk": next_cfg.get("auto_start_low_risk", True) is True,
        "auto_start_feedback": next_cfg.get("auto_start_feedback", DEFAULT_BOT_CONFIG["auto_start_feedback"]) is True,
        "fast_text": next_cfg.get("fast_text", DEFAULT_BOT_CONFIG["fast_text"]) is True,
        "troubleshooting_policy": (
            str(next_cfg.get("troubleshooting_policy") or "auto_fix_or_confirm").strip().lower()
            if str(next_cfg.get("troubleshooting_policy") or "").strip().lower() in TROUBLESHOOTING_POLICIES
            else "auto_fix_or_confirm"
        ),
        "sources": dict(next_cfg["sources"]),
        "policy_slot": {
            "preset": ps.get("preset", "balanced"),
            "app_bot_default": ps.get("app_bot_default", "digest"),
            "work_tracks_in_action": bool(ps.get("work_tracks_in_action", True)),
            "rules": list(ps.get("rules") or []),
        },
        "verify_policy": _normalize_verify_policy(next_cfg.get("verify_policy")),
        "default_model": str(next_cfg.get("default_model") or "").strip()[:120],
        "default_agent": str(next_cfg.get("default_agent") or "").strip()[:80],
        "default_model_params": dict(next_cfg.get("default_model_params") or {}),
        "cooldown_seconds": int(next_cfg.get("cooldown_seconds") or 120),
        "auto_paused": bool(next_cfg.get("auto_paused", False)),
    }
    db.execute(
        "INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
        (BOT_CONFIG_KEY, pack(stored)),
    )
    return get_config(db)


def update_config(db, patch: dict[str, Any]) -> dict[str, Any]:
    """Persist additive Veeco Bot configuration patch into `meta`."""
    if "quick_model_member" in patch:
        from . import composer_models
        composer_models.save_bot(db, str(patch["quick_model_member"]), patch["quick_model"])
        return get_config(db)
    cur = get_config(db)
    next_cfg = {
        "autonomy_level": cur["autonomy_level"],
        "single_entry": cur["single_entry"],
        "approval_mode": normalize_approval_mode(cur.get("approval_mode")),
        "auto_start_low_risk": cur.get("auto_start_low_risk", True) is True,
        "auto_start_feedback": cur.get("auto_start_feedback", DEFAULT_BOT_CONFIG["auto_start_feedback"]) is True,
        "fast_text": cur.get("fast_text", DEFAULT_BOT_CONFIG["fast_text"]) is True,
        "troubleshooting_policy": str(cur.get("troubleshooting_policy") or "auto_fix_or_confirm"),
        "sources": dict(cur["sources"]),
        "policy_slot": {
            "preset": cur["policy_slot"]["preset"],
            "app_bot_default": cur["policy_slot"]["app_bot_default"],
            "work_tracks_in_action": cur["policy_slot"]["work_tracks_in_action"],
            "rules": list(cur["policy_slot"]["rules"]),
        },
        "verify_policy": _normalize_verify_policy(cur.get("verify_policy")),
        "default_model": cur.get("default_model", ""),
        "default_agent": cur.get("default_agent", ""),
        "default_model_params": dict(cur.get("default_model_params") or {}),
        "cooldown_seconds": int(cur.get("cooldown_seconds") or 120),
        "auto_paused": bool(cur.get("auto_paused", False)),
    }
    if "autonomy_level" in patch:
        lvl = str(patch.get("autonomy_level") or "").strip().upper()
        if lvl not in AUTONOMY_LEVELS:
            raise Problem(f"不支持的自治等级：{lvl or '(空)'}")
        next_cfg["autonomy_level"] = lvl
    if "single_entry" in patch:
        next_cfg["single_entry"] = bool(patch.get("single_entry"))
    for flag in ("auto_start_feedback", "fast_text"):
        if flag in patch:
            if type(patch[flag]) is not bool:
                raise Problem("请选择有效的对话或启动策略")
            next_cfg[flag] = patch[flag]
    if "auto_start_low_risk" in patch:
        next_cfg["auto_start_low_risk"] = patch["auto_start_low_risk"] is True
        if not next_cfg["auto_start_low_risk"]:
            next_cfg["approval_mode"] = "review"
        elif next_cfg["approval_mode"] == "review":
            next_cfg["approval_mode"] = DEFAULT_APPROVAL_MODE
    if "approval_mode" in patch:
        mode = normalize_approval_mode(patch.get("approval_mode"), strict=True)
        next_cfg["approval_mode"] = mode
        next_cfg["auto_start_low_risk"] = mode != "review"
        next_cfg["auto_start_feedback"] = mode != "review"
    if "troubleshooting_policy" in patch:
        tp_val = str(patch.get("troubleshooting_policy") or "").strip().lower()
        if tp_val not in TROUBLESHOOTING_POLICIES:
            raise Problem(f"不支持的排查推进策略：{tp_val or '(空)'}")
        next_cfg["troubleshooting_policy"] = tp_val
    if "default_model" in patch:
        next_cfg["default_model"] = str(patch.get("default_model") or "").strip()[:120]
    if "default_agent" in patch:
        next_cfg["default_agent"] = str(patch.get("default_agent") or "").strip()[:80]
    if isinstance(patch.get("default_model_params"), dict):
        next_cfg["default_model_params"] = dict(patch["default_model_params"])
    if "cooldown_seconds" in patch:
        try:
            cd = int(patch.get("cooldown_seconds") or 120)
        except (TypeError, ValueError):
            raise Problem("冷静期秒数无效")
        if cd not in (30, 120, 300):
            raise Problem("冷静期仅支持 30 / 120 / 300 秒")
        next_cfg["cooldown_seconds"] = cd
    if "auto_paused" in patch:
        next_cfg["auto_paused"] = bool(patch.get("auto_paused"))
        try:
            from . import secretary_autonomy
            secretary_autonomy.wake_autonomy_loop()
        except Exception:
            pass
    if isinstance(patch.get("sources"), dict):
        for key in ("local", "feishu", "team"):
            if key in patch["sources"]:
                next_cfg["sources"][key] = bool(patch["sources"][key])
    if isinstance(patch.get("policy_slot"), dict):
        ps_patch = patch["policy_slot"]
        merged_ps = dict(next_cfg["policy_slot"])
        if "preset" in ps_patch:
            preset_id = str(ps_patch.get("preset") or "").strip().lower()
            if preset_id not in POLICY_PRESETS:
                raise Problem(f"不支持的策略预设：{preset_id or '(空)'}")
            merged_ps["preset"] = preset_id
            # Switching preset updates its defaults unless explicitly overridden in the same patch
            if "app_bot_default" not in ps_patch:
                merged_ps["app_bot_default"] = POLICY_PRESETS[preset_id]["app_bot_default"]
            if "work_tracks_in_action" not in ps_patch:
                merged_ps["work_tracks_in_action"] = POLICY_PRESETS[preset_id]["work_tracks_in_action"]
        if "app_bot_default" in ps_patch:
            abd = str(ps_patch.get("app_bot_default") or "").strip().lower()
            if abd not in POLICY_ACTIONS:
                raise Problem(f"不支持的应用通知默认动作：{abd or '(空)'}")
            merged_ps["app_bot_default"] = abd
        if "work_tracks_in_action" in ps_patch:
            merged_ps["work_tracks_in_action"] = bool(ps_patch.get("work_tracks_in_action"))
        if isinstance(ps_patch.get("rules"), list):
            merged_ps["rules"] = ps_patch["rules"]
        next_cfg["policy_slot"] = _normalize_policy_slot(merged_ps)
    if isinstance(patch.get("verify_policy"), dict):
        vp_patch = patch["verify_policy"]
        merged_vp = dict(next_cfg["verify_policy"])
        if "mode" in vp_patch:
            vp_mode = str(vp_patch.get("mode") or "").strip().lower()
            if vp_mode not in VERIFY_POLICY_MODES:
                raise Problem(f"不支持的验收策略档位：{vp_mode or '(空)'}")
            merged_vp["mode"] = vp_mode
        if "auto_archive_hours" in vp_patch:
            try:
                vp_hours = int(vp_patch.get("auto_archive_hours") or 24)
            except (TypeError, ValueError):
                raise Problem("自动归档窗口小时数无效")
            if vp_hours not in VERIFY_AUTO_ARCHIVE_HOURS:
                raise Problem("自动归档窗口仅支持 1 / 2 / 4 / 24 小时")
            merged_vp["auto_archive_hours"] = vp_hours
            merged_vp["user_set_hours"] = True
        if "max_recent_items" in vp_patch:
            try:
                vp_cap = int(vp_patch.get("max_recent_items") or RECENT_DONE_MAX_ITEMS)
            except (TypeError, ValueError):
                raise Problem("近期完成保留上限无效")
            merged_vp["max_recent_items"] = max(1, min(50, vp_cap))
        next_cfg["verify_policy"] = _normalize_verify_policy(merged_vp)
    return _persist_config(db, next_cfg)


def mutate_policy_rule(db, payload: dict[str, Any]) -> dict[str, Any]:
    """Add, update, toggle, or delete a Policy Slot rule (`POST /api/bot/policy/rule`)."""
    cur = get_config(db)
    ps = dict(cur["policy_slot"])
    rules = list(ps.get("rules") or [])
    op = str(payload.get("op") or "upsert").strip().lower()
    rid = str(payload.get("id") or "").strip()

    if op == "delete":
        if not rid:
            raise Problem("缺少规则 ID")
        rules = [r for r in rules if r["id"] != rid]
        return update_config(db, {"policy_slot": {"rules": rules}})

    if op == "toggle":
        if not rid:
            raise Problem("缺少规则 ID")
        found = False
        for r in rules:
            if r["id"] == rid:
                r["enabled"] = bool(payload.get("enabled", not r.get("enabled", True)))
                found = True
        if not found:
            raise Problem("未找到对应策略规则", 404)
        return update_config(db, {"policy_slot": {"rules": rules}})

    norm = _normalize_policy_rule(payload.get("rule") if isinstance(payload.get("rule"), dict) else payload)
    if not norm:
        raise Problem("规则格式无效")
    # Deduplicate by same (source, sender_kind, sorted keywords) when creating new rule without explicit id
    replaced = False
    for idx, existing in enumerate(rules):
        same_id = bool(rid and existing["id"] == rid)
        same_sig = (
            not rid
            and existing["match"].get("source") == norm["match"].get("source")
            and existing["match"].get("sender_kind") == norm["match"].get("sender_kind")
            and sorted(k.lower() for k in existing["match"].get("keywords") or [])
            == sorted(k.lower() for k in norm["match"].get("keywords") or [])
            and bool(norm["match"].get("keywords"))
        )
        if same_id or same_sig:
            norm["id"] = existing["id"]
            rules[idx] = norm
            replaced = True
            break
    if not replaced:
        rules.insert(0, norm)
    return update_config(db, {"policy_slot": {"rules": rules}})


def _is_app_bot_feishu_item(raw_item: dict[str, Any], *, title: str = "", summary: str = "", chat_name: str = "", sender: str = "") -> bool:
    sr = raw_item.get("self_review") if isinstance(raw_item.get("self_review"), dict) else {}
    if sr.get("is_bot_source"):
        return True
    hay = " ".join([
        str(chat_name or raw_item.get("chat_name") or ""),
        str(sender or raw_item.get("sender_name") or ""),
        str(title or raw_item.get("headline") or ""),
        str(summary or raw_item.get("summary") or "")[:120],
    ])
    if str(raw_item.get("item_kind") or "") == "context_note" and _APP_BOT_SIGNAL_RE.search(hay):
        return True
    if _APP_BOT_SIGNAL_RE.search(str(chat_name or raw_item.get("chat_name") or "")) or _APP_BOT_SIGNAL_RE.search(str(sender or raw_item.get("sender_name") or "")):
        return True
    if re.search(r"(?:环境[:：]\s*production|production\s*正式环境|邮箱助手|审批提醒|pr\s*提醒|构建失败|部署通知)", hay, re.I):
        return True
    return False


def _evaluate_policy_slot(
    policy_slot: dict[str, Any],
    *,
    source: str,
    sender_kind: str,
    line: str,
    title: str,
    summary: str,
    chat_name: str = "",
    sender: str = "",
    extra_text: str = "",
    default_bucket: str = "action_required",
    priority: str = "normal",
    kind: str = "",
) -> tuple[str, str, str]:
    """Evaluate Pluggable Policy Slot rules + preset.

    Returns `(decision, reason, rule_id)` where `decision` is one of:
    `"keep" | "promote_action" | "digest" | "mute"`.
    """
    hay = " ".join([title, summary, chat_name, sender, extra_text]).lower()
    for rule in policy_slot.get("rules") or []:
        if not rule.get("enabled", True):
            continue
        m = rule.get("match") or {}
        if m.get("source") and m["source"] != source:
            continue
        if m.get("sender_kind") and m["sender_kind"] != sender_kind:
            continue
        if m.get("line") and m["line"] != line:
            continue
        kws = [str(k).strip().lower() for k in (m.get("keywords") or []) if str(k).strip()]
        if kws and not any(kw in hay for kw in kws):
            continue
        if not m.get("source") and not m.get("sender_kind") and not m.get("line") and not kws:
            continue
        act = str(rule.get("action") or "digest")
        act_lbl = {"promote_action": "升格待拍板", "digest": "折叠进摘要", "mute": "静默过滤"}.get(act, act)
        return act, f"规则「{rule.get('name') or '自定义'}」· {act_lbl}", str(rule.get("id") or "")

    preset_id = str(policy_slot.get("preset") or "balanced")
    preset_meta = POLICY_PRESETS.get(preset_id, POLICY_PRESETS["balanced"])
    app_bot_def = str(policy_slot.get("app_bot_default") or preset_meta["app_bot_default"])
    hi_kws = [k.lower() for k in (preset_meta.get("high_signal_keywords") or [])]

    if sender_kind == "app_bot":
        if preset_id == "ops_oncall" and any(k in hay for k in hi_kws):
            return "promote_action", f"{preset_meta['short']} · 关键研发/运维通知升格", ""
        if preset_id == "balanced" and any(k in hay for k in hi_kws):
            return "promote_action", f"{preset_meta['short']} · 高危告警/审批升格", ""
        if app_bot_def == "promote_action":
            return "promote_action", f"{preset_meta['short']} · 应用通知置顶拍板", ""
        if app_bot_def == "mute":
            return "mute", f"{preset_meta['short']} · 应用/机器人通知已静默", ""
        return "digest", f"{preset_meta['short']} · 应用/机器人通知归入摘要", ""

    if sender_kind == "work_track" and default_bucket == "action_required":
        if not policy_slot.get("work_tracks_in_action", True):
            return "digest", f"{preset_meta['short']} · 未竟项降噪归入摘要", ""

    if preset_id == "focus_deep" and source == "feishu" and default_bucket == "action_required" and priority != "urgent":
        return "digest", "深度专注 · 非紧急飞书消息归入摘要", ""

    if preset_id == "biz_pm" and source == "feishu" and default_bucket == "action_required":
        if any(k in hay for k in ("ci", "github", "gitlab", "jenkins", "流水线", "构建")):
            return "digest", "产品商务 · 研发流水线通知归入摘要", ""

    return "keep", "", ""


def _line_name_map(db) -> dict[str, str]:
    out: dict[str, str] = {}
    for r in rows(db, "SELECT id, name FROM lines"):
        out[str(r["id"])] = str(r["name"] or r["id"])
    return out


def _archived_keys(db, kind: str) -> set[str]:
    prefix = f"archive:{kind}:"
    return {
        str(r["key"])[len(prefix) :]
        for r in rows(db, "SELECT key FROM meta WHERE key LIKE ?", (prefix + "%",))
    }


def _acked_task_ids(db) -> set[str]:
    prefix = "ack:done:"
    acked = {
        str(r["key"])[len(prefix) :]
        for r in rows(db, "SELECT key FROM meta WHERE key LIKE ?", (prefix + "%",))
    }
    try:
        acked.update(str(k) for k in ack_map(db).keys() if k)
    except Exception:
        pass
    return acked


def _priority_rank(priority: str) -> int:
    return {"urgent": 3, "high": 2, "normal": 1, "low": 0}.get(priority, 1)


def _feishu_item_priority(item: dict[str, Any]) -> tuple[str, int]:
    sr = item.get("self_review") or {}
    pri = str(sr.get("priority") or "").strip().lower()
    score = int(sr.get("priority_score") or 0)
    if pri == "urgent" or score >= 85:
        return "urgent", max(score, 90)
    if pri in ("action", "high") or item.get("item_kind") in ("reply_draft", "task_proposal") or score >= 65:
        return "high", max(score, 72)
    if pri == "fyi":
        return "low", max(score, 35)
    return "normal", max(score, 50)


def _is_feishu_actionable(item: dict[str, Any]) -> bool:
    if item.get("item_kind") == "muted_digest":
        return False
    sr = item.get("self_review") or {}
    pri = str(sr.get("priority") or "").strip().lower()
    if pri == "fyi":
        return False
    return True


def _build_buckets(
    db,
    store_root: Path | None = None,
    *,
    line: str = "",
    source: str = "",
    query: str = "",
    include_feishu_status: bool = False,
) -> dict[str, Any]:
    """Build normalized 4-bucket payload across local tasks/tracks, Feishu proxy, and Team."""
    cfg = get_config(db)
    enabled_sources = cfg["sources"]
    policy_slot = cfg["policy_slot"]
    clean_line = str(line or "").strip()
    clean_source = str(source or "").strip().lower()
    clean_query = str(query or "").strip().lower()
    line_names = _line_name_map(db)

    buckets: dict[str, list[dict[str, Any]]] = {
        "action_required": [],
        "in_progress": [],
        "inbox_digest": [],
        "completed": [],
    }
    filtered_items: list[dict[str, Any]] = []

    archived_tasks = _archived_keys(db, "task")
    archived_cands = _archived_keys(db, "candidate")
    acked_done = _acked_task_ids(db)

    # Track already-surfaced task IDs per bucket to prevent duplicate cards
    surfaced_action_tasks: set[str] = set()
    surfaced_progress_tasks: set[str] = set()
    surfaced_done_tasks: set[str] = set()

    # ── 1. Local Workbench (Tasks, Candidates, Workflow Gates, Work Tracks) ──
    if enabled_sources.get("local", True):
        # 1a. Candidates awaiting manual confirmation (VEECO-PROD-001)
        cand_rows = rows(
            db,
            "SELECT * FROM candidates WHERE status='pending' ORDER BY created DESC LIMIT 60",
        )
        for c in cand_rows:
            cid = str(c["id"])
            if cid in archived_cands:
                continue
            c_line = str(c.get("line") or "")
            if clean_line and c_line != clean_line:
                continue
            pri_raw = str(c.get("priority") or "normal").lower()
            pri = "urgent" if pri_raw == "urgent" else ("high" if pri_raw == "high" else "normal")
            buckets["action_required"].append(
                {
                    "id": f"local:candidate:{cid}",
                    "bucket": "action_required",
                    "source": "local",
                    "kind": "task_candidate",
                    "priority": pri,
                    "priority_score": 82 if pri in ("urgent", "high") else 74,
                    "title": _clean_text(c.get("title") or "待确认任务", 120),
                    "summary": _clean_text(c.get("body") or c.get("criteria") or "等待你确认后启动执行", 220),
                    "line": c_line,
                    "line_name": line_names.get(c_line, c_line or "全局"),
                    "sender": str(c.get("source") or "工作台"),
                    "chat_name": "",
                    "draft": "",
                    "why_care": "新任务待你 1 键确认后方可自动推进",
                    "risk": "low",
                    "ts": int(c.get("created") or 0),
                    "unread": True,
                    "group_count": 1,
                    "meta": {
                        "candidate_id": cid,
                        "version": int(c.get("version") or 1),
                        "flow": str(c.get("flow") or ""),
                        "agent": str(c.get("agent") or ""),
                    },
                }
            )

        # 1b. Workflow approval gates
        try:
            gates = my_workflows.list_pending_workflow_gates(db)
        except Exception:
            gates = []
        for gt in gates:
            g_line = str(gt.get("line") or "")
            if clean_line and g_line and g_line != clean_line:
                continue
            run_id = str(gt.get("run_id") or gt.get("id") or "")
            rev = int(gt.get("revision") or 1)
            node_title = str(gt.get("node_title") or gt.get("step_title") or "人工审核")
            gate_prompt = str(gt.get("gate_prompt") or gt.get("prompt") or gt.get("preview") or "等待确认继续执行后续步骤")
            buckets["action_required"].append(
                {
                    "id": f"local:gate:{run_id}",
                    "bucket": "action_required",
                    "source": "local",
                    "kind": "workflow_gate",
                    "priority": "high",
                    "priority_score": 84,
                    "title": _clean_text(gt.get("workflow_name") or gt.get("title") or "工作流审批门禁", 120),
                    "summary": _clean_text(f"{node_title}：{gate_prompt}", 220),
                    "line": g_line,
                    "line_name": line_names.get(g_line, g_line or "工作流"),
                    "sender": "工作流引擎",
                    "chat_name": "",
                    "draft": "",
                    "why_care": "流程门禁待拍板",
                    "risk": "medium",
                    "ts": int(gt.get("started_at") or gt.get("updated") or gt.get("created") or 0),
                    "unread": True,
                    "group_count": 1,
                    "meta": {
                        "gate_id": run_id,
                        "run_id": run_id,
                        "revision": rev,
                        "workflow_id": str(gt.get("workflow_id") or ""),
                        "node_id": str(gt.get("node_id") or ""),
                        "node_title": node_title,
                    },
                }
            )

        # 1c. Local Tasks (blocked / approval / active / recent done)
        task_rows = rows(
            db,
            """SELECT t.id, t.line, c.title, c.body, c.flow, c.target, t.status, t.reason, c.agent, t.revision,
                      d.body AS delivery, t.created, t.updated,
                      COALESCE((SELECT MAX(tc.files_count) FROM task_turn_changes tc WHERE tc.task=t.id), 0) AS changed_files_count,
                      COALESCE((SELECT COUNT(*) FROM task_artifacts a WHERE a.task=t.id), 0) AS artifacts_count
               FROM tasks t JOIN candidates c ON c.id=t.id
               LEFT JOIN deliveries d ON d.task=t.id
               ORDER BY t.updated DESC LIMIT 120""",
        )
        for t in task_rows:
            tid = str(t["id"])
            if tid in archived_tasks:
                continue
            t_line = str(t.get("line") or "")
            if clean_line and t_line != clean_line:
                continue
            st = str(t.get("status") or "")
            reason = str(t.get("reason") or "")
            title = _clean_text(t.get("title") or "未命名任务", 120)
            ts = int(t.get("updated") or t.get("created") or 0)
            if st == "blocked" or (st == "waiting" and reason in ("plan_confirm", "agent_question")):
                surfaced_action_tasks.add(tid)
                is_q = st == "waiting" and reason == "agent_question"
                is_plan = st == "waiting" and reason == "plan_confirm"
                kind = "task_question" if is_q else ("task_plan_confirm" if is_plan else "task_blocked")
                why = (
                    "Agent 正在等你回答关键问题"
                    if is_q
                    else ("方案待你确认后开干" if is_plan else "任务执行受阻，需要接管或重试")
                )
                buckets["action_required"].append(
                    {
                        "id": f"local:task:{tid}",
                        "bucket": "action_required",
                        "source": "local",
                        "kind": kind,
                        "priority": "urgent" if st == "blocked" else "high",
                        "priority_score": 88 if st == "blocked" else 83,
                        "title": title,
                        "summary": _clean_text(reason if (reason and reason not in ("plan_confirm", "agent_question")) else why, 220),
                        "line": t_line,
                        "line_name": line_names.get(t_line, t_line or "全局"),
                        "sender": str(t.get("agent") or "本机"),
                        "chat_name": "",
                        "draft": "",
                        "why_care": why,
                        "risk": "medium" if st == "blocked" else "low",
                        "ts": ts,
                        "unread": True,
                        "group_count": 1,
                        "meta": {
                            "task_id": tid,
                            "revision": int(t.get("revision") or 1),
                            "status": st,
                            "reason": reason,
                            "agent": str(t.get("agent") or ""),
                        },
                    }
                )
            elif st in ("running", "queued", "publishing", "remote", "waiting"):
                surfaced_progress_tasks.add(tid)
                st_text = {
                    "running": "进行中",
                    "queued": "排队等待执行",
                    "publishing": "外部交付核实中",
                    "remote": "等待云端回执",
                    "waiting": "等待材料或复查",
                }.get(st, st)
                buckets["in_progress"].append(
                    {
                        "id": f"local:task:{tid}",
                        "bucket": "in_progress",
                        "source": "local",
                        "kind": "task_running",
                        "priority": "high" if st == "running" else "normal",
                        "priority_score": 76 if st == "running" else 60,
                        "title": title,
                        "summary": _clean_text(reason or st_text, 220),
                        "line": t_line,
                        "line_name": line_names.get(t_line, t_line or "全局"),
                        "sender": str(t.get("agent") or "本机"),
                        "chat_name": "",
                        "draft": "",
                        "why_care": st_text,
                        "risk": "low",
                        "ts": ts,
                        "unread": False,
                        "group_count": 1,
                        "meta": {
                            "task_id": tid,
                            "revision": int(t.get("revision") or 1),
                            "status": st,
                            "agent": str(t.get("agent") or ""),
                        },
                    }
                )
            elif st == "done" and len(surfaced_done_tasks) < 30:
                surfaced_done_tasks.add(tid)
                sem_kind = classify_task_semantic_kind(
                    str(t.get("flow") or ""),
                    changed_files_count=int(t.get("changed_files_count") or 0),
                    artifacts_count=int(t.get("artifacts_count") or 0),
                    has_target=bool(str(t.get("target") or "").strip()),
                    title=title,
                    body=str(t.get("body") or ""),
                )
                is_light_info = is_info_summary_semantic(sem_kind) and str(t.get("flow") or "").strip().lower() == "quick"
                is_unacked = (tid not in acked_done) and not is_light_info
                deliv_raw = str(t.get("delivery") or "")
                deliv_summary = _clean_text(re.sub(r"[#>*`\[\]]+", " ", deliv_raw), 200)
                done_lbl = semantic_done_label(sem_kind)
                why_care = ("新交付待阅读" if sem_kind in ("delivery", "build") else f"{done_lbl}待查看") if is_unacked else done_lbl
                buckets["completed"].append(
                    {
                        "id": f"local:done:{tid}",
                        "bucket": "completed",
                        "source": "local",
                        "kind": "task_done",
                        "priority": "normal" if is_unacked else "low",
                        "priority_score": 68 if is_unacked else 30,
                        "title": title,
                        "summary": deliv_summary or f"{done_lbl}，点击查看完整结果",
                        "line": t_line,
                        "line_name": line_names.get(t_line, t_line or "全局"),
                        "sender": str(t.get("agent") or "本机"),
                        "chat_name": "",
                        "draft": "",
                        "why_care": why_care,
                        "risk": "low",
                        "ts": ts,
                        "unread": is_unacked,
                        "group_count": 1,
                        "meta": {
                            "task_id": tid,
                            "acked": not is_unacked,
                            "agent": str(t.get("agent") or ""),
                            "semantic_kind": sem_kind,
                            "done_label": done_lbl,
                        },
                    }
                )

        # 1d. Unfinished Work Tracks (open + recently closed)
        try:
            tracks_res = work_tracks.list_tracks(db, line=clean_line, include_done=True)
            all_tracks = tracks_res.get("tracks") or []
        except Exception:
            all_tracks = []
        closed_track_count = 0
        for trk in all_tracks:
            trk_id = str(trk.get("id") or "")
            trk_state = str(trk.get("state") or "active")
            ekind = str(trk.get("entity_kind") or "")
            eid = str(trk.get("entity_id") or "")
            if ekind == "thread" and eid and work_tracks.is_internal_bot_or_matter_thread(db, eid):
                continue
            t_line = str(trk.get("line") or "")
            if clean_line and t_line != clean_line:
                continue
            ts = int(trk.get("last_activity_at") or trk.get("updated") or 0)
            summary = _clean_text(trk.get("next_action") or trk.get("progress_summary") or trk.get("auto_reason") or "", 220)
            sub_tot = int(trk.get("subtasks_total") or 0)
            sub_done = int(trk.get("subtasks_done") or 0)
            base_meta = {
                "track_id": trk_id,
                "entity_kind": ekind,
                "entity_id": eid,
                "track_state": trk_state,
                "subtasks_done": sub_done,
                "subtasks_total": sub_tot,
                "is_forgotten": bool(trk.get("is_forgotten")),
                "origin": str(trk.get("origin") or ""),
                "host_status": str(trk.get("host_status") or ""),
            }
            if trk_state in ("done", "cancelled"):
                if ekind == "task" and eid in surfaced_done_tasks:
                    continue
                if closed_track_count >= 15:
                    continue
                closed_track_count += 1
                buckets["completed"].append(
                    {
                        "id": f"local:track_done:{trk_id}",
                        "bucket": "completed",
                        "source": "local",
                        "kind": "track_done",
                        "priority": "low",
                        "priority_score": 26,
                        "title": _clean_text(trk.get("title") or "未竟事项", 120),
                        "summary": summary or ("已完成收尾" if trk_state == "done" else "已取消追踪"),
                        "line": t_line,
                        "line_name": line_names.get(t_line, t_line or "全局"),
                        "sender": "未竟雷达",
                        "chat_name": "",
                        "draft": "",
                        "why_care": "已完结未竟项" if trk_state == "done" else "已取消",
                        "risk": "low",
                        "ts": ts,
                        "unread": False,
                        "group_count": 1,
                        "meta": base_meta,
                    }
                )
            elif trk_state == "waiting_me" or trk.get("is_forgotten"):
                if ekind == "task" and eid in surfaced_action_tasks:
                    continue
                trk_title = _clean_text(trk.get("title") or "未竟事项", 120)
                trk_summary = summary or "有待你决策或推进的未竟项"
                pol_act, pol_reason, pol_rid = _evaluate_policy_slot(
                    policy_slot,
                    source="local",
                    sender_kind="work_track",
                    line=t_line,
                    title=trk_title,
                    summary=trk_summary,
                    sender="未竟雷达",
                    default_bucket="action_required",
                    priority="high",
                    kind="track_waiting_me",
                )
                trk_card = {
                    "id": f"local:track:{trk_id}",
                    "bucket": "action_required",
                    "source": "local",
                    "kind": "track_waiting_me",
                    "sender_kind": "work_track",
                    "is_app_bot": False,
                    "policy_reason": pol_reason,
                    "matched_rule_id": pol_rid,
                    "priority": "high",
                    "priority_score": 78 if trk_state == "waiting_me" else 72,
                    "title": trk_title,
                    "summary": trk_summary,
                    "line": t_line,
                    "line_name": line_names.get(t_line, t_line or "全局"),
                    "sender": "未竟雷达",
                    "chat_name": "",
                    "draft": "",
                    "why_care": "遗忘提醒 · 需拍板是否继续" if trk.get("is_forgotten") else "未竟事项等你拍板",
                    "risk": "low",
                    "ts": ts,
                    "unread": True,
                    "group_count": 1,
                    "meta": base_meta,
                }
                if pol_act == "mute":
                    trk_card["bucket"] = "filtered"
                    filtered_items.append(trk_card)
                elif pol_act == "digest":
                    trk_card["bucket"] = "inbox_digest"
                    trk_card["priority"] = "low"
                    trk_card["priority_score"] = 45
                    buckets["inbox_digest"].append(trk_card)
                else:
                    buckets["action_required"].append(trk_card)
            elif trk_state in ("active", "waiting_ext", "hold"):
                if ekind == "task" and eid in surfaced_progress_tasks:
                    continue
                buckets["in_progress"].append(
                    {
                        "id": f"local:track:{trk_id}",
                        "bucket": "in_progress",
                        "source": "local",
                        "kind": "track_active",
                        "priority": "normal" if trk_state != "hold" else "low",
                        "priority_score": 66 if trk_state == "active" else (52 if trk_state == "waiting_ext" else 40),
                        "title": _clean_text(trk.get("title") or "未竟事项", 120),
                        "summary": summary or "进行中的未竟事项",
                        "line": t_line,
                        "line_name": line_names.get(t_line, t_line or "全局"),
                        "sender": "未竟雷达",
                        "chat_name": "",
                        "draft": "",
                        "why_care": "暂缓待复查" if trk_state == "hold" else ("等待外部回复" if trk_state == "waiting_ext" else "持续追踪中"),
                        "risk": "low",
                        "ts": ts,
                        "unread": False,
                        "group_count": 1,
                        "meta": base_meta,
                    }
                )

    # ── 2. Feishu Personal Proxy ─────────────────────────────────────────────
    feishu_stats: dict[str, Any] = {}
    if enabled_sources.get("feishu", True):
        try:
            fp = feishu_proxy.overview(db, store_root=store_root, include_feishu=include_feishu_status)
        except Exception:
            fp = {}
        feishu_stats = dict(fp.get("stats") or {})
        pending_fp = fp.get("pending_items") or []
        recent_fp = fp.get("recent_items") or []

        # Group low-priority FYI / muted_digest / policy-folded app notifications by chat_id
        digest_groups: dict[str, list[dict[str, Any]]] = {}

        for it in pending_fp:
            it_line = str(it.get("target_line_id") or "")
            if clean_line and it_line and it_line != clean_line:
                continue
            sr = it.get("self_review") if isinstance(it.get("self_review"), dict) else {}
            src_msg_ids = it.get("source_msg_ids") if isinstance(it.get("source_msg_ids"), list) else []
            pri, score = _feishu_item_priority(it)
            ts = int(it.get("updated_at") or it.get("created_at") or 0)
            chat_name = str(it.get("chat_name") or it.get("sender_name") or "飞书会话")
            sender_name = str(it.get("sender_name") or chat_name)
            headline = _clean_text(it.get("headline") or it.get("summary") or chat_name, 120)
            summary = _clean_text(it.get("summary") or it.get("source_excerpt") or "", 220)
            why_care = str(sr.get("why_care") or "")
            key_points = [str(p) for p in (sr.get("key_points") or []) if str(p).strip()][:4]
            is_app_bot = _is_app_bot_feishu_item(it, title=headline, summary=summary, chat_name=chat_name, sender=sender_name)
            sender_kind = "app_bot" if is_app_bot else "human"
            default_actionable = _is_feishu_actionable(it)
            pol_act, pol_reason, pol_rid = _evaluate_policy_slot(
                policy_slot,
                source="feishu",
                sender_kind=sender_kind,
                line=it_line,
                title=headline,
                summary=summary,
                chat_name=chat_name,
                sender=sender_name,
                extra_text=str(it.get("source_excerpt") or "")[:240],
                default_bucket="action_required" if default_actionable else "inbox_digest",
                priority=pri,
                kind=str(it.get("item_kind") or ""),
            )

            if pol_act == "mute":
                filtered_items.append(
                    {
                        "id": f"feishu:filtered:{it['id']}",
                        "bucket": "filtered",
                        "source": "feishu",
                        "kind": "feishu_digest",
                        "sender_kind": sender_kind,
                        "is_app_bot": is_app_bot,
                        "policy_reason": pol_reason or "策略已静默",
                        "matched_rule_id": pol_rid,
                        "title": headline,
                        "summary": summary,
                        "line": it_line,
                        "line_name": line_names.get(it_line, it_line or "飞书"),
                        "sender": sender_name,
                        "chat_name": chat_name,
                        "ts": ts,
                        "meta": {"proxy_item_id": str(it["id"]), "chat_id": str(it.get("chat_id") or "")},
                    }
                )
                continue

            if "核对这件事的回复依据" in why_care and pol_act != "digest":
                buckets["in_progress"].append(
                    {
                        "id": f"feishu:research:{it['id']}",
                        "bucket": "in_progress",
                        "source": "feishu",
                        "kind": "feishu_researching",
                        "sender_kind": sender_kind,
                        "is_app_bot": is_app_bot,
                        "policy_reason": pol_reason,
                        "matched_rule_id": pol_rid,
                        "priority": "normal",
                        "priority_score": 58,
                        "title": headline,
                        "summary": summary,
                        "line": it_line,
                        "line_name": line_names.get(it_line, it_line or "飞书"),
                        "sender": sender_name,
                        "chat_name": chat_name,
                        "draft": "",
                        "why_care": why_care,
                        "risk": "low",
                        "ts": ts,
                        "unread": False,
                        "group_count": int(sr.get("message_count") or len(src_msg_ids) or 1),
                        "meta": {
                            "proxy_item_id": str(it["id"]),
                            "chat_id": str(it.get("chat_id") or ""),
                        },
                    }
                )
            elif pol_act == "promote_action" or (default_actionable and pol_act != "digest"):
                draft = str(it.get("draft_body") or "") if it.get("item_kind") == "reply_draft" else str(sr.get("reply_draft") or "")
                kind = "feishu_task_proposal" if it.get("item_kind") == "task_proposal" else "feishu_reply_draft"
                buckets["action_required"].append(
                    {
                        "id": f"feishu:item:{it['id']}",
                        "bucket": "action_required",
                        "source": "feishu",
                        "kind": kind,
                        "sender_kind": sender_kind,
                        "is_app_bot": is_app_bot,
                        "policy_reason": pol_reason,
                        "matched_rule_id": pol_rid,
                        "priority": "high" if pol_act == "promote_action" and pri in ("low", "normal") else pri,
                        "priority_score": max(score, 76) if pol_act == "promote_action" else score,
                        "title": headline,
                        "summary": summary,
                        "line": it_line,
                        "line_name": line_names.get(it_line, it_line or "飞书"),
                        "sender": sender_name,
                        "chat_name": chat_name,
                        "draft": draft,
                        "why_care": why_care or ("AI 已拟好回复草稿，待你 1 键确认发出" if draft else "飞书消息待你拍板处理"),
                        "risk": str(sr.get("risk") or "low"),
                        "ts": ts,
                        "unread": True,
                        "group_count": int(sr.get("message_count") or len(src_msg_ids) or 1),
                        "meta": {
                            "proxy_item_id": str(it["id"]),
                            "revision": int(it.get("revision") or 1),
                            "chat_id": str(it.get("chat_id") or ""),
                            "chat_type": str(it.get("chat_type") or ""),
                            "item_kind": str(it.get("item_kind") or ""),
                            "source_text": _clean_text(it.get("source_excerpt") or "", 420),
                            "key_points": key_points,
                            "research": sr.get("research"),
                            "echo_guard_flag": bool(it.get("echo_guard_flag")),
                            "confidence": sr.get("confidence"),
                            "is_app_bot": is_app_bot,
                        },
                    }
                )
            else:
                grp_key = str(it.get("chat_id") or it["id"])
                it_copy = dict(it)
                it_copy["_policy_reason"] = pol_reason
                it_copy["_matched_rule_id"] = pol_rid
                it_copy["_is_app_bot"] = is_app_bot
                it_copy["_sender_kind"] = sender_kind
                digest_groups.setdefault(grp_key, []).append(it_copy)

        for grp_key, grp_items in digest_groups.items():
            grp_items.sort(key=lambda x: int(x.get("updated_at") or x.get("created_at") or 0), reverse=True)
            lead = grp_items[0]
            it_line = str(lead.get("target_line_id") or "")
            chat_name = str(lead.get("chat_name") or lead.get("sender_name") or "飞书群/消息")
            lead_app_bot = bool(lead.get("_is_app_bot"))
            lead_pol_reason = str(lead.get("_policy_reason") or "")
            total_msgs = sum(
                max(
                    1,
                    int(
                        (x.get("self_review") if isinstance(x.get("self_review"), dict) else {}).get("message_count")
                        or len(x.get("source_msg_ids") if isinstance(x.get("source_msg_ids"), list) else [])
                        or 1
                    ),
                )
                for x in grp_items
            )
            pts: list[str] = []
            for x in grp_items:
                xsr = x.get("self_review") if isinstance(x.get("self_review"), dict) else {}
                x_kps = xsr.get("key_points") or []
                for p in x_kps:
                    sp = _clean_text(p, 110)
                    if sp and sp not in pts:
                        pts.append(sp)
                if not x_kps:
                    hl = _clean_text(x.get("headline") or x.get("summary") or "", 110)
                    if hl and hl not in pts:
                        pts.append(hl)
                if len(pts) >= 4:
                    break
            buckets["inbox_digest"].append(
                {
                    "id": f"feishu:digest:{grp_key}",
                    "bucket": "inbox_digest",
                    "source": "feishu",
                    "kind": "feishu_digest",
                    "sender_kind": "app_bot" if lead_app_bot else "human",
                    "is_app_bot": lead_app_bot,
                    "policy_reason": lead_pol_reason,
                    "matched_rule_id": str(lead.get("_matched_rule_id") or ""),
                    "priority": "low",
                    "priority_score": 42 if len(grp_items) > 1 else 35,
                    "title": f"{chat_name} · {_clean_text(lead.get('headline') or '信息摘要', 80)}",
                    "summary": _clean_text(lead.get("summary") or "；".join(pts), 220),
                    "line": it_line,
                    "line_name": line_names.get(it_line, it_line or "飞书"),
                    "sender": str(lead.get("sender_name") or chat_name),
                    "chat_name": chat_name,
                    "draft": "",
                    "why_care": lead_pol_reason or (f"已自动归并 {total_msgs} 条飞书消息（免打扰摘要）" if total_msgs > 1 else "飞书知会摘要"),
                    "risk": "low",
                    "ts": int(lead.get("updated_at") or lead.get("created_at") or 0),
                    "unread": True,
                    "group_count": total_msgs,
                    "meta": {
                        "proxy_item_id": str(lead["id"]),
                        "proxy_item_ids": [str(x["id"]) for x in grp_items],
                        "revision": int(lead.get("revision") or 1),
                        "chat_id": str(lead.get("chat_id") or ""),
                        "key_points": pts,
                        "is_muted": bool(lead.get("item_kind") == "muted_digest" or lead.get("is_muted_source")),
                        "is_app_bot": lead_app_bot,
                    },
                }
            )

        for it in recent_fp[:15]:
            it_line = str(it.get("target_line_id") or "")
            if clean_line and it_line and it_line != clean_line:
                continue
            st = str(it.get("status") or "")
            if st == "dismissed":
                continue
            st_lbl = {"sent": "已发送飞书回复", "approved": "已转为项目任务", "resolved": "已处理"}.get(st, "已处理")
            rsr = it.get("self_review") if isinstance(it.get("self_review"), dict) else {}
            r_src_ids = it.get("source_msg_ids") if isinstance(it.get("source_msg_ids"), list) else []
            buckets["completed"].append(
                {
                    "id": f"feishu:done:{it['id']}",
                    "bucket": "completed",
                    "source": "feishu",
                    "kind": "feishu_resolved",
                    "priority": "low",
                    "priority_score": 28,
                    "title": _clean_text(it.get("headline") or it.get("chat_name") or "飞书事项", 120),
                    "summary": _clean_text(it.get("draft_body") or it.get("summary") or st_lbl, 200),
                    "line": it_line,
                    "line_name": line_names.get(it_line, it_line or "飞书"),
                    "sender": str(it.get("sender_name") or it.get("chat_name") or "飞书"),
                    "chat_name": str(it.get("chat_name") or ""),
                    "draft": "",
                    "why_care": st_lbl,
                    "risk": "low",
                    "ts": int(it.get("updated_at") or it.get("created_at") or 0),
                    "unread": False,
                    "group_count": int(rsr.get("message_count") or len(r_src_ids) or 1),
                    "meta": {
                        "proxy_item_id": str(it["id"]),
                        "status": st,
                        "chat_id": str(it.get("chat_id") or ""),
                    },
                }
            )

    # ── 3. Veeco Team Collaborative Inquiries ────────────────────────────────
    team_enabled = False
    if enabled_sources.get("team", True):
        try:
            tm = team.overview(db, store_root=store_root)
        except Exception:
            tm = {}
        team_enabled = bool(tm.get("orgs"))

        for inq in tm.get("inbound_pending") or []:
            inq_id = str(inq.get("id") or inq.get("inquiry_id") or "")
            q_line = str(inq.get("local_line_id") or "")
            if clean_line and q_line and q_line != clean_line:
                continue
            card = inq.get("distilled_card") if isinstance(inq.get("distilled_card"), dict) else {}
            opts = card.get("options") if isinstance(card.get("options"), list) and card.get("options") else (
                inq.get("suggested_options") if isinstance(inq.get("suggested_options"), list) else []
            )
            is_l2 = str(card.get("triage_level") or "") == "L2_SENSITIVE_GUARD"
            from_who = str(inq.get("peer_display_name") or inq.get("from_display_name") or inq.get("from_handle") or "同事")
            org_name = str(inq.get("org_name") or "团队")
            rec_idx = card.get("recommended_option_index") if isinstance(card.get("recommended_option_index"), int) else 0
            draft_ans = str(card.get("draft_answer") or inq.get("draft_answer") or "")
            if not draft_ans and opts and 0 <= rec_idx < len(opts):
                first_opt = opts[rec_idx]
                draft_ans = str(first_opt.get("label") if isinstance(first_opt, dict) else first_opt or "")
            buckets["action_required"].append(
                {
                    "id": f"team:inbound:{inq_id}",
                    "bucket": "action_required",
                    "source": "team",
                    "kind": "team_inbound",
                    "priority": "urgent" if is_l2 else "high",
                    "priority_score": 89 if is_l2 else 81,
                    "title": _clean_text(f"{from_who} 协同问询：{inq.get('question') or inq.get('topic') or '待答复'}", 120),
                    "summary": _clean_text(inq.get("context_summary") or inq.get("question") or "", 220),
                    "line": q_line,
                    "line_name": line_names.get(q_line, org_name),
                    "sender": from_who,
                    "chat_name": org_name,
                    "draft": draft_ans,
                    "why_care": "检测到高敏关键词，请审慎核验或退回" if is_l2 else "同事协同请求待你确认答复（A1 拍板）",
                    "risk": "high" if is_l2 else "low",
                    "ts": int(inq.get("updated_at") or inq.get("created_at") or 0),
                    "unread": True,
                    "group_count": 1,
                    "meta": {
                        "inquiry_id": inq_id,
                        "revision": int(inq.get("revision") or 1),
                        "org_id": str(inq.get("org_id") or ""),
                        "status": str(inq.get("status") or ""),
                        "options": opts[:5],
                        "recommended_option_index": rec_idx,
                        "is_l2": is_l2,
                    },
                }
            )

        for inq in tm.get("outbound") or []:
            inq_id = str(inq.get("id") or inq.get("inquiry_id") or "")
            st = str(inq.get("status") or "")
            q_line = str(inq.get("local_line_id") or "")
            if clean_line and q_line and q_line != clean_line:
                continue
            to_who = str(inq.get("peer_display_name") or inq.get("to_display_name") or inq.get("to_handle") or "同事")
            org_name = str(inq.get("org_name") or "团队")
            ans_obj = inq.get("answer") if isinstance(inq.get("answer"), dict) else {}
            ans_text = str(ans_obj.get("answer_text") or ans_obj.get("reason_text") or inq.get("answer_text") or "")
            ts = int(inq.get("updated_at") or inq.get("created_at") or 0)
            if st == "draft_confirm":
                buckets["action_required"].append(
                    {
                        "id": f"team:outbound_draft:{inq_id}",
                        "bucket": "action_required",
                        "source": "team",
                        "kind": "team_outbound_draft",
                        "priority": "high",
                        "priority_score": 79,
                        "title": _clean_text(f"待确认发给 {to_who}：{inq.get('question') or ''}", 120),
                        "summary": _clean_text(inq.get("context_summary") or inq.get("question") or "", 220),
                        "line": q_line,
                        "line_name": line_names.get(q_line, org_name),
                        "sender": f"发往 {to_who}",
                        "chat_name": org_name,
                        "draft": str(inq.get("question") or ""),
                        "why_care": "对外协同问询草稿，需你 1 键确认发出",
                        "risk": "low",
                        "ts": ts,
                        "unread": True,
                        "group_count": 1,
                        "meta": {
                            "inquiry_id": inq_id,
                            "revision": int(inq.get("revision") or 1),
                            "org_id": str(inq.get("org_id") or ""),
                            "status": st,
                        },
                    }
                )
            elif st in ("queued_outbox", "routed", "delivered_to_peer", "distilling", "awaiting_peer_owner"):
                buckets["in_progress"].append(
                    {
                        "id": f"team:outbound:{inq_id}",
                        "bucket": "in_progress",
                        "source": "team",
                        "kind": "team_outbound_active",
                        "priority": "normal",
                        "priority_score": 56,
                        "title": _clean_text(f"等待 {to_who} 回复：{inq.get('question') or ''}", 120),
                        "summary": _clean_text(inq.get("question") or "", 220),
                        "line": q_line,
                        "line_name": line_names.get(q_line, org_name),
                        "sender": to_who,
                        "chat_name": org_name,
                        "draft": "",
                        "why_care": "已发起 Team 协同，等待对方回执",
                        "risk": "low",
                        "ts": ts,
                        "unread": False,
                        "group_count": 1,
                        "meta": {
                            "inquiry_id": inq_id,
                            "revision": int(inq.get("revision") or 1),
                            "org_id": str(inq.get("org_id") or ""),
                            "status": st,
                        },
                    }
                )
            elif st in ("answered", "closed"):
                buckets["inbox_digest"].append(
                    {
                        "id": f"team:reply:{inq_id}",
                        "bucket": "inbox_digest",
                        "source": "team",
                        "kind": "team_reply_received",
                        "priority": "normal",
                        "priority_score": 55,
                        "title": _clean_text(f"{to_who} 已回复：{inq.get('question') or ''}", 120),
                        "summary": _clean_text(ans_text or "已收到同事答复", 220),
                        "line": q_line,
                        "line_name": line_names.get(q_line, org_name),
                        "sender": to_who,
                        "chat_name": org_name,
                        "draft": "",
                        "why_care": "Team 协同已收到答复",
                        "risk": "low",
                        "ts": ts,
                        "unread": False,
                        "group_count": 1,
                        "meta": {
                            "inquiry_id": inq_id,
                            "org_id": str(inq.get("org_id") or ""),
                            "status": st,
                        },
                    }
                )

        for inq in (tm.get("inbound_recent") or [])[:12]:
            inq_id = str(inq.get("id") or inq.get("inquiry_id") or "")
            q_line = str(inq.get("local_line_id") or "")
            if clean_line and q_line and q_line != clean_line:
                continue
            from_who = str(inq.get("peer_display_name") or inq.get("from_display_name") or inq.get("from_handle") or "同事")
            org_name = str(inq.get("org_name") or "团队")
            ans_obj = inq.get("answer") if isinstance(inq.get("answer"), dict) else {}
            ans_text = str(ans_obj.get("answer_text") or ans_obj.get("reason_text") or inq.get("answer_text") or "")
            buckets["completed"].append(
                {
                    "id": f"team:done:{inq_id}",
                    "bucket": "completed",
                    "source": "team",
                    "kind": "team_resolved",
                    "priority": "low",
                    "priority_score": 25,
                    "title": _clean_text(f"已处理 {from_who} 问询：{inq.get('question') or ''}", 120),
                    "summary": _clean_text(ans_text or str(inq.get("status") or "已完成"), 200),
                    "line": q_line,
                    "line_name": line_names.get(q_line, org_name),
                    "sender": from_who,
                    "chat_name": org_name,
                    "draft": "",
                    "why_care": "已答复同事问询",
                    "risk": "low",
                    "ts": int(inq.get("updated_at") or inq.get("created_at") or 0),
                    "unread": False,
                    "group_count": 1,
                    "meta": {
                        "inquiry_id": inq_id,
                        "org_id": str(inq.get("org_id") or ""),
                        "status": str(inq.get("status") or ""),
                    },
                }
            )

    # Sort each bucket deterministically
    for b_key, items in buckets.items():
        if b_key == "action_required":
            items.sort(key=lambda x: (-_priority_rank(x["priority"]), -int(x["priority_score"]), -int(x["ts"])))
        elif b_key == "in_progress":
            items.sort(key=lambda x: (-int(x["priority_score"]), -int(x["ts"])))
        elif b_key == "inbox_digest":
            items.sort(key=lambda x: (-int(x["ts"]), -int(x["group_count"])))
        else:
            items.sort(key=lambda x: (-int(bool(x["unread"])), -int(x["ts"])))

    # Compute source totals BEFORE source/query filtering so filter pills show full counts
    all_items_unfiltered = [it for lst in buckets.values() for it in lst]
    by_source = {
        "all": len(all_items_unfiltered),
        "local": sum(1 for it in all_items_unfiltered if it["source"] == "local"),
        "feishu": sum(1 for it in all_items_unfiltered if it["source"] == "feishu"),
        "team": sum(1 for it in all_items_unfiltered if it["source"] == "team"),
    }

    # Optional source & keyword filters
    if clean_source in ("local", "feishu", "team"):
        for b_key in buckets:
            buckets[b_key] = [it for it in buckets[b_key] if it["source"] == clean_source]
    if clean_query:
        def _matches_query(it: dict[str, Any]) -> bool:
            hay = " ".join(
                [
                    str(it.get("title") or ""),
                    str(it.get("summary") or ""),
                    str(it.get("sender") or ""),
                    str(it.get("chat_name") or ""),
                    str(it.get("line_name") or ""),
                    str(it.get("why_care") or ""),
                    str(it.get("draft") or ""),
                ]
            ).lower()
            return clean_query in hay

        for b_key in buckets:
            buckets[b_key] = [it for it in buckets[b_key] if _matches_query(it)]

    counts = {
        "action_required": len(buckets["action_required"]),
        "in_progress": len(buckets["in_progress"]),
        "inbox_digest": len(buckets["inbox_digest"]),
        "completed": len(buckets["completed"]),
        "unacked_done": sum(1 for it in buckets["completed"] if it.get("unread")),
        "attention_total": len(buckets["action_required"]),
        "filtered_by_policy": len(filtered_items),
    }

    top_preview = ""
    if buckets["action_required"]:
        top = buckets["action_required"][0]
        top_preview = _clean_text(f"待拍板：{top['title']}", 60)
    elif buckets["in_progress"]:
        top = buckets["in_progress"][0]
        top_preview = _clean_text(f"进行中：{top['title']}", 60)
    elif buckets["inbox_digest"]:
        top = buckets["inbox_digest"][0]
        top_preview = _clean_text(f"新摘要：{top['title']}", 60)
    elif counts["unacked_done"]:
        top_preview = f"{counts['unacked_done']} 项新交付待查看"
    else:
        top_preview = "一切井然有序 · 发一句话给 Bot"

    return {
        "config": cfg,
        "counts": counts,
        "by_source": by_source,
        "top_preview": top_preview,
        "buckets": buckets,
        "filtered_items": filtered_items[:20],
        "feishu_stats": feishu_stats,
        "team_enabled": team_enabled,
        "generated_at": now(),
    }


def _align_master_roster_status(roster_members: list[dict[str, Any]], counts: dict[str, Any]) -> list[dict[str, Any]]:
    if not roster_members:
        return roster_members
    for m in roster_members:
        if not (m.get("is_master") or m.get("id") == "master"):
            continue
        if isinstance(m.get("matter_stats"), dict):
            # Already hydrated with per-Bot single-track stats by `bot_group.list_roster_summary`.
            continue
        urgent_n = int(counts.get("todo_urgent") or 0) + int(counts.get("tracking_blocked") or 0)
        trk_n = int(counts.get("in_progress") or counts.get("tracking") or 0)
        todo_n = int(counts.get("action_required") or counts.get("todo") or 0)
        if urgent_n > 0:
            m["status"] = "urgent"
            m["status_label"] = f"待关注 · {urgent_n}"
        elif trk_n > 0:
            m["status"] = "running"
            m["status_label"] = f"推进中 · {trk_n}"
        elif todo_n > 0:
            m["status"] = "running"
            m["status_label"] = f"待处理 · {todo_n}"
        else:
            m["status"] = "done"
            m["status_label"] = "主 Bot 在线"
        m["progress_text"] = m["status_label"]
    return roster_members


def snapshot_summary(db) -> dict[str, Any]:
    """Compact summary attached to `/api/state` (read-only, fast, v4-aligned)."""
    from . import bot_group

    cfg = get_config(db)
    ps = cfg["policy_slot"]
    roster_members = bot_group.list_roster_summary(db)
    active_tid_row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_ACTIVE_THREAD_KEY,)).fetchone()
    try:
        m_rows = db.execute(
            "SELECT bucket, sub_bucket, COUNT(*) AS c FROM bot_matters WHERE bucket != 'archived' GROUP BY bucket, sub_bucket"
        ).fetchall()
    except Exception:
        m_rows = []

    dm_running_total = 0
    try:
        r_dm = db.execute("SELECT COUNT(*) AS c FROM task_daemons WHERE status='running'").fetchone()
        dm_running_total = int(r_dm["c"] or 0) if r_dm else 0
    except Exception:
        dm_running_total = 0
    if m_rows:
        todo_u = todo_d = todo_v = todo_rd = trk_b = trk_r = trk_w = info_n = 0
        for r in m_rows:
            b, sb, c = str(r["bucket"] or ""), str(r["sub_bucket"] or ""), int(r["c"] or 0)
            if b == "todo":
                if sb == "urgent":
                    todo_u += c
                elif sb == "verify":
                    todo_v += c
                elif sb == "recent_done":
                    todo_rd += c
                else:
                    todo_d += c
            elif b == "tracking":
                if sb == "blocked":
                    trk_b += c
                elif sb == "waiting_ext":
                    trk_w += c
                else:
                    trk_r += c
            elif b == "info":
                info_n += c
        todo_tot = todo_u + todo_d + todo_v
        trk_tot = trk_b + trk_r + trk_w
        parts: list[str] = []
        if todo_u:
            parts.append(f"急件 {todo_u}")
        if todo_d:
            parts.append(f"待拍板 {todo_d}")
        if todo_v:
            parts.append(f"待验收 {todo_v}")
        if trk_tot:
            parts.append(f"推进中 {trk_tot}")
        top_preview = " · ".join(parts[:2]) if parts else "一切井然有序 · 直接发消息"
        counts_payload = {
            "todo": todo_tot,
            "todo_urgent": todo_u,
            "todo_decision": todo_d,
            "todo_verify": todo_v,
            "todo_recent_done": todo_rd,
            "tracking": trk_tot,
            "tracking_blocked": trk_b,
            "info": info_n,
            "action_required": todo_tot,
            "in_progress": trk_tot,
            "inbox_digest": info_n,
            "completed": todo_v,
            "unacked_done": todo_v,
            "attention_total": todo_tot,
            "running_daemons": dm_running_total,
        }
        return {
            "autonomy_level": cfg["autonomy_level"],
            "autonomy_short": cfg["autonomy_meta"]["short"],
            "single_entry": cfg["single_entry"],
            "policy_preset": ps["preset"],
            "policy_preset_short": ps["preset_meta"]["short"],
            "policy_rules_count": len(ps.get("rules") or []),
            "active_thread_id": str(active_tid_row["value"] or "") if active_tid_row else "",
            "counts": counts_payload,
            "by_source": {},
            "top_preview": top_preview,
            "members": _align_master_roster_status(roster_members, counts_payload),
        }

    ov = _build_buckets(db, store_root=None, include_feishu_status=False)
    return {
        "autonomy_level": ov["config"]["autonomy_level"],
        "autonomy_short": ov["config"]["autonomy_meta"]["short"],
        "single_entry": ov["config"]["single_entry"],
        "policy_preset": ps["preset"],
        "policy_preset_short": ps["preset_meta"]["short"],
        "policy_rules_count": len(ps.get("rules") or []),
        "active_thread_id": str(active_tid_row["value"] or "") if active_tid_row else "",
        "counts": ov["counts"],
        "by_source": ov["by_source"],
        "top_preview": ov["top_preview"],
        "members": _align_master_roster_status(roster_members, ov["counts"]),
    }


def is_bot_thread(db, thread_id: str) -> bool:
    tid = str(thread_id or "").strip()
    if not tid:
        return False
    row = db.execute("SELECT 1 FROM meta WHERE key=?", (BOT_THREAD_META_PREFIX + tid,)).fetchone()
    return bool(row)


def read_bot_thread(db) -> dict[str, Any] | None:
    """Read the active persistent Veeco Bot thread without acquiring a write lock."""
    row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_ACTIVE_THREAD_KEY,)).fetchone()
    if row and row["value"]:
        tid = str(row["value"]).strip()
        exists = db.execute("SELECT id FROM agent_threads WHERE id=?", (tid,)).fetchone()
        if exists:
            return agent_core.get_thread(db, tid)
    return None


def ensure_bot_thread(db, store_root: Path | None = None) -> dict[str, Any]:
    """Return the active persistent Veeco Bot thread (a standard `agent_threads` row)."""
    existing = read_bot_thread(db)
    if existing is not None:
        tid = str(existing.get("id") or "").strip()
        if tid:
            try:
                from .store import Store
                if Store.is_write_connection(db):
                    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_META_PREFIX + tid, "1"))
                    db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_OWNER_META_PREFIX + tid, "master"))
            except Exception:
                pass
        return existing
    return new_bot_thread(db, store_root=store_root)


def new_bot_thread(db, store_root: Path | None = None) -> dict[str, Any]:
    """Create a fresh persistent Veeco Bot conversation thread and mark it active."""
    prev_row = db.execute("SELECT value FROM meta WHERE key=?", (BOT_ACTIVE_THREAD_KEY,)).fetchone()
    prev_tid = str(prev_row["value"] or "").strip() if prev_row else ""
    if prev_tid:
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_META_PREFIX + prev_tid, "1"))
        db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_OWNER_META_PREFIX + prev_tid, "master"))
    th = agent_core.create_thread(
        db,
        line="",
        title="Veeco Bot",
        store_root=store_root,
        include_briefing=False,
    )
    tid = str(th["id"])
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_META_PREFIX + tid, "1"))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_OWNER_META_PREFIX + tid, "master"))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (BOT_ACTIVE_THREAD_KEY, tid))
    try:
        from . import bot_group
        bot_group.sync_master_thread_id(db, tid)
    except Exception:
        pass
    return agent_core.get_thread(db, tid)


def list_bot_history_threads(
    db,
    *,
    member_id: str = "master",
    exclude_thread_id: str = "",
) -> list[dict[str, Any]]:
    """Return non-empty historical Bot chat threads for `member_id`, ordered oldest -> newest (read-only)."""
    mid = str(member_id or "master").strip() or "master"
    excl = str(exclude_thread_id or "").strip()

    member_by_id: dict[str, dict[str, Any]] = {}
    owner_by_active_tid: dict[str, str] = {}
    try:
        for r in db.execute("SELECT id, name, thread_id, is_master FROM bot_group_members").fetchall():
            rid = str(r["id"] or "").strip()
            if not rid:
                continue
            member_by_id[rid] = {
                "id": rid,
                "name": str(r["name"] or "").strip(),
                "thread_id": str(r["thread_id"] or "").strip(),
                "is_master": bool(r["is_master"]),
            }
            if r["thread_id"]:
                owner_by_active_tid[str(r["thread_id"]).strip()] = rid
    except Exception:
        pass

    owner_meta: dict[str, str] = {}
    try:
        hi = BOT_THREAD_OWNER_META_PREFIX[:-1] + chr(ord(BOT_THREAD_OWNER_META_PREFIX[-1]) + 1)
        for r in db.execute(
            "SELECT key, value FROM meta WHERE key >= ? AND key < ?",
            (BOT_THREAD_OWNER_META_PREFIX, hi),
        ).fetchall():
            k = str(r["key"] or "")
            if k.startswith(BOT_THREAD_OWNER_META_PREFIX):
                owner_meta[k[len(BOT_THREAD_OWNER_META_PREFIX):]] = str(r["value"] or "").strip()
    except Exception:
        pass

    has_matters_tbl = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone()
    )
    matter_excl_sql = (
        "AND NOT EXISTS (SELECT 1 FROM bot_matters m WHERE m.thread_id = t.id)"
        if has_matters_tbl
        else ""
    )
    sql = f"""
        SELECT t.rowid AS _rowid, t.id, t.title, t.line, t.created, t.updated,
               COUNT(am.rowid) AS msg_count,
               SUM(CASE WHEN NOT (am.role = 'assistant' AND am.runtime = 'veeco-bot-group') THEN 1 ELSE 0 END) AS real_msg_count
        FROM agent_threads t
        JOIN meta bm ON bm.key = ? || t.id
        JOIN agent_messages am ON am.thread = t.id
        WHERE 1=1 {matter_excl_sql}
        GROUP BY t.id
        HAVING real_msg_count > 0
        ORDER BY t.created ASC, t.rowid ASC
    """
    candidates = db.execute(sql, (BOT_THREAD_META_PREFIX,)).fetchall()
    target_member = member_by_id.get(mid)
    target_title = f"Bot · {target_member['name']}"[:48] if (target_member and target_member.get("name")) else ""

    out: list[dict[str, Any]] = []
    for r in candidates:
        tid = str(r["id"] or "").strip()
        if not tid or (excl and tid == excl):
            continue
        explicit_owner = owner_meta.get(tid, "")
        if explicit_owner:
            if explicit_owner != mid:
                continue
        else:
            active_owner = owner_by_active_tid.get(tid, "")
            if active_owner:
                if active_owner != mid:
                    continue
            else:
                title = str(r["title"] or "").strip()
                if mid == "master":
                    if title.startswith("Bot · "):
                        continue
                else:
                    if not target_title or title != target_title:
                        continue
        out.append(
            {
                "id": tid,
                "title": str(r["title"] or ""),
                "line": str(r["line"] or ""),
                "created": int(r["created"] or 0),
                "updated": int(r["updated"] or 0),
                "msg_count": int(r["msg_count"] or 0),
            }
        )
    return out


def read_bot_thread_history_meta(
    db,
    *,
    member_id: str = "master",
    active_thread_id: str = "",
) -> dict[str, Any]:
    """Return lightweight read-only metadata indicating whether older Bot sessions exist."""
    hist = list_bot_history_threads(db, member_id=member_id, exclude_thread_id=active_thread_id)
    return {
        "has_more": bool(hist),
        "total_sessions": len(hist),
    }


def read_bot_thread_history(
    db,
    *,
    member_id: str = "master",
    active_thread_id: str = "",
    before_thread_id: str = "",
    before_msg_created: int = 0,
    before_msg_rowid: int = 0,
    limit: int = 24,
) -> dict[str, Any]:
    """Read paginated historical Bot sessions before the active thread or cursor (read-only)."""
    from . import uploads

    lim = max(1, min(int(limit or 24), 80))
    hist_threads = list_bot_history_threads(db, member_id=member_id, exclude_thread_id=active_thread_id)
    total_sessions = len(hist_threads)
    if not hist_threads:
        return {"sessions": [], "has_more": False, "next_cursor": None, "total_sessions": 0}

    before_tid = str(before_thread_id or "").strip()
    before_created = int(before_msg_created or 0)
    before_rowid = int(before_msg_rowid or 0)

    if before_tid and before_tid != str(active_thread_id or "").strip():
        idx_map = {t["id"]: i for i, t in enumerate(hist_threads)}
        if before_tid in idx_map:
            cur_idx = idx_map[before_tid]
            if before_rowid <= 0:
                cur_idx -= 1
        else:
            # Cursor thread may have been empty/unpersisted or removed; gracefully fall back
            # to the newest historical thread created strictly before `before_tid` (or latest).
            before_row = db.execute("SELECT created FROM agent_threads WHERE id=?", (before_tid,)).fetchone()
            before_ts = int(before_row["created"] or 0) if before_row else 0
            cur_idx = -1
            if before_ts > 0:
                for i in range(total_sessions - 1, -1, -1):
                    if int(hist_threads[i].get("created") or 0) <= before_ts:
                        cur_idx = i
                        break
            else:
                cur_idx = total_sessions - 1
            before_rowid = 0
            before_created = 0
    else:
        cur_idx = total_sessions - 1
        before_rowid = 0
        before_created = 0

    if cur_idx < 0:
        return {"sessions": [], "has_more": False, "next_cursor": None, "total_sessions": total_sessions}

    collected_sessions: list[dict[str, Any]] = []
    all_raw_msgs: list[dict[str, Any]] = []
    remaining = lim
    has_more = False
    oldest_cursor: dict[str, Any] | None = None

    while cur_idx >= 0 and remaining > 0:
        th = hist_threads[cur_idx]
        tid = th["id"]
        use_cursor = before_rowid > 0 and tid == before_tid
        if use_cursor:
            fetched = rows(
                db,
                """SELECT rowid AS _rowid, * FROM agent_messages
                   WHERE thread=? AND (created < ? OR (created = ? AND rowid < ?))
                   ORDER BY created DESC, rowid DESC
                   LIMIT ?""",
                (tid, before_created, before_created, before_rowid, remaining + 1),
            )
            before_rowid = 0
            before_created = 0
        else:
            fetched = rows(
                db,
                """SELECT rowid AS _rowid, * FROM agent_messages
                   WHERE thread=?
                   ORDER BY created DESC, rowid DESC
                   LIMIT ?""",
                (tid, remaining + 1),
            )

        more_in_thread = len(fetched) > remaining
        chunk = fetched[:remaining]
        if chunk:
            chunk.reverse()  # chronological ASC within session
            all_raw_msgs.extend(chunk)
            oldest_row = chunk[0]
            oldest_cursor = {
                "before_thread_id": tid,
                "before_msg_created": int(oldest_row.get("created") or 0),
                "before_msg_rowid": int(oldest_row.get("_rowid") or 0),
            }
            collected_sessions.append(
                {
                    "thread_id": tid,
                    "title": th["title"],
                    "created": th["created"],
                    "updated": th["updated"],
                    "total_messages": th["msg_count"],
                    "partial_top": bool(more_in_thread),
                    "_raw_msgs": chunk,
                }
            )
            remaining -= len(chunk)

        if more_in_thread:
            has_more = True
            break
        if remaining <= 0:
            has_more = cur_idx > 0
            break
        cur_idx -= 1

    user_msg_ids = [str(m.get("id") or "") for m in all_raw_msgs if m.get("role") == "user" and m.get("id")]
    msg_att_map = uploads.message_attachments_map(db, "agent_msg_attachments", user_msg_ids) if user_msg_ids else {}

    from . import task_receipts
    task_receipts.project(db, all_raw_msgs)
    collected_sessions.reverse()  # chronological ASC across sessions
    out_sessions: list[dict[str, Any]] = []
    for sess in collected_sessions:
        raw_list = sess.pop("_raw_msgs", [])
        decoded = []
        for m in raw_list:
            row_copy = dict(m)
            row_copy.pop("_rowid", None)
            item = agent_core._decode_message(row_copy)
            if item.get("role") == "user" and item.get("id") in msg_att_map:
                item["attachments"] = msg_att_map[item["id"]]
            decoded.append(item)
        sess["messages"] = decoded
        out_sessions.append(sess)

    return {
        "sessions": out_sessions,
        "has_more": bool(has_more),
        "next_cursor": oldest_cursor if has_more else None,
        "total_sessions": total_sessions,
    }


def _short_task_ref(text: str, max_len: int = 26) -> str:
    """Keep referenced task titles compact inside conversational secretary replies."""
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) > max_len:
        return clean[: max_len - 1].rstrip() + "…"
    return clean


def _infer_secretary_action_verb(user_text: str, title: str = "") -> str:
    """Choose a natural spoken action verb matching the user's request."""
    sample = f"{user_text or ''} {title or ''}".strip()
    if re.search(r"(?:为什么|排查|查一下|查查|怎么回事|原因|报错|失败|卡住|异常)", sample):
        return "查查"
    if re.search(r"[?？]|(?:什么意思|怎么|好吗|可以吗|有没有|看看|帮我看|确认一下)", sample):
        return "看看"
    if re.search(r"(?:修|改|优化|调整|换|加|删|移除|去掉|对齐|实现|重构|开发|\bfix\b)", sample, re.I):
        return "处理"
    return "跟进"


def record_task_in_bot_thread(
    db,
    *,
    thread_id: str = "",
    bot_id: str = "",
    user_text: str = "",
    target_line: str = "",
    candidate_id: str = "",
    task_id: str = "",
    confirmed: bool = False,
    attachment_ids: list[str] | None = None,
    preserve_active_thread: bool = False,
    merge_info: dict[str, Any] | None = None,
    followup_info: dict[str, Any] | None = None,
    sequence_info: dict[str, Any] | None = None,
    parallel_info: dict[str, Any] | None = None,
    routing_info: dict[str, Any] | None = None,
    store_root: Path | None = None,
) -> dict[str, Any]:
    """Record a Bot-launched task directly inside the Bot chat stream for inline follow-through."""
    tid = str(thread_id or "").strip()
    is_matter_th = False
    if tid and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone():
        is_matter_th = bool(db.execute("SELECT 1 FROM bot_matters WHERE thread_id=?", (tid,)).fetchone())
    if not tid or not db.execute("SELECT id FROM agent_threads WHERE id=?", (tid,)).fetchone():
        th = ensure_bot_thread(db, store_root=store_root)
        tid = str(th["id"])
    else:
        if not is_matter_th:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (BOT_THREAD_META_PREFIX + tid, "1"))
        if not preserve_active_thread and not is_matter_th:
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (BOT_ACTIVE_THREAD_KEY, tid))

    item_id = str(task_id or candidate_id or "").strip()
    if not item_id:
        raise Problem("缺少任务或候选 ID")
    try:
        from . import bot_group as _bg_rec
        _bg_rec.stamp_task_owner_from_thread(db, item_id, tid, explicit_bot_id=bot_id, overwrite=False)
    except Exception:
        pass
    line_names = _line_name_map(db)
    line_lbl = line_names.get(target_line, target_line or "当前工作台")
    title = ""
    cand_flow = ""
    row_c = db.execute("SELECT title, line, flow FROM candidates WHERE id=?", (item_id,)).fetchone()
    if row_c:
        title = str(row_c["title"] or "")
        cand_flow = str(row_c["flow"] or "").strip().lower()
        if row_c["line"]:
            target_line = str(row_c["line"])
            line_lbl = line_names.get(target_line, target_line)

    effective_routing = (
        routing_info
        if isinstance(routing_info, dict) and routing_info.get("level")
        else line_routing.get_task_routing_decision(db, item_id)
    )
    rt_level = str((effective_routing or {}).get("level") or "").strip().lower()
    rt_reason = str((effective_routing or {}).get("reason") or "").strip()
    rt_cue = line_routing.format_colloquial_routing_cue(effective_routing, line_lbl)
    cur_line_binding = ""
    if target_line:
        from . import secretary_scope as _ss_rt
        proj_st = _ss_rt._projects(db, target_line).get(target_line)
        if proj_st:
            cur_line_binding = _ss_rt._fingerprint(target_line, *proj_st, _ss_rt._directory(proj_st[1]))
    card_rt_meta = {
        "line_name": line_lbl,
        **({"binding": cur_line_binding} if cur_line_binding else {}),
        **({"routing_level": rt_level} if rt_level else {}),
        **({"routing_reason": rt_reason} if rt_reason else {}),
    }

    asst_cnt_row = db.execute(
        "SELECT COUNT(*) AS c FROM agent_messages WHERE thread=? AND role='assistant'",
        (tid,),
    ).fetchone()
    v_idx = int((asst_cnt_row["c"] if asst_cnt_row else 0) or 0)

    stamp = now()
    clean_user = str(user_text or "").strip() or (f"交办任务：{title}" if title else "交办任务")
    action_v = _infer_secretary_action_verb(clean_user, title)
    short_title = _short_task_ref(title or item_id)
    user_msg_id = uid()
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (user_msg_id, tid, "user", clean_user, "", "", "[]", "[]", stamp),
    )
    if attachment_ids:
        from . import uploads
        pub_atts, _ = uploads.resolve_chat_attachments(db, "", attachment_ids, store_root)
        if pub_atts:
            uploads.bind_message_attachments(db, "agent_msg_attachments", user_msg_id, pub_atts)

    if confirmed and isinstance(followup_info, dict) and followup_info.get("explicit"):
        f_mode = str(followup_info.get("mode") or "followup").strip().lower()
        q_size = int(followup_info.get("queue_size") or 0)
        round_no = int(followup_info.get("round") or 0)
        att_note = "，附件也一起带上了" if attachment_ids else ""
        if f_mode == "queued":
            q_hint = f"（前面还有 {q_size} 条在排队）" if q_size > 1 else ""
            asst_body = f"收到啦，这条补充我已经帮你挂到 **{line_lbl}** 的「{short_title}」下一轮队列里了{q_hint}{att_note}～ 等这轮一跑完就自动接着处理，不用再盯。"
            card_note = "已排入下一轮队列"
        else:
            r_hint = f"第 {round_no} 轮" if round_no > 1 else "新一轮"
            asst_body = f"好哒，已经帮你接着 **{line_lbl}** 的「{short_title}」发起{r_hint}追问啦{att_note}～ 进度和结果我继续帮你同步在这边。"
            card_note = f"已发起{r_hint}追问"
        cards = [{
            "kind": "bot_task",
            "id": item_id,
            "line": target_line,
            **card_rt_meta,
            "note": card_note,
            "followup": True,
            "followup_mode": f_mode,
        }]
    elif confirmed and isinstance(merge_info, dict) and merge_info.get("merged"):
        m_mode = str(merge_info.get("mode") or "").strip().lower()
        imode = str(merge_info.get("integration_mode") or "").strip().lower()
        t_lbl = _short_task_ref(str(merge_info.get("target_title") or title or item_id))
        t_stage = str(merge_info.get("target_stage_name") or "").strip()
        q_size = int(merge_info.get("queue_size") or 0)
        att_note = "，附件也一并带过去了" if attachment_ids else ""
        if imode == "co_design":
            st_hint = f"「{t_stage}」" if t_stage else "设计阶段"
            asst_body = f"好哒，**{line_lbl}** 那边的「{t_lbl}」还没开始写代码，我顺手把这条要求一起并进它的{st_hint}统一设计啦{att_note}～ 也同步挂进同一张进度图里了。"
        elif imode == "mid_exec":
            asst_body = f"收到啦，**{line_lbl}** 的「{t_lbl}」刚好正在写代码，我帮你顺手插到这轮收尾前一起补改啦{att_note}～ 改完后会统一验收。"
        elif imode == "tail_followup" and m_mode == "queued":
            q_hint = f"（当前排队 {q_size} 条）" if q_size > 1 else ""
            asst_body = f"好的呀，**{line_lbl}** 的「{t_lbl}」已经在验收了，为了不打断验收，我先帮你排在它下一轮队列里啦{q_hint}{att_note}～ 这轮一过就自动接着跑。"
        elif m_mode == "queued":
            q_hint = f"（当前排队 {q_size} 条）" if q_size > 1 else ""
            asst_body = f"收到啦，我看 **{line_lbl}** 里正好有件强相关的「{t_lbl}」在跑，怕两边改冲突，我先帮你排在它下一轮队列里啦{q_hint}{att_note}～ 这轮跑完就自动接上。"
        elif m_mode == "supplement":
            asst_body = f"好哒，**{line_lbl}** 里刚好有件相关的待办「{t_lbl}」，我顺手把这条补充并进去了{att_note}，到时候一并处理。"
        else:
            asst_body = f"好哒，已经帮你并进 **{line_lbl}** 的「{t_lbl}」开启新一轮推进啦{att_note}～ 进度我继续帮你盯着。"
        cards = [{
            "kind": "bot_task",
            "id": item_id,
            "line": target_line,
            **card_rt_meta,
            "note": "已并入进行中任务",
            "merged": True,
            "merge_mode": m_mode,
            "integration_mode": imode,
        }]
    elif confirmed and isinstance(parallel_info, dict) and parallel_info.get("parallel_branch") and parallel_info.get("peer_id"):
        p_lbl = _short_task_ref(str(parallel_info.get("peer_title") or parallel_info.get("peer_id")))
        cue_lead = f"{rt_cue}，" if rt_cue else f"在 **{line_lbl}** 这边，"
        asst_body = f"好哒，{cue_lead}我看这件事跟正在跑的「{p_lbl}」虽然同主题但改的文件不冲突，已经帮你开了条**并行分支**一起推进啦～ 两边会独立验收，进度也都归在同一张关系图里。"
        cards = [{"kind": "bot_task", "id": item_id, "line": target_line, **card_rt_meta, "note": "并行分支：无文件冲突，独立推进与验收", "integration_mode": "parallel_branch"}]
    elif confirmed and isinstance(sequence_info, dict) and sequence_info.get("wait_for_id"):
        w_lbl = _short_task_ref(str(sequence_info.get("wait_for_title") or sequence_info.get("wait_for_id")))
        conf_items = [str(x).strip() for x in (sequence_info.get("conflicts") or []) if str(x).strip()][:2]
        conf_hint = f"（都涉及 {'、'.join(conf_items)}）" if conf_items else ""
        cue_lead = f"{rt_cue}，" if rt_cue else f"已经帮你安排到 **{line_lbl}** 啦，"
        asst_body = f"收到啦，{cue_lead}不过它和正在跑的「{w_lbl}」可能会改到同一块代码{conf_hint}，为了稳妥我先帮它排在后面，等前面跑完就自动接上啦～"
        cards = [{"kind": "bot_task", "id": item_id, "line": target_line, **card_rt_meta, "note": "冲突保护：等待前置任务完成后自动接续", "integration_mode": "sequence_wait"}]
    elif confirmed:
        is_quick_lookup = cand_flow == "quick"
        if rt_level == "low":
            low_variants = (
                (
                    f"这次不太确定归哪个项目，我先去 **{line_lbl}** 帮你查一下啦～ 要是不对点下面项目标签随时换一下就好，查完我直接把关键信息汇总在下面。",
                    f"拿不太准这件事属于哪个项目，先在 **{line_lbl}** 帮你看看情况～ 如果归错了点下面标签改一下就行，有结果马上汇总在下面。",
                )
                if is_quick_lookup
                else (
                    f"这次不太确定归哪个项目，我先帮你暂放到 **{line_lbl}** 里跑着啦～ 要是不对点下面项目标签随时换一下就好，进度我会一直帮你盯着。",
                    f"拿不太准这件事属于哪个项目，先暂放到 **{line_lbl}** 帮你跑起来啦～ 如果归错了点下面标签改一下就行，跑完我第一时间把结果放下面。",
                )
            )
            asst_body = low_variants[v_idx % len(low_variants)]
        elif rt_cue:
            hi_variants = (
                (
                    f"好哒，{rt_cue}，这就帮你{action_v}一下～ 查完我直接把关键信息汇总在下面。",
                    f"收到啦，{rt_cue}，马上帮你{action_v}～ 关键结论等会直接摆在下面。",
                    f"明白啦，{rt_cue}，这就帮你去{action_v}～ 查到重点我马上整理好贴在下面。",
                )
                if is_quick_lookup
                else (
                    f"好哒，{rt_cue}，我已经帮你安排下去{action_v}啦～ 进度我先帮你盯着，有结果第一时间放到下面。",
                    f"收到啦，{rt_cue}，这就帮你放进去{action_v}～ 跑完我会把结果直接摆在下面，你先忙别的就好。",
                    f"好的呀，{rt_cue}，已经帮你接上{action_v}啦～ 过程我来帮你看着，完成后马上给你看结果。",
                    f"明白啦，{rt_cue}，这就帮你安排{action_v}～ 进度会直接同步在这边，有需要你拍板的我再叫你。",
                )
            )
            asst_body = hi_variants[v_idx % len(hi_variants)]
        else:
            plain_variants = (
                (
                    f"好哒，这就去 **{line_lbl}** 帮你{action_v}一下～ 查完我直接把关键信息汇总在下面。",
                    f"收到啦，马上在 **{line_lbl}** 帮你{action_v}～ 关键结论等会直接摆在下面。",
                    f"明白啦，这就去 **{line_lbl}** 帮你{action_v}～ 查到重点我马上整理好贴在下面。",
                )
                if is_quick_lookup
                else (
                    f"好哒，已经帮你放进 **{line_lbl}** 安排下去{action_v}啦～ 进度我先帮你盯着，有结果第一时间放到下面。",
                    f"收到啦，这就帮你放到 **{line_lbl}** 里{action_v}～ 跑完我会把结果直接摆在下面，你先忙别的就好。",
                    f"好的呀，已经帮你在 **{line_lbl}** 接上{action_v}啦～ 过程我来帮你看着，完成后马上给你看结果。",
                    f"明白啦，这就帮你在 **{line_lbl}** 安排{action_v}～ 进度会直接同步在这边，有需要你拍板的我再叫你。",
                )
            )
            asst_body = plain_variants[v_idx % len(plain_variants)]
        cards = [{"kind": "bot_task", "id": item_id, "line": target_line, **card_rt_meta, "note": "在 Bot 对话内跟进进度与结果"}]
    else:
        from . import task_receipts
        asst_body, cards = task_receipts.receipt(item_id, line_lbl, confirmed=False)
        cards[0].update(line=target_line, **card_rt_meta)

    asst_id = uid()
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (asst_id, tid, "assistant", asst_body, "local-deterministic", "", "[]", pack(cards), stamp),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, tid))
    return agent_core.get_thread(db, tid)


def _find_bot_thread_and_msg_for_task(db, task_id: str) -> tuple[str, str, int]:
    """Return `(thread_id, message_id, rowid)` for the most recent Bot chat thread message referencing `task_id`."""
    clean_tid = str(task_id or "").strip()
    if not clean_tid:
        return ("", "", 0)
    has_matters_tbl = bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='bot_matters'").fetchone()
    )
    msg_rows = db.execute(
        """SELECT m.rowid AS rowid, m.id, m.thread, m.cards
           FROM agent_messages m
           WHERE m.cards LIKE ?
           ORDER BY m.created DESC, m.rowid DESC
           LIMIT 24""",
        (f"%{clean_tid}%",),
    ).fetchall()
    for row in msg_rows:
        th_id = str(row["thread"] or "").strip()
        if not th_id:
            continue
        if has_matters_tbl and db.execute("SELECT 1 FROM bot_matters WHERE thread_id=?", (th_id,)).fetchone():
            continue
        is_bot_th = db.execute(
            "SELECT 1 FROM meta WHERE key=? OR key=? OR (key=? AND value=?)",
            (BOT_THREAD_META_PREFIX + th_id, BOT_THREAD_OWNER_META_PREFIX + th_id, BOT_ACTIVE_THREAD_KEY, th_id),
        ).fetchone()
        if not is_bot_th:
            is_bot_th = db.execute("SELECT 1 FROM bot_group_members WHERE thread_id=?", (th_id,)).fetchone()
        if not is_bot_th:
            continue
        try:
            cards = json.loads(row["cards"] or "[]")
        except (TypeError, ValueError):
            cards = []
        if not isinstance(cards, list):
            continue
        for c in cards:
            if isinstance(c, dict) and str(c.get("id") or "").strip() == clean_tid and str(c.get("kind") or "") in ("bot_task", "candidate"):
                return (th_id, str(row["id"] or ""), int(row["rowid"] or 0))
    return ("", "", 0)


def _resolve_task_reply_bot_target(db, task_id: str) -> tuple[str, str, int]:
    """Resolve `(target_active_bot_thread_id, orig_chat_thread_id, orig_msg_rowid)` for single-track task reply routing.

    - Classic non-Bot Workbench/Schedule tasks (`raw_owner == ''` and `orig_tid == ''`) return `('', '', 0)` so Bot chats are never spammed.
    - Tasks initiated in Bot X (including Goal milestones inheriting `bot:goal_owner:*` or rotated `⌘N` sessions)
      always route replies to Bot X's current active chat thread (falling back to master only if Bot X was deleted).
    """
    from . import bot_group as _bg_rep

    clean_tid = str(task_id or "").strip()
    if not clean_tid:
        return ("", "", 0)
    orig_tid, _orig_mid, orig_rowid = _find_bot_thread_and_msg_for_task(db, clean_tid)
    ownership = _bg_rep.collect_bot_source_ownership(db)
    raw_owner = str((ownership.get("raw_task_owners") or {}).get(clean_tid) or "").strip()
    if not raw_owner and not orig_tid:
        return ("", "", 0)
    if raw_owner:
        eff_owner = str((ownership.get("effective_task_owners") or {}).get(clean_tid) or "master")
    else:
        eff_owner = str((ownership.get("thread_to_effective_member") or {}).get(orig_tid) or "master")
    active_tid = _bg_rep.resolve_active_thread_for_bot(db, eff_owner) or orig_tid
    return (active_tid, orig_tid, orig_rowid)


def _find_bot_thread_for_task(db, task_id: str) -> str:
    """Return the most recent Bot thread ID that references `task_id` in its message cards."""
    th_id, _mid, _rid = _find_bot_thread_and_msg_for_task(db, task_id)
    return th_id


def notify_bot_thread_task_attention(
    db,
    task_id: str,
    *,
    kind: str = "",
    summary: str = "",
) -> bool:
    """Append an idempotent update into the originating Bot chat when a task needs attention OR an info-summary task completes after newer chat turns.

    - Blocked / question / plan_confirm: always append one idempotent attention card.
    - Done (info / summary / query tasks without code changes or external delivery targets):
      - If the original dispatch capsule is still the latest message in the Bot thread, do NOT append a duplicate message (the capsule expands in-place with the summary).
      - If newer messages arrived while it was running (original capsule scrolled up), append ONE concise summary reply at the bottom of the Bot stream.
    - Done (build / code-change / delivery tasks): silently refresh the inline capsule without spamming the Bot stream.
    """
    clean_tid = str(task_id or "").strip()
    if not clean_tid:
        return False
    row = db.execute(
        """SELECT t.id, t.line, t.status, t.reason, t.revision,
                  c.title, c.body, c.criteria, c.flow, c.target,
                  d.body AS delivery,
                  COALESCE((SELECT MAX(tc.files_count) FROM task_turn_changes tc WHERE tc.task=t.id), 0) AS changed_files_count,
                  COALESCE((SELECT COUNT(*) FROM task_artifacts a WHERE a.task=t.id), 0) AS artifacts_count
           FROM tasks t
           JOIN candidates c ON c.id = t.id
           LEFT JOIN deliveries d ON d.task = t.id
           WHERE t.id=?""",
        (clean_tid,),
    ).fetchone()
    if not row:
        return False
    status = str(row["status"] or "").strip().lower()
    reason = str(row["reason"] or "").strip()
    rnd_row = db.execute(
        "SELECT COUNT(*) AS c FROM events WHERE task=? AND kind='turn_user'",
        (clean_tid,),
    ).fetchone()
    round_no = max(1, int((rnd_row["c"] if rnd_row else 1) or 1))

    if status == "done":
        sem_kind = classify_task_semantic_kind(
            str(row["flow"] or ""),
            changed_files_count=int(row["changed_files_count"] or 0),
            artifacts_count=int(row["artifacts_count"] or 0),
            has_target=bool(str(row["target"] or "").strip()),
            title=str(row["title"] or ""),
            body=str(row["body"] or ""),
        )
        if not is_info_summary_semantic(sem_kind):
            return False
        delivery_body = str(row["delivery"] or "").strip()
        if not delivery_body:
            return False
        # Auto-ack pure read-only Q&A / progress lookups once summarized in chat so they never inflate pending-verify badges.
        try:
            from . import secretary_prep, smart_routing
            disp_info = smart_routing.task_dispatch_map(db).get(clean_tid)
            vp_mode = str((get_config(db).get("verify_policy") or {}).get("mode") or "tier_a").strip().lower()
            disposition, _rc, _rl = secretary_prep.classify_done_task_verification(
                title=str(row["title"] or ""),
                body=str(row["body"] or ""),
                criteria=str(row["criteria"] or ""),
                flow=str(row["flow"] or ""),
                target=str(row["target"] or ""),
                delivery=delivery_body,
                dispatch_info=disp_info,
                policy_mode=vp_mode,
                changed_files_count=int(row["changed_files_count"] or 0),
            )
            if disposition == "direct_qa":
                db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"verify:source:{clean_tid}", secretary_prep.VERIFY_SOURCE_DIRECT_QA))
        except Exception:
            pass

        bot_tid, orig_tid, orig_rowid = _resolve_task_reply_bot_target(db, clean_tid)
        if not bot_tid or not orig_tid or orig_rowid <= 0:
            return False
        dedup_done_key = f"bot_done_notified:{clean_tid}:{round_no}"
        if db.execute("SELECT 1 FROM meta WHERE key=?", (dedup_done_key,)).fetchone():
            return False
        if bot_tid == orig_tid:
            newer_row = db.execute(
                "SELECT COUNT(*) AS c FROM agent_messages WHERE thread=? AND rowid>?",
                (orig_tid, orig_rowid),
            ).fetchone()
            newer_cnt = int((newer_row["c"] if newer_row else 0) or 0)
            if newer_cnt <= 0:
                # Original capsule is still the latest item in view -> expand in-place without extra chat message.
                db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (dedup_done_key, f"inline:{now()}"))
                return False
        extracted = extract_task_inline_summary(delivery_body, max_lines=4, max_chars=320)
        headline = str(extracted.get("headline") or "").strip()
        bullets = [str(b).strip() for b in (extracted.get("bullets") or []) if str(b).strip()]
        if not headline and not bullets:
            return False
        title = _short_task_ref(row["title"] or clean_tid, 32)
        line_id = str(row["line"] or "").strip()
        line_lbl = _line_name_map(db).get(line_id, line_id or "当前工作台")
        round_hint = f"第 {round_no} 轮" if round_no > 1 else ""
        done_verb = "整理好啦" if sem_kind == "research" else ("查好啦" if sem_kind == "summary" else "有结果啦")
        if headline and bullets:
            bullet_lines = "\n".join(f"- {b}" for b in bullets[:3])
            body = f"「{title}」{round_hint}{done_verb}：{headline}\n\n{bullet_lines}"
        elif headline:
            body = f"「{title}」{round_hint}{done_verb}：{headline}"
        else:
            bullet_lines = "\n".join(f"- {b}" for b in bullets[:4])
            body = f"「{title}」{round_hint}{done_verb}：\n\n{bullet_lines}"
        stamp = now()
        cards = [{
            "kind": "bot_task",
            "id": clean_tid,
            "line": line_id,
            "line_name": line_lbl,
            "completion_summary": True,
            "semantic_kind": sem_kind,
            "round": round_no,
        }]
        db.execute(
            "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
            (uid(), bot_tid, "assistant", body, "local-deterministic", "", "[]", pack(cards), stamp),
        )
        db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, bot_tid))
        db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (dedup_done_key, str(stamp)))
        return True

    if status == "waiting" and reason == "agent_question":
        reason_key = "agent_question"
    elif status == "waiting" and reason == "plan_confirm":
        reason_key = "plan_confirm"
    elif status == "blocked":
        takeover_row = db.execute("SELECT value FROM meta WHERE key=?", (f"takeover:{clean_tid}",)).fetchone()
        reason_key = "takeover" if takeover_row else "blocked"
    else:
        return False
    if kind:
        reason_key = str(kind).strip().lower() or reason_key

    dedup_key = f"bot_attn_notified:{clean_tid}:{round_no}:{reason_key}"
    if db.execute("SELECT 1 FROM meta WHERE key=?", (dedup_key,)).fetchone():
        return False

    bot_tid, _orig_tid_attn, _orig_rowid_attn = _resolve_task_reply_bot_target(db, clean_tid)
    if not bot_tid:
        return False

    line_id = str(row["line"] or "").strip()
    line_lbl = _line_name_map(db).get(line_id, line_id or "当前工作台")
    round_prefix = f"第 {round_no} 轮" if round_no > 1 else ""
    q_count = 0

    if reason_key == "agent_question":
        q_txt = ""
        q_row = db.execute("SELECT value FROM meta WHERE key=?", (f"task_question:{clean_tid}",)).fetchone()
        if q_row and q_row["value"]:
            try:
                q_obj = json.loads(q_row["value"])
                if isinstance(q_obj, dict):
                    q_list = q_obj.get("questions") if isinstance(q_obj.get("questions"), list) else []
                    q_count = len([x for x in q_list if isinstance(x, dict) and str(x.get("question") or "").strip()])
                    q_txt = _clean_text(q_obj.get("question") or "", 100)
                    if not q_txt and q_list and isinstance(q_list[0], dict):
                        q_txt = _clean_text(q_list[0].get("question") or "", 100)
            except (TypeError, ValueError):
                pass
        if q_txt:
            if q_count > 1:
                body = f"{round_prefix}有 {q_count} 个问题待确认：**{q_txt}** 等"
            else:
                body = f"{round_prefix}需要你确认：**{q_txt}**"
        else:
            body = f"{round_prefix}有个问题等你确认。"
    elif reason_key == "plan_confirm":
        body = f"{round_prefix}执行方案已就绪，确认后即可开跑。"
    elif reason_key == "takeover":
        body = f"{round_prefix}遇到浏览器验证或登录，需要你接管一下。"
    else:
        err_snip = _clean_text(summary or reason, 110)
        if err_snip:
            body = f"{round_prefix}执行卡了一下：{err_snip}"
        else:
            body = f"{round_prefix}执行卡了一下，点下方查看原因或重试。"

    stamp = now()
    card_payload: dict[str, Any] = {
        "kind": "bot_task",
        "id": clean_tid,
        "line": line_id,
        "line_name": line_lbl,
        "attention": reason_key,
        "round": round_no,
    }
    if q_count > 1:
        card_payload["question_count"] = q_count
    cards = [card_payload]
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid(), bot_tid, "assistant", body, "local-deterministic", "", "[]", pack(cards), stamp),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, bot_tid))
    db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (dedup_key, str(stamp)))
    return True


def notify_bot_thread_daemon_alert(
    db,
    task_id: str,
    daemon_id: str,
    label: str,
    exit_reason: str,
) -> bool:
    """Push a crash/abnormal-exit alert card into the originating Bot thread (fallback: global Bot thread)."""
    clean_tid = str(task_id or "").strip()
    clean_did = str(daemon_id or "").strip()
    if not clean_tid or not clean_did:
        return False
    bot_tid, _orig_tid, _orig_rowid = _resolve_task_reply_bot_target(db, clean_tid)
    if not bot_tid:
        fallback_row = db.execute("SELECT value FROM meta WHERE key='bot_hub:thread_id'").fetchone()
        bot_tid = str(fallback_row["value"] or "").strip() if fallback_row else ""
    if not bot_tid:
        return False
    clean_label = _clean_text(label or clean_did, 80)
    clean_reason = _clean_text(exit_reason or "unknown", 80)
    body = f"常驻进程「{clean_label}」异常退出（{clean_reason}），可进入任务查看尾行日志或一键重启。"
    stamp = now()
    cards = [{
        "kind": "task",
        "id": clean_tid,
        "attention": "daemon_exited",
        "daemon_id": clean_did,
    }]
    db.execute(
        "INSERT INTO agent_messages(id,thread,role,content,runtime,model,tools,cards,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (uid(), bot_tid, "assistant", body, "local-deterministic", "", "[]", pack(cards), stamp),
    )
    db.execute("UPDATE agent_threads SET updated=? WHERE id=?", (stamp, bot_tid))
    return True


def sync_matter_on_task_followup(db, task_id: str, *, round_no: int = 2) -> None:
    """Move linked Bot matters back to tracking/running when a task enters a new direct Agent Core round."""
    clean_tid = str(task_id or "").strip()
    if not clean_tid:
        return
    stamp = now()
    matter_ids = [
        str(r["id"])
        for r in db.execute(
            """SELECT DISTINCT m.id
               FROM bot_matters m
               LEFT JOIN bot_matter_links l ON l.matter_id = m.id AND l.source_kind='task'
               WHERE m.source_fingerprint = ? OR l.source_id = ?""",
            (f"task:{clean_tid}", clean_tid),
        ).fetchall()
    ]
    if not matter_ids:
        return
    meta_label = f"第 {max(2, int(round_no or 2))} 轮" if int(round_no or 0) > 1 else "执行中"
    for mid in matter_ids:
        db.execute("DELETE FROM meta WHERE key=?", (f"verify:matter:{mid}",))
        db.execute(
            """UPDATE bot_matters
               SET bucket='tracking', sub_bucket='running', one_line_meta=?,
                   revision=revision+1, updated_at=?
               WHERE id=? AND (bucket IN ('archived','todo','info') OR sub_bucket!='running')""",
            (meta_label, stamp, mid),
        )
        db.execute(
            """UPDATE bot_task_nodes
               SET status='running', error_summary='', updated_at=?
               WHERE matter_id=? AND linked_task_id=? AND status IN ('done','blocked','failed','paused')""",
            (stamp, mid, clean_tid),
        )


def sync_matter_on_task_steer(
    db,
    task_id: str,
    preview_text: str = "",
    *,
    interrupted: bool = False,
    emit_graph_event: bool = True,
) -> None:
    """Update linked tracking Bot matters and active DAG nodes when a task receives a steered instruction."""
    clean_tid = str(task_id or "").strip()
    if not clean_tid:
        return
    stamp = now()
    clean_preview = " ".join(str(preview_text or "").strip().split())[:80]
    meta_label = "已插队重跑" if interrupted else "已追加指令"
    progress_txt = (
        f"已插队注入：{clean_preview}" if (interrupted and clean_preview)
        else (f"已追加指令：{clean_preview}" if clean_preview else meta_label)
    )
    matter_ids = [
        str(r["id"])
        for r in db.execute(
            """SELECT DISTINCT m.id
               FROM bot_matters m
               LEFT JOIN bot_matter_links l ON l.matter_id = m.id AND l.source_kind='task'
               WHERE m.source_fingerprint = ? OR l.source_id = ?""",
            (f"task:{clean_tid}", clean_tid),
        ).fetchall()
    ]
    if not matter_ids:
        return
    for mid in matter_ids:
        db.execute(
            """UPDATE bot_matters
               SET one_line_meta=?, updated_at=?
               WHERE id=? AND bucket='tracking'""",
            (meta_label, stamp, mid),
        )
        node_rows = db.execute(
            """SELECT id FROM bot_task_nodes
               WHERE matter_id=? AND linked_task_id=? AND status IN ('running', 'queued')""",
            (mid, clean_tid),
        ).fetchall()
        if node_rows:
            db.execute(
                """UPDATE bot_task_nodes
                   SET progress_text=?, updated_at=?
                   WHERE matter_id=? AND linked_task_id=? AND status IN ('running', 'queued')""",
                (progress_txt, stamp, mid, clean_tid),
            )
            if emit_graph_event:
                from . import secretary_graph
                from .store import after_commit
                for nr in node_rows:
                    nid = str(nr["id"] or "").strip()
                    if not nid:
                        continue
                    payload = {
                        "type": "node_interject",
                        "node_id": nid,
                        "text": clean_preview,
                        "action": "steered" if interrupted else "appended",
                        "ts": stamp,
                    }
                    after_commit(lambda m=mid, p=payload: secretary_graph.publish_graph_event(m, p))


def format_focused_context_block(focused_context: dict[str, Any] | None) -> str:
    """Format the currently focused Matter or DAG Node into a concise priority prompt block."""
    if not isinstance(focused_context, dict):
        return ""
    focus_kind = str(focused_context.get("focus_kind") or "matter").strip().lower()
    if focus_kind == "node":
        node_slug = _clean_text(focused_context.get("node_slug") or focused_context.get("title") or "", 100)
        if not node_slug:
            return ""
        matter_title = _clean_text(focused_context.get("matter_title") or "", 120)
        node_status = _clean_text(focused_context.get("node_status") or "", 30)
        runner = _clean_text(focused_context.get("runner") or "", 40)
        progress = _clean_text(focused_context.get("progress_text") or "", 240)
        err = _clean_text(focused_context.get("error_summary") or "", 240)
        out = [
            "【当前定向节点插话上下文（用户正盯着该子任务节点发指令，请仅围绕此节点处理）】",
            f"- 所属多任务：{matter_title or '推进中事项'}",
            f"- 目标节点：{node_slug}（状态：{node_status or 'running'}{' · ' + runner if runner else ''}）",
        ]
        if progress:
            out.append(f"- 当前进展：{progress}")
        if err:
            out.append(f"- 阻塞原因：{err}")
        return "\n".join(out) + "\n\n"

    title = _clean_text(focused_context.get("title") or "", 140)
    if not title:
        return ""
    src_map = {"local": "站内", "feishu": "飞书", "team": "Team"}
    bucket_map = {
        "action_required": "待拍板",
        "in_progress": "进行中",
        "inbox_digest": "信息摘要",
        "completed": "已完成",
        "todo": "待处理",
        "tracking": "进行中",
        "info": "信息",
    }
    src = src_map.get(str(focused_context.get("source") or "").strip().lower(), str(focused_context.get("source") or "站内"))
    bkt = bucket_map.get(str(focused_context.get("bucket") or "").strip().lower(), str(focused_context.get("bucket") or ""))
    kind = _clean_text(focused_context.get("kind_label") or focused_context.get("kind") or "", 40)
    line_name = _clean_text(focused_context.get("line_name") or focused_context.get("line") or "", 60)
    sender = _clean_text(focused_context.get("sender") or "", 60)
    chat_name = _clean_text(focused_context.get("chat_name") or "", 60)
    summary = _clean_text(focused_context.get("summary") or "", 400)
    why_care = _clean_text(focused_context.get("why_care") or "", 200)
    draft = _clean_text(focused_context.get("draft") or "", 500)
    excerpt = _clean_text(focused_context.get("excerpt") or "", 500)

    header_tags = [t for t in (src, kind, bkt, f"项目:{line_name}" if line_name else "") if t]
    out = [
        "【当前聚焦上下文（用户正在查看此事项，请优先围绕该事项理解与回应）】",
        f"- 标题：{title}（{' · '.join(header_tags)}）",
    ]
    if sender or chat_name:
        who = " / ".join(x for x in (chat_name, sender) if x)
        out.append(f"- 来源会话/发送人：{who}")
    if summary and summary != title:
        out.append(f"- 摘要：{summary}")
    if why_care:
        out.append(f"- 关注原因：{why_care}")
    if draft:
        out.append(f"- 当前拟稿：{draft}")
    if excerpt and excerpt != summary:
        out.append(f"- 原文摘录：{excerpt}")
    return "\n".join(out) + "\n\n"


def build_bot_prompt_summary(
    db,
    store_root: Path | None = None,
    *,
    line: str = "",
    focused_context: dict[str, Any] | None = None,
    user_text: str = "",
    thread_id: str = "",
    allowed_lines: set[str] | list[str] | tuple[str, ...] | None = None,
) -> str:
    """Concise live Bot context + dual-layer Bot Group P0/P1 context + bounded habits & lessons."""
    allowed_set = (
        {str(x).strip() for x in allowed_lines if str(x or "").strip()}
        if allowed_lines is not None else None
    )
    eff_ov_line = str(line or "").strip()
    if allowed_set is not None:
        if eff_ov_line and eff_ov_line not in allowed_set:
            eff_ov_line = sorted(allowed_set)[0] if len(allowed_set) == 1 else ""
        elif not eff_ov_line and len(allowed_set) == 1:
            eff_ov_line = next(iter(allowed_set))
    ov = _build_buckets(db, store_root=store_root, line=eff_ov_line, include_feishu_status=False)
    if allowed_set is not None:
        for bkt_key in ("action_required", "in_progress", "inbox_digest", "completed"):
            ov["buckets"][bkt_key] = [
                it for it in (ov["buckets"].get(bkt_key) or [])
                if isinstance(it, dict) and str(it.get("line") or "") in allowed_set
            ]
        ov["counts"] = {
            **ov["counts"],
            "action_required": len(ov["buckets"]["action_required"]),
            "in_progress": len(ov["buckets"]["in_progress"]),
            "inbox_digest": len(ov["buckets"]["inbox_digest"]),
            "completed": len(ov["buckets"]["completed"]),
        }
    c = ov["counts"]
    ps = ov["config"]["policy_slot"]
    group_prefix = ""
    active_bot_id = str((focused_context or {}).get("bot_id") or "").strip() if isinstance(focused_context, dict) else ""
    try:
        from . import bot_group
        if not active_bot_id and thread_id:
            m_hit = bot_group.find_member_by_thread(db, thread_id)
            if m_hit and m_hit.get("id"):
                active_bot_id = str(m_hit["id"])
        if allowed_set is not None and (not active_bot_id or active_bot_id == "master"):
            active_bot_id = ""
        elif not active_bot_id:
            active_bot_id = "master"
        group_prefix = bot_group.build_group_prompt_block(
            db, thread_id=thread_id, bot_id=active_bot_id, line=eff_ov_line, focused_context=focused_context, allowed_lines=allowed_lines
        )
    except Exception:
        group_prefix = ""
        if allowed_set is not None and (not active_bot_id or active_bot_id == "master"):
            active_bot_id = ""
        elif not active_bot_id:
            active_bot_id = "master"
    focused_prefix = format_focused_context_block(focused_context)
    scope_header = (
        "工作线代理状态" if allowed_set is not None else "Veeco Bot 全局状态"
    )
    lines_out = [
        f"{scope_header}（策略预设：{ps['preset_meta']['short']} · 自定义规则 {len(ps['rules'])} 条 · 自治等级：{ov['config']['autonomy_level']}）：",
        f"- 待拍板 {c['action_required']} 项 · 进行中 {c['in_progress']} 项 · 归并信息摘要 {c['inbox_digest']} 组 · 近期已完成 {c['completed']} 项（策略静默降噪 {c['filtered_by_policy']} 条）。",
    ]
    try:
        from . import secretary_autonomy
        tone_rules = secretary_autonomy.get_active_tone_instructions(db, line=eff_ov_line, bot_id=active_bot_id, limit=5)
        if tone_rules:
            lines_out.append("- 用户已学习的表达与汇报习惯（请严格遵循）：")
            for tr in tone_rules:
                lines_out.append(f"  · {tr}")
        fc_q = " ".join([
            str((focused_context or {}).get("title") or ""),
            str((focused_context or {}).get("summary") or ""),
            str((focused_context or {}).get("why_care") or ""),
            str(user_text or ""),
        ]).strip()
        lesson_rules = secretary_autonomy.get_active_lesson_instructions(
            db, line=eff_ov_line, bot_id=active_bot_id, query_text=fc_q, limit=5
        )
        if lesson_rules:
            lines_out.append("- 历史修正与避坑经验（严禁复发）：")
            for lr in lesson_rules:
                lines_out.append(f"  · {lr}")
    except Exception:
        pass
    if ov["buckets"]["action_required"]:
        lines_out.append("- 当前优先待拍板：")
        for it in ov["buckets"]["action_required"][:5]:
            src = {"local": "站内", "feishu": "飞书", "team": "Team"}.get(it["source"], it["source"])
            lines_out.append(f"  · [{src}] {it['title']}（{it['why_care']}）")
    if ov["buckets"]["in_progress"]:
        lines_out.append("- 正在进行中：")
        for it in ov["buckets"]["in_progress"][:4]:
            lines_out.append(f"  · {it['title']}（{it['why_care']}）")
    return group_prefix + focused_prefix + "\n".join(lines_out) + "\n"


def try_apply_nl_policy_command(
    db,
    text: str,
    *,
    line: str = "",
    thread_id: str = "",
    bot_id: str = "",
) -> dict[str, Any] | None:
    """Parse natural-language Policy Slot & Secretary habit commands in Bot chat."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 180:
        return None
    eff_line = str(line or "").strip()
    eff_bot_id = str(bot_id or "").strip()
    if not eff_bot_id and thread_id:
        try:
            from . import bot_group
            m_hit = bot_group.find_member_by_thread(db, thread_id)
            if m_hit and m_hit.get("id"):
                eff_bot_id = str(m_hit["id"])
        except Exception:
            eff_bot_id = ""
    # 1. Preset switch
    preset_map = [
        ("focus_deep", r"(?:深度专注|极简|零打扰|免打扰模式)"),
        ("ops_oncall", r"(?:研发值班|运维值班|值班策略|告警模式)"),
        ("biz_pm", r"(?:产品商务|商务协同|产品协同)"),
        ("balanced", r"(?:均衡过滤|默认策略|恢复默认策略)"),
    ]
    if re.search(r"(?:切换|改成|换成|启用|使用|设为|调成).{0,8}(?:策略|模式|预设)", raw, re.I):
        for pid, pat in preset_map:
            if re.search(pat, raw, re.I):
                cfg = update_config(db, {"policy_slot": {"preset": pid}})
                pm = cfg["policy_slot"]["preset_meta"]
                return {
                    "reply": f"已将 Veeco Bot 关注策略切换为 **{pm['label']}**：{pm['desc']}\n\n列表已按新策略重新分桶，随时可在「设置 → Bot 习惯 → 全局规则」微调。",
                    "config": cfg,
                }

    # 2. Keyword rule mutation -> writes both Policy Slot (v3 compat) and bot_habits (v4)
    m = re.search(
        r"(?:以后|之后|默认|请)?(?:帮我)?(?:把|将)\s*([^\s，。！？,!?]{2,28}?)\s*(?:的)?(?:应用|机器人|飞书|告警|监控)?(?:通知|提醒|消息|告警|推送)?\s*(?:都|全部|统一|直接)?\s*(静默|屏蔽|忽略|过滤掉|折叠(?:到|进)?摘要|归入摘要|放进摘要|置顶急件|强制置顶|升格|置顶|放(?:到|进)待拍板|提醒我)",
        raw,
        re.I,
    )
    if m:
        kw = m.group(1).strip("「」\"' ")
        verb = m.group(2)
        if kw and kw not in ("所有", "全部", "这些", "那些"):
            if re.search(r"静默|屏蔽|忽略|过滤", verb):
                action = "mute"
                act_lbl = "静默过滤"
            elif re.search(r"急件|升格|置顶|待拍板|提醒", verb):
                action = "promote_action"
                act_lbl = "升格「待处理」"
            else:
                action = "digest"
                act_lbl = "折叠归入「信息摘要」"
            cfg = mutate_policy_rule(
                db,
                {
                    "op": "upsert",
                    "rule": {
                        "name": f"{kw} → {act_lbl}",
                        "enabled": True,
                        "match": {"source": "", "sender_kind": "", "keywords": [kw], "line": ""},
                        "action": action,
                    },
                },
            )
            try:
                from . import secretary_autonomy, secretary_prep
                hab_act = "urgent" if action == "promote_action" else action
                secretary_autonomy.learn_filter_habit(db, keywords=[kw], action=hab_act, origin="user_explicit")
                secretary_prep.apply_filter_habits_to_existing_matters(db)
            except Exception:
                pass
            return {
                "reply": f"已记住并生效：**命中「{kw}」→ {act_lbl}**。列表已按新规则重算，随时可在「设置 → Bot 习惯 → 全局规则」编辑或撤销。",
                "config": cfg,
            }

    # 3. Tone / habit instructions (v4)
    try:
        from . import secretary_autonomy
        sec_res = secretary_autonomy.try_parse_secretary_instruction(db, raw, line=eff_line, bot_id=eff_bot_id)
        if sec_res:
            return sec_res
    except Exception:
        pass
    return None


def overview(
    db,
    store_root: Path | None = None,
    *,
    line: str = "",
    source: str = "",
    query: str = "",
) -> dict[str, Any]:
    """Full 4-bucket overview for `GET /api/bot/overview`."""
    return _build_buckets(
        db,
        store_root=store_root,
        line=line,
        source=source,
        query=query,
        include_feishu_status=False,
    )


def _infer_target_line(
    db,
    text: str,
    explicit_line: str = "",
    *,
    focused_line: str = "",
    thread_id: str = "",
    has_attachments: bool = False,
) -> tuple[str, str, bool]:
    """Infer target project line via pre-dispatch multi-signal project analysis.

    Returns `(line_id, line_name, matched_specifically)` where `matched_specifically`
    is True when an explicit line or non-fallback project signal decided the line.
    """
    clean_exp = str(explicit_line or "").strip()
    decision = line_routing.analyze_line_routing(
        db,
        text,
        explicit_line=clean_exp,
        line_locked=bool(clean_exp),
        focused_line=focused_line,
        thread_id=thread_id,
        has_attachments=has_attachments,
    )
    return (
        str(decision.get("line") or ""),
        str(decision.get("line_name") or "工作台"),
        bool(decision.get("matched_specifically")),
    )


def _build_local_briefing(ov: dict[str, Any], text: str, *, scope_label: str = "") -> dict[str, Any]:
    """Compose a concise structured local briefing answering status queries instantly."""
    c = ov["counts"]
    b = ov["buckets"]
    scope_prefix = f"「{scope_label}」" if scope_label else "当前全局"
    lines_out: list[str] = [
        f"{scope_prefix}状态：待我拍板 **{c['action_required']}** 项 · 进行中 **{c['in_progress']}** 项 · 收到摘要 **{c['inbox_digest']}** 组 · 近期已完成 **{c['completed']}** 项（未读交付 {c['unacked_done']}）。"
    ]
    highlights: list[dict[str, Any]] = []
    if b["action_required"]:
        lines_out.append("")
        lines_out.append("**优先待拍板：**")
        for it in b["action_required"][:4]:
            src_lbl = {"local": "站内", "feishu": "飞书", "team": "Team"}.get(it["source"], it["source"])
            lines_out.append(f"- [{src_lbl}] {it['title']}（{it['why_care']}）")
            highlights.append(
                {
                    "id": it["id"],
                    "bucket": "action_required",
                    "source": it["source"],
                    "kind": it["kind"],
                    "title": it["title"],
                    "meta": it["meta"],
                }
            )
    if b["in_progress"]:
        lines_out.append("")
        lines_out.append("**正在推进：**")
        for it in b["in_progress"][:3]:
            lines_out.append(f"- {it['title']}（{it['why_care']}）")
    if b["inbox_digest"]:
        lines_out.append("")
        lines_out.append(f"**已归并信息摘要：** {len(b['inbox_digest'])} 组，已按会话/主题聚合，可在「收到的信息」桶中批量处理。")
    if not b["action_required"] and not b["in_progress"] and not b["inbox_digest"]:
        lines_out.append("目前没有积压的待拍板或进行中事项，直接告诉我你想推进的事情即可。")
    return {
        "route": "briefing",
        "title": f"Veeco Bot 即时简报 · {scope_label}" if scope_label else "Veeco Bot 即时简报",
        "reply": "\n".join(lines_out),
        "counts": c,
        "highlights": highlights,
        "query": text,
    }


def legacy_dispatch_result(db, store_root, result, mode):
    """Project the shared model turn into the route envelope used by older clients."""
    from . import bot_group
    message = result["assistant_message"]
    thread = result["thread"]["id"]
    from .secretary_scope import TurnScope
    scope = TurnScope.current_receipt(db, thread, message["id"])
    if result.get("superseded") or not scope or (scope["bot"] in ("legacy", "matter") and not scope["line"]):
        return {"route":"thread", "title":"会话已更新", "line":"", "line_name":"", "thread_id":thread,
                "superseded":True, "overview":{}, "cards":[], "line_routing":{},
                "reply":"会话已更新，请刷新后再试。", "prompt":""}
    line, intent = scope["line"], scope["intent"]
    member = bot_group.find_member_by_thread(db, thread)
    unbound = member and not member.get("is_master") and not member.get("line")
    ov = {} if unbound else overview(db, store_root, line=line)
    name = db.execute("SELECT name FROM lines WHERE id=?", (line,)).fetchone()
    output = {"route":"thread", "title":"助手回复", "line":line,
              "line_name":name[0] if name else "工作台", "thread_id":thread, "overview":ov,
              "reply":message["content"], "cards":message["cards"],
              "prompt":result["user_message"]["content"], "line_routing":{}}
    card = next((c for c in message["cards"] if c.get("kind") == "candidate"), None)
    if card:
        row = one(db, "SELECT id,line,title,version,flow,agent FROM candidates WHERE id=? AND line=?",
                  (card["id"], line))
        output.update(route="candidate", title=row["title"], candidate=dict(row),
                      line_routing=line_routing.get_task_routing_decision(db, card["id"]) or {})
    elif mode == "briefing" or intent in ("workspace","status"):
        output.update(route="briefing", title="工作台概览", counts=ov.get("counts", {}),
                      query=output["prompt"], highlights=[])
    return output


def dispatch_message(
    db,
    payload: dict[str, Any],
    *,
    store_root: Path | None = None,
    routing_decision: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Internal structured commands only. Natural language uses agent_core.chat_turn.

    Respects `VEECO-PROD-001`: creating a task ALWAYS creates a pending candidate
    requiring explicit 1-click user confirmation; never auto-starts unconfirmed
    heavy tasks.
    """
    raw_att_ids = (
        payload.get("attachment_ids")
        if isinstance(payload.get("attachment_ids"), list)
        else (payload.get("attachments") if isinstance(payload.get("attachments"), list) else [])
    )
    has_attachments = bool(raw_att_ids)
    text = str(payload.get("text") or "").strip()
    if not text and has_attachments:
        text = "分析所附图片并处理"
    if not text:
        raise Problem("请输入想交办或咨询的内容")
    mode = str(payload.get("mode") or "auto").strip().lower()
    if mode not in ("briefing", "chat", "task"):
        raise Problem("自动调度需要先通过秘书模型判断。")
    explicit_line = str(payload.get("line") or "").strip()
    if not (isinstance(routing_decision, dict) and str(routing_decision.get("line") or "").strip()):
        routing_decision = line_routing.analyze_line_routing(
            db,
            text,
            explicit_line=explicit_line,
            line_locked=bool(explicit_line),
            focused_line=str(payload.get("focused_line") or "").strip(),
            thread_id=str(payload.get("thread_id") or "").strip(),
            has_attachments=has_attachments,
            attachment_ids=[str(a) for a in raw_att_ids if str(a or "").strip()],
            store_root=store_root,
        )
    target_line = str(routing_decision.get("line") or "")
    target_line_name = str(routing_decision.get("line_name") or "工作台")
    matched_line = bool(routing_decision.get("matched_specifically"))
    if mode == "briefing":
        brief_line = target_line if matched_line else ""
        brief_label = target_line_name if matched_line else ""
        ov = _build_buckets(db, store_root=store_root, line=brief_line)
        return _build_local_briefing(ov, text, scope_label=brief_label)

    # 2. Task proposal route (A1 boundary: create pending candidate for 1-click confirmation)
    if mode == "task":
        clean_title = compact_title(text.splitlines()[0], routing_decision.get("suggested_title"))
        cand_payload: dict[str, Any] = {
            "line": target_line or "personal",
            "title": clean_title,
            "body": text,
            "priority": str(payload.get("priority") or "normal"),
        }
        if payload.get("agent"):
            cand_payload["agent"] = str(payload["agent"])
        if not str(payload.get("flow") or "").strip() and (
            routing_decision.get("vision_used") or routing_decision.get("semantic_used")
        ):
            from . import store as _store_mod
            is_det_quick = _store_mod.is_quick_request(clean_title, text, has_attachments=has_attachments) or _store_mod.is_readonly_progress_query(
                clean_title, text, has_attachments=has_attachments
            )
            rt_flow = str(routing_decision.get("suggested_flow") or "").strip().lower()
            if rt_flow == "ask":
                cand_payload["flow"] = "brief"
                cand_payload["_auto_flow_inferred"] = True
                if not str(routing_decision.get("suggested_tier") or "").strip():
                    routing_decision["suggested_tier"] = "L1"
            elif rt_flow in ("quick", "brief", "build", "research"):
                if is_det_quick and rt_flow in ("brief", "research"):
                    rt_flow = "quick"
                if rt_flow == "quick" and has_attachments:
                    rt_flow = "brief"
                cand_payload["flow"] = rt_flow
                cand_payload["_auto_flow_inferred"] = True
        cid = create_candidate(db, cand_payload, "veeco-bot", f"bot:{now()}:{len(text)}")
        try:
            from . import bot_group as _bg_disp
            _bg_disp.stamp_task_owner_from_thread(
                db,
                cid,
                str(payload.get("thread_id") or "").strip(),
                explicit_bot_id=payload.get("owner_bot_id") or payload.get("bot_member_id") or "",
            )
        except Exception:
            pass
        if raw_att_ids:
            clean_att_ids = [str(a).strip() for a in raw_att_ids if str(a or "").strip()]
            cand_line = str(cand_payload["line"] or "personal")
            if clean_att_ids:
                for aid in clean_att_ids:
                    up_r = db.execute("SELECT value FROM meta WHERE key=?", (f"upload:{aid}",)).fetchone()
                    if up_r and up_r["value"]:
                        try:
                            um = json.loads(up_r["value"])
                            if isinstance(um, dict) and um.get("line") != cand_line and um.get("line") in ("personal", ""):
                                um["line"] = cand_line
                                db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)", (f"upload:{aid}", pack(um)))
                        except ValueError:
                            pass
                try:
                    from . import uploads
                    uploads.bind_attachments(db, cid, cand_line, clean_att_ids)
                except Exception:
                    pass
        line_routing.save_task_routing_decision(db, cid, routing_decision)
        cand_row = one(db, "SELECT id, line, title, version, flow, agent FROM candidates WHERE id=?", (cid,))
        rt_cue = line_routing.format_colloquial_routing_cue(routing_decision, target_line_name)
        lead = f"好哒，{rt_cue}，我已经先帮你把任务草案「{cand_row['title']}」理好并放到「待处理」啦～" if rt_cue else f"好哒，已经先帮你在 **{target_line_name}** 理好任务草案「{cand_row['title']}」并放到「待处理」啦～"
        return {
            "route": "candidate",
            "title": f"已帮你在「{target_line_name}」理好任务草案",
            "reply": f"{lead} 点下面按钮就能确认开跑，或者先点进去微调一下。",
            "line": str(cand_row["line"]),
            "line_name": target_line_name,
            "line_routing": routing_decision,
            "candidate": dict(cand_row),
        }

    # 3. Direct lightweight conversation route (creates or reuses Bot/project thread)
    clean_title = _clean_text(text.splitlines()[0], 48) or "Veeco Bot 对话"
    th = agent_core.create_thread(
        db,
        line=target_line,
        title=clean_title,
        store_root=store_root,
        include_briefing=False,
    )
    return {
        "route": "thread",
        "title": f"已接上「{target_line_name}」对话",
        "reply": f"好的呀，已经帮你打开 **{target_line_name}** 的对话转过去处理啦～",
        "line": target_line,
        "line_name": target_line_name,
        "line_routing": routing_decision,
        "thread_id": str(th["id"]),
        "prompt": text,
    }


def ack_all(db, scope: str = "done", *, line: str = "") -> dict[str, Any]:
    """Batch-acknowledge completed deliveries or dismiss Feishu muted digests."""
    clean_scope = str(scope or "done").strip().lower()
    clean_line = str(line or "").strip()
    acked_done_cnt = 0
    dismissed_digest_cnt = 0
    stamp = now()

    if clean_scope in ("done", "all"):
        archived = _archived_keys(db, "task")
        acked = _acked_task_ids(db)
        sql = "SELECT id FROM tasks WHERE status='done'"
        params: list[Any] = []
        if clean_line:
            sql += " AND line=?"
            params.append(clean_line)
        for r in rows(db, sql, tuple(params)):
            tid = str(r["id"])
            if tid in archived or tid in acked:
                continue
            db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (f"ack:done:{tid}", str(stamp)))
            db.execute("INSERT OR IGNORE INTO meta(key,value) VALUES(?,?)", (f"ack:task:{tid}", str(stamp)))
            acked_done_cnt += 1

    if clean_scope in ("digest", "all"):
        # Dismiss muted_digest + low-priority FYI items currently grouped in inbox_digest
        ov_cur = _build_buckets(db, store_root=None, line=clean_line)
        digest_ids: list[str] = []
        for it in ov_cur["buckets"].get("inbox_digest") or []:
            if it.get("source") != "feishu":
                continue
            m = it.get("meta") or {}
            pids = m.get("proxy_item_ids") or ([m.get("proxy_item_id")] if m.get("proxy_item_id") else [])
            for pid in pids:
                spid = str(pid or "").strip()
                if spid and spid not in digest_ids:
                    digest_ids.append(spid)
        if digest_ids:
            res = feishu_proxy.dismiss_items_batch(db, item_ids=digest_ids)
        else:
            res = feishu_proxy.dismiss_items_batch(db, scope="muted_digest")
        dismissed_digest_cnt = int(res.get("dismissed") or 0)

    return {
        "ok": True,
        "acked_done": acked_done_cnt,
        "dismissed_digest": dismissed_digest_cnt,
    }
