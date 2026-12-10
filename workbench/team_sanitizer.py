"""Deterministic outbound sanitizer and inbound safety guard for Veeco Team A2A (VPIP-1).

Ensures local filesystem paths, credentials, and private secrets never leave
the local node unredacted, and flags high-risk inbound inquiries before owner review.
"""
from __future__ import annotations

import os
import re
from typing import Any

_MAC_HOME_RE = re.compile(r"/Users/[A-Za-z0-9._-]+(?:/[^\s\"'`<>()\]}]+)*")
_LINUX_HOME_RE = re.compile(r"/home/[A-Za-z0-9._-]+(?:/[^\s\"'`<>()\]}]+)*")
_WIN_HOME_RE = re.compile(r"[A-Za-z]:\\Users\\[A-Za-z0-9._-]+(?:\\[^\s\"'`<>()\]}]+)*")

_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("pem_private_key", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----")),
    ("openai_or_anthropic_key", re.compile(r"\bsk-(?:ant|proj|live|test)?-?[A-Za-z0-9_-]{18,}\b")),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("slack_token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b")),
    ("google_api_key", re.compile(r"\bAIzaSy[A-Za-z0-9_-]{20,}\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{16,}\b", re.IGNORECASE)),
    (
        "env_secret_assign",
        re.compile(
            r"\b(?:API_KEY|APP_SECRET|ACCESS_TOKEN|SECRET_KEY|PRIVATE_KEY|PASSWORD|DB_PASSWORD|CLIENT_SECRET)\s*[:=]\s*['\"]?[^\s'\",;]{6,}['\"]?",
            re.IGNORECASE,
        ),
    ),
]

_INBOUND_L2_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "credential_request",
        re.compile(
            r"(?:api[_\s-]?key|access[_\s-]?token|private[_\s-]?key|\.env|keychain|cookie|密码|密钥|凭据|私钥|令牌)",
            re.IGNORECASE,
        ),
    ),
    (
        "private_line_probe",
        re.compile(r"(?:个人私有线|personal\s+line|私人笔记|私人任务|私聊记录|本地目录树)", re.IGNORECASE),
    ),
    (
        "external_write_request",
        re.compile(r"(?:替我执行|直接删除|转账|付款|对外发布|修改生产配置|rm\s+-rf)", re.IGNORECASE),
    ),
]


def _replace_local_path(match: re.Match[str]) -> str:
    raw = match.group(0)
    norm = raw.replace("\\", "/").rstrip("/")
    base = os.path.basename(norm) or "workspace"
    return f"<local_path>/{base}"


def sanitize_text(text: str, *, limit: int = 2400) -> tuple[str, list[str], bool]:
    """Sanitize a text string. Returns ``(clean_text, redaction_tags, has_high_risk_secret)``."""
    s = str(text or "").strip()
    if not s:
        return "", [], False
    tags: list[str] = []
    has_secret = False

    for tag, pat in _SECRET_PATTERNS:
        if pat.search(s):
            s = pat.sub("[REDACTED_SECRET]", s)
            tags.append(tag)
            has_secret = True

    for tag, pat in (
        ("macos_local_path", _MAC_HOME_RE),
        ("linux_local_path", _LINUX_HOME_RE),
        ("windows_local_path", _WIN_HOME_RE),
    ):
        if pat.search(s):
            s = pat.sub(_replace_local_path, s)
            if tag not in tags:
                tags.append(tag)

    if len(s) > limit:
        s = s[: max(0, limit - 1)].rstrip() + "…"
    return s, tags, has_secret


def sanitize_outbound_payload(
    *,
    question: str,
    context_summary: str = "",
    suggested_options: list[Any] | None = None,
    source_task_title: str = "",
) -> dict[str, Any]:
    """Deterministically sanitize an outbound PeerInquiry payload before persistence."""
    redactions: list[str] = []
    has_secret = False

    clean_q, tags_q, sec_q = sanitize_text(question, limit=1000)
    redactions.extend(tags_q)
    has_secret = has_secret or sec_q

    clean_ctx, tags_ctx, sec_ctx = sanitize_text(context_summary, limit=2400)
    redactions.extend(tags_ctx)
    has_secret = has_secret or sec_ctx

    clean_title, tags_t, sec_t = sanitize_text(source_task_title, limit=160)
    redactions.extend(tags_t)
    has_secret = has_secret or sec_t

    clean_opts: list[dict[str, Any]] = []
    for idx, opt in enumerate((suggested_options or [])[:5]):
        if isinstance(opt, str):
            lbl, t_l, s_l = sanitize_text(opt, limit=120)
            redactions.extend(t_l)
            has_secret = has_secret or s_l
            if lbl:
                clean_opts.append({"label": lbl, "detail": "", "recommended": idx == 0})
        elif isinstance(opt, dict):
            lbl, t_l, s_l = sanitize_text(str(opt.get("label") or opt.get("title") or ""), limit=120)
            det, t_d, s_d = sanitize_text(str(opt.get("detail") or opt.get("desc") or ""), limit=180)
            redactions.extend(t_l)
            redactions.extend(t_d)
            has_secret = has_secret or s_l or s_d
            if lbl:
                clean_opts.append({
                    "label": lbl,
                    "detail": det,
                    "recommended": bool(opt.get("recommended")) if "recommended" in opt else (idx == 0),
                })

    dedup_tags = list(dict.fromkeys(redactions))
    return {
        "question": clean_q,
        "context_summary": clean_ctx,
        "source_task_title": clean_title,
        "suggested_options": clean_opts,
        "redactions": dedup_tags,
        "has_sensitive_match": has_secret,
    }


def check_inbound_safety(question: str, context_summary: str = "") -> dict[str, Any]:
    """Zero-token L2 guard for inbound A2A inquiries."""
    combined = f"{question or ''}\n{context_summary or ''}"
    hits: list[str] = []
    for tag, pat in _INBOUND_L2_PATTERNS:
        if pat.search(combined):
            hits.append(tag)
    return {
        "flagged": bool(hits),
        "level": "L2_SENSITIVE_GUARD" if hits else "L1_OWNER_DECIDE",
        "reasons": hits,
    }
