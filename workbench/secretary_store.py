"""Veeco Secretary (Veeco Bot v4) — Additive SQLite Storage & Data Access Layer.

Strict compliance with:
- VEECO-COLLAB-003: Additive CREATE TABLE IF NOT EXISTS only (zero breaking changes).
- VEECO-PROD-001: Optimistic revision locking on mutations; explicit approval gates.
- VEECO-PROD-002: Explicit `line` organization isolation on every table.
"""
from __future__ import annotations

import json
from typing import Any

from .store import Problem, now, pack, rows, uid


def maybe_one(db, sql: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
    r = db.execute(sql, params).fetchone()
    return dict(r) if r is not None else None

SCHEMA = """
CREATE TABLE IF NOT EXISTS bot_matters(
  id TEXT PRIMARY KEY,
  line TEXT NOT NULL DEFAULT '',
  bucket TEXT NOT NULL DEFAULT 'todo',
  sub_bucket TEXT NOT NULL DEFAULT 'decision',
  title TEXT NOT NULL DEFAULT '',
  one_line_meta TEXT NOT NULL DEFAULT '',
  digest_md TEXT NOT NULL DEFAULT '',
  evidence_json TEXT NOT NULL DEFAULT '[]',
  actions_json TEXT NOT NULL DEFAULT '[]',
  thread_id TEXT NOT NULL DEFAULT '',
  graph_root_id TEXT NOT NULL DEFAULT '',
  source_count INTEGER NOT NULL DEFAULT 1,
  source_fingerprint TEXT NOT NULL DEFAULT '',
  priority_score INTEGER NOT NULL DEFAULT 50,
  due_at INTEGER NOT NULL DEFAULT 0,
  sla_timeout_at INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_matters_scope
  ON bot_matters(line, bucket, sub_bucket, priority_score DESC, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_bot_matters_fp
  ON bot_matters(line, source_fingerprint);

CREATE TABLE IF NOT EXISTS bot_matter_links(
  id TEXT PRIMARY KEY,
  matter_id TEXT NOT NULL REFERENCES bot_matters(id) ON DELETE CASCADE,
  source_kind TEXT NOT NULL,
  source_id TEXT NOT NULL,
  role TEXT NOT NULL DEFAULT 'primary',
  created_at INTEGER NOT NULL DEFAULT 0,
  UNIQUE(source_kind, source_id)
);
CREATE INDEX IF NOT EXISTS idx_bot_matter_links_matter
  ON bot_matter_links(matter_id);

CREATE TABLE IF NOT EXISTS bot_task_nodes(
  id TEXT PRIMARY KEY,
  matter_id TEXT NOT NULL REFERENCES bot_matters(id) ON DELETE CASCADE,
  line TEXT NOT NULL DEFAULT '',
  parent_node_id TEXT NOT NULL DEFAULT '',
  stage_idx INTEGER NOT NULL DEFAULT 0,
  stage_label TEXT NOT NULL DEFAULT '',
  slug TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'waiting',
  runner TEXT NOT NULL DEFAULT '',
  progress_text TEXT NOT NULL DEFAULT '',
  error_summary TEXT NOT NULL DEFAULT '',
  unblock_actions_json TEXT NOT NULL DEFAULT '[]',
  linked_task_id TEXT NOT NULL DEFAULT '',
  linked_thread_id TEXT NOT NULL DEFAULT '',
  sort_order INTEGER NOT NULL DEFAULT 0,
  started_at INTEGER NOT NULL DEFAULT 0,
  finished_at INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_task_nodes_matter_stage
  ON bot_task_nodes(matter_id, stage_idx, sort_order);
CREATE INDEX IF NOT EXISTS idx_bot_task_nodes_linked_task
  ON bot_task_nodes(linked_task_id);

CREATE TABLE IF NOT EXISTS bot_task_edges(
  id TEXT PRIMARY KEY,
  matter_id TEXT NOT NULL REFERENCES bot_matters(id) ON DELETE CASCADE,
  src_node_id TEXT NOT NULL,
  dst_node_id TEXT NOT NULL,
  edge_kind TEXT NOT NULL DEFAULT 'depends_on',
  UNIQUE(matter_id, src_node_id, dst_node_id)
);
CREATE INDEX IF NOT EXISTS idx_bot_task_edges_matter
  ON bot_task_edges(matter_id);

CREATE TABLE IF NOT EXISTS bot_cooldown_queue(
  id TEXT PRIMARY KEY,
  matter_id TEXT NOT NULL DEFAULT '',
  line TEXT NOT NULL DEFAULT '',
  proposal_id TEXT NOT NULL DEFAULT '',
  action_kind TEXT NOT NULL DEFAULT 'feishu_reply',
  target_ref TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '',
  payload_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  execute_at INTEGER NOT NULL DEFAULT 0,
  cancelled_reason TEXT NOT NULL DEFAULT '',
  revision INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_cooldown_status_exec
  ON bot_cooldown_queue(status, execute_at);

CREATE TABLE IF NOT EXISTS bot_habits(
  id TEXT PRIMARY KEY,
  line TEXT NOT NULL DEFAULT '',
  bot_id TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'filter',
  title TEXT NOT NULL DEFAULT '',
  match_json TEXT NOT NULL DEFAULT '{}',
  instruction_text TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL DEFAULT 'user_explicit',
  hit_count INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_habits_kind_enabled
  ON bot_habits(kind, enabled, line);

CREATE TABLE IF NOT EXISTS bot_upgrade_proposals(
  id TEXT PRIMARY KEY,
  line TEXT NOT NULL DEFAULT '',
  action_kind TEXT NOT NULL DEFAULT 'feishu_reply',
  title TEXT NOT NULL DEFAULT '',
  scope_desc TEXT NOT NULL DEFAULT '',
  match_json TEXT NOT NULL DEFAULT '{}',
  evidence_stats_json TEXT NOT NULL DEFAULT '{}',
  status TEXT NOT NULL DEFAULT 'pending',
  approved_at INTEGER NOT NULL DEFAULT 0,
  revision INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_upgrade_proposals_status
  ON bot_upgrade_proposals(status, line);

CREATE TABLE IF NOT EXISTS bot_habit_revisions(
  id TEXT PRIMARY KEY,
  habit_id TEXT NOT NULL DEFAULT '',
  target_kind TEXT NOT NULL DEFAULT 'habit',
  line TEXT NOT NULL DEFAULT '',
  bot_id TEXT NOT NULL DEFAULT '',
  op TEXT NOT NULL DEFAULT 'edit',
  source_origin TEXT NOT NULL DEFAULT 'user_explicit',
  before_json TEXT NOT NULL DEFAULT '{}',
  after_json TEXT NOT NULL DEFAULT '{}',
  reason TEXT NOT NULL DEFAULT '',
  lesson_text TEXT NOT NULL DEFAULT '',
  prevent_pattern TEXT NOT NULL DEFAULT '',
  lesson_enabled INTEGER NOT NULL DEFAULT 1,
  created_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_bot_habit_revisions_habit
  ON bot_habit_revisions(habit_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_bot_habit_revisions_line
  ON bot_habit_revisions(line, lesson_enabled, created_at DESC);
"""


def ensure_schema_columns(db) -> None:
    """Backward-compatible additive columns for per-Bot habit scoping (VEECO-COLLAB-003)."""
    hab_cols = {r[1] for r in db.execute("PRAGMA table_info(bot_habits)").fetchall()}
    if hab_cols and "bot_id" not in hab_cols:
        db.execute("ALTER TABLE bot_habits ADD COLUMN bot_id TEXT NOT NULL DEFAULT ''")
    rev_cols = {r[1] for r in db.execute("PRAGMA table_info(bot_habit_revisions)").fetchall()}
    if rev_cols and "bot_id" not in rev_cols:
        db.execute("ALTER TABLE bot_habit_revisions ADD COLUMN bot_id TEXT NOT NULL DEFAULT ''")
    if hab_cols:
        db.execute("CREATE INDEX IF NOT EXISTS idx_bot_habits_bot_scope ON bot_habits(bot_id, kind, enabled, line)")

VALID_BUCKETS = frozenset({"todo", "tracking", "info", "archived"})
VALID_SUB_BUCKETS = frozenset({
    "urgent", "decision", "verify", "recent_done",
    "blocked", "running", "followup", "waiting_ext",
    "digest", "muted", "archived",
})
VALID_NODE_STATUSES = frozenset({"done", "running", "blocked", "waiting", "paused", "failed"})
VALID_EDGE_KINDS = frozenset({"depends_on", "triggers", "blocks", "context_ref"})
VALID_HABIT_KINDS = frozenset({"filter", "tone", "routing"})
VALID_HABIT_ORIGINS = frozenset({"auto_learned", "user_explicit", "rescue_feedback", "user_corrected"})
VALID_REVISION_OPS = frozenset({"create", "edit", "correct", "toggle", "revoke", "restore", "proposal_ignore", "proposal_revoke"})
VALID_PROPOSAL_STATUSES = frozenset({"pending", "approved", "ignored", "paused", "revoked"})
VALID_COOLDOWN_STATUSES = frozenset({"pending", "paused", "executing", "cancelled", "executed", "failed"})


def json_loads(raw: Any, fallback: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not raw:
        return fallback
    try:
        parsed = json.loads(raw)
        if type(parsed) is type(fallback):
            return parsed
        return parsed if parsed is not None else fallback
    except Exception:
        return fallback


def hydrate_matter(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["evidence"] = json_loads(out.pop("evidence_json", "[]"), [])
    out["actions"] = json_loads(out.pop("actions_json", "[]"), [])
    out["source_count"] = int(out.get("source_count") or 1)
    out["priority_score"] = int(out.get("priority_score") or 50)
    out["due_at"] = int(out.get("due_at") or 0)
    out["sla_timeout_at"] = int(out.get("sla_timeout_at") or 0)
    out["revision"] = int(out.get("revision") or 1)
    out["created_at"] = int(out.get("created_at") or 0)
    out["updated_at"] = int(out.get("updated_at") or 0)
    return out


def hydrate_node(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["unblock_actions"] = json_loads(out.pop("unblock_actions_json", "[]"), [])
    out["stage_idx"] = int(out.get("stage_idx") or 0)
    out["sort_order"] = int(out.get("sort_order") or 0)
    out["started_at"] = int(out.get("started_at") or 0)
    out["finished_at"] = int(out.get("finished_at") or 0)
    out["updated_at"] = int(out.get("updated_at") or 0)
    return out


def hydrate_cooldown(row: dict[str, Any] | None, *, current_ts: int | None = None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["payload"] = json_loads(out.pop("payload_json", "{}"), {})
    out["execute_at"] = int(out.get("execute_at") or 0)
    out["revision"] = int(out.get("revision") or 1)
    out["created_at"] = int(out.get("created_at") or 0)
    out["updated_at"] = int(out.get("updated_at") or 0)
    ts = now() if current_ts is None else current_ts
    out["remaining_seconds"] = max(0, out["execute_at"] - ts) if out["status"] == "pending" else 0
    return out


def hydrate_habit(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["bot_id"] = str(out.get("bot_id") or "")
    out["match"] = json_loads(out.pop("match_json", "{}"), {})
    out["hit_count"] = int(out.get("hit_count") or 0)
    out["enabled"] = bool(out.get("enabled"))
    out["created_at"] = int(out.get("created_at") or 0)
    out["updated_at"] = int(out.get("updated_at") or 0)
    return out


def hydrate_habit_revision(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["bot_id"] = str(out.get("bot_id") or "")
    out["before"] = json_loads(out.pop("before_json", "{}"), {})
    out["after"] = json_loads(out.pop("after_json", "{}"), {})
    out["lesson_enabled"] = bool(out.get("lesson_enabled"))
    out["created_at"] = int(out.get("created_at") or 0)
    return out


def hydrate_proposal(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if not row:
        return None
    out = dict(row)
    out["match"] = json_loads(out.pop("match_json", "{}"), {})
    out["evidence_stats"] = json_loads(out.pop("evidence_stats_json", "{}"), {})
    out["approved_at"] = int(out.get("approved_at") or 0)
    out["revision"] = int(out.get("revision") or 1)
    out["created_at"] = int(out.get("created_at") or 0)
    out["updated_at"] = int(out.get("updated_at") or 0)
    return out


# ── Matters & Links ──────────────────────────────────────────────────────────

def get_matter(db, matter_id: str) -> dict[str, Any] | None:
    row = maybe_one(db, "SELECT * FROM bot_matters WHERE id=?", (str(matter_id or "").strip(),))
    return hydrate_matter(row)


def find_matter_by_link(db, source_kind: str, source_id: str) -> dict[str, Any] | None:
    row = maybe_one(
        db,
        """SELECT m.* FROM bot_matters m
           JOIN bot_matter_links l ON l.matter_id = m.id
           WHERE l.source_kind=? AND l.source_id=?""",
        (str(source_kind or "").strip(), str(source_id or "").strip()),
    )
    return hydrate_matter(row)


def find_matter_by_fingerprint(db, line: str, fingerprint: str) -> dict[str, Any] | None:
    fp = str(fingerprint or "").strip()
    if not fp:
        return None
    row = maybe_one(
        db,
        """SELECT * FROM bot_matters
           WHERE line=? AND source_fingerprint=? AND bucket != 'archived'
           ORDER BY updated_at DESC LIMIT 1""",
        (str(line or "").strip(), fp),
    )
    return hydrate_matter(row)


def upsert_matter(
    db,
    *,
    matter_id: str = "",
    line: str = "",
    bucket: str = "todo",
    sub_bucket: str = "decision",
    title: str = "",
    one_line_meta: str = "",
    digest_md: str = "",
    evidence: list[dict[str, Any]] | None = None,
    actions: list[dict[str, Any]] | None = None,
    thread_id: str = "",
    graph_root_id: str = "",
    source_count: int = 1,
    source_fingerprint: str = "",
    priority_score: int = 50,
    due_at: int = 0,
    sla_timeout_at: int = 0,
    updated_at: int | None = None,
    preserve_manual_bucket: bool = False,
) -> dict[str, Any]:
    clean_bucket = bucket if bucket in VALID_BUCKETS else "todo"
    clean_sub = sub_bucket if sub_bucket in VALID_SUB_BUCKETS else "decision"
    stamp = now() if updated_at is None else int(updated_at)
    mid = str(matter_id or "").strip()
    existing = maybe_one(db, "SELECT * FROM bot_matters WHERE id=?", (mid,)) if mid else None
    if existing:
        is_manual_snooze = existing["bucket"] == "info" and str(existing["one_line_meta"] or "") == "已挂起"
        keep_manual = preserve_manual_bucket and (existing["bucket"] == "archived" or is_manual_snooze)
        next_bucket = str(existing["bucket"]) if keep_manual else clean_bucket
        next_sub = str(existing["sub_bucket"]) if keep_manual else clean_sub
        next_thread = str(thread_id or existing["thread_id"] or "")
        next_root = str(graph_root_id or existing["graph_root_id"] or "")
        ev_json = pack(evidence) if evidence is not None else str(existing["evidence_json"] or "[]")
        act_json = pack(actions) if actions is not None else str(existing["actions_json"] or "[]")
        next_title = str(title or existing["title"] or "")
        next_meta = "已挂起" if is_manual_snooze and keep_manual else str(one_line_meta if one_line_meta != "" else existing["one_line_meta"] or "")
        next_digest = str(digest_md if digest_md != "" else existing["digest_md"] or "")
        next_fp = str(source_fingerprint or existing["source_fingerprint"] or "")
        db.execute(
            """UPDATE bot_matters
               SET line=?, bucket=?, sub_bucket=?, title=?, one_line_meta=?, digest_md=?,
                   evidence_json=?, actions_json=?, thread_id=?, graph_root_id=?,
                   source_count=?, source_fingerprint=?, priority_score=?,
                   due_at=?, sla_timeout_at=?, updated_at=?
               WHERE id=?""",
            (
                str(line if line is not None else existing["line"]),
                next_bucket,
                next_sub,
                next_title,
                next_meta,
                next_digest,
                ev_json,
                act_json,
                next_thread,
                next_root,
                max(1, int(source_count or 1)),
                next_fp,
                int(priority_score),
                int(due_at or 0),
                int(sla_timeout_at or 0),
                max(stamp, int(existing["updated_at"] or 0)),
                mid,
            ),
        )
        return get_matter(db, mid)  # type: ignore[return-value]

    mid = mid or f"mat_{uid()[:12]}"
    db.execute(
        """INSERT INTO bot_matters(
             id, line, bucket, sub_bucket, title, one_line_meta, digest_md,
             evidence_json, actions_json, thread_id, graph_root_id,
             source_count, source_fingerprint, priority_score,
             due_at, sla_timeout_at, revision, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
        (
            mid,
            str(line or "").strip(),
            clean_bucket,
            clean_sub,
            str(title or "未命名事项"),
            str(one_line_meta or ""),
            str(digest_md or ""),
            pack(evidence or []),
            pack(actions or []),
            str(thread_id or ""),
            str(graph_root_id or ""),
            max(1, int(source_count or 1)),
            str(source_fingerprint or ""),
            int(priority_score),
            int(due_at or 0),
            int(sla_timeout_at or 0),
            stamp,
            stamp,
        ),
    )
    return get_matter(db, mid)  # type: ignore[return-value]


def link_source_to_matter(
    db,
    matter_id: str,
    source_kind: str,
    source_id: str,
    *,
    role: str = "primary",
) -> None:
    sk = str(source_kind or "").strip()
    sid = str(source_id or "").strip()
    if not matter_id or not sk or not sid:
        return
    db.execute(
        """INSERT OR IGNORE INTO bot_matter_links(id, matter_id, source_kind, source_id, role, created_at)
           VALUES(?,?,?,?,?,?)""",
        (f"ml_{uid()[:12]}", matter_id, sk, sid, str(role or "primary"), now()),
    )


def list_matter_links(
    db,
    matter_id: str,
    *,
    exclude_kinds: tuple[str, ...] | None = None,
    limit_feishu: int | None = None,
) -> list[dict[str, Any]]:
    mid = str(matter_id or "").strip()
    if exclude_kinds:
        placeholders = ",".join("?" for _ in exclude_kinds)
        return rows(
            db,
            f"SELECT * FROM bot_matter_links WHERE matter_id=? AND source_kind NOT IN ({placeholders}) ORDER BY created_at ASC",
            (mid, *exclude_kinds),
        )
    if limit_feishu is not None and limit_feishu >= 0:
        non_feishu = rows(
            db,
            "SELECT * FROM bot_matter_links WHERE matter_id=? AND source_kind != 'feishu_item' ORDER BY created_at ASC",
            (mid,),
        )
        if limit_feishu == 0:
            return non_feishu
        feishu_tail = rows(
            db,
            "SELECT * FROM bot_matter_links WHERE matter_id=? AND source_kind = 'feishu_item' ORDER BY created_at DESC, id DESC LIMIT ?",
            (mid, int(limit_feishu)),
        )
        feishu_tail.reverse()
        return non_feishu + feishu_tail
    return rows(
        db,
        "SELECT * FROM bot_matter_links WHERE matter_id=? ORDER BY created_at ASC",
        (mid,),
    )


def count_matter_links(db, matter_id: str) -> int:
    row = maybe_one(
        db,
        "SELECT count(*) AS cnt FROM bot_matter_links WHERE matter_id=?",
        (str(matter_id or "").strip(),),
    )
    return int(row["cnt"] or 0) if row else 0


def bump_matter_state(
    db,
    matter_id: str,
    *,
    expected_revision: int | None = None,
    bucket: str | None = None,
    sub_bucket: str | None = None,
    title: str | None = None,
    one_line_meta: str | None = None,
    digest_md: str | None = None,
    actions: list[dict[str, Any]] | None = None,
    thread_id: str | None = None,
    priority_score: int | None = None,
) -> dict[str, Any]:
    cur = maybe_one(db, "SELECT * FROM bot_matters WHERE id=?", (str(matter_id or "").strip(),))
    if not cur:
        raise Problem("未找到对应事项", 404)
    cur_rev = int(cur["revision"] or 1)
    if expected_revision is not None and int(expected_revision) != cur_rev:
        raise Problem("事项状态已更新，请刷新后重试", 409)
    next_bucket = bucket if (bucket and bucket in VALID_BUCKETS) else str(cur["bucket"])
    next_sub = sub_bucket if (sub_bucket and sub_bucket in VALID_SUB_BUCKETS) else str(cur["sub_bucket"])
    next_title = str(title) if title is not None else str(cur["title"])
    next_meta = str(one_line_meta) if one_line_meta is not None else str(cur["one_line_meta"])
    next_digest = str(digest_md) if digest_md is not None else str(cur["digest_md"])
    next_actions = pack(actions) if actions is not None else str(cur["actions_json"])
    next_thread = str(thread_id) if thread_id is not None else str(cur["thread_id"])
    next_score = int(priority_score) if priority_score is not None else int(cur["priority_score"] or 50)
    res = db.execute(
        """UPDATE bot_matters
           SET bucket=?, sub_bucket=?, title=?, one_line_meta=?, digest_md=?,
               actions_json=?, thread_id=?, priority_score=?, revision=revision+1, updated_at=?
           WHERE id=? AND revision=?""",
        (
            next_bucket,
            next_sub,
            next_title,
            next_meta,
            next_digest,
            next_actions,
            next_thread,
            next_score,
            now(),
            matter_id,
            cur_rev,
        ),
    )
    if res.rowcount == 0:
        raise Problem("事项并发冲突，请刷新后重试", 409)
    return get_matter(db, matter_id)  # type: ignore[return-value]


def list_matters(
    db,
    *,
    line: str = "",
    bucket: str = "",
    sub_bucket: str = "",
    query: str = "",
    include_archived: bool = False,
    order_by_updated: bool = False,
    limit: int = 200,
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if line:
        where.append("line=?")
        params.append(str(line).strip())
    if bucket:
        where.append("bucket=?")
        params.append(str(bucket).strip())
    elif not include_archived:
        where.append("bucket != 'archived'")
    if sub_bucket:
        where.append("sub_bucket=?")
        params.append(str(sub_bucket).strip())
    if query:
        like = f"%{str(query).strip()}%"
        where.append("(title LIKE ? OR digest_md LIKE ? OR one_line_meta LIKE ?)")
        params.extend([like, like, like])
    sql = "SELECT * FROM bot_matters"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if order_by_updated:
        sql += " ORDER BY updated_at DESC, created_at DESC LIMIT ?"
    else:
        sql += " ORDER BY priority_score DESC, updated_at DESC LIMIT ?"
    params.append(max(1, min(int(limit or 200), 500)))
    return [hydrate_matter(r) for r in rows(db, sql, tuple(params))]  # type: ignore[misc]


# ── Habits & Revision / Experience Sedimentation ─────────────────────────────

def get_habit(db, habit_id: str) -> dict[str, Any] | None:
    return hydrate_habit(maybe_one(db, "SELECT * FROM bot_habits WHERE id=?", (str(habit_id or "").strip(),)))


def habit_snapshot(hab: dict[str, Any] | None) -> dict[str, Any]:
    if not hab:
        return {}
    return {
        "id": str(hab.get("id") or ""),
        "line": str(hab.get("line") or ""),
        "bot_id": str(hab.get("bot_id") or ""),
        "kind": str(hab.get("kind") or "filter"),
        "title": str(hab.get("title") or ""),
        "instruction_text": str(hab.get("instruction_text") or ""),
        "match": dict(hab.get("match") or {}) if isinstance(hab.get("match"), dict) else {},
        "origin": str(hab.get("origin") or "user_explicit"),
        "enabled": bool(hab.get("enabled", True)),
    }


def compute_prevent_pattern(hab: dict[str, Any] | None) -> str:
    """Compute a deterministic anti-recurrence key for a habit snapshot."""
    if not hab:
        return ""
    import hashlib as _hl
    kind = str(hab.get("kind") or "filter").strip().lower()
    h_line = str(hab.get("line") or "").strip().lower()
    m = hab.get("match") if isinstance(hab.get("match"), dict) else {}
    if kind == "filter":
        act = str(m.get("action") or "digest").strip().lower()
        kws = sorted({str(k).strip().lower() for k in (m.get("keywords") or []) if str(k).strip()})
        if kws:
            return f"filter:{h_line}:{act}:{','.join(kws[:8])}"
        src = str(m.get("source") or "").strip().lower()
        sk = str(m.get("sender_kind") or "").strip().lower()
        if src or sk:
            return f"filter:{h_line}:{act}:{src}:{sk}"
    if kind == "tone":
        trait = str(m.get("trait") or "").strip().lower()
        if trait:
            return f"tone:{h_line}:{trait}"
    title_norm = " ".join(str(hab.get("title") or hab.get("instruction_text") or "").strip().lower().split())
    if not title_norm:
        return ""
    h = _hl.sha256(title_norm.encode("utf-8")).hexdigest()[:12]
    return f"{kind}:{h_line}:{h}"


def synthesize_lesson_text(
    op: str,
    before: dict[str, Any],
    after: dict[str, Any],
    reason: str = "",
) -> str:
    """Distill a concise, prompt-injectable counter-example lesson from a revision."""
    clean_reason = " ".join(str(reason or "").split()).strip()[:120]
    b_title = str(before.get("title") or before.get("instruction_text") or "").strip()[:70]
    a_title = str(after.get("title") or after.get("instruction_text") or "").strip()[:70]
    suffix = f"（原因：{clean_reason}）" if clean_reason else ""

    if op == "correct":
        if b_title and a_title and b_title != a_title:
            return f"勿沿用旧总结「{b_title}」；应改为「{a_title}」{suffix}"[:200]
        if a_title and clean_reason:
            return f"已修正「{a_title}」{suffix}"[:200]
        if b_title:
            return f"已人工修正 Bot 总结「{b_title}」{suffix}"[:200]
    elif op == "revoke":
        if b_title:
            if clean_reason:
                return f"不要自动总结或应用「{b_title}」{suffix}"[:200]
            return f"用户已撤销「{b_title}」，避免再次总结同类规则"[:200]
    elif op == "edit":
        if b_title and a_title and b_title != a_title:
            return f"策略从「{b_title}」调整为「{a_title}」{suffix}"[:200]
        if clean_reason and a_title:
            return f"调整「{a_title}」{suffix}"[:200]
    elif op == "toggle":
        if not after.get("enabled", True) and b_title and clean_reason:
            return f"已停用「{b_title}」{suffix}"[:200]
    elif op in ("proposal_ignore", "proposal_revoke"):
        if b_title:
            verb = "撤销" if op == "proposal_revoke" else "拒绝"
            return f"用户已{verb}自动执行提案「{b_title}」，同类场景保持人工拍板{suffix}"[:200]
    return clean_reason[:200]


def record_habit_revision(
    db,
    *,
    habit_id: str,
    target_kind: str = "habit",
    line: str = "",
    bot_id: str = "",
    op: str = "edit",
    source_origin: str = "user_explicit",
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str = "",
    lesson_text: str | None = None,
    prevent_pattern: str = "",
    lesson_enabled: bool = True,
) -> dict[str, Any]:
    clean_op = op if op in VALID_REVISION_OPS else "edit"
    b_obj = dict(before or {})
    a_obj = dict(after or {})
    clean_reason = " ".join(str(reason or "").split()).strip()[:200]
    final_lesson = (
        " ".join(str(lesson_text).split()).strip()[:220]
        if lesson_text is not None
        else synthesize_lesson_text(clean_op, b_obj, a_obj, clean_reason)
    )
    rid = f"hrev_{uid()[:12]}"
    stamp = now()
    clean_bot_id = str(bot_id or a_obj.get("bot_id") or b_obj.get("bot_id") or "").strip()[:64]
    db.execute(
        """INSERT INTO bot_habit_revisions(
             id, habit_id, target_kind, line, bot_id, op, source_origin,
             before_json, after_json, reason, lesson_text,
             prevent_pattern, lesson_enabled, created_at
           ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            rid,
            str(habit_id or "").strip(),
            str(target_kind or "habit").strip(),
            str(line or "").strip()[:80],
            clean_bot_id,
            clean_op,
            str(source_origin or "user_explicit").strip()[:40],
            pack(b_obj),
            pack(a_obj),
            clean_reason,
            final_lesson,
            str(prevent_pattern or "").strip()[:240],
            1 if (lesson_enabled and (final_lesson or prevent_pattern)) else 0,
            stamp,
        ),
    )
    return hydrate_habit_revision(maybe_one(db, "SELECT * FROM bot_habit_revisions WHERE id=?", (rid,)))  # type: ignore[return-value]


def list_habit_revisions(db, habit_id: str, *, limit: int = 20) -> list[dict[str, Any]]:
    hid = str(habit_id or "").strip()
    if not hid:
        return []
    return [
        hydrate_habit_revision(r)
        for r in rows(
            db,
            "SELECT * FROM bot_habit_revisions WHERE habit_id=? ORDER BY created_at DESC LIMIT ?",
            (hid, max(1, min(int(limit or 20), 100))),
        )
    ]  # type: ignore[misc]


def list_habit_lessons(
    db,
    *,
    line: str = "",
    bot_id: str = "",
    include_global_bot: bool = True,
    enabled_only: bool = False,
    limit: int = 60,
    include_intent_scopes: bool = False,
) -> list[dict[str, Any]]:
    from . import intent_feedback
    where: list[str] = ["(lesson_text != '' OR prevent_pattern != '')"]
    params: list[Any] = []
    if line:
        where.append("(line='' OR line=?)")
        params.append(str(line).strip())
    clean_bot_id = str(bot_id or "").strip()
    if clean_bot_id:
        if include_global_bot:
            where.append("(bot_id='' OR bot_id=?)")
        else:
            where.append("bot_id=?")
        params.append(clean_bot_id)
    stamp = now()
    if enabled_only:
        where.append(intent_feedback.EFFECTIVE)
        params.append(stamp)
    base = "SELECT h.* FROM bot_habit_revisions h WHERE " + " AND ".join(where)
    order = " ORDER BY " + intent_feedback.EFFECTIVE + " DESC, created_at DESC, h.rowid DESC"
    params.append(stamp)
    page = max(1, min(int(limit or 60), 200))
    records = rows(db, base + order + " LIMIT ?", (*params, page))
    if include_intent_scopes and len(records) == page:
        # The workspace changes Bots without reloading its whole payload.
        # A busy Bot's recent rows must not hide another scope's controls.
        seen = {r["id"] for r in records}
        more = base + " AND h.target_kind='intent'" + order
        records.extend(r for r in rows(db, more, tuple(params)) if r["id"] not in seen)
    return intent_feedback.present(db, [hydrate_habit_revision(r) for r in records])


def is_prevent_pattern_active(db, pattern: str, *, line: str = "") -> bool:
    pat = str(pattern or "").strip()
    if not pat:
        return False
    # Check both exact line-scoped pattern and global pattern variant
    pats = [pat]
    parts = pat.split(":", 2)
    if len(parts) == 3 and parts[1]:
        pats.append(f"{parts[0]}::{parts[2]}")
    ph = ",".join("?" for _ in pats)
    row = maybe_one(
        db,
        f"SELECT id FROM bot_habit_revisions WHERE lesson_enabled=1 AND prevent_pattern IN ({ph}) LIMIT 1",
        tuple(pats),
    )
    return row is not None


def attach_revisions_to_habits(db, habits: list[dict[str, Any]], *, per_habit_limit: int = 8) -> list[dict[str, Any]]:
    """Attach `revision_count` and recent `revisions` array to each habit in batch."""
    if not habits:
        return habits
    hids = [str(h.get("id") or "") for h in habits if h.get("id")]
    if not hids:
        return habits
    ph = ",".join("?" for _ in hids)
    all_revs = rows(
        db,
        f"SELECT * FROM bot_habit_revisions WHERE habit_id IN ({ph}) ORDER BY created_at DESC",
        tuple(hids),
    )
    by_hid: dict[str, list[dict[str, Any]]] = {}
    for r in all_revs:
        hydrated = hydrate_habit_revision(r)
        if hydrated:
            by_hid.setdefault(str(hydrated["habit_id"]), []).append(hydrated)
    out: list[dict[str, Any]] = []
    for h in habits:
        item = dict(h)
        revs = by_hid.get(str(h.get("id") or ""), [])
        item["revision_count"] = len(revs)
        item["revisions"] = revs[: max(1, int(per_habit_limit))]
        out.append(item)
    return out


def update_habit_lesson(db, rev_id: str, patch: dict[str, Any]) -> dict[str, Any]:
    rid = str(rev_id or "").strip()
    cur = maybe_one(db, "SELECT * FROM bot_habit_revisions WHERE id=?", (rid,))
    if not cur:
        raise Problem("未找到对应修正与经验记录", 404)
    from . import intent_feedback
    current = intent_feedback.present(db, [dict(cur)])[0]
    next_enabled = int(bool(patch.get("lesson_enabled", current["lesson_enabled"])))
    next_lesson = (
        " ".join(str(patch["lesson_text"] or "").split()).strip()[:220]
        if "lesson_text" in patch
        else str(cur["lesson_text"] or "")
    )
    next_reason = (
        " ".join(str(patch["reason"] or "").split()).strip()[:200]
        if "reason" in patch
        else str(cur["reason"] or "")
    )
    db.execute(
        """UPDATE bot_habit_revisions
           SET lesson_enabled=?, lesson_text=?, reason=?
           WHERE id=?""",
        (next_enabled, next_lesson, next_reason, rid),
    )
    if next_lesson:
        from . import context_engine as _ce_ss
        if not next_enabled:
            _ce_ss.record_memory_tombstone(
                db,
                scope_bot=str(cur.get("bot_id") or ""),
                scope_line=str(cur.get("line") or ""),
                target_kind="intent",
                text=next_lesson,
            )
        else:
            _ce_ss.clear_memory_tombstone(
                db,
                scope_bot=str(cur.get("bot_id") or ""),
                scope_line=str(cur.get("line") or ""),
                target_kind="intent",
                text=next_lesson,
            )
    updated = hydrate_habit_revision(maybe_one(db, "SELECT * FROM bot_habit_revisions WHERE id=?", (rid,)))
    return intent_feedback.present(db, [updated])[0]


def delete_habit_lesson(db, rev_id: str) -> dict[str, Any]:
    rid = str(rev_id or "").strip()
    cur = maybe_one(db, "SELECT bot_id, line, lesson_text FROM bot_habit_revisions WHERE id=?", (rid,))
    res = db.execute("DELETE FROM bot_habit_revisions WHERE id=?", (rid,))
    if res.rowcount == 0:
        raise Problem("未找到对应修正与经验记录", 404)
    if cur and cur.get("lesson_text"):
        from . import context_engine as _ce_ss
        _ce_ss.record_memory_tombstone(
            db,
            scope_bot=str(cur.get("bot_id") or ""),
            scope_line=str(cur.get("line") or ""),
            target_kind="intent",
            text=str(cur["lesson_text"]),
        )
    return {"ok": True, "id": rid}


def restore_revoked_habit(db, rev_id: str) -> dict[str, Any]:
    """Restore a previously revoked habit from its revision snapshot and disable its suppression guard."""
    rid = str(rev_id or "").strip()
    cur = hydrate_habit_revision(maybe_one(db, "SELECT * FROM bot_habit_revisions WHERE id=?", (rid,)))
    if not cur:
        raise Problem("未找到对应修正记录", 404)
    snap = cur.get("before") if isinstance(cur.get("before"), dict) else {}
    if cur.get("target_kind") != "habit" or not (snap.get("title") or snap.get("instruction_text")):
        raise Problem("该记录不包含可恢复的习惯规则", 400)
    db.execute("UPDATE bot_habit_revisions SET lesson_enabled=0 WHERE id=?", (rid,))
    if cur.get("prevent_pattern"):
        db.execute("UPDATE bot_habit_revisions SET lesson_enabled=0 WHERE prevent_pattern=?", (str(cur["prevent_pattern"]),))
    hab = create_habit(
        db,
        {
            "id": snap.get("id") or cur.get("habit_id") or "",
            "line": snap.get("line") if "line" in snap else cur.get("line", ""),
            "bot_id": snap.get("bot_id") if "bot_id" in snap else cur.get("bot_id", ""),
            "kind": snap.get("kind") or "filter",
            "title": snap.get("title") or "",
            "instruction_text": snap.get("instruction_text") or "",
            "match": snap.get("match") if isinstance(snap.get("match"), dict) else {},
            "origin": "user_explicit",
            "enabled": True,
        },
        record_revision=False,
    )
    rev = record_habit_revision(
        db,
        habit_id=hab["id"],
        line=hab["line"],
        bot_id=hab.get("bot_id", ""),
        op="restore",
        source_origin="user_explicit",
        before=snap,
        after=habit_snapshot(hab),
        reason="从修正记录恢复规则",
        lesson_text="",
        prevent_pattern="",
        lesson_enabled=False,
    )
    return {"habit": hab, "revision": rev}


def list_habits(
    db,
    *,
    line: str = "",
    bot_id: str = "",
    include_global_bot: bool = True,
    kind: str = "",
    enabled_only: bool = False,
    with_revisions: bool = False,
) -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if line:
        where.append("(line='' OR line=?)")
        params.append(str(line).strip())
    clean_bot_id = str(bot_id or "").strip()
    if clean_bot_id:
        if include_global_bot:
            where.append("(bot_id='' OR bot_id=?)")
        else:
            where.append("bot_id=?")
        params.append(clean_bot_id)
    if kind:
        where.append("kind=?")
        params.append(str(kind).strip())
    if enabled_only:
        where.append("enabled=1")
    sql = "SELECT * FROM bot_habits"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if clean_bot_id and include_global_bot:
        sql += " ORDER BY enabled DESC, CASE WHEN bot_id != '' THEN 0 ELSE 1 END, hit_count DESC, updated_at DESC"
    else:
        sql += " ORDER BY enabled DESC, hit_count DESC, updated_at DESC"
    items = [hydrate_habit(r) for r in rows(db, sql, tuple(params))]  # type: ignore[misc]
    if with_revisions:
        items = attach_revisions_to_habits(db, items)
    return items


def create_habit(db, payload: dict[str, Any], *, record_revision: bool = False) -> dict[str, Any]:
    kind = str(payload.get("kind") or "filter").strip().lower()
    if kind not in VALID_HABIT_KINDS:
        raise Problem(f"不支持的习惯类型：{kind}")
    title = str(payload.get("title") or "").strip()[:140]
    instruction = str(payload.get("instruction_text") or "").strip()[:500]
    if not title and not instruction:
        raise Problem("请填写习惯标题或说明")
    if not title:
        title = instruction[:80]
    if not instruction:
        instruction = title
    origin = str(payload.get("origin") or "user_explicit").strip().lower()
    if origin not in VALID_HABIT_ORIGINS:
        origin = "user_explicit"
    match_obj = payload.get("match") if isinstance(payload.get("match"), dict) else {}
    h_line = str(payload.get("line") or "").strip()[:80]
    h_bot_id = str(payload.get("bot_id") or "").strip()[:64]
    enabled = 1 if payload.get("enabled", True) else 0
    hid = str(payload.get("id") or "").strip()[:64] or f"hab_{uid()[:10]}"
    existing = maybe_one(db, "SELECT * FROM bot_habits WHERE id=?", (hid,))
    stamp = now()
    db.execute(
        """INSERT OR REPLACE INTO bot_habits(
             id, line, bot_id, kind, title, match_json, instruction_text,
             origin, hit_count, enabled, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,COALESCE((SELECT hit_count FROM bot_habits WHERE id=?),0),?,
                    COALESCE((SELECT created_at FROM bot_habits WHERE id=?),?),?)""",
        (hid, h_line, h_bot_id, kind, title, pack(match_obj), instruction, origin, hid, enabled, hid, stamp, stamp),
    )
    hab = hydrate_habit(maybe_one(db, "SELECT * FROM bot_habits WHERE id=?", (hid,)))  # type: ignore[return-value]
    if record_revision and hab and not existing:
        reason = str(payload.get("reason") or "").strip()
        record_habit_revision(
            db,
            habit_id=hab["id"],
            line=hab["line"],
            bot_id=hab.get("bot_id", ""),
            op="create",
            source_origin=origin,
            before={},
            after=habit_snapshot(hab),
            reason=reason,
            lesson_text="",
            prevent_pattern="",
            lesson_enabled=False,
        )
    if origin == "user_explicit" and enabled and instruction:
        from . import context_engine as _ce_ss
        _ce_ss.clear_memory_tombstone(
            db, scope_bot=h_bot_id, scope_line=h_line, target_kind=kind, text=instruction,
        )
    return hab


def update_habit(
    db,
    habit_id: str,
    patch: dict[str, Any],
    *,
    return_revision: bool = False,
) -> dict[str, Any] | tuple[dict[str, Any], dict[str, Any] | None]:
    hid = str(habit_id or "").strip()
    cur_raw = maybe_one(db, "SELECT * FROM bot_habits WHERE id=?", (hid,))
    if not cur_raw:
        raise Problem("未找到对应习惯规则", 404)
    cur = hydrate_habit(cur_raw)
    assert cur is not None
    before_snap = habit_snapshot(cur)

    title = str(patch.get("title") if "title" in patch else cur["title"]).strip()[:140]
    instruction = str(patch.get("instruction_text") if "instruction_text" in patch else cur["instruction_text"]).strip()[:500]
    kind = str(patch.get("kind") if "kind" in patch else cur["kind"]).strip().lower()
    if kind not in VALID_HABIT_KINDS:
        raise Problem(f"不支持的习惯类型：{kind}")
    next_match = patch["match"] if isinstance(patch.get("match"), dict) else cur["match"]
    enabled = int(bool(patch["enabled"])) if "enabled" in patch else int(bool(cur["enabled"]))
    h_line = str(patch["line"]).strip()[:80] if "line" in patch else str(cur["line"])
    h_bot_id = str(patch["bot_id"]).strip()[:64] if "bot_id" in patch else str(cur.get("bot_id") or "")

    final_title = title or str(cur["title"])
    final_instruction = instruction or final_title
    content_changed = (
        final_title != cur["title"]
        or final_instruction != cur["instruction_text"]
        or kind != cur["kind"]
        or next_match != cur["match"]
        or h_line != cur["line"]
        or h_bot_id != str(cur.get("bot_id") or "")
    )
    enabled_changed = bool(enabled) != bool(cur["enabled"])
    was_secretary_learned = str(cur["origin"]) in ("auto_learned", "rescue_feedback")
    next_origin = "user_corrected" if (was_secretary_learned and content_changed) else str(cur["origin"])
    if "origin" in patch and str(patch.get("origin") or "").strip().lower() in VALID_HABIT_ORIGINS:
        next_origin = str(patch["origin"]).strip().lower()

    db.execute(
        """UPDATE bot_habits
           SET line=?, bot_id=?, kind=?, title=?, match_json=?, instruction_text=?, origin=?, enabled=?, updated_at=?
           WHERE id=?""",
        (h_line, h_bot_id, kind, final_title, pack(next_match), final_instruction, next_origin, enabled, now(), hid),
    )
    from . import context_engine as _ce_ss
    if content_changed and cur.get("instruction_text") and final_instruction != cur["instruction_text"]:
        _ce_ss.record_memory_tombstone(
            db,
            scope_bot=str(cur.get("bot_id") or ""),
            scope_line=str(cur.get("line") or ""),
            target_kind=str(cur.get("kind") or kind),
            text=str(cur["instruction_text"]),
        )
    if enabled and final_instruction and (enabled_changed or (content_changed and next_origin in ("user_explicit", "user_corrected"))):
        _ce_ss.clear_memory_tombstone(
            db, scope_bot=h_bot_id, scope_line=h_line, target_kind=kind, text=final_instruction,
        )
    elif enabled_changed and not enabled and final_instruction:
        _ce_ss.record_memory_tombstone(
            db, scope_bot=h_bot_id, scope_line=h_line, target_kind=kind, text=final_instruction,
        )
    updated = hydrate_habit(maybe_one(db, "SELECT * FROM bot_habits WHERE id=?", (hid,)))
    assert updated is not None

    rev: dict[str, Any] | None = None
    reason = str(patch.get("reason") or "").strip()
    want_record = bool(patch.get("record_revision", True))
    if want_record and (content_changed or enabled_changed or reason):
        op = "correct" if (was_secretary_learned and content_changed) else ("edit" if content_changed else "toggle")
        prevent_flag = bool(patch.get("prevent_recurrence", was_secretary_learned and content_changed))
        old_pat = compute_prevent_pattern(before_snap) if prevent_flag else ""
        new_pat = compute_prevent_pattern(habit_snapshot(updated))
        # Only guard old pattern if it actually differs from the new pattern
        prevent_pat = old_pat if (old_pat and old_pat != new_pat) else ""
        lesson_enabled = bool(patch.get("record_lesson", op in ("correct", "edit") or bool(reason)))
        rev = record_habit_revision(
            db,
            habit_id=hid,
            line=h_line or str(cur["line"]),
            bot_id=h_bot_id or str(cur.get("bot_id") or ""),
            op=op,
            source_origin=str(cur["origin"]),
            before=before_snap,
            after=habit_snapshot(updated),
            reason=reason,
            prevent_pattern=prevent_pat,
            lesson_enabled=lesson_enabled,
        )
    if return_revision:
        return updated, rev
    return updated


def delete_habit(
    db,
    habit_id: str,
    *,
    reason: str = "",
    prevent_recurrence: bool = True,
) -> dict[str, Any]:
    hid = str(habit_id or "").strip()
    cur_raw = maybe_one(db, "SELECT * FROM bot_habits WHERE id=?", (hid,))
    if not cur_raw:
        raise Problem("未找到对应习惯规则", 404)
    cur = hydrate_habit(cur_raw)
    assert cur is not None
    before_snap = habit_snapshot(cur)
    res = db.execute("DELETE FROM bot_habits WHERE id=?", (hid,))
    if res.rowcount == 0:
        raise Problem("未找到对应习惯规则", 404)
    if prevent_recurrence and cur.get("instruction_text"):
        from . import context_engine as _ce_ss
        _ce_ss.record_memory_tombstone(
            db,
            scope_bot=str(cur.get("bot_id") or ""),
            scope_line=str(cur.get("line") or ""),
            target_kind=str(cur.get("kind") or "tone"),
            text=str(cur["instruction_text"]),
        )
    prevent_pat = compute_prevent_pattern(before_snap) if prevent_recurrence else ""
    rev = record_habit_revision(
        db,
        habit_id=hid,
        line=str(cur["line"]),
        bot_id=str(cur.get("bot_id") or ""),
        op="revoke",
        source_origin=str(cur["origin"]),
        before=before_snap,
        after={},
        reason=reason,
        prevent_pattern=prevent_pat,
        lesson_enabled=bool(prevent_recurrence or reason or str(cur["origin"]) in ("auto_learned", "rescue_feedback")),
    )
    return {"ok": True, "id": hid, "revision": rev}


# ── Upgrade Proposals (L2 Whitelist) ─────────────────────────────────────────

def list_proposals(db, *, line: str = "", status: str = "") -> list[dict[str, Any]]:
    where: list[str] = []
    params: list[Any] = []
    if line:
        where.append("(line='' OR line=?)")
        params.append(str(line).strip())
    if status:
        where.append("status=?")
        params.append(str(status).strip())
    sql = "SELECT * FROM bot_upgrade_proposals"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 WHEN 'paused' THEN 2 ELSE 3 END, updated_at DESC"
    return [hydrate_proposal(r) for r in rows(db, sql, tuple(params))]  # type: ignore[misc]


def get_proposal(db, proposal_id: str) -> dict[str, Any] | None:
    return hydrate_proposal(maybe_one(db, "SELECT * FROM bot_upgrade_proposals WHERE id=?", (str(proposal_id or "").strip(),)))


def create_proposal(db, payload: dict[str, Any]) -> dict[str, Any]:
    pid = str(payload.get("id") or "").strip()[:64] or f"prop_{uid()[:10]}"
    p_line = str(payload.get("line") or "").strip()[:80]
    action_kind = str(payload.get("action_kind") or "feishu_reply").strip()[:48]
    title = str(payload.get("title") or "自动执行建议").strip()[:160]
    scope_desc = str(payload.get("scope_desc") or "").strip()[:240]
    match_obj = payload.get("match") if isinstance(payload.get("match"), dict) else {}
    ev_stats = payload.get("evidence_stats") if isinstance(payload.get("evidence_stats"), dict) else {}
    status = str(payload.get("status") or "pending").strip().lower()
    if status not in VALID_PROPOSAL_STATUSES:
        status = "pending"
    stamp = now()
    approved_at = stamp if status == "approved" else 0
    db.execute(
        """INSERT INTO bot_upgrade_proposals(
             id, line, action_kind, title, scope_desc, match_json,
             evidence_stats_json, status, approved_at, revision, created_at, updated_at
           ) VALUES(?,?,?,?,?,?,?,?,?,1,?,?)""",
        (pid, p_line, action_kind, title, scope_desc, pack(match_obj), pack(ev_stats), status, approved_at, stamp, stamp),
    )
    return get_proposal(db, pid)  # type: ignore[return-value]
