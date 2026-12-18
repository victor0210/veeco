"""Unified 6-Layer Context Semantics, Open-World Working Memory & Tombstone Governance (v0.4.0).

Eliminates host-vs-model split-brain context slicing without extra LLM round-trips or keyword lists:
  - L0: Immutable turn & user-input envelope ledger (`secretary_user_turns`) + deterministic burst coalescing
  - L1: Head+Tail semantic-preserving sliding history window (never chops closing offers/options)
  - L2: Open-world structured working memory (`secretary_working_state`: TopicFrames, OpenOffers, ArtifactShelf, Hypotheses)
  - L3: Zero-LLM deterministic per-topic incremental checkpoints (`secretary_topic_summaries`)
  - L4: Unified memory secret-scrubbing & anti-resurrection tombstones (`secretary_memory_tombstones`)
  - L5: Live authoritative workspace state join (tasks / candidates / goals / schedules)
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import re
from typing import Any, Sequence

from .store import now, pack, rows, uid

BURST_MAX_TOTAL_SEC = 300
BURST_MAX_GAP_SEC = 120
BURST_MAX_PRIOR_MSGS = 3
ACTIVE_CONTINUITY_SEC = 1800       # 30m threshold for auto-start eligibility
VISIBLE_THREAD_WINDOW_SEC = 259200 # 72h thread card & visible history horizon
HEAD_TAIL_THRESHOLD = 360
HEAD_TAIL_HALF = 180

_ACTION_CARD_KINDS = frozenset({
    "task", "bot_task", "candidate", "draft_project", "inspect_project", "goal_blueprint",
})

_AUTO_PLACEHOLDERS = frozenset({
    "请分析附带图片", "请分析附带视频", "请分析附带内容", "请分析附带文件与图片",
})

SCHEMA = """
CREATE TABLE IF NOT EXISTS secretary_user_turns(
    msg_id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    bot TEXT NOT NULL DEFAULT '',
    owner TEXT NOT NULL DEFAULT '',
    locked_line TEXT NOT NULL DEFAULT '',
    binding TEXT NOT NULL DEFAULT '',
    user_authored INTEGER NOT NULL DEFAULT 1,
    has_material INTEGER NOT NULL DEFAULT 0,
    private INTEGER NOT NULL DEFAULT 0,
    created_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sec_user_turns_thread
    ON secretary_user_turns(thread_id, created_at DESC);

CREATE TABLE IF NOT EXISTS secretary_working_state(
    thread_id TEXT PRIMARY KEY,
    bot TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 1,
    state_json TEXT NOT NULL DEFAULT '{}',
    updated_at INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS secretary_topic_summaries(
    id TEXT PRIMARY KEY,
    thread_id TEXT NOT NULL,
    topic_id TEXT NOT NULL,
    line_id TEXT NOT NULL DEFAULT '',
    line_binding TEXT NOT NULL DEFAULT '',
    source_state_rev INTEGER NOT NULL DEFAULT 1,
    confirmed_goal TEXT NOT NULL DEFAULT '',
    constraints_json TEXT NOT NULL DEFAULT '[]',
    rejected_items_json TEXT NOT NULL DEFAULT '[]',
    open_questions_json TEXT NOT NULL DEFAULT '[]',
    evidence_msg_ids_json TEXT NOT NULL DEFAULT '[]',
    updated_at INTEGER NOT NULL DEFAULT 0,
    UNIQUE(thread_id, topic_id)
);
CREATE INDEX IF NOT EXISTS idx_sec_topic_summaries_thread
    ON secretary_topic_summaries(thread_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS secretary_memory_tombstones(
    id TEXT PRIMARY KEY,
    scope_bot TEXT NOT NULL DEFAULT '',
    scope_line TEXT NOT NULL DEFAULT '',
    target_kind TEXT NOT NULL DEFAULT '',
    norm_fingerprint TEXT NOT NULL DEFAULT '',
    sample_text TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sec_mem_tombstones_scope
    ON secretary_memory_tombstones(scope_bot, scope_line, target_kind);
"""

# Deterministic secret / credential / one-time pairing-code detector (VEECO-ENG-004 & L4 gate)
_SECRET_PATTERNS = (
    re.compile(r"\bsk-(?:live|test|ant|proj|[A-Za-z0-9]{2,})-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9]{18,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"\bAIzaSy[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{12,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{6,}\b"),
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b", re.I),
    re.compile(r"(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|password|passwd|pwd)\s*[:=]\s*['\"]?[A-Za-z0-9._\-/+=]{6,}", re.I),
    re.compile(r"(?:pairing\s*code|passcode|otp|配对码|验证码|口令)[^\n\d]{0,16}\b\d{3}[-\s]?\d{3}\b", re.I),
)

_NUMBERED_OPTION_LINE_RE = re.compile(
    r"^\s*(?:([1-6])\s*[.)、）:：]|([①②③④⑤⑥]))\s*(.+?)\s*$"
)
_CIRCLED_MAP = {"①": 1, "②": 2, "③": 3, "④": 4, "⑤": 5, "⑥": 6}


def contains_sensitive_secret(text: str) -> bool:
    s = str(text or "")
    if not s:
        return False
    return any(pat.search(s) for pat in _SECRET_PATTERNS)


def redact_sensitive_text(text: str) -> str:
    s = str(text or "")
    if not s:
        return ""
    for pat in _SECRET_PATTERNS:
        s = pat.sub("[REDACTED]", s)
    return s


# ── L4 Anti-Resurrection Tombstones ──────────────────────────────────────────

def _norm_alnum_text(text: str) -> str:
    return "".join(ch for ch in str(text or "").casefold() if ch.isalnum())


def memory_fingerprint(text: str) -> str:
    norm = _norm_alnum_text(text)
    if not norm:
        return ""
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]


def _bigrams(norm: str) -> set[str]:
    if len(norm) < 2:
        return {norm} if norm else set()
    return {norm[i:i + 2] for i in range(len(norm) - 1)}


def _semantic_units(text: str) -> set[str]:
    """Language-agnostic atomic units: whole words/numbers for alphabetic scripts, individual glyphs for CJK/Kana/Hangul."""
    low = str(text or "").casefold()
    units: set[str] = set()
    buf: list[str] = []
    for ch in low:
        if ch.isalnum():
            if ord(ch) >= 0x2E80:
                if buf:
                    units.add("".join(buf))
                    buf.clear()
                units.add(ch)
            else:
                buf.append(ch)
        elif buf:
            units.add("".join(buf))
            buf.clear()
    if buf:
        units.add("".join(buf))
    return units


def record_memory_tombstone(
    db,
    *,
    scope_bot: str,
    scope_line: str,
    target_kind: str,
    text: str,
) -> str:
    clean = " ".join(str(text or "").split()).strip()
    fp = memory_fingerprint(clean)
    if not fp:
        return ""
    bot_key = str(scope_bot or "").strip()
    line_key = str(scope_line or "").strip()
    kind_key = str(target_kind or "memory").strip()[:32]
    existing = db.execute(
        """SELECT id FROM secretary_memory_tombstones
           WHERE scope_bot=? AND scope_line=? AND target_kind=? AND norm_fingerprint=? LIMIT 1""",
        (bot_key, line_key, kind_key, fp),
    ).fetchone()
    if existing:
        return str(existing[0])
    tid = f"tomb_{uid()[:12]}"
    safe_sample = redact_sensitive_text(clean)[:160]
    db.execute(
        """INSERT INTO secretary_memory_tombstones(
             id, scope_bot, scope_line, target_kind, norm_fingerprint, sample_text, created_at
           ) VALUES(?,?,?,?,?,?,?)""",
        (tid, bot_key, line_key, kind_key, fp, safe_sample, now()),
    )
    return tid


def clear_memory_tombstone(
    db,
    *,
    scope_bot: str,
    scope_line: str,
    target_kind: str,
    text: str,
) -> None:
    fp = memory_fingerprint(text)
    if not fp:
        return
    db.execute(
        """DELETE FROM secretary_memory_tombstones
           WHERE scope_bot=? AND scope_line=? AND target_kind=? AND norm_fingerprint=?""",
        (str(scope_bot or "").strip(), str(scope_line or "").strip(), str(target_kind or "").strip(), fp),
    )


def is_tombstoned(
    db,
    *,
    scope_bot: str,
    scope_line: str,
    target_kind: str,
    text: str,
    similarity_threshold: float = 0.85,
) -> bool:
    norm = _norm_alnum_text(text)
    if not norm:
        return False
    fp = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:32]
    bot_key = str(scope_bot or "").strip()
    line_key = str(scope_line or "").strip()
    kind_key = str(target_kind or "").strip()
    tomb_rows = rows(
        db,
        """SELECT norm_fingerprint, sample_text FROM secretary_memory_tombstones
           WHERE scope_bot IN ('', ?) AND scope_line IN ('', ?) AND target_kind IN ('', 'all', ?)
           ORDER BY created_at DESC LIMIT 64""",
        (bot_key, line_key, kind_key),
    )
    if not tomb_rows:
        return False
    cand_bg = _bigrams(norm)
    cand_units = _semantic_units(text)
    for r in tomb_rows:
        if r["norm_fingerprint"] == fp:
            return True
        sample_raw = str(r.get("sample_text") or "")
        sample_norm = _norm_alnum_text(sample_raw)
        if sample_norm and len(sample_norm) >= 4 and len(norm) >= 4:
            tomb_units = _semantic_units(sample_raw)
            # Only block near-verbatim re-extractions that introduce ZERO new tokens/characters
            # (so antonym/value substitutions like 英文->中文 or adding negation 不要/never are never blocked).
            if cand_units and tomb_units and not (cand_units - tomb_units) and len(tomb_units - cand_units) <= 1:
                unit_jacc = len(cand_units & tomb_units) / max(1, len(cand_units | tomb_units))
                t_bg = _bigrams(sample_norm)
                jacc = (len(cand_bg & t_bg) / max(1, len(cand_bg | t_bg))) if (cand_bg and t_bg) else 0.0
                if unit_jacc >= similarity_threshold and jacc >= 0.75:
                    return True
    return False


# ── L1 Head+Tail Semantic Preservation ───────────────────────────────────────

def format_history_turn_head_tail(
    text: str,
    *,
    threshold: int = HEAD_TAIL_THRESHOLD,
    half: int = HEAD_TAIL_HALF,
) -> str:
    """Preserve both opening conclusion and closing offer/options of long historical turns."""
    clean = str(text or "").strip()
    if len(clean) <= threshold:
        return clean
    head = clean[:half].rstrip()
    tail = clean[-half:].lstrip()
    return f"{head} … {tail}"


# ── L0 User Turn Envelope & Burst Coalescer ──────────────────────────────────

def record_user_turn_envelope(
    db,
    *,
    msg_id: str,
    thread_id: str,
    scope,
    user_authored: bool,
    has_material: bool,
    created_at: int,
) -> None:
    if not msg_id or not thread_id:
        return
    bot = str(getattr(scope, "bot", "") or "")
    owner = str(getattr(scope, "owner", "") or "")
    locked = str(getattr(scope, "locked", "") or "")
    binding = scope.binding(locked) if (scope and locked) else ""
    db.execute(
        """INSERT OR REPLACE INTO secretary_user_turns(
             msg_id, thread_id, bot, owner, locked_line, binding,
             user_authored, has_material, private, created_at
           ) VALUES(?,?,?,?,?,?,?,?,0,?)""",
        (
            msg_id,
            thread_id,
            bot,
            owner,
            locked,
            binding,
            1 if user_authored else 0,
            1 if has_material else 0,
            int(created_at or now()),
        ),
    )


def mark_user_turn_private(db, msg_id: str) -> None:
    if msg_id:
        db.execute("UPDATE secretary_user_turns SET private=1 WHERE msg_id=?", (msg_id,))


@dataclass
class BurstEnvelope:
    prior_msg_ids: list[str] = field(default_factory=list)
    prior_texts: list[str] = field(default_factory=list)
    prior_attachments: list[dict[str, Any]] = field(default_factory=list)
    prior_att_sources: dict[str, str] = field(default_factory=dict)
    prior_meta_lines: dict[str, str] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return bool(self.prior_texts or self.prior_attachments)

    def combined_text(self, current_text: str) -> str:
        cur = str(current_text or "").strip()
        if not self.prior_texts:
            return cur
        return "\n".join([*self.prior_texts, cur]).strip() if cur else "\n".join(self.prior_texts).strip()


def coalesce_unanswered_burst(
    db,
    raw_history: Sequence[dict[str, Any]],
    *,
    scope,
    current_ts: int,
) -> BurstEnvelope:
    """Collect consecutive unanswered/superseded user turns after the last assistant reply.

    Enforces strict owner, locked_line, directory-binding, non-private, non-material,
    and <=300s/120s/3-message bounds so stale orphans or cross-scope turns never leak.
    """
    env = BurstEnvelope()
    if not raw_history or not scope:
        return env
    trailing_users: list[dict[str, Any]] = []
    for m in reversed(raw_history):
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        if role == "assistant":
            break
        if role == "user" and m.get("id"):
            trailing_users.append(m)
            if len(trailing_users) >= BURST_MAX_PRIOR_MSGS:
                break
        else:
            break
    if not trailing_users:
        return env
    trailing_users.reverse()

    mids = [str(m["id"]) for m in trailing_users]
    ph = ",".join("?" for _ in mids)
    meta_map = {
        r["msg_id"]: r
        for r in rows(
            db,
            f"SELECT * FROM secretary_user_turns WHERE msg_id IN ({ph})",
            tuple(mids),
        )
    }
    # Check receipts too: if a user message actually already got a receipt, it's not unanswered
    answered_ids = {
        r["question"]
        for r in rows(
            db,
            f"SELECT question FROM secretary_turns WHERE question IN ({ph})",
            tuple(mids),
        )
    }

    from . import collab, uploads

    valid_msgs: list[dict[str, Any]] = []
    next_ts = int(current_ts or now())
    for m in reversed(trailing_users):
        mid = str(m["id"])
        if mid in answered_ids:
            break
        m_ts = int(m.get("created") or 0)
        if not (0 <= current_ts - m_ts <= BURST_MAX_TOTAL_SEC and 0 <= next_ts - m_ts <= BURST_MAX_GAP_SEC):
            break
        env_row = meta_map.get(mid)
        if not env_row:
            break
        if (
            env_row["owner"] != scope.owner
            or int(env_row["private"] or 0) != 0
            or int(env_row["has_material"] or 0) != 0
            or str(env_row["locked_line"] or "") != str(scope.locked or "")
        ):
            break
        locked = str(scope.locked or "")
        if locked and str(env_row["binding"] or "") != scope.binding(locked):
            break
        valid_msgs.append(m)
        next_ts = m_ts

    if not valid_msgs:
        return env
    valid_msgs.reverse()

    valid_ids = [str(m["id"]) for m in valid_msgs]
    att_map = uploads.message_attachments_map(db, "agent_msg_attachments", valid_ids)
    for m in valid_msgs:
        mid = str(m["id"])
        authored, mat = collab.split_composer_text(str(m.get("content") or ""))
        if mat:
            continue
        clean_t = authored.strip()
        m_atts = att_map.get(mid, [])
        is_placeholder = clean_t in _AUTO_PLACEHOLDERS and bool(m_atts)
        if clean_t and not is_placeholder:
            env.prior_texts.append(clean_t[:600])
        if clean_t or m_atts:
            env.prior_msg_ids.append(mid)
        for pa in m_atts:
            aid = str(pa.get("id") or "")
            if not aid or aid in env.prior_att_sources:
                continue
            r_up = db.execute("SELECT value FROM meta WHERE key=?", ("upload:" + aid,)).fetchone()
            up_line = ""
            if r_up:
                try:
                    up_line = str(json.loads(r_up[0]).get("line") or "")
                except ValueError:
                    up_line = ""
            env.prior_attachments.append(pa)
            env.prior_att_sources[aid] = mid
            env.prior_meta_lines[aid] = up_line
    return env


# ── L2 Open-World Working Memory & L3 Deterministic Topic Checkpoints ────────

def _empty_working_state() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "revision": 1,
        "last_applied_msg_id": "",
        "reply_language_pref": "",
        "active_topic_ids": [],
        "topics": {},
        "open_offers": {},
        "artifact_shelf": {},
    }


def load_working_state(db, thread_id: str) -> tuple[int, dict[str, Any]]:
    if not thread_id:
        return 1, _empty_working_state()
    row = db.execute(
        "SELECT revision, state_json FROM secretary_working_state WHERE thread_id=?",
        (thread_id,),
    ).fetchone()
    if not row:
        return 1, _empty_working_state()
    rev = int(row["revision"] or 1)
    try:
        parsed = json.loads(row["state_json"] or "{}")
    except ValueError:
        parsed = {}
    if not isinstance(parsed, dict):
        parsed = {}
    base = _empty_working_state()
    base.update({k: parsed[k] for k in base if k in parsed and type(parsed[k]) is type(base[k])})
    base["revision"] = rev
    return rev, base


def _binding_valid(scope, line_id: str, saved_binding: str) -> bool:
    if not line_id or line_id == "personal":
        return True
    if not scope:
        return True
    if line_id not in scope.projects:
        return False
    if saved_binding:
        return saved_binding == scope.binding(line_id)
    _, r_path, l_gen = scope.projects[line_id]
    return int(l_gen or 0) <= (1 if str(r_path or "").strip() else 0)


def build_prompt_working_memory_view(
    db,
    thread_id: str,
    *,
    scope,
    locked_line: str,
    by_id: dict[str, dict[str, Any]],
    now_ts: int,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Return `(raw_state, prompt_working_view, prompt_topic_summaries)` filtered strictly by TurnScope.

    CRITICAL invariant (`test_c01_master_switch_excludes_previous_project_history`):
    When `locked_line != ""`, ONLY items with `line_id == locked_line` and valid directory binding
    may appear in `prompt_working_view` or `prompt_topic_summaries`.
    When nothing is active/relevant, returns empty `{}` / `[]` so single-turn prompts stay 100% clean.
    """
    _, state = load_working_state(db, thread_id)
    topics_raw: dict[str, dict[str, Any]] = state.get("topics") or {}
    offers_raw: dict[str, dict[str, Any]] = state.get("open_offers") or {}
    shelf_raw: dict[str, dict[str, Any]] = state.get("artifact_shelf") or {}

    # Reconcile L2 references (`linked_task_id`, `consumed_by`) against live L5 `candidates`/`tasks` ledger:
    # if a pending candidate card was ignored/discarded without spawning a task, release its consumed attachment
    # and mark `_linked_card_discarded` so host Tier 3 and model working-memory stay 100% symmetric!
    ref_cids = {
        str(cid)
        for cid in (
            *(tp.get("linked_task_id") for tp in topics_raw.values() if isinstance(tp, dict)),
            *(sh.get("consumed_by") for sh in shelf_raw.values() if isinstance(sh, dict)),
        )
        if cid
    }
    discarded_cids: set[str] = set()
    if ref_cids:
        ph = ",".join("?" for _ in ref_cids)
        live_rows = {
            str(r["id"]): r
            for r in rows(
                db,
                f"""SELECT c.id, c.status AS cand_status,
                           EXISTS(SELECT 1 FROM meta m WHERE m.key='archive:candidate:'||c.id) AS arch_cand,
                           t.status AS task_status
                    FROM candidates c
                    LEFT JOIN tasks t ON t.id=c.id
                    WHERE c.id IN ({ph})""",
                tuple(ref_cids),
            )
        }
        for rcid in ref_cids:
            lr = live_rows.get(rcid)
            if lr is None:
                discarded_cids.add(rcid)
            elif not lr.get("task_status"):
                c_st = str(lr.get("cand_status") or "").strip().lower()
                if c_st in ("ignored", "withdrawn") or bool(lr.get("arch_cand")):
                    discarded_cids.add(rcid)
                elif c_st == "pending":
                    for tp in topics_raw.values():
                        if isinstance(tp, dict) and str(tp.get("linked_task_id") or "") == rcid:
                            tp["_linked_card_pending"] = True
    if discarded_cids:
        for tp in topics_raw.values():
            if isinstance(tp, dict) and str(tp.get("linked_task_id") or "") in discarded_cids:
                tp["_linked_card_discarded"] = True
        for sh in shelf_raw.values():
            if isinstance(sh, dict) and str(sh.get("consumed_by") or "") in discarded_cids:
                sh["consumed_by"] = ""

    cur_owner = str(getattr(scope, "owner", "") or "") if scope else ""
    cur_bot = str(getattr(scope, "bot", "") or "") if scope else ""
    visible_topics: dict[str, dict[str, Any]] = {}
    for tid, tp in topics_raw.items():
        if not isinstance(tp, dict) or tp.get("focus_state") == "cancelled":
            continue
        t_line = str(tp.get("line_id") or "")
        t_bind = str(tp.get("line_binding") or "")
        t_owner = str(tp.get("scope_owner") or "")
        t_age = now_ts - int(tp.get("updated_at") or 0)
        if t_age < 0 or t_age > VISIBLE_THREAD_WINDOW_SEC:
            continue
        if locked_line:
            if t_line != locked_line or not _binding_valid(scope, t_line, t_bind):
                continue
            if cur_bot in ("", "legacy") and t_owner and cur_owner and t_owner != cur_owner:
                continue
        else:
            if t_owner and cur_owner and t_owner != cur_owner:
                continue
            if t_line and (t_line not in by_id or not _binding_valid(scope, t_line, t_bind)):
                continue
        visible_topics[tid] = tp

    active_ids = [tid for tid in (state.get("active_topic_ids") or []) if tid in visible_topics]
    if not active_ids and visible_topics:
        newest = max(visible_topics.values(), key=lambda item: int(item.get("updated_at") or 0))
        if newest.get("focus_state") == "active":
            active_ids = [str(newest["topic_id"])]

    single_offer = None
    visible_offers_raw: dict[str, dict[str, Any]] = {}
    visible_offers: list[dict[str, Any]] = []
    for oid, off in offers_raw.items():
        if not isinstance(off, dict) or off.get("status") != "pending":
            continue
        o_line = str(off.get("line_id") or "")
        o_bind = str(off.get("line_binding") or "")
        o_owner = str(off.get("scope_owner") or "")
        o_age = now_ts - int(off.get("created_at") or 0)
        if o_age < 0 or o_age > VISIBLE_THREAD_WINDOW_SEC:
            continue
        is_project_choice = off.get("kind") in ("draft_project", "inspect_project")
        locked_choice_match = False
        if locked_line:
            if o_line:
                if o_line != locked_line or not _binding_valid(scope, o_line, o_bind):
                    continue
                if cur_bot in ("", "legacy") and o_owner and cur_owner and o_owner != cur_owner:
                    continue
            elif is_project_choice:
                if cur_bot in ("", "legacy") and o_owner and cur_owner and o_owner != cur_owner:
                    continue
                c_ids = set(
                    off.get("choice_ids")
                    or [str(op.get("option_id") or "") for op in (off.get("options") or ()) if isinstance(op, dict)]
                )
                if locked_line not in c_ids:
                    continue
                pres_mid = str(off.get("presented_in_msg") or "")
                if pres_mid and o_owner != cur_owner:
                    rec_r = db.execute("SELECT result FROM secretary_turns WHERE reply=?", (pres_mid,)).fetchone()
                    if rec_r and str(rec_r[0] or "") != "ok":
                        continue
                off_binds = off.get("bindings")
                if isinstance(off_binds, dict) and off_binds:
                    if scope and (locked_line not in scope.projects or off_binds.get(locked_line) != scope.binding(locked_line)):
                        continue
                elif scope:
                    if locked_line not in scope.projects:
                        continue
                    _, r_path, l_gen = scope.projects[locked_line]
                    if int(l_gen or 0) > (1 if str(r_path or "").strip() else 0):
                        continue
                locked_choice_match = True
            else:
                continue
        else:
            if o_owner and cur_owner and o_owner != cur_owner:
                continue
            if o_line and (o_line not in by_id or not _binding_valid(scope, o_line, o_bind)):
                continue
        if off.get("kind") == "task_offer":
            # Filtered history can skip a private turn. Require physical adjacency
            # to the current question, plus a successful receipt in this Bot scope.
            if (not scope or o_line not in by_id or o_owner != cur_owner
                    or o_age > ACTIVE_CONTINUITY_SEC or not o_bind
                    or o_bind != scope.binding(o_line)):
                continue
            previous = db.execute("""
                SELECT s.reply FROM secretary_turns s
                WHERE s.reply=? AND s.bot=? AND s.owner=? AND s.intent='chat' AND s.result='ok'
                  AND s.reply=(SELECT id FROM agent_messages WHERE thread=? AND rowid <
                      (SELECT rowid FROM agent_messages WHERE id=? AND thread=? AND role='user')
                      ORDER BY rowid DESC LIMIT 1)
            """, (off["presented_in_msg"], cur_bot, cur_owner, thread_id, scope.question, thread_id)).fetchone()
            if previous:
                visible_offers_raw[oid] = off
                single_offer = {"offer_id": oid, "项目": by_id[o_line]["name"], "提议": off["question"]}
            continue
        visible_offers_raw[oid] = off
        opts = off.get("options") or []
        if locked_choice_match and locked_line in by_id:
            visible_offers.append({
                "offer_id": oid,
                "topic_id": str(off.get("topic_id") or ""),
                "项目": by_id[locked_line]["name"],
                "问题": str(off.get("question") or "")[:140],
                "选项": [{"序号": 1, "内容": str(by_id[locked_line]["name"])[:100]}],
            })
        elif isinstance(opts, list) and opts:
            pres_cnt = int(off.get("presented_count") or 0)
            cap_n = min(6, pres_cnt) if (is_project_choice and pres_cnt > 0) else 6
            visible_offers.append({
                "offer_id": oid,
                "topic_id": str(off.get("topic_id") or ""),
                "项目": by_id[o_line]["name"] if o_line in by_id else "",
                "问题": str(off.get("question") or "")[:140],
                "选项": [
                    {"序号": int(op.get("idx") or i + 1), "内容": str(op.get("label") or "")[:100]}
                    for i, op in enumerate(opts[:cap_n]) if isinstance(op, dict)
                ],
            })

    visible_shelf_raw: dict[str, dict[str, Any]] = {}
    visible_shelf: list[dict[str, Any]] = []
    for aid, sh in shelf_raw.items():
        if not isinstance(sh, dict):
            continue
        s_inf = str(sh.get("inferred_line") or "")
        s_up = str(sh.get("upload_line") or "")
        s_line = s_inf or s_up
        s_bind = str(sh.get("line_binding") or "")
        s_owner = str(sh.get("scope_owner") or "")
        s_age = now_ts - int(sh.get("created_at") or 0)
        if s_age < 0 or s_age > VISIBLE_THREAD_WINDOW_SEC:
            continue
        if s_inf and s_inf != "personal" and not _binding_valid(scope, s_inf, s_bind):
            continue
        if locked_line:
            if s_line not in (locked_line,) and str(sh.get("scope_locked") or "") != locked_line:
                continue
            if not _binding_valid(scope, locked_line, s_bind if s_inf == locked_line else ""):
                continue
            if cur_bot in ("", "legacy") and s_owner and cur_owner and s_owner != cur_owner:
                continue
        else:
            if s_owner and cur_owner and s_owner != cur_owner:
                continue
            if s_line and s_line != "personal" and s_line not in by_id:
                continue
        visible_shelf_raw[aid] = sh
        if sh.get("consumed_by"):
            continue
        visible_shelf.append({
            "id": str(aid),
            "kind": str(sh.get("kind") or "file"),
            "项目线索": by_id[s_line]["name"] if (s_line in by_id and s_line != "personal") else "",
        })

    prompt_view: dict[str, Any] = {}
    active_frames = []
    paused_index = []
    for tid, tp in sorted(visible_topics.items(), key=lambda kv: int(kv[1].get("updated_at") or 0), reverse=True):
        t_line = str(tp.get("line_id") or "")
        p_name = by_id[t_line]["name"] if (t_line in by_id and t_line != "personal") else (by_id[t_line]["name"] if t_line in by_id else "")
        spec = tp.get("committed_spec") or {}
        if tid in active_ids:
            frame: dict[str, Any] = {
                "topic_id": tid,
                "主题": str(tp.get("label") or "")[:120],
                "项目": p_name,
            }
            if spec.get("goal"):
                frame["已确认诉求"] = str(spec["goal"])[:200]
            if spec.get("constraints"):
                frame["限制"] = [str(c)[:100] for c in (spec.get("constraints") or [])[:5]]
            hyps = [h for h in (tp.get("hypotheses") or []) if isinstance(h, dict) and h.get("status") == "open"]
            if hyps:
                frame["仅试算未采纳假设"] = [str(h.get("summary") or "")[:120] for h in hyps[:3]]
            active_frames.append(frame)
        else:
            paused_index.append({
                "topic_id": tid,
                "主题": str(tp.get("label") or "")[:80],
                "项目": p_name,
            })

    if active_frames:
        prompt_view["当前活跃话题"] = active_frames[:2]
    if single_offer:
        prompt_view["上一轮任务提议"] = single_offer
    if visible_offers:
        prompt_view["待用户确认选项"] = visible_offers[:2]
    if visible_shelf:
        prompt_view["本话题未消费附件"] = visible_shelf[:3]
    if paused_index:
        prompt_view["可切回的暂停话题"] = paused_index[:5]

    # Load L3 deterministic topic checkpoints ONLY for older paused topics not already in active_frames
    active_set = set(active_ids)
    sum_rows = rows(
        db,
        """SELECT * FROM secretary_topic_summaries
           WHERE thread_id=? ORDER BY updated_at DESC LIMIT 8""",
        (thread_id,),
    )
    summaries_out: list[dict[str, Any]] = []
    for sr in sum_rows:
        stid = str(sr["topic_id"] or "")
        if stid in active_set:
            continue
        s_line = str(sr["line_id"] or "")
        s_bind = str(sr["line_binding"] or "")
        if locked_line:
            if s_line != locked_line or not _binding_valid(scope, s_line, s_bind):
                continue
            raw_tp_s = topics_raw.get(stid) or {}
            if cur_bot in ("", "legacy") and raw_tp_s.get("scope_owner") and cur_owner and raw_tp_s.get("scope_owner") != cur_owner:
                continue
        else:
            raw_tp_s = topics_raw.get(stid) or {}
            if raw_tp_s.get("scope_owner") and cur_owner and raw_tp_s.get("scope_owner") != cur_owner:
                continue
            if s_line and (s_line not in by_id or not _binding_valid(scope, s_line, s_bind)):
                continue
        # Precedence rule (MAJOR-2): if L2 has a newer revision for this topic, skip stale L3 summary
        l2_tp = visible_topics.get(stid)
        if l2_tp and int(l2_tp.get("source_rev") or state["revision"]) > int(sr["source_state_rev"] or 0):
            continue
        goal_txt = str(sr["confirmed_goal"] or "").strip()
        if not goal_txt:
            continue
        summaries_out.append({
            "topic_id": stid,
            "项目": by_id[s_line]["name"] if s_line in by_id else "",
            "历史已确认结论": goal_txt[:180],
            "限制": json.loads(sr["constraints_json"] or "[]")[:4],
        })
        if len(summaries_out) >= 4:
            break

    filtered_state = {
        **state,
        "topics": visible_topics,
        "active_topic_ids": active_ids,
        "open_offers": visible_offers_raw,
        "artifact_shelf": visible_shelf_raw,
        "raw_artifact_shelf": shelf_raw,
    }
    return filtered_state, prompt_view, summaries_out


def unconsumed_dialogue_segment(
    history: Sequence[dict[str, Any]],
    *,
    now_ts: int,
    max_messages: int = 8,
    max_age_sec: int = VISIBLE_THREAD_WINDOW_SEC,
) -> list[dict[str, Any]]:
    """Return the trailing slice of LLM-visible history after the most recent non-passive action card.

    Implements `R1`: prevents both mixed-project false negatives (an older completed task in project A
    polluting a newer unconsumed chat about project B) and consumed-task false positives.
    """
    visible = [
        m for m in (history or [])[-max_messages:]
        if isinstance(m, dict)
        and m.get("runtime") != "briefing"
        and 0 <= now_ts - int(m.get("created") or 0) <= max_age_sec
    ]
    segment: list[dict[str, Any]] = []
    for m in reversed(visible):
        if any(
            isinstance(c, dict)
            and not c.get("passive")
            and c.get("kind") in _ACTION_CARD_KINDS
            for c in (m.get("cards") or [])
        ):
            break
        segment.append(m)
    segment.reverse()
    return segment


def extract_structured_options_from_reply(reply_text: str, *, intent: str = "") -> list[dict[str, Any]]:
    """Language-agnostic structural numbered-option extractor when model omits `offer_options`.

    Extracts when >=2 sequential numbered bullets (`1. ... / 2. ...` or `① ... / ② ...`) are present
    AND a structural solicitation signal holds (`intent == 'clarify'`, an interrogative mark `?`/`？`/`؟`
    from the first option onward, or a trailing choice reference pairing `1` and `2`), so declarative
    evidence lists never masquerade as action offers while period-ended choice prompts are captured.
    """
    txt = str(reply_text or "").strip()
    if not txt:
        return []
    lines = txt.splitlines()
    found: list[dict[str, Any]] = []
    first_line_idx = -1
    last_line_idx = -1
    for i, line in enumerate(lines):
        m = _NUMBERED_OPTION_LINE_RE.match(line)
        if not m:
            continue
        idx = int(m.group(1)) if m.group(1) else _CIRCLED_MAP.get(m.group(2) or "", 0)
        label = (m.group(3) or "").strip()
        if idx == len(found) + 1 and 2 <= len(label) <= 160:
            if first_line_idx < 0:
                first_line_idx = i
            last_line_idx = i
            found.append({
                "idx": idx,
                "option_id": f"opt_{idx}",
                "label": label,
                "destructive": False,
            })
    if len(found) < 2:
        return []
    is_clarify = str(intent or "").strip().lower() == "clarify"
    post_first_text = "\n".join(lines[first_line_idx:])
    has_question_mark = any(q in post_first_text for q in ("?", "？", "؟"))
    trailing_after = "\n".join(lines[last_line_idx + 1:])
    has_ordinal_solicitation = bool(
        re.search(r"(?<!\d)1(?:\D{1,8})2(?!\d)", trailing_after)
        or re.search(r"①.{0,8}②", trailing_after)
    )
    if is_clarify or has_question_mark or has_ordinal_solicitation:
        # Structured analytical findings (nested sub-bullets, heading colons, or multi-line trailing prose)
        # are explanations rather than compact mutually-exclusive action choices.
        if any(re.match(r"^\s*[-*•·]\s+", ln) for ln in lines[first_line_idx:]):
            return []
        if any(str(item.get("label") or "").rstrip("*_ \t").endswith((":", "：")) for item in found):
            return []
        non_empty_after = [ln.strip() for ln in lines[last_line_idx + 1:] if ln.strip()]
        if not is_clarify and len(non_empty_after) > 1:
            return []
        return found
    return []


def pending_multi_option(state, *, locked_line, scope, now_ts):
    """Use the same live, binding-checked offer for ambiguity and for a chosen label."""
    offers = state.get("open_offers") or {}
    pending_multi: list[dict[str, Any]] = []
    for off in offers.values():
        if not isinstance(off, dict) or off.get("status") != "pending":
            continue
        if off.get("kind") in ("draft_project", "inspect_project"):
            continue
        o_line = str(off.get("line_id") or "")
        o_bind = str(off.get("line_binding") or "")
        if now_ts - int(off.get("created_at") or 0) > ACTIVE_CONTINUITY_SEC:
            continue
        if locked_line and o_line and o_line != locked_line:
            continue
        if o_line and not _binding_valid(scope, o_line, o_bind):
            continue
        opts = off.get("options") or []
        if isinstance(opts, list) and len(opts) >= 2:
            pending_multi.append(off)

    return max(pending_multi, key=lambda item: int(item.get("created_at") or 0), default=None)


def check_multi_option_offer_ambiguity(
    state: dict[str, Any],
    *,
    user_text: str,
    topic_delta: dict[str, Any] | None,
    locked_line: str,
    scope,
    now_ts: int,
    draft_summary: str = "",
) -> str | None:
    """Deterministic host disambiguation guard (`CRITICAL-1.2` & `P0-3` — zero keyword lists).

    Returns a clarification prompt string if an active `len(options) >= 2` OpenOffer is unresolved,
    or `None` if unambiguous.
    """
    latest_off = pending_multi_option(state, locked_line=locked_line, scope=scope, now_ts=now_ts)
    if not latest_off:
        return None
    opts = latest_off["options"]
    opt_summary = " / ".join(f"{op.get('idx', i + 1)}. {op.get('label', '')}" for i, op in enumerate(opts[:5]))

    if isinstance(topic_delta, dict) and "option_idx" in topic_delta and topic_delta["option_idx"] is not None:
        raw_idx = topic_delta["option_idx"]
        if type(raw_idx) is not int or not (1 <= raw_idx <= len(opts)):
            return f"当前共有 {len(opts)} 个待选方案（{opt_summary}），请确认要采用哪一项？"
        return None

    all_op_bgs = [_bigrams(_norm_alnum_text(str(op.get("label") or ""))) for op in opts]
    all_op_units = [_semantic_units(str(op.get("label") or "")) for op in opts]
    common_bg = set.intersection(*all_op_bgs) if all_op_bgs else set()
    common_units = set.intersection(*all_op_units) if all_op_units else set()
    dist_profiles = [(op_bg - common_bg, op_u - common_units) for op_bg, op_u in zip(all_op_bgs, all_op_units)]
    if (
        latest_off.get("offer_source") == "heuristic"
        and not any(bool(op.get("destructive")) for op in opts)
        and draft_summary
    ):
        sum_bg = _bigrams(_norm_alnum_text(draft_summary))
        sum_units = _semantic_units(draft_summary)
        joint_ok = all(
            (len(d_bg) >= 2 or len(d_u) >= 2)
            and (len(sum_bg & d_bg) >= 2 or len(sum_units & d_u) >= 2)
            for d_bg, d_u in dist_profiles
        )
        if joint_ok:
            return None

    clean_u = str(user_text or "").strip()
    norm_u = _norm_alnum_text(clean_u)
    # 1. Pure symbol / emoji affirmation (e.g. "👍", "👌！") has zero alnum selection signal
    if not norm_u:
        return f"请确认希望采用哪一种方案：{opt_summary}？"

    # 2. Explicit ordinal digit / circled numeral in user turn selects unambiguously
    if any(ch.isdigit() or ch in _CIRCLED_MAP for ch in clean_u):
        return None

    # 3. Language-agnostic provenance check across all multi-option action proposals:
    # Does the user's message uniquely discriminate one option lexically?
    u_bg = _bigrams(norm_u)
    u_units = _semantic_units(clean_u)
    opt_profiles: list[tuple[int, set[str], set[str]]] = []
    for op in opts:
        lbl = str(op.get("label") or "")
        op_bg = _bigrams(_norm_alnum_text(lbl))
        op_units = _semantic_units(lbl)
        u_score = len(u_bg & op_bg) + 2 * len(u_units & op_units)
        opt_profiles.append((u_score, op_bg, op_units))

    sorted_scores = sorted((sc for sc, _, _ in opt_profiles), reverse=True)
    if sorted_scores[0] > 0 and (len(sorted_scores) == 1 or sorted_scores[0] > sorted_scores[1]):
        return None

    # User's message does NOT uniquely discriminate among the options (e.g. bare endorsement in any language).
    if any(bool(op.get("destructive")) for op in opts) or len(norm_u) <= 10:
        return f"上轮包含多个互斥方案（{opt_summary}），请明确指定采用哪一项？"

    # Check if the model blindly copied an option into `draft_summary` without grounding in `user_text`
    if draft_summary:
        sum_bg = _bigrams(_norm_alnum_text(draft_summary))
        sum_units = _semantic_units(draft_summary)
        is_heur = latest_off.get("offer_source") == "heuristic"
        bg_thresh = 4 if is_heur else 2
        unit_thresh = 3 if is_heur else 2
        for d_bg, d_u in dist_profiles:
            if len((sum_bg & d_bg) - u_bg) >= bg_thresh or len((sum_units & d_u) - u_units) >= unit_thresh:
                return f"上轮包含多个互斥方案（{opt_summary}），请明确指定采用哪一项？"
    return None


def reduce_turn_state(
    db,
    *,
    thread_id: str,
    scope,
    user_msg_id: str,
    asst_msg_id: str,
    user_text: str,
    reply_text: str,
    intent: str,
    resolved_line: str,
    cards: Sequence[dict[str, Any]],
    current_attachments: Sequence[dict[str, Any]],
    bound_attachment_ids: Sequence[str],
    topic_delta: dict[str, Any] | None = None,
    offer_options: list[Any] | None = None,
    reply_lang: str | None = None,
    draft_summary: str = "",
    draft_constraints: Sequence[str] = (),
    draft_only: bool = False,
    is_private: bool = False,
    consumed_offer_origin: str = "",
    offer_cancelled: bool = False,
    is_tool_loop: bool = False,
    now_ts: int | None = None,
) -> None:
    """Deterministically advance L2 `secretary_working_state` and L3 `secretary_topic_summaries` (`0ms`, 0 LLM calls)."""
    if not thread_id or is_private:
        return
    stamp = int(now_ts or now())
    rev, state = load_working_state(db, thread_id)
    next_rev = rev + 1
    topics: dict[str, dict[str, Any]] = dict(state.get("topics") or {})
    offers: dict[str, dict[str, Any]] = dict(state.get("open_offers") or {})
    shelf: dict[str, dict[str, Any]] = dict(state.get("artifact_shelf") or {})
    active_ids: list[str] = [t for t in (state.get("active_topic_ids") or []) if t in topics]

    td = topic_delta if isinstance(topic_delta, dict) else {}
    t_op = str(td.get("op") or "").strip().lower()
    req_tid = str(td.get("topic_id") or "").strip()
    eff_line = str(resolved_line or (getattr(scope, "locked", "") if scope else "") or "").strip()
    eff_binding = scope.binding(eff_line) if (scope and eff_line and eff_line in scope.projects) else ""
    cur_scope_owner = str(getattr(scope, "owner", "") or "") if scope else ""
    cur_scope_locked = str(getattr(scope, "locked", "") or "") if scope else ""

    if isinstance(reply_lang, str) and reply_lang.strip():
        state["reply_language_pref"] = reply_lang.strip()[:24]

    # 1. Register current-turn uploaded attachments onto ArtifactShelf
    consumed_set = {str(x) for x in (bound_attachment_ids or ()) if x}
    card_id = ""
    for c in (cards or ()):
        if isinstance(c, dict) and not c.get("passive") and c.get("kind") in ("task", "candidate") and c.get("id"):
            card_id = str(c["id"])
            break

    for att in (current_attachments or ()):
        aid = str(att.get("id") or "")
        if not aid:
            continue
        shelf[aid] = {
            "attachment_id": aid,
            "kind": str(att.get("kind") or "file"),
            "source_msg_id": user_msg_id,
            "upload_line": str(att.get("source_line") or att.get("line") or "personal"),
            "inferred_line": eff_line if eff_line not in ("", "personal") else "",
            "line_binding": eff_binding if eff_line not in ("", "personal") else "",
            "scope_locked": cur_scope_locked,
            "scope_owner": cur_scope_owner,
            "consumed_by": card_id if (card_id and aid in consumed_set) else "",
            "created_at": stamp,
        }
    if card_id and consumed_set:
        for aid in consumed_set:
            if aid in shelf and isinstance(shelf[aid], dict):
                shelf[aid]["consumed_by"] = card_id
                if eff_line and eff_line != "personal" and not shelf[aid].get("inferred_line"):
                    shelf[aid]["inferred_line"] = eff_line
                    shelf[aid]["line_binding"] = eff_binding

    # 2. Resolve or create target TopicFrame
    target_tid = ""
    has_unscoped_choice_card = bool(
        not eff_line
        and any(isinstance(c, dict) and c.get("kind") in ("draft_project", "inspect_project") for c in (cards or ()))
    )
    if req_tid and req_tid in topics:
        target_tid = req_tid
    elif t_op != "new":
        # Prefer active topic matching eff_line (or empty line if unlocking/continuing)
        for tid in active_ids:
            tp = topics.get(tid) or {}
            if has_unscoped_choice_card:
                if not tp.get("line_id"):
                    target_tid = tid
                    break
            elif not eff_line or tp.get("line_id") in ("", eff_line):
                target_tid = tid
                break
        if not target_tid and eff_line:
            # Check paused topics matching eff_line
            matching_paused = [
                tp for tp in topics.values()
                if isinstance(tp, dict) and tp.get("focus_state") != "cancelled" and tp.get("line_id") == eff_line
            ]
            if matching_paused:
                best_p = max(matching_paused, key=lambda item: int(item.get("updated_at") or 0))
                target_tid = str(best_p["topic_id"])

    if t_op == "cancel" and target_tid in topics:
        topics[target_tid]["focus_state"] = "cancelled"
        topics[target_tid]["updated_at"] = stamp
        for off in offers.values():
            if isinstance(off, dict) and off.get("topic_id") == target_tid and off.get("status") == "pending":
                off["status"] = "declined"
        active_ids = [t for t in active_ids if t != target_tid]
    elif intent in ("workspace", "status"):
        # Quick workspace/status checks do NOT disturb existing active topics unless the user explicitly switches/starts a topic.
        if t_op in ("new", "switch") and eff_line:
            target_tid = f"tp_{uid()[:10]}"
            topics[target_tid] = {
                "topic_id": target_tid,
                "label": redact_sensitive_text(user_text)[:120],
                "focus_state": "active",
                "line_id": eff_line,
                "line_binding": eff_binding,
                "scope_owner": cur_scope_owner,
                "scope_locked": cur_scope_locked,
                "source_rev": next_rev,
                "committed_spec": {"goal": "", "constraints": [], "draft_only": False, "updated_by_msg": ""},
                "hypotheses": [],
                "evidence_msg_ids": [user_msg_id] if user_msg_id else [],
                "linked_task_id": "",
                "updated_at": stamp,
            }
            for other_id in active_ids:
                if other_id != target_tid and other_id in topics and topics[other_id].get("focus_state") == "active":
                    topics[other_id]["focus_state"] = "paused"
                    _upsert_deterministic_topic_summary(db, thread_id, topics[other_id], next_rev, stamp)
            active_ids = [target_tid]
    elif intent in ("execute", "goal", "select") or t_op in ("new", "switch", "continue", "compare", "hypothesis", "adopt_hypothesis") or eff_line or current_attachments:
        # Pure trivial greetings ("hi", "hello") with no line, no attachments, and intent=="chat" preserve existing focus untouched!
        is_substantive = bool(
            intent in ("execute", "goal", "select", "inspect", "followup")
            or t_op in ("new", "switch", "compare", "hypothesis", "adopt_hypothesis")
            or current_attachments
            or (eff_line and len(_norm_alnum_text(user_text)) >= 4)
        )
        if is_substantive:
            if t_op == "compare" and not req_tid:
                paused_cands = sorted(
                    (tp_c for tid_c, tp_c in topics.items() if tid_c not in active_ids and isinstance(tp_c, dict) and tp_c.get("focus_state") != "cancelled"),
                    key=lambda item: int(item.get("updated_at") or 0),
                    reverse=True,
                )
                if paused_cands:
                    target_tid = str(paused_cands[0]["topic_id"])
            if not target_tid or t_op == "new" or (
                t_op != "compare"
                and target_tid in topics
                and eff_line
                and topics[target_tid].get("line_id") not in ("", eff_line)
            ):
                target_tid = f"tp_{uid()[:10]}"
                topics[target_tid] = {
                    "topic_id": target_tid,
                    "label": redact_sensitive_text(draft_summary or user_text)[:120],
                    "focus_state": "active",
                    "line_id": eff_line,
                    "line_binding": eff_binding,
                    "source_rev": next_rev,
                    "committed_spec": {
                        "goal": "",
                        "constraints": [],
                        "draft_only": False,
                        "updated_by_msg": "",
                    },
                    "hypotheses": [],
                    "evidence_msg_ids": [],
                    "linked_task_id": "",
                    "updated_at": stamp,
                }

            tp = topics[target_tid]
            # Pause other previously active topics unless comparing
            if t_op != "compare":
                for other_id in active_ids:
                    if other_id != target_tid and other_id in topics and topics[other_id].get("focus_state") == "active":
                        topics[other_id]["focus_state"] = "paused"
                        _upsert_deterministic_topic_summary(db, thread_id, topics[other_id], next_rev, stamp)
                active_ids = [target_tid]
            elif target_tid not in active_ids:
                active_ids = [*active_ids[:2], target_tid]

            tp["focus_state"] = "active"
            tp["source_rev"] = next_rev
            tp["updated_at"] = stamp
            if cur_scope_owner:
                tp["scope_owner"] = cur_scope_owner
                tp["scope_locked"] = cur_scope_locked
            if eff_line:
                tp["line_id"] = eff_line
                tp["line_binding"] = eff_binding
            ev_list = list(tp.get("evidence_msg_ids") or [])
            if user_msg_id and user_msg_id not in ev_list:
                ev_list.append(user_msg_id)
            tp["evidence_msg_ids"] = ev_list[-12:]

            if t_op == "hypothesis" and intent in ("chat", "clarify", "inspect"):
                hyps = list(tp.get("hypotheses") or [])
                hyps.append({
                    "hyp_id": f"hyp_{uid()[:8]}",
                    "summary": redact_sensitive_text(user_text)[:140],
                    "source_msg": user_msg_id,
                    "status": "open",
                })
                tp["hypotheses"] = hyps[-5:]
            elif intent in ("execute", "goal") and (draft_summary or card_id):
                clean_goal = redact_sensitive_text(draft_summary or tp.get("label") or user_text)[:240]
                tp["label"] = clean_goal[:120]
                tp["committed_spec"] = {
                    "goal": clean_goal,
                    "constraints": [redact_sensitive_text(c)[:140] for c in (draft_constraints or ())[:8]],
                    "draft_only": bool(draft_only),
                    "updated_by_msg": user_msg_id,
                }
                tp["hypotheses"] = []
                if card_id:
                    tp["linked_task_id"] = card_id
                for off in offers.values():
                    if not isinstance(off, dict) or off.get("status") != "pending":
                        continue
                    if is_tool_loop and off.get("kind") in ("draft_project", "inspect_project"):
                        if consumed_offer_origin and (not off.get("origin_msg") or str(off.get("origin_msg")) == consumed_offer_origin):
                            off["status"] = "declined" if offer_cancelled else "accepted"
                        continue
                    if off.get("topic_id") in ("", target_tid):
                        off["status"] = "accepted"
                _upsert_deterministic_topic_summary(db, thread_id, tp, next_rev, stamp)

    # A single task offer is valid only for the immediate reply, even on a topic switch.
    for off in offers.values():
        if isinstance(off, dict) and off.get("kind") == "task_offer" and off.get("status") == "pending":
            off["status"] = "superseded"

    # 3. Register a new OpenOffer for the visible proposal or choice card.
    choice_card = next(
        (c for c in (cards or ()) if isinstance(c, dict) and c.get("kind") in ("draft_project", "inspect_project")),
        None,
    )
    if not choice_card:
        for off in offers.values():
            if (
                isinstance(off, dict)
                and off.get("kind") in ("draft_project", "inspect_project")
                and off.get("status") == "pending"
            ):
                if is_tool_loop:
                    if consumed_offer_origin and (not off.get("origin_msg") or str(off.get("origin_msg")) == consumed_offer_origin):
                        off["status"] = "declined" if offer_cancelled else "accepted"
                    else:
                        nxt_u = int(off.get("unanswered_turns") or 0) + 1
                        off["unanswered_turns"] = nxt_u
                        if nxt_u >= 10:
                            off["status"] = "expired"
                elif (
                    intent == "select"
                    or (eff_line and intent in ("execute", "goal", "inspect") and str(off.get("line_id") or "") in ("", eff_line))
                ):
                    off["status"] = "accepted"
                else:
                    off["status"] = "expired"
    if choice_card:
        choice_origin = str(choice_card.get("origin") or choice_card.get("source_message") or user_msg_id)
        is_carried_offer = "origin" in choice_card and any(
            isinstance(o, dict)
            and o.get("kind") == choice_card.get("kind")
            and o.get("status") == "pending"
            and (not o.get("origin_msg") or str(o.get("origin_msg")) == choice_origin)
            for o in offers.values()
        )
        if is_carried_offer:
            for o in offers.values():
                if (
                    isinstance(o, dict)
                    and o.get("kind") == choice_card.get("kind")
                    and o.get("status") == "pending"
                    and (not o.get("origin_msg") or str(o.get("origin_msg")) == choice_origin)
                ):
                    if choice_card.get("reconfirm_prompted"):
                        o["unanswered_turns"] = min(int(o.get("unanswered_turns") or 0), 9)
                    else:
                        o["unanswered_turns"] = int(o.get("unanswered_turns") or 0) + 1
                        if o["unanswered_turns"] >= 10:
                            o["status"] = "expired"
        else:
            for off in offers.values():
                if isinstance(off, dict) and off.get("kind") in ("draft_project", "inspect_project") and off.get("status") == "pending":
                    off["status"] = "superseded"
            all_choices = [p for p in (choice_card.get("choices") or ()) if isinstance(p, dict) and p.get("id")]
            raw_vis = choice_card.get("presented", all_choices)
            vis = [p for p in (raw_vis if isinstance(raw_vis, list) else []) if isinstance(p, dict) and p.get("id")]
            vis_ids = {str(p["id"]) for p in vis}
            ordered_opts = [*vis, *[p for p in all_choices if str(p["id"]) not in vis_ids]]
            if ordered_opts:
                oid = f"off_{uid()[:10]}"
                offers[oid] = {
                    "offer_id": oid,
                    "topic_id": target_tid,
                    "kind": str(choice_card["kind"]),
                    "origin_msg": choice_origin,
                    "unanswered_turns": 0,
                    "line_id": eff_line,
                    "line_binding": eff_binding,
                    "scope_owner": cur_scope_owner,
                    "scope_locked": cur_scope_locked,
                    "presented_in_msg": asst_msg_id,
                    "presented_count": len(vis),
                    "choice_ids": [str(p["id"]) for p in all_choices[:32]],
                    "bindings": {
                        str(k): str(v)
                        for k, v in (choice_card.get("bindings") or {}).items()
                        if k and isinstance(v, str)
                    },
                    "question": redact_sensitive_text(reply_text)[:160],
                    "options": [
                        {"idx": i + 1, "option_id": str(p.get("id") or f"p_{i+1}"), "label": str(p.get("name") or ""), "destructive": False}
                        for i, p in enumerate(ordered_opts[:24])
                    ],
                    "status": "pending",
                    "created_at": stamp,
                }
    elif intent in ("chat", "clarify"):
        parsed_opts: list[dict[str, Any]] = []
        raw_opts = offer_options if isinstance(offer_options, list) else (td.get("offer_options") if isinstance(td.get("offer_options"), list) else None)
        offer_source = "model" if (isinstance(raw_opts, list) and len(raw_opts) >= 2) else ""
        if isinstance(raw_opts, list) and len(raw_opts) >= 2:
            for i, item in enumerate(raw_opts[:6]):
                if isinstance(item, dict):
                    lbl = str(item.get("label") or item.get("title") or "").strip()
                    destr = bool(item.get("destructive"))
                else:
                    lbl = str(item or "").strip()
                    destr = False
                if lbl:
                    parsed_opts.append({
                        "idx": i + 1,
                        "option_id": f"opt_{i + 1}",
                        "label": redact_sensitive_text(lbl)[:140],
                        "destructive": destr,
                    })
        quote = td.get("task_offer")
        # An explicit empty list suppresses inference on ordinary explanations.
        # A proposed action must still be checked for conflicting visible choices.
        if raw_opts is None or (not raw_opts and quote):
            parsed_opts = extract_structured_options_from_reply(reply_text, intent=intent)
            if len(parsed_opts) >= 2:
                offer_source = "heuristic"
        if (intent == "chat" and not cards and not raw_opts and len(parsed_opts) < 2
                and t_op not in ("hypothesis", "cancel", "compare")
                and eff_binding and eff_line != "personal" and cur_scope_owner
                and isinstance(quote, str) and 0 < len(quote.strip()) <= 400 and quote.strip() in reply_text
                and redact_sensitive_text(quote.strip()) == quote.strip()):
            oid = f"off_{uid()[:10]}"
            offers[oid] = {
                "offer_id": oid, "topic_id": target_tid, "kind": "task_offer",
                "line_id": eff_line, "line_binding": eff_binding, "scope_owner": cur_scope_owner,
                "presented_in_msg": asst_msg_id, "question": quote.strip(),
                "status": "pending", "created_at": stamp,
            }
        if len(parsed_opts) >= 2:
            # Supersede older action_proposal offers on the same topic
            for off in offers.values():
                if isinstance(off, dict) and off.get("topic_id") == target_tid and off.get("kind") == "action_proposal" and off.get("status") == "pending":
                    off["status"] = "superseded"
            oid = f"off_{uid()[:10]}"
            offers[oid] = {
                "offer_id": oid,
                "topic_id": target_tid,
                "kind": "action_proposal",
                "offer_source": offer_source or "model",
                "line_id": eff_line,
                "line_binding": eff_binding,
                "scope_owner": cur_scope_owner,
                "scope_locked": cur_scope_locked,
                "presented_in_msg": asst_msg_id,
                "question": redact_sensitive_text(reply_text[-180:])[:180],
                "options": parsed_opts,
                "status": "pending",
                "created_at": stamp,
            }

    # Bound state dictionary sizes cleanly
    if len(topics) > 16:
        keep_tids = set(active_ids) | {
            k for k, _ in sorted(topics.items(), key=lambda kv: int(kv[1].get("updated_at") or 0), reverse=True)[:14]
        }
        topics = {k: v for k, v in topics.items() if k in keep_tids}
    if len(offers) > 16:
        keep_oids = {
            k for k, _ in sorted(offers.items(), key=lambda kv: int(kv[1].get("created_at") or 0), reverse=True)[:12]
        }
        offers = {k: v for k, v in offers.items() if k in keep_oids}
    if len(shelf) > 20:
        keep_aids = {
            k for k, _ in sorted(shelf.items(), key=lambda kv: int(kv[1].get("created_at") or 0), reverse=True)[:16]
        }
        shelf = {k: v for k, v in shelf.items() if k in keep_aids}

    state.update(
        revision=next_rev,
        last_applied_msg_id=user_msg_id,
        active_topic_ids=active_ids[:3],
        topics=topics,
        open_offers=offers,
        artifact_shelf=shelf,
    )
    bot_id = str(getattr(scope, "bot", "") or "") if scope else ""
    db.execute(
        """INSERT INTO secretary_working_state(thread_id, bot, revision, state_json, updated_at)
           VALUES(?,?,?,?,?)
           ON CONFLICT(thread_id) DO UPDATE SET
             bot=excluded.bot,
             revision=excluded.revision,
             state_json=excluded.state_json,
             updated_at=excluded.updated_at""",
        (thread_id, bot_id, next_rev, pack(state), stamp),
    )


def settle_foreign_draft_working_state(
    db,
    *,
    thread_id: str,
    scope,
    cards: Sequence[dict[str, Any]],
    resolved_line: str,
    bound_attachment_ids: Sequence[str],
    consumed_offer_origin: str = "",
    offer_cancelled: bool = False,
    is_tool_loop: bool = False,
    now_ts: int | None = None,
) -> None:
    """Mark consumed shelf attachments and accepted/declined offers without writing foreign text into TopicFrame."""
    if not thread_id:
        return
    card_id = ""
    for c in (cards or ()):
        if isinstance(c, dict) and not c.get("passive") and c.get("kind") in ("task", "candidate") and c.get("id"):
            card_id = str(c["id"])
            break
    if not card_id and not consumed_offer_origin:
        return
    rev, state = load_working_state(db, thread_id)
    if not rev:
        return
    shelf: dict[str, dict[str, Any]] = dict(state.get("artifact_shelf") or {})
    offers: dict[str, dict[str, Any]] = dict(state.get("open_offers") or {})
    eff_line = str(resolved_line or (getattr(scope, "locked", "") if scope else "") or "").strip()
    eff_binding = scope.binding(eff_line) if (scope and eff_line and eff_line in scope.projects) else ""
    changed = False
    if card_id:
        for aid in (bound_attachment_ids or ()):
            clean_aid = str(aid or "")
            if clean_aid and clean_aid in shelf and isinstance(shelf[clean_aid], dict):
                if shelf[clean_aid].get("consumed_by") != card_id:
                    shelf[clean_aid]["consumed_by"] = card_id
                    changed = True
                if eff_line and eff_line != "personal" and not shelf[clean_aid].get("inferred_line"):
                    shelf[clean_aid]["inferred_line"] = eff_line
                    shelf[clean_aid]["line_binding"] = eff_binding
                    changed = True
    for off in offers.values():
        if (
            isinstance(off, dict)
            and off.get("kind") in ("draft_project", "inspect_project")
            and off.get("status") == "pending"
        ):
            if is_tool_loop:
                if consumed_offer_origin and (not off.get("origin_msg") or str(off.get("origin_msg")) == consumed_offer_origin):
                    off["status"] = "declined" if offer_cancelled else "accepted"
                    changed = True
            elif str(off.get("line_id") or "") in ("", eff_line):
                off["status"] = "accepted"
                changed = True
    if not changed:
        return
    stamp = int(now_ts or now())
    next_rev = rev + 1
    state.update(revision=next_rev, open_offers=offers, artifact_shelf=shelf)
    bot_id = str(getattr(scope, "bot", "") or "") if scope else ""
    db.execute(
        """INSERT INTO secretary_working_state(thread_id, bot, revision, state_json, updated_at)
           VALUES(?,?,?,?,?)
           ON CONFLICT(thread_id) DO UPDATE SET
             bot=excluded.bot,
             revision=excluded.revision,
             state_json=excluded.state_json,
             updated_at=excluded.updated_at""",
        (thread_id, bot_id, next_rev, pack(state), stamp),
    )


def _upsert_deterministic_topic_summary(
    db,
    thread_id: str,
    topic: dict[str, Any],
    state_rev: int,
    stamp: int,
) -> None:
    tid = str(topic.get("topic_id") or "").strip()
    if not thread_id or not tid:
        return
    spec = topic.get("committed_spec") or {}
    goal = redact_sensitive_text(spec.get("goal") or topic.get("label") or "").strip()[:240]
    if not goal:
        return
    constraints = [redact_sensitive_text(c)[:140] for c in (spec.get("constraints") or [])[:8]]
    ev_ids = list(dict.fromkeys(str(mid) for mid in (topic.get("evidence_msg_ids") or []) if mid))[-12:]
    sid = f"tsum_{hashlib.sha256((thread_id + ':' + tid).encode('utf-8')).hexdigest()[:14]}"
    db.execute(
        """INSERT INTO secretary_topic_summaries(
             id, thread_id, topic_id, line_id, line_binding, source_state_rev,
             confirmed_goal, constraints_json, rejected_items_json, open_questions_json,
             evidence_msg_ids_json, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(thread_id, topic_id) DO UPDATE SET
             line_id=excluded.line_id,
             line_binding=excluded.line_binding,
             source_state_rev=excluded.source_state_rev,
             confirmed_goal=excluded.confirmed_goal,
             constraints_json=excluded.constraints_json,
             evidence_msg_ids_json=excluded.evidence_msg_ids_json,
             updated_at=excluded.updated_at""",
        (
            sid,
            thread_id,
            tid,
            str(topic.get("line_id") or ""),
            str(topic.get("line_binding") or ""),
            int(state_rev),
            goal,
            pack(constraints),
            "[]",
            "[]",
            pack(ev_ids),
            int(stamp),
        ),
    )
